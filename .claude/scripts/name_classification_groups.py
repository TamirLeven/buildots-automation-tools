"""Name SystemClassificationGroupDefinitions groups after their model filenames.

Input : a project classification (SystemClassificationGroupDefinitions.json, or a
        zip / folder containing it) + one or more row-config JSONs (the per-CU /
        per-zone files that list the model links).
Output: the same classification, with every group_name replaced by the filename of
        the model whose document_id the group matches.

Values other than group_name are never touched; entry order is preserved.
"""

import argparse
import json
import re
from datetime import datetime
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

CLASSIFICATION_BASENAME = "SystemClassificationGroupDefinitions.json"


def downloads_dir(fallback: Path | None = None) -> Path:
    """The user's Downloads folder. Not everyone's lives under the home folder -
    OneDrive redirection is common - so check that too before giving up."""
    for candidate in (Path.home() / "Downloads",
                      Path.home() / "OneDrive" / "Downloads",
                      Path.home() / "OneDrive - Buildots" / "Downloads"):
        if candidate.is_dir():
            return candidate
    if fallback is not None:
        return fallback
    target = Path.home() / "Downloads"
    target.mkdir(parents=True, exist_ok=True)
    return target


# ---------------------------------------------------------------- loading


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def is_classification(obj: Any) -> bool:
    """A classification file has group_definitions.property_values as a list."""
    if not isinstance(obj, dict):
        return False
    gd = obj.get("group_definitions")
    if not isinstance(gd, dict):
        return False
    return isinstance(gd.get("property_values"), list)


def expand(path: Path, workdir: Path, tag: str) -> List[Path]:
    """Return the JSON files behind an argument: a .json, a .zip, or a folder."""
    if path.is_dir():
        return sorted(p for p in path.rglob("*.json"))
    if path.suffix.lower() == ".zip":
        dest = workdir / tag
        dest.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path) as zf:
            zf.extractall(dest)
        return sorted(p for p in dest.rglob("*.json"))
    if path.suffix.lower() == ".json":
        return [path]
    raise SystemExit(f"Unsupported input (expected .json, .zip or a folder): {path}")


# ---------------------------------------------------------------- mapping


def collect_doc_map(obj: Any, mapping: Dict[str, str], candidates: Dict[str, set],
                    conflicts: List[Tuple[str, str, str]]) -> int:
    """Walk a row config and record every document_id -> filename pair.

    `mapping` is first-wins. `candidates` keeps every filename ever seen for an ID,
    because document IDs are not always unique across CUs.
    """
    added = 0
    stack = [obj]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            doc_id, filename = x.get("document_id"), x.get("filename")
            if doc_id is not None and filename is not None:
                key, value = str(doc_id), str(filename)
                candidates.setdefault(key, set()).add(value)
                if key not in mapping:
                    mapping[key] = value
                    added += 1
                elif mapping[key] != value:
                    conflicts.append((key, mapping[key], value))
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
    return added


EXPORT_DATE_RE = re.compile(r"(\d{2})[_-](\d{2})[_-](\d{4})")


def export_date(name: str) -> str | None:
    """Pull the dd_mm_yyyy export stamp out of a row config filename, if present."""
    m = EXPORT_DATE_RE.search(name)
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else None


def is_unresolved(entry: dict) -> bool:
    """True when group_name is empty or still just the raw document id."""
    name = str(entry.get("group_name", ""))
    return (not name) or name in [str(m) for m in entry.get("match", [])]


# ---------------------------------------------------------------- writing


def write_output(classification: Any, out_path: Path, source_zip: Path | None) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(classification, ensure_ascii=False, indent=2)

    if out_path.suffix.lower() != ".zip":
        out_path.write_text(text, encoding="utf-8")
        return

    # Keep every other entry of the source zip byte-identical; replace only the
    # classification file. A zip we did not come from just gets the one file.
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        wrote = False
        if source_zip is not None:
            with zipfile.ZipFile(source_zip) as src:
                for info in src.infolist():
                    if Path(info.filename).name == CLASSIFICATION_BASENAME and not wrote:
                        zf.writestr(info.filename, text)
                        wrote = True
                    else:
                        zf.writestr(info, src.read(info.filename))
        if not wrote:
            zf.writestr(CLASSIFICATION_BASENAME, text)


RULE = "=" * 68
THIN = "-" * 68


