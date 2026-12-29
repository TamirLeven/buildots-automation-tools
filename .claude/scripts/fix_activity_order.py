"""
Fix activity ordering in a Buildots project configuration.

Ordering rules
--------------
1. Activity groups are ordered lexicographically by their `name`.
2. Activities are grouped so every activity_group is contiguous, and the
   groups appear in that same lexicographic order.
3. Inside a group, the existing relative order of activities is preserved.

Only array order changes. No field value is ever added, removed or edited.

Usage
-----
  py fix_activity_order.py <config.zip | config_dir> [-o OUTPUT] [--dry-run]

  --dry-run   report what would change, write nothing
  -o OUTPUT   explicit output path. Defaults to "<input>_ordered.zip"
              for a zip, or in-place for a directory.
"""

import argparse
import json
import os
import shutil
import sys
import tempfile
import zipfile

ACTIVITIES_FILE = "ActivitiesDefinitions.json"
GROUPS_FILE = "ActivityGroupsDefinitions.json"


# --------------------------------------------------------------------------
# formatting-preserving json helpers
# --------------------------------------------------------------------------

def load_json(path):
    """Load JSON and remember how the file was formatted."""
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    data = json.loads(text)
    style = {
        "pretty": "\n" in text.strip(),
        "trailing_newline": text.endswith("\n"),
    }
    if style["pretty"]:
        # best-effort indent detection
        for line in text.split("\n")[1:]:
            stripped = line.lstrip(" ")
            if stripped and line != stripped:
                style["indent"] = len(line) - len(stripped)
                break
        style.setdefault("indent", 2)
    return data, style


def dump_json(data, style):
    if style["pretty"]:
        text = json.dumps(data, indent=style["indent"], ensure_ascii=False)
    else:
        text = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    if style["trailing_newline"]:
        text += "\n"
    return text


# --------------------------------------------------------------------------
# core reordering
# --------------------------------------------------------------------------

def label(activity):
    """What the UI shows for an activity: display_name when set, else name."""
    return (activity.get("display_name") or activity.get("name") or "")


def reorder(groups_doc, activities_doc, sort_within=False):
    """Return (new_groups_doc, new_activities_doc, report).

    `groups_doc` may be None: the group order is derived from the
    `activity_group` field of the activities themselves, so
    ActivitiesDefinitions.json alone is enough.
    """
    activities = activities_doc["activities"]

    # Group order comes from the activities themselves. The groups file, when
    # present, only contributes groups that have no activities yet.
    referenced = {a.get("activity_group") for a in activities
                  if a.get("activity_group") is not None}
    declared = [g["name"] for g in groups_doc["activity_groups"]] if groups_doc else []
    all_groups = sorted(set(declared) | referenced)
    rank = {name: i for i, name in enumerate(all_groups)}

    undeclared = sorted(referenced - set(declared)) if groups_doc else []

    def sort_key(item):
        index, activity = item
        name = activity.get("activity_group")
        if name is None:
            # activities with no group go last, in their original order
            return (1, 0, "", index)
        within = label(activity).casefold() if sort_within else ""
        return (0, rank[name], within, index)

    new_activities = [a for _, a in sorted(enumerate(activities), key=sort_key)]

    if groups_doc is None:
        old_group_order = new_group_order = all_groups
        new_groups = None
    else:
        groups = groups_doc["activity_groups"]
        old_group_order = [g["name"] for g in groups]
        new_groups = sorted(groups, key=lambda g: g["name"])
        new_group_order = [g["name"] for g in new_groups]

    old_activity_order = [a.get("name") for a in activities]
    new_activity_order = [a.get("name") for a in new_activities]

    moved = [n for o, n in zip(old_activity_order, new_activity_order) if o != n]

    report = {
        "groups_total": len(all_groups),
        "groups_file_present": groups_doc is not None,
        "groups_were_sorted": old_group_order == new_group_order,
        "groups_old_order": old_group_order,
        "groups_new_order": new_group_order,
        "sorted_within_group": sort_within,
        "activities_total": len(new_activities),
        "activities_were_ordered": old_activity_order == new_activity_order,
        "activity_positions_changed": len(moved),
        "undeclared_groups": undeclared,
        "ungrouped_activities": [a.get("name") for a in activities
                                 if a.get("activity_group") is None],
    }

    if groups_doc is not None:
        groups_doc = dict(groups_doc)
        groups_doc["activity_groups"] = new_groups
        # safety net: ordering only, never a content change
        assert sorted(map(repr, groups)) == sorted(map(repr, new_groups))
    activities_doc = dict(activities_doc)
    activities_doc["activities"] = new_activities

    assert sorted(map(repr, activities)) == sorted(map(repr, new_activities))

    return groups_doc, activities_doc, report


def is_clean(report):
    """True when the input was already correctly ordered."""
    return report["activities_were_ordered"] and report["groups_were_sorted"]


