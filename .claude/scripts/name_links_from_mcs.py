"""Fill unnamed classification links with the Link Name from the project's MCS reports.

Same rules as "MCS Link Namer.html" - change both together.

usage: name_links_from_mcs.py <classification.json | config.zip> <report.html | folder> ...
       [--mode auto|names|groups] [--set ID=NAME ...] [--merge GROUP ...] [-o OUT.zip] [--dry-run]
In groups mode NAME is the group to put that link in.
Prints a JSON report to stdout.
"""
import argparse
import datetime
import json
import re
import sys
import zipfile
from html.parser import HTMLParser
from pathlib import Path

ADDED, DELETED = "\u2795", "\u2796"


class Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self.stack = [], []

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            rows = []
            self.tables.append(rows)
            self.stack.append([rows, None, None])
        elif self.stack and tag == "tr":
            self.stack[-1][1] = []
            self.stack[-1][0].append(self.stack[-1][1])
        elif self.stack and tag in ("td", "th") and self.stack[-1][1] is not None:
            self.stack[-1][2] = []
            self.stack[-1][1].append(self.stack[-1][2])

    def handle_endtag(self, tag):
        if tag == "table" and self.stack:
            self.stack.pop()
        elif self.stack and tag in ("td", "th"):
            self.stack[-1][2] = None

    def handle_data(self, data):
        if self.stack and self.stack[-1][2] is not None:
            self.stack[-1][2].append(data)


def is_child(doc_id, name, parent_id):
    """Ids listed under a [Parent Link] row: parent id + suffix, a short running number,
    or (some 16-digit DWG parents, unstructured names only) a sibling number."""
    # a short parent id ("2", "3") is a prefix of most long ids, so only short ids can be its children
    return len(doc_id) < 8 or (len(parent_id) >= 8 and doc_id.startswith(parent_id)) or (
        not link_key(name) and len(parent_id) >= 16 and len(doc_id) == len(parent_id) and doc_id[:8] == parent_id[:8])


def parse_report(path):
    parser = Tables()
    parser.feed(path.read_text(encoding="utf-8-sig", errors="replace"))
    tables = [[["".join(c).strip() for c in row] for row in t] for t in parser.tables]
    info = {"file": str(path), "cu": "", "project": "", "model_date": "", "report_date": "", "links": [], "added": 0}
    labels = {"Project Name:": "project", "Construction Unit:": "cu", "Model Export Date:": "model_date",
              "Report Export Date:": "report_date"}
    found = False
    for table in tables:
        header = None
        parent = None  # (id, name) of the [Parent Link] row the current rows belong to
        for row in table:
            for i, cell in enumerate(row[:-1]):
                if cell in labels and not info[labels[cell]]:
                    info[labels[cell]] = row[i + 1]
            if "Document ID:" in row and "Link Name:" in row and "Status" in row:
                header = {name: row.index(name) for name in ("Status", "Document ID:", "Link Name:")}
                found = True
                continue
            if not header or len(row) <= max(header.values()):
                continue
            match = re.match(r"^(.*?)\s*(?:\([^()]*\))?\s*(?:\[[^\]]*\])?$", row[header["Document ID:"]], re.S)
            doc_id = match.group(1).strip() if match else ""
            name = row[header["Link Name:"]]
            status = row[header["Status"]]
            inherited = None
            if "[Parent Link]" in row[header["Document ID:"]]:
                parent = (doc_id, name)
            elif parent and is_child(doc_id, name, parent[0]):
                inherited = parent[1]
            else:
                parent = None
            if doc_id and name and DELETED not in status:
                info["links"].append((doc_id, name, ADDED in status, inherited))
                info["added"] += ADDED in status
    return info if found else None


def load_classification(path):
    """A bare JSON, or a zip holding it (a configuration export). Read in memory, never extracted."""
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            names = [n for n in archive.namelist()
                     if n.rsplit("/", 1)[-1] == "SystemClassificationGroupDefinitions.json"]
            if len(names) != 1:
                return None
            raw = archive.read(names[0])
    else:
        raw = path.read_bytes()
    data = json.loads(raw.decode("utf-8-sig"))
    ok = isinstance(data, dict) and "property_values" in data.get("group_definitions", {})
    return data if ok else None