def render(report: dict) -> str:
    """The human-facing summary. ASCII only - this is read in a cmd.exe window."""
    L: List[str] = ["", RULE, "  NAME CLASSIFICATION GROUPS", RULE, ""]

    cus = report["cu_names"]
    dates = report["export_dates"]
    L.append(f"  Classification : {report['total_entries']:,} groups")
    L.append(f"  Row configs    : {len(report['row_config_files'])} file(s), "
             f"{report['document_ids_in_map']:,} document IDs")
    if cus:
        L.append(f"  CUs covered    : {', '.join(cus)}")
    if dates:
        L.append(f"  Export date(s) : {', '.join(dates)}")
    L.append("")

    unresolved = report["unresolved_after"]
    if unresolved:
        L += [THIN, f"  RESULT:  INCOMPLETE - {unresolved:,} groups still have no name", THIN]
    elif report["nothing_to_do"]:
        L += [THIN, "  RESULT:  NOTHING TO DO - every group already has the right name", THIN]
    else:
        L += [THIN, "  RESULT:  COMPLETE - every group that could be named, was", THIN]
    L.append("")
    L.append(f"   {report['entries_renamed']:>6,}  groups renamed")
    L.append(f"   {unresolved:>6,}  groups still showing a raw document ID")
    if report["overwritten_count"]:
        L.append(f"   {report['overwritten_count']:>6,}  existing names replaced      (listed below)")
    if report["kept_ambiguous_count"]:
        L.append(f"   {report['kept_ambiguous_count']:>6,}  ambiguous IDs left untouched (listed below)")
    if report["kept_existing_count"]:
        L.append(f"   {report['kept_existing_count']:>6,}  groups that already had a name, left alone")
    L.append("")
    if not report["rename_existing"]:
        L += ["  Only groups with no name were touched. Names already in the file",
              "  were never changed. (--rename-existing overrides this.)", ""]

    if unresolved:
        L += [
            "  !!  WHAT TO DO",
            "",
            "      These groups are unnamed because no row config you gave me knows",
            "      those models. A project has ONE row config per CU/zone, and each",
            "      one only knows its own - so you need them all.",
            "",
            f"      You gave me {len(report['row_config_files'])} file(s)"
            + (f": {', '.join(cus)}" if cus else "") + ".",
            "      Send the rest, from the same export, and run this again.",
            "",
            "      Unnamed document IDs (first few): "
            + ", ".join(report["unresolved_document_ids"][:6]),
            "",
        ]

    if len(dates) > 1:
        L += [
            f"  !!  The row configs come from {len(dates)} different exports: {', '.join(dates)}.",
            "      A day or two apart is one batch and fine. Months apart means the",
            "      older file holds stale names that can overwrite correct ones -",
            "      check the replaced names below.",
            "",
        ]

    if report["overwritten_entries"]:
        L += ["  REPLACED NAMES - these already had a real filename, worth a glance:", ""]
        for o in report["overwritten_entries"][:10]:
            L += [f"      {o['document_id']}", f"        was : {o['was']}", f"        now : {o['now']}"]
        L.append("")

    if report["kept_ambiguous_entries"]:
        L += ["  AMBIGUOUS - row configs disagree on these IDs, so the name already",
              "  in the file was kept. Nothing changed; no action needed:", ""]
        for k in report["kept_ambiguous_entries"][:10]:
            L += [f"      {k['document_id']}", f"        kept  : {k['kept']}"]
            for other in k["other_candidates"][:3]:
                L.append(f"        other : {other}")
        L.append("")

    if report["nothing_to_do"] and not report["output"]:
        L += ["  No file written - the classification is already correct as it is.", ""]
    elif report["dry_run"]:
        L += ["  DRY RUN - nothing was written.", ""]
    else:
        L += ["  SAVED TO:", f"      {report['output']}", ""]
    L.append(RULE)
    return "\n".join(L)


PATH_TOKEN = re.compile(r'"([^"]+)"|(\S+)')
PATH_START = re.compile(r'^(?:[A-Za-z]:[\\/]|\\\\)')