def process_dir(config_dir, dry_run=False, sort_within=False):
    groups_path = os.path.join(config_dir, GROUPS_FILE)
    activities_path = os.path.join(config_dir, ACTIVITIES_FILE)

    if not os.path.isfile(activities_path):
        sys.exit("error: %s not found in %s" % (ACTIVITIES_FILE, config_dir))

    activities_doc, activities_style = load_json(activities_path)

    # The groups file is optional: group order is derived from the activities.
    groups_doc = groups_style = None
    if os.path.isfile(groups_path):
        groups_doc, groups_style = load_json(groups_path)

    groups_doc, activities_doc, report = reorder(groups_doc, activities_doc,
                                                 sort_within=sort_within)

    if not dry_run:
        with open(activities_path, "w", encoding="utf-8", newline="") as fh:
            fh.write(dump_json(activities_doc, activities_style))
        if groups_doc is not None:
            with open(groups_path, "w", encoding="utf-8", newline="") as fh:
                fh.write(dump_json(groups_doc, groups_style))

    return report


def process_zip(src_zip, out_zip, dry_run=False, sort_within=False):
    """Rewrite only the definition files; every other entry is copied
    through byte-for-byte."""
    workdir = tempfile.mkdtemp(prefix="cfgorder_")
    try:
        with zipfile.ZipFile(src_zip) as zf:
            names = zf.namelist()
            members = {name: zf.read(name) for name in names}
            infos = {i.filename: i for i in zf.infolist()}

        def find(basename, required):
            matches = [n for n in names if os.path.basename(n) == basename]
            if not matches:
                if required:
                    sys.exit("error: %s not found inside %s" % (basename, src_zip))
                return None
            return matches[0]

        activities_name = find(ACTIVITIES_FILE, required=True)
        groups_name = find(GROUPS_FILE, required=False)

        for entry in (activities_name, groups_name):
            if entry is None:
                continue
            dest = os.path.join(workdir, os.path.basename(entry))
            with open(dest, "wb") as fh:
                fh.write(members[entry])

        report = process_dir(workdir, dry_run=False, sort_within=sort_within)

        # Nothing out of order means nothing to hand back.
        if dry_run or is_clean(report):
            return report

        with open(os.path.join(workdir, ACTIVITIES_FILE), "rb") as fh:
            members[activities_name] = fh.read()
        if groups_name is not None:
            with open(os.path.join(workdir, GROUPS_FILE), "rb") as fh:
                members[groups_name] = fh.read()

        with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            for name in names:
                info = infos[name]
                new_info = zipfile.ZipInfo(name, date_time=info.date_time)
                new_info.compress_type = info.compress_type
                new_info.external_attr = info.external_attr
                zf.writestr(new_info, members[name])

        return report
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input",
                    help="ActivitiesDefinitions.json, a config .zip, "
                         "or an extracted config directory")
    ap.add_argument("-o", "--output", help="output path")
    ap.add_argument("--dry-run", action="store_true",
                    help="report changes without writing")
    ap.add_argument("--sort-within", action="store_true",
                    help="also sort alphabetically inside each group "
                         "(default: keep the existing order inside a group)")
    ap.add_argument("--brief", action="store_true",
                    help="print a short human summary instead of the JSON report")
    args = ap.parse_args()

    src = os.path.abspath(args.input)

    if os.path.isdir(src):
        if args.output and os.path.abspath(args.output) != src:
            shutil.copytree(src, args.output, dirs_exist_ok=True)
            src = os.path.abspath(args.output)
        report = process_dir(src, dry_run=args.dry_run, sort_within=args.sort_within)
        out = src
    elif zipfile.is_zipfile(src):
        base, ext = os.path.splitext(src)
        out = os.path.abspath(args.output) if args.output else base + "_ordered" + ext
        report = process_zip(src, out, dry_run=args.dry_run,
                             sort_within=args.sort_within)
    elif src.lower().endswith(".json"):
        # single-file mode: just ActivitiesDefinitions.json
        workdir = tempfile.mkdtemp(prefix="cfgorder_")
        try:
            shutil.copyfile(src, os.path.join(workdir, ACTIVITIES_FILE))
            report = process_dir(workdir, dry_run=False,
                                 sort_within=args.sort_within)
            out = (os.path.abspath(args.output) if args.output
                   else os.path.splitext(src)[0] + "_ordered.json")
            if args.dry_run or is_clean(report):
                out = None
            else:
                shutil.copyfile(os.path.join(workdir, ACTIVITIES_FILE), out)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
    else:
        sys.exit("error: %s is not a .json file, a directory or a zip archive" % src)

    if args.dry_run or is_clean(report):
        out = None
    report["output"] = out
    report["dry_run"] = args.dry_run

    if args.brief:
        print_brief(src, report)
    else:
        print(json.dumps(report, indent=2, ensure_ascii=False))


def print_brief(src, report):
    """Short human summary, for the drag-and-drop shortcut."""
    print("  input : %s" % os.path.basename(src))
    if report["activities_were_ordered"] and report["groups_were_sorted"]:
        print("  result: already in order - nothing to change")
    else:
        print("  moved : %d of %d activities" % (
            report["activity_positions_changed"], report["activities_total"]))
        print("  groups: %d, now alphabetical" % report["groups_total"])
        print("  output: %s" % report["output"])

    if report["ungrouped_activities"]:
        print()
        print("  NOTE: %d activities have no activity_group and were put at the end."
              % len(report["ungrouped_activities"]))
        for name in report["ungrouped_activities"][:10]:
            print("        - %s" % name)
        print("        Assign them in the project; this tool will not guess.")
    if report["undeclared_groups"]:
        print()
        print("  NOTE: groups used by activities but absent from the groups file: %s"
              % ", ".join(report["undeclared_groups"]))


if __name__ == "__main__":
    main()