def is_unnamed(entry):
    name = (entry.get("group_name") or "").strip()
    # the system also leaves new links in one entry whose "name" is the comma list of their IDs
    return not name or name in entry.get("match", []) or bool(re.fullmatch(r"\d+(\s*,\s*\d+)+", name))


def analyse(classification, reports):
    links = {}  # id -> {name -> {"cus": [], "added": bool}}
    for report in reports:
        for doc_id, name, added, _ in report["links"]:
            slot = links.setdefault(doc_id, {}).setdefault(name, {"cus": [], "added": False})
            if report["cu"] not in slot["cus"]:
                slot["cus"].append(report["cu"])
            slot["added"] = slot["added"] or added

    result = {"named": [], "conflicts": [], "differences": [], "missing": []}
    for index, entry in enumerate(classification["group_definitions"]["property_values"]):
        options = {}
        for doc_id in entry.get("match", []):
            for name, slot in links.get(doc_id, {}).items():
                merged = options.setdefault(name, {"name": name, "cus": [], "added": False})
                merged["cus"] += [c for c in slot["cus"] if c not in merged["cus"]]
                merged["added"] = merged["added"] or slot["added"]
        options = list(options.values())
        item = {"index": index, "id": ", ".join(entry.get("match", [])), "current": entry.get("group_name") or ""}
        if is_unnamed(entry):
            if not options:
                result["missing"].append(item)
            elif len(options) == 1:
                result["named"].append({**item, **options[0]})
            else:
                result["conflicts"].append({**item, "options": options})
        else:
            new = [o for o in options if o["added"]]
            if new and item["current"] not in [o["name"] for o in options]:
                result["differences"].append({**item, "options": new})
    return result


def date_key(text):
    return "".join(reversed(text.split("-")))  # dd-mm-yyyy -> yyyymmdd


def latest_per_cu(reports):
    """An MCS folder keeps every past export; only the newest one of each CU counts."""
    best = {}
    for r in reports:
        key = (r["project"], r["cu"] or r["file"])
        rank = (date_key(r["model_date"]), date_key(r["report_date"]))
        if key not in best or rank > best[key][0]:
            best[key] = (rank, r)
    used = sorted((r for _, r in best.values()), key=lambda r: r["cu"])
    return used, [r for r in reports if r not in used]


# ---------- group mode: classification entries are "UPN - 132-MX-PTS" groups holding many links ----------
GROUP_NAME = re.compile(r"^(.*?)(\d{3})-([A-Z0-9]{2})-([A-Z0-9]{3})\s*$")
# PROJ1-3FK-132-MX-C0Z00-PTS-CM.nwc -> UPN number 132, system MX, trade PTS
LINK_KEY = re.compile(r"(?<![A-Z0-9])(\d{3})-([A-Z0-9]{2})-[A-Z0-9]{5}-([A-Z0-9]{3})(?![A-Z0-9])")
# models without that pattern follow their siblings: 1249_SM1_..., IFF-PROJ1-MLB-...
FAMILY = re.compile(r"^(\d+_[A-Za-z0-9]+_|IFF-[A-Za-z0-9]+-[A-Za-z]+-)")


def key_of(number, system, trade):
    return f"{number}-{system.replace('0', 'O')}-{trade}"  # file names say A0/I0, group names AO/IO


def group_key(name):
    m = GROUP_NAME.match(name or "")
    return key_of(m[2], m[3], m[4]) if m else None


def clean(name):
    return re.sub("[\u200b-\u200f\u202a-\u202e\ufeff]", "", name).strip()


def link_key(name):
    m = LINK_KEY.search(clean(name).upper())
    return key_of(m[1], m[2], m[3]) if m else None


def family_of(name):
    m = FAMILY.match(clean(name))
    return m[1] if m else None


def detect_mode(classification):
    named = [e for e in classification["group_definitions"]["property_values"] if not is_unnamed(e)]
    grouped = sum(1 for e in named if group_key(e["group_name"]))
    return "groups" if named and grouped * 2 > len(named) else "names"