def parse_dropped_line(line: str) -> List[str]:
    """Pull paths out of a line of text dropped into the console window.

    Dragging a file into a terminal types its path, quoted when it holds spaces,
    and several files dropped at once arrive space-separated on one line. A path
    pasted by hand may have no quotes, so unquoted runs are glued back together:
    a new path is assumed to start only at 'X:\\' or '\\\\'.
    """
    tokens = [("q", q) if q else ("b", b) for q, b in PATH_TOKEN.findall(line)]
    out: List[str] = []
    buffer: List[str] = []

    def flush() -> None:
        if buffer:
            out.append(" ".join(buffer))
            buffer.clear()

    for kind, text in tokens:
        if kind == "q":
            flush()
            out.append(text)
        elif PATH_START.match(text) or not buffer:
            flush()
            buffer.append(text)
        else:
            buffer.append(text)
    flush()
    # A pasted path can pick up a BOM or zero-width space, raw or mis-decoded as
    # "i>>?" in a cp1252 console. None of those can begin a real path.
    junk = "\N{ZERO WIDTH NO-BREAK SPACE}\N{ZERO WIDTH SPACE}\N{LATIN SMALL LETTER I WITH DIAERESIS}" \
           "\N{RIGHT-POINTING DOUBLE ANGLE QUOTATION MARK}\N{INVERTED QUESTION MARK} \"'"
    return [cleaned for cleaned in (p.strip(junk) for p in out) if cleaned]


def prompt_for_files() -> List[str]:
    """Collect input files by letting the user drag them into this window."""
    print("")
    print(RULE)
    print("  NAME CLASSIFICATION GROUPS")
    print(RULE)
    print("")
    print("  DRAG YOUR FILES INTO THIS WINDOW, then press ENTER.")
    print("")
    print("    - Drag the project classification (the config .zip or")
    print("      SystemClassificationGroupDefinitions.json) and ALL of the")
    print("      project's CU / zone row config .json files.")
    print("    - You can drop them all at once, or a few at a time.")
    print("    - When the list is complete, press ENTER on an empty line.")
    print("")

    collected: List[str] = []
    while True:
        try:
            # Strip a stray BOM / zero-width space: pasting from some editors
            # and terminals prefixes one, which would corrupt the first path.
            line = input("  drop files here > ").lstrip("\N{ZERO WIDTH NO-BREAK SPACE}"
                                                        "\N{ZERO WIDTH SPACE}").strip()
        except EOFError:
            break
        if not line:
            if collected:
                break
            print("     Nothing dropped yet - drag the files into this window first.")
            continue
        found = parse_dropped_line(line)
        added = [p for p in found if p not in collected]
        collected.extend(added)
        missing = [p for p in added if not Path(p).exists()]
        print(f"     + {len(added)} file(s), {len(collected)} in total."
              + ("  Press ENTER when done." if collected else ""))
        for m in missing:
            print(f"     !! not found: {m}")
    return collected


def confirm(paths: List[str]) -> bool:
    """Show what was dropped and wait for ENTER. Done here rather than in the .bat
    because cmd's string parsing mangles names holding & ^ ( ) - and the real files
    are named things like 'Configurations_..._110 (1).zip'."""
    print("")
    print(RULE)
    print("  NAME CLASSIFICATION GROUPS")
    print(RULE)
    print("")
    print("  Files you dropped:")
    print("")
    missing = 0
    for i, raw in enumerate(paths, 1):
        p = Path(raw)
        if p.exists():
            print(f"    {i:>2}. {p.name}")
        else:
            missing += 1
            print(f"    {i:>2}. [MISSING] {raw}")
    print("")
    print(f"  {len(paths)} file(s): 1 classification + the CU / zone row configs.")
    print("  Remember: EVERY zone's row config, or some groups stay unnamed.")
    if missing:
        print(f"  !! {missing} of them could not be found - check the list above.")
    print("")
    print(THIN)
    print("")
    try:
        answer = input("  Press ENTER to start, or type N then ENTER to cancel: ").strip().lower()
    except EOFError:
        return True
    return answer != "n"


