#!/usr/bin/env python3
"""Check a Buildots F62 project's element-type and activity names against the F62 naming rules.

Input (any of):
  * the project's *Translations* workbook (.xlsx, sheet PROJECT DATA)  -> elements + activities + project systems
  * a config .zip / folder / ModelElementTypesDefinitions.json         -> elements only
  * a plain .txt/.csv of names (one per line, treated as elements)
Output: an Excel report in Downloads (Summary / Problems / Elements / Activities); --json prints a summary.

Rules (keep in lockstep with F62 Name Checker.html and .claude/agents/f62-project-checker.md):
  Element : <Type> - <UPN>-<SYSTEM>-<TRADE>[ - Phase 1+2]      (no suffix = Phase 3)
  Activity: <ActivityType> - <UPN>-<SYSTEM>-<TRADE> - Phase 3 | - Phase 1+2
  UPN 3 digits, SYSTEM 2 chars (letters, a digit is accepted), TRADE 3 letters, exact " - " spacing.
  Only Pipe/Valve/Hanger/Duct may take " Large Bore"/" Small Bore". Type casing is exact.
Statuses: ok / warn (exception) / bad (not valid) / ign (F62 ignored element). Names with no code
(e.g. "Door") are skipped. Cross-checks (UPN in Project System, element<->activity) are exceptions.
"""
import argparse, collections, datetime, json, os, re, sys, zipfile

TARGET = "ModelElementTypesDefinitions.json"
BORE_BASES = ["Pipe", "Valve", "Hanger", "Duct"]
OTHER_TYPES = ["Damper", "Grille", "Conduits", "Cable Tray", "Electrical Panel", "Transformer", "Control Panel",
               "Lighting Fixture", "Junction Box", "Socket", "Switch Box", "Fire Alarm Panel", "Speaker",
               # added from the Intel F62 Utility project (user asked to make them known types)
               "Pump", "Receptacle", "Electrical Cabinet", "Sink", "Water Heater", "Fan coil", "Toilet",
               "Security Devices", "Security Camera", "Access Reader", "Communication Panel",
               "Communication Board", "Telephone Devices", "Telecom Rack", "Gutter"]
ELEMENT_TYPES = BORE_BASES + [b + s for b in BORE_BASES for s in (" Large Bore", " Small Bore")] + OTHER_TYPES
ACTIVITY_TYPES = ["Pipework", "Ductwork", "Conduits", "Cable Tray", "Electrical Equipment",
                  "Fire Alarm Device", "Electrical Fixture",
                  # added from the Intel F62 Utility project
                  "Support", "Communication Device", "Control Panel", "Security Device", "Plumbing Fixture",
                  "Hanger Small Bore", "Mechanical Equipment", "Lighting Fixture"]
IGNORED = ["Floor Drain", "Cap", "Pipe Insulations", "Pipe Tap", "Pipe Weld", "Pipe Nipple", "Sprinkler Head",
           "Opening", "Air Gauge", "Stairs", "Adapter", "Bolt", "Bushing", "Chain Wheel", "Clearances", "Gasket",
           "Rod", "Nut", "Washer", "Blue Banger", "Wall Leave out", "Olet", "plug", "POC", "Mech Screen",
           "Vented Paddle"]
P12 = " - Phase 1+2"


def lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def closest(txt, types):
    t = re.sub(r"\s+", " ", txt).strip().lower()
    best, bd = None, 99
    for ty in types:
        d = lev(t, ty.lower())
        if d < bd:
            best, bd = ty, d
    return best if bd <= max(2, len(t) // 4) else None


def check_name(raw, kind="element"):
    """kind: 'element' or 'activity'. Returns dict(status, type, phase, code, msgs, fix)."""
    types = ELEMENT_TYPES if kind == "element" else ACTIVITY_TYPES
    name = raw.strip()
    res = {"name": raw, "status": "ok", "type": "", "phase": "", "code": None, "msgs": [], "fix": ""}

    def bad(m):
        res["status"] = "bad"; res["msgs"].append(m)

    def warn(m):
        if res["status"] == "ok":
            res["status"] = "warn"
        res["msgs"].append(m)

    m = re.match(r"^([^-]*?)(\s*)-(\s*)(.*)$", name, re.S)
    type_txt = (m.group(1) if m else name).strip()
    if kind == "element":
        ign = next((x for x in IGNORED if x.lower() == type_txt.lower()), None)
        if ign:
            res["status"] = "ign"; res["msgs"].append(f'"{ign}" ברשימת ה-Elements שמתעלמים מהם ב-F62'); return res
    if not m:
        res["status"] = "skip"; res["msgs"].append("שם בלי קוד UPN-SYSTEM-TRADE - לא נבדק"); return res

    sp1, sp2, rest = m.group(2), m.group(3), m.group(4)
    fixable = True
    mm = re.match(r"^(.*\S)\s+(\d{3})$", type_txt)  # "Speaker 630-HF-BIR": ' - ' missing
    if mm:
        type_txt, rest, sp1, sp2 = mm.group(1), mm.group(2) + "-" + rest, " ", " "
        bad("חסר ' - ' (רווח, מקף, רווח) בין הסוג לקוד")

    typ = type_txt if type_txt in types else None
    if not typ:
        norm = re.sub(r"\s+", " ", type_txt).lower()
        ci = next((t for t in types if t.lower() == norm), None)
        bm = re.match(r"^(.*?)\s+(large|small)\s+bore$", type_txt, re.I) if kind == "element" else None
        bb = bm and next((t for t in OTHER_TYPES + BORE_BASES if t.lower() == bm.group(1).lower()), None)
        if bb and bb not in BORE_BASES:
            typ = bb; bad(f'"{bb}" לא יכול לקבל Large/Small Bore - רק Pipe, Valve, Hanger ו-Duct')
        elif ci:
            typ = ci; bad(f'אותיות גדולות/קטנות או רווחים בסוג: "{type_txt}" צריך להיות בדיוק "{ci}"')
        else:
            c = closest(type_txt, types)
            typ = type_txt; fixable = False
            warn(f'חריג: הסוג "{type_txt}" לא ברשימת ה-F62' + (f' (הכוונה אולי ל-"{c}"?)' if c else ""))
    res["type"] = typ

    if not mm and (sp1 != " " or sp2 != " "):
        bad("אחרי הסוג חייב להיות ' - ' - בדיוק רווח אחד מכל צד")

    sm = re.match(r"^(.*?)(\s*-?\s*Phase\b.*)$", rest, re.I | re.S)
    code, suf = (sm.group(1), sm.group(2)) if sm else (rest, "")
    if kind == "element":
        phase = "3"
        if suf == P12:
            phase = "1+2"
        elif suf:
            if re.match(r"^\s*-?\s*Phase\s*1\s*\+\s*2\s*$", suf, re.I):
                phase = "1+2"; bad(f'הסיומת "{suf}" לא כתובה נכון - צריך בדיוק " - Phase 1+2"')
            elif re.match(r"^\s*-?\s*Phase\s*3\s*$", suf, re.I):
                bad("ב-Phase 3 של Element אין שום סיומת - יש להסיר את ' - Phase 3'")
            else:
                phase = "?"; fixable = False
                bad(f'סיומת לא חוקית "{suf.strip()}" - מותר רק ללא סיומת (Phase 3) או " - Phase 1+2"')
    else:  # activity: suffix is required
        if suf in (P12, " - Phase 3"):
            phase = suf[len(" - Phase "):]
        elif re.match(r"^\s*-?\s*Phase\s*1\s*\+\s*2\s*$", suf, re.I):
            phase = "1+2"; bad(f'הסיומת "{suf}" לא כתובה נכון - צריך בדיוק " - Phase 1+2"')
        elif re.match(r"^\s*-?\s*Phase\s*3\s*$", suf, re.I):
            phase = "3"; bad(f'הסיומת "{suf}" לא כתובה נכון - צריך בדיוק " - Phase 3"')
        elif suf:
            phase = "?"; fixable = False
            bad(f'סיומת לא חוקית "{suf.strip()}" - מותר רק " - Phase 1+2" או " - Phase 3"')
        else:
            phase = "?"; fixable = False
            warn("חריג: חסרה סיומת Phase (' - Phase 1+2' או ' - Phase 3')")
    res["phase"] = phase

    code = code.rstrip()
    parts = code.split("-")
    if not code.strip():
        bad("חסר קוד UPN-SYSTEM-TRADE"); fixable = False
    elif len(parts) != 3:
        bad(f'הקוד "{code}" צריך להיות בדיוק שלושה חלקים: UPN-SYSTEM-TRADE'); fixable = False
    else:
        if any(p != p.strip() for p in parts):
            bad("בתוך הקוד אסור רווחים סביב המקפים (למשל 132-MX-HHI)")
        upn, sys_, trd = (p.strip() for p in parts)
        ok_code = True
        if not re.fullmatch(r"\d{3}", upn):
            bad(f'UPN "{upn}" צריך להיות בדיוק 3 ספרות'); fixable = False; ok_code = False
        if not re.fullmatch(r"[A-Za-z0-9]{2}", sys_):
            if re.fullmatch(r"[A-Za-z]+", sys_):
                warn(f'SYSTEM "{sys_}" - לרוב 2 תווים, כאן {len(sys_)}. חריג')
            else:
                bad(f'SYSTEM "{sys_}" צריך להיות אותיות באנגלית'); fixable = False; ok_code = False
        if not re.fullmatch(r"[A-Za-z]{3}", trd):
            bad(f'TRADE "{trd}" צריך להיות בדיוק 3 אותיות באנגלית'); fixable = False; ok_code = False
        for lbl, v in (("SYSTEM", sys_), ("TRADE", trd)):
            if re.fullmatch(r"[A-Za-z0-9]+", v) and v != v.upper():
                warn(f'{lbl} "{v}" - בדרך כלל באותיות גדולות')
        if ok_code:
            res["code"] = (upn, sys_.upper(), trd.upper())
        if res["status"] == "bad" and fixable and typ in types:
            suffix = P12 if phase == "1+2" else (" - Phase 3" if kind == "activity" else "")
            res["fix"] = f"{typ} - {upn}-{sys_}-{trd}{suffix}"
    return res


# ---------- input readers ----------
def read_xlsx(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True)
    ws = wb["PROJECT DATA"] if "PROJECT DATA" in wb.sheetnames else wb.worksheets[0]
    out = {"element": [], "activity": [], "system": []}
    for r in list(ws.iter_rows(values_only=True))[1:]:
        ent, nm = (r[0] or "").strip(), r[3]
        if nm is None:
            continue
        nm = str(nm)
        if ent == "Element Type":
            out["element"].append(nm)
        elif ent == "Activity":
            out["activity"].append(nm)
        elif ent == "Project System":
            out["system"].append(nm.strip())
    return out


def names_from_json(d):
    arr = d["model_element_types"] if isinstance(d, dict) else d
    return [x["name"] if isinstance(x, dict) else x for x in arr]


def read_any(path):
    low = path.lower()
    if low.endswith(".xlsx"):
        return read_xlsx(path)
    if os.path.isdir(path):
        for root, _, files in os.walk(path):
            if TARGET in files:
                with open(os.path.join(root, TARGET), encoding="utf-8-sig") as f:
                    return {"element": names_from_json(json.load(f)), "activity": [], "system": []}
        sys.exit(f"{TARGET} not found in folder")
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            hit = next((n for n in z.namelist() if n.split("/")[-1] == TARGET), None)
            if not hit:
                sys.exit(f"{TARGET} not found in zip")
            return {"element": names_from_json(json.loads(z.read(hit).decode("utf-8-sig"))), "activity": [], "system": []}
    if low.endswith(".json"):
        with open(path, encoding="utf-8-sig") as f:
            return {"element": names_from_json(json.load(f)), "activity": [], "system": []}
    with open(path, encoding="utf-8-sig") as f:
        return {"element": [l.strip() for l in f if l.strip()], "activity": [], "system": []}


def project_label(path):
    b = os.path.splitext(os.path.basename(path))[0]
    m = re.match(r"Configurations_(.+?)_version-index_(\d+)", b)
    if m:
        return f"{m.group(1)}_v{m.group(2)}"
    return re.sub(r"_Translations.*$", "", b)


# ---------- main check ----------
def run(data):
    systems = set(data["system"])
    rows = {"element": [], "activity": []}
    for kind in ("element", "activity"):
        seen = {}
        for i, n in enumerate(data[kind], 1):
            r = check_name(n, kind); r["line"] = i; r["kind"] = kind
            k = n.strip().lower()
            if k in seen:
                r["msgs"].append(f"כפילות - כבר מופיע בשורה {seen[k]}")
                if r["status"] == "ok":
                    r["status"] = "warn"
            else:
                seen[k] = i
            if systems and r["code"] and r["code"][0] not in systems:
                r["msgs"].append(f'חריג: UPN {r["code"][0]} לא קיים ב-Project System')
                if r["status"] == "ok":
                    r["status"] = "warn"
            rows[kind].append(r)
    # element <-> activity cross-check (only when both are present)
    if rows["element"] and rows["activity"]:
        ekeys = {(r["code"], r["phase"]) for r in rows["element"] if r["code"] and r["phase"] != "?"}
        akeys = {(r["code"], r["phase"]) for r in rows["activity"] if r["code"] and r["phase"] != "?"}
        for r in rows["element"]:
            if r["code"] and r["phase"] != "?" and (r["code"], r["phase"]) not in akeys:
                r["msgs"].append("חריג: אין Activity עם אותו קוד ואותה Phase")
                if r["status"] == "ok":
                    r["status"] = "warn"
        for r in rows["activity"]:
            if r["code"] and r["phase"] != "?" and (r["code"], r["phase"]) not in ekeys:
                r["msgs"].append("חריג: אין Element עם אותו קוד ואותה Phase")
                if r["status"] == "ok":
                    r["status"] = "warn"
    return rows


LABELS = {"ok": "תקין", "warn": "חריג", "bad": "לא תקין", "ign": "מתעלמים", "skip": "דולג"}
FILLS = {"ok": "E6F4EC", "warn": "FFF4D6", "bad": "FDE8E6", "ign": "ECEFF4", "skip": "ECEFF4"}
KIND = {"element": "Element", "activity": "Activity"}


def write_xlsx(out, label, rows):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    hdr = PatternFill("solid", fgColor="1D2330")
    cols = ["שורה", "Entity", "תוצאה", "שם", "Phase", "הערות", "תיקון מוצע"]
    widths = [7, 10, 11, 52, 9, 62, 52]

    def sheet(ws, items):
        ws.sheet_view.rightToLeft = True
        ws.append(cols)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF"); c.fill = hdr; c.alignment = Alignment(horizontal="center")
        for r in items:
            ws.append([r["line"], KIND[r["kind"]], LABELS[r["status"]], r["name"],
                       f'Phase {r["phase"]}' if r["phase"] else "", "\n".join(r["msgs"]), r["fix"]])
            ws.cell(ws.max_row, 3).fill = PatternFill("solid", fgColor=FILLS[r["status"]])
        for i, w in enumerate(widths):
            ws.column_dimensions[chr(65 + i)].width = w
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(vertical="top", wrap_text=True, horizontal="left" if c.column == 4 else None)
        ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions

    s = wb.active; s.title = "סיכום"; s.sheet_view.rightToLeft = True
    s.append([f"בדיקת שמות F62 - {label}"]); s["A1"].font = Font(bold=True, size=14); s.append([])
    s.append(["Entity", "סה\"כ", "תקין", "חריג", "לא תקין", "מתעלמים", "דולג"])
    for c in s[3]:
        c.font = Font(bold=True, color="FFFFFF"); c.fill = hdr
    for kind in ("element", "activity"):
        if rows[kind]:
            cnt = collections.Counter(r["status"] for r in rows[kind])
            s.append(["Elements" if kind == "element" else "Activities", len(rows[kind]),
                      cnt["ok"], cnt["warn"], cnt["bad"], cnt["ign"], cnt["skip"]])
    s.column_dimensions["A"].width = 16
    allr = rows["element"] + rows["activity"]
    sheet(wb.create_sheet("בעיות"), [r for r in allr if r["status"] in ("bad", "warn")])
    if rows["element"]:
        sheet(wb.create_sheet("Elements"), rows["element"])
    if rows["activity"]:
        sheet(wb.create_sheet("Activities"), rows["activity"])
    wb.save(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", help="Translations .xlsx, config .zip/folder, .json, or .txt of names")
    ap.add_argument("-o", "--output")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-xlsx", action="store_true")
    a = ap.parse_args()
    data = read_any(a.input)
    label = project_label(a.input)
    rows = run(data)
    out = ""
    if not a.no_xlsx:
        out = a.output or os.path.join(os.path.expanduser("~"), "Downloads",
                                        f"F62_CHECK_{label}_{datetime.datetime.now():%Y%m%d_%H%M%S}.xlsx")
        write_xlsx(out, label, rows)
    summary = {"project": label, "output": out, "project_systems": len(data["system"]), "kinds": {}, "problems": []}
    for kind in ("element", "activity"):
        if rows[kind]:
            summary["kinds"][kind] = dict(collections.Counter(r["status"] for r in rows[kind]), total=len(rows[kind]))
    for r in rows["element"] + rows["activity"]:
        if r["status"] in ("bad", "warn"):
            summary["problems"].append({"kind": r["kind"], "line": r["line"], "name": r["name"],
                                        "status": r["status"], "msgs": r["msgs"], "fix": r["fix"]})
    if a.json:
        print(json.dumps(summary, ensure_ascii=True, indent=1))
    else:
        print(label, summary["kinds"], out)


if __name__ == "__main__":
    main()