def analyse_groups(classification, reports):
    values = classification["group_definitions"]["property_values"]
    links = {}  # id -> {name -> [cus]}
    parents = {}  # (id, name) -> parent link name
    new_ids = {doc_id for report in reports for doc_id, _, is_new, _ in report["links"] if is_new}
    for report in reports:
        for doc_id, name, _, parent in report["links"]:
            if parent:
                parents[doc_id, name] = parent
            cus = links.setdefault(doc_id, {}).setdefault(name, [])
            if report["cu"] not in cus:
                cus.append(report["cu"])

    def key_for(doc_id, name):
        # a child model goes where its parent link goes; its own name counts only without a structured parent
        return link_key(parents.get((doc_id, name), "")) or link_key(name)

    by_key, by_name, families, prefixes = {}, {}, {}, []
    for index, entry in enumerate(values):
        if is_unnamed(entry):
            continue
        name = entry["group_name"]
        by_name.setdefault(name, []).append(index)
        key = group_key(name)
        if key:
            prefixes.append(GROUP_NAME.match(name)[1])
            best = by_key.get(key)
            if best is None or len(entry["match"]) > len(values[best]["match"]):
                by_key[key] = index
        for doc_id in entry["match"]:
            for link in links.get(doc_id, {}):
                if family_of(link):
                    families.setdefault(family_of(link), set()).add(name)
    prefix = max(prefixes, key=prefixes.count) if prefixes else "UPN - "

    result = {"prefix": prefix, "moves": [], "decisions": [], "missing": [], "recommendations": [],
              "duplicates": [{"group": n, "entries": len(i), "links": sum(len(values[k]["match"]) for k in i),
                              "new_ids": [d for k in i for d in values[k]["match"] if d in new_ids],
                              "smaller_ids": [d for k in i if k != max(i, key=lambda x: len(values[x]["match"]))
                                              for d in values[k]["match"]]}
                             for n, i in by_name.items() if len(i) > 1],
              "groups": sorted(by_name)}
    for index, entry in enumerate(values):
        if is_unnamed(entry):
            for doc_id in entry["match"]:
                names = links.get(doc_id, {})
                if not names:
                    result["missing"].append({"index": index, "id": doc_id})
                    continue
                keys = {key_for(doc_id, n) for n in names}
                item = {"index": index, "id": doc_id, "name": " / ".join(names),
                        "cus": sorted({c for v in names.values() for c in v})}
                # named in the output only where the parent changed the answer
                via = sorted({parents[doc_id, n] for n in names
                              if (doc_id, n) in parents and key_for(doc_id, n) != link_key(n)})
                if via:
                    item["parent"] = " / ".join(via)
                if len(keys) == 1 and None not in keys:
                    key = keys.pop()
                    target = values[by_key[key]]["group_name"] if key in by_key else prefix + key
                    result["moves"].append({**item, "group": target, "new": key not in by_key})
                else:
                    options = {prefix + k for k in keys if k}
                    for n in names:
                        options |= families.get(family_of(n), set())
                    result["decisions"].append({**item, "options": sorted(options)})
            continue
        current = group_key(entry["group_name"])
        if not current:
            continue
        for doc_id in entry["match"]:
            keys = {key_for(doc_id, n) for n in links.get(doc_id, {})}
            if len(keys) == 1 and None not in keys and current not in keys:
                key = keys.pop()
                target = values[by_key[key]]["group_name"] if key in by_key else prefix + key
                result["recommendations"].append({"index": index, "id": doc_id, "name": " / ".join(links[doc_id]),
                                                  "group": entry["group_name"], "suggested": target,
                                                  "new": doc_id in new_ids})
    return result