def safe_name(text: str) -> str:
    """Make a string usable in a filename."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-")[:60]


def default_output_name(project: str | None, ext: str) -> str:
    """A name you can actually spot in a Downloads folder full of near-identical
    exports: distinct prefix, the project, and the moment it was made."""
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    middle = f"_{safe_name(project)}" if project else ""
    return f"NAMED{middle}_{stamp}.{ext}"


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix, n = path.stem, path.suffix, 2
    while True:
        candidate = path.with_name(f"{stem}_{n}{suffix}")
        if not candidate.exists():
            return candidate
        n += 1


# ---------------------------------------------------------------- main


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inputs", nargs="*",
                    help="classification (.json/.zip/folder) and row config(s) (.json/.zip/folder), in any order")
    ap.add_argument("-o", "--output", help="output path; defaults to Downloads/SystemClassificationGroupDefinitions.zip")
    ap.add_argument("--format", choices=["zip", "json"], help="force output format (default: follow the output path / zip)")
    ap.add_argument("--dry-run", action="store_true", help="report without writing anything")
    ap.add_argument("--overwrite", action="store_true", help="overwrite the output path instead of adding a suffix")
    ap.add_argument("--confirm", action="store_true",
                    help="list the input files and wait for ENTER before doing anything")
    ap.add_argument("--prompt-for-files", action="store_true",
                    help="when no files are given, ask the user to drag them into the window")
    ap.add_argument("--path-file", help="write the output path to this file (the .bat uses it to "
                                        "open Explorer on the result)")
    ap.add_argument("--json", action="store_true",
                    help="print the full machine-readable report instead of the summary")
    ap.add_argument("--rename-existing", action="store_true",
                    help="also correct groups that already carry a real filename "
                         "(default: only fill in groups that have no name)")
    ap.add_argument("--write-anyway", action="store_true",
                    help="write the output file even when nothing needed renaming")
    ap.add_argument("--allow-incomplete", action="store_true",
                    help="exit 0 even when entries are left unresolved for want of row configs")
    args = ap.parse_args(list(argv) if argv is not None else None)

    if not args.inputs and args.prompt_for_files:
        args.inputs = prompt_for_files()
    if not args.inputs:
        ap.error("no input files given")

    if args.confirm and not confirm(args.inputs):
        print("\n  Cancelled. Nothing was changed.\n")
        return 1

    workdir = Path(tempfile.mkdtemp(prefix="classgroups_"))
    try:
        classification = None
        classification_path: Path | None = None
        source_zip: Path | None = None
        row_files: List[Path] = []

        # Sort every supplied file into "the classification" or "a row config".
        for i, raw in enumerate(args.inputs):
            path = Path(raw).expanduser()
            if not path.exists():
                raise SystemExit(f"Input not found: {path}")
            is_zip = path.suffix.lower() == ".zip"
            for jf in expand(path, workdir, f"in{i}"):
                try:
                    obj = load_json(jf)
                except Exception as exc:
                    print(f"WARNING: could not read {jf}: {exc}", file=sys.stderr)
                    continue
                if classification is None and is_classification(obj):
                    classification, classification_path = obj, jf
                    source_zip = path if is_zip else None
                else:
                    row_files.append(jf)

        if classification is None:
            raise SystemExit("No classification file found (needs group_definitions.property_values).")
        if not row_files:
            raise SystemExit("No row config file found (needs document_id/filename pairs).")

        doc_map: Dict[str, str] = {}
        doc_candidates: Dict[str, set] = {}
        conflicts: List[Tuple[str, str, str]] = []
        per_file = {}
        for jf in row_files:
            try:
                obj = load_json(jf)
            except Exception as exc:
                print(f"WARNING: could not read {jf}: {exc}", file=sys.stderr)
                continue
            per_file[jf.name] = {
                "document_ids": collect_doc_map(obj, doc_map, doc_candidates, conflicts),
                "cu_name": obj.get("cu_name") if isinstance(obj, dict) else None,
                "project_name": obj.get("project_name") if isinstance(obj, dict) else None,
                "export_date": export_date(jf.name),
            }

        entries = classification["group_definitions"]["property_values"]
        before_unresolved = sum(1 for e in entries if is_unresolved(e))

        renamed = 0
        matched = 0
        overwritten: List[dict] = []
        kept_ambiguous: List[dict] = []
        kept_existing: List[dict] = []
        for e in entries:
            for m in e.get("match", []):
                key = str(m)
                if key in doc_map:
                    matched += 1
                    old = e.get("group_name")
                    if old == doc_map[key]:
                        break
                    # A document ID is not always unique across CUs. When the row
                    # configs disagree about one and the entry already holds one of
                    # the candidate filenames, that existing name is as good an
                    # answer as any - keep it rather than letting file order decide.
                    if len(doc_candidates.get(key, ())) > 1 and old in doc_candidates[key]:
                        kept_ambiguous.append({
                            "document_id": key, "kept": old,
                            "other_candidates": sorted(doc_candidates[key] - {old}),
                        })
                        break
                    if not is_unresolved(e):
                        # By default the tool only fills in blanks. A group that
                        # already carries a real filename is left exactly as it
                        # is, so a stale or disagreeing row config can never
                        # damage a name that was already right.
                        if not args.rename_existing:
                            kept_existing.append({
                                "document_id": key, "kept": old, "row_configs_say": doc_map[key]})
                            break
                        # Opted in: replacing a real filename is worth flagging.
                        overwritten.append({"document_id": key, "was": old, "now": doc_map[key]})
                    e["group_name"] = doc_map[key]
                    renamed += 1
                    break

        after_unresolved = [e for e in entries if is_unresolved(e)]

        projects = [v["project_name"] for v in per_file.values() if v.get("project_name")]
        project = str(projects[0]) if projects else None

        # A classification that is already fully named needs no new file. Writing
        # one anyway invites someone to upload a pointless copy.
        nothing_to_do = (renamed == 0 and not after_unresolved)

        out_path = None
        if not args.dry_run and not (nothing_to_do and not args.write_anyway):
            if args.output:
                out_path = Path(args.output).expanduser()
            else:
                ext = "json" if args.format == "json" else "zip"
                near_input = Path(args.inputs[0]).expanduser().resolve().parent
                out_path = downloads_dir(near_input) / default_output_name(project, ext)
            if args.format == "json" and out_path.suffix.lower() == ".zip":
                out_path = out_path.with_suffix(".json")
            if args.format == "zip" and out_path.suffix.lower() != ".zip":
                out_path = out_path.with_suffix(".zip")
            if not args.overwrite:
                out_path = unique_path(out_path)
            write_output(classification, out_path, source_zip)
            if args.path_file:
                Path(args.path_file).write_text(str(out_path), encoding="utf-8")

        # Warnings. The common mistake is supplying only some of a project's CU/zone
        # row configs, which leaves entries unresolved and looks like a broken file.
        warnings: List[str] = []
        cus = sorted({str(v["cu_name"]) for v in per_file.values() if v["cu_name"]})
        dates = sorted({v["export_date"] for v in per_file.values() if v["export_date"]})

        if after_unresolved:
            warnings.append(
                f"INCOMPLETE: {len(after_unresolved)} of {len(entries)} entries are still named "
                f"after their raw document ID, because no supplied row config knows those models. "
                f"You supplied {len(per_file)} row config(s)"
                + (f" covering CU(s): {', '.join(cus)}. " if cus else ". ")
                + "A project has one row config per CU/zone - supply the rest of them, from the "
                "same export, and re-run. Pass --allow-incomplete to silence this."
            )
        if len(dates) > 1:
            warnings.append(
                f"MIXED EXPORT DATES: the row configs come from {len(dates)} different exports "
                f"({', '.join(dates)}). An older export carries stale document_id -> filename pairs "
                "and can overwrite a correct name with an outdated one. Check conflicting_document_ids "
                "and overwritten_entries below, or re-run with one export only."
            )
        if conflicts:
            warnings.append(
                f"CONFLICTS: {len(conflicts)} document ID(s) got different filenames in different row "
                "configs; where the entry's current name was not itself one of the candidates, the "
                "first file supplied won."
            )
        if kept_ambiguous:
            warnings.append(
                f"AMBIGUOUS: {len(kept_ambiguous)} entry/entries matched a document ID that several row "
                "configs name differently, and kept the name they already had because it was one of the "
                "candidates. Nothing was changed for them; see kept_ambiguous_entries."
            )
        if overwritten:
            warnings.append(
                f"OVERWRITES: {len(overwritten)} entry/entries already had a real filename that was "
                "replaced with a different one, because --rename-existing was passed. These are the "
                "renames worth eyeballing."
            )
        if kept_existing:
            warnings.append(
                f"KEPT: {len(kept_existing)} group(s) already had a name that the row configs spell "
                "differently; they were left untouched. Pass --rename-existing to apply those changes."
            )

        report = {
            "classification_file": str(classification_path),
            "row_config_files": per_file,
            "cu_names": cus,
            "export_dates": dates,
            "warnings": warnings,
            "complete": not after_unresolved,
            "document_ids_in_map": len(doc_map),
            "total_entries": len(entries),
            "entries_matched": matched,
            "entries_renamed": renamed,
            "unresolved_before": before_unresolved,
            "unresolved_after": len(after_unresolved),
            "unresolved_document_ids": [str(e.get("match", [""])[0]) for e in after_unresolved[:25]],
            "conflicting_document_ids": [
                {"document_id": d, "kept": a, "ignored": b} for d, a, b in conflicts[:10]
            ],
            "conflict_count": len(conflicts),
            "nothing_to_do": nothing_to_do,
            "overwritten_entries": overwritten[:25],
            "overwritten_count": len(overwritten),
            "kept_ambiguous_entries": kept_ambiguous[:25],
            "kept_ambiguous_count": len(kept_ambiguous),
            "kept_existing_entries": kept_existing[:25],
            "kept_existing_count": len(kept_existing),
            "rename_existing": bool(args.rename_existing),
            "output": str(out_path) if out_path else None,
            "dry_run": bool(args.dry_run),
        }
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(render(report))

        return 2 if (after_unresolved and not args.allow_incomplete) else 0
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