def apply_groups(classification, placements, merges):
    """placements: {doc id: group name}. merges: group names whose repeated entries become one."""
    values = classification["group_definitions"]["property_values"]
    flagged = bool(values) and values[-1].get("append_undefined_results") is True \
        and sum(e.get("append_undefined_results") is True for e in values) == 1
    flag_entry = values[-1] if flagged else None
    targets = {}
    for entry in values:
        if not is_unnamed(entry):
            best = targets.get(entry["group_name"])
            if best is None or len(entry["match"]) > len(best["match"]):
                targets[entry["group_name"]] = entry
    next_index = max((e.get("group_index", 0) for e in values), default=0) + 1
    # which entries to drop is decided only at the end: one emptied by a move can still receive a merge
    originally_empty = [e for e in values if not e["match"]]
    moving = []
    for entry in values:
        going = [i for i in entry["match"] if i in placements]
        if going:
            moving.append((entry, going))
    for entry, going in moving:
        entry["match"] = [i for i in entry["match"] if i not in going]
        for doc_id in going:
            name = placements[doc_id]
            if name not in targets:
                new = {**entry, "match": [], "group_name": name, "group_index": next_index,
                       "append_undefined_results": False}
                next_index += 1
                # the new group takes the place of the unnamed entry it came from
                values.insert(next(k for k, e in enumerate(values) if e is entry), new)
                targets[name] = new
            targets[name]["match"].append(doc_id)
        if entry["match"] and "," in entry["group_name"] and is_unnamed(entry):
            entry["group_name"] = ",".join(entry["match"])  # the list no longer names links that left
    for name in merges:
        same = [e for e in values if e["group_name"] == name]
        for extra in same:
            if extra is not targets.get(name):
                targets[name]["match"] += [i for i in extra["match"] if i not in targets[name]["match"]]
                extra["match"] = []
    values[:] = [e for e in values if e["match"] or any(e is x for x in originally_empty)]
    if flagged and values:
        if any(e is flag_entry for e in values):
            flag_entry["append_undefined_results"] = False
        values[-1]["append_undefined_results"] = True


def placement_of(values):
    """id -> (name of its entry, still unnamed, links sharing that name)"""
    sizes = {}
    for e in values:
        sizes[e.get("group_name")] = sizes.get(e.get("group_name"), 0) + len(e["match"])
    return {i: (e.get("group_name"), is_unnamed(e), sizes[e.get("group_name")]) for e in values for i in e["match"]}


def link_table(reports, before, after, mode, by_parent):
    """One row per link: everything the output changes, plus every link the MCS marks as added."""
    seen, added = {}, {}  # id -> (names, cus); (id, name) -> cus of the rows marked as added
    for report in reports:
        for doc_id, name, is_new, _ in report["links"]:
            names, cus = seen.setdefault(doc_id, ({}, set()))
            names[name] = None
            cus.add(report["cu"])
            if is_new:
                added.setdefault((doc_id, name), set()).add(report["cu"])
    new_ids = {doc_id for doc_id, _ in added}
    items = [(doc_id, name, cus, True) for (doc_id, name), cus in added.items()]
    items += [(doc_id, " / ".join(seen[doc_id][0]), seen[doc_id][1], False) for doc_id, old in before.items()
              if doc_id not in new_ids and doc_id in seen and doc_id in after and after[doc_id][0] != old[0]]
    old_names = {v[0] for v in before.values()}
    out = []
    for doc_id, name, cus, is_new in items:
        old, now = before.get(doc_id), after.get(doc_id)
        item = {"id": doc_id, "name": name, "cus": sorted(cus), "new": is_new}
        if old is None:
            item["status"] = "not_in_classification"
        else:
            if now[1]:
                item["status"] = "manual"
            elif old[1]:
                item["status"] = "grouped" if mode == "groups" else "named"
            else:
                item["status"] = "changed" if now[0] != old[0] else "unchanged"
            item["now"] = now[0]
            item["links_in_group"] = now[2]
            item["new_group"] = item["status"] == "grouped" and now[0] not in old_names
            item["by_parent"] = doc_id in by_parent
            if item["status"] == "changed":
                item["was"] = old[0]
        out.append(item)
    return out


def warnings_for(reports):
    out = []
    projects = sorted({r["project"] for r in reports if r["project"]})
    if len(projects) > 1:
        out.append("Reports from different projects: " + ", ".join(projects))
    dates = sorted({r["model_date"] for r in reports if r["model_date"]})
    if len(dates) > 1:
        out.append("Reports with different model export dates: " + ", ".join(dates))
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("inputs", nargs="+")
    parser.add_argument("--set", action="append", default=[], metavar="ID=NAME",
                        help="a name the user approved for a conflict or difference")
    parser.add_argument("-o", "--output")
    parser.add_argument("--mode", choices=["auto", "names", "groups"], default="auto")
    parser.add_argument("--merge", action="append", default=[], metavar="GROUP",
                        help="groups mode: merge the repeated entries of this group (approved by the user)")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    files = []
    for raw in args.inputs:
        path = Path(raw)
        if path.is_dir():
            files += sorted(path.rglob("*.html"))
        else:
            files.append(path)

    classification, reports, ignored = None, [], []
    for path in files:
        if path.suffix.lower() in (".json", ".zip"):
            data = load_classification(path)
            if data is not None:
                if classification is not None:
                    sys.exit("More than one classification file was given")
                classification = data
                continue
        elif path.suffix.lower() in (".html", ".htm"):
            report = parse_report(path)
            if report:
                reports.append(report)
                continue
        ignored.append(str(path))
    if classification is None or not reports:
        sys.exit("Need one classification (JSON or zip) and at least one MCS HTML report")

    reports, older = latest_per_cu(reports)
    mode = detect_mode(classification) if args.mode == "auto" else args.mode
    values = classification["group_definitions"]["property_values"]
    before = placement_of(values)
    approved = dict(s.split("=", 1) for s in args.set)
    if mode == "groups":
        result = analyse_groups(classification, reports)
        placements = {m["id"]: m["group"] for m in result["moves"]}
        allowed = {d["id"] for d in result["recommendations"]}
        unknown = [i for i in approved if i not in allowed]
        if unknown:
            sys.exit("--set IDs that are not a recommendation: " + ", ".join(unknown))
        repeated = {d["group"] for d in result["duplicates"]}
        if [g for g in args.merge if g not in repeated]:
            sys.exit("--merge takes only group names listed under duplicates")
        placements.update(approved)
        changed = len(placements) + len(args.merge)
        if changed:
            apply_groups(classification, placements, args.merge)
    else:
        result = analyse(classification, reports)
        changes = {item["index"]: item["name"] for item in result["named"]}
        for item in result["conflicts"] + result["differences"]:
            name = approved.pop(item["id"], None)
            if name is not None:
                changes[item["index"]] = name
                item["applied"] = name
        if approved:
            sys.exit("--set IDs that are not a conflict or difference: " + ", ".join(approved))
        changed = len(changes)
        for index, name in changes.items():
            values[index]["group_name"] = name

    # everything the output still leaves without a name or group: the user assigns these by hand
    manual = [{"id": d["id"], "name": d["name"], "reason": "no UPN-System-Trade in the link name",
               "options": d["options"]} for d in result.get("decisions", [])]
    manual += [{"id": c["id"], "name": " / ".join(o["name"] for o in c["options"]), "reason": "several names in the MCS"}
               for c in result.get("conflicts", []) if "applied" not in c]
    manual += [{"id": m["id"], "name": "", "reason": "not found in any MCS report"} for m in result["missing"]]

    table = link_table(reports, before, placement_of(classification["group_definitions"]["property_values"]), mode,
                       {m["id"] for m in result.get("moves", []) if "parent" in m})

    output = None
    if not args.dry_run and changed:
        stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
        project = next((r["project"] for r in reports if r["project"]), "classification")
        project = re.sub(r'[\\/:*?"<>|]+', "-", project)
        output = Path(args.output) if args.output else (
            Path.home() / "Downloads" / f"NAMED_{project}_{stamp}.zip")
        # the upload shape: a zip with the classification file at its root, under its standard name
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("SystemClassificationGroupDefinitions.json",
                             json.dumps(classification, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    print(json.dumps({
        "output": str(output) if output else None,
        "mode": mode,
        "reports": [{**{k: v for k, v in r.items() if k != "links"}, "links": len(r["links"])} for r in reports],
        "warnings": warnings_for(reports),
        "ignored_files": ignored,
        "older_reports_skipped": [r["file"] for r in older],
        "changed": changed,
        "manual": manual,
        "table": table,
        **result,
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
