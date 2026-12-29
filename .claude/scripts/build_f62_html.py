#!/usr/bin/env python3
"""Build 'F62 Project Checker.html' (standalone, no dependencies) from f62_checker_template.html,
injecting the type lists from f62_check_project.py so the two engines never drift apart.
Run after changing any rule/list:  python build_f62_html.py
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import f62_check_project as m

lists = "\n".join(f"const {n} = {json.dumps(getattr(m, n), ensure_ascii=False)};"
                  for n in ("BORE_BASES", "OTHER_TYPES", "ELEMENT_TYPES", "ACTIVITY_TYPES", "IGNORED"))
tpl = open(os.path.join(HERE, "f62_checker_template.html"), encoding="utf-8").read()
assert "/*LISTS*/" in tpl
out = os.path.abspath(os.path.join(HERE, "..", "..", "F62 Project Checker.html"))
with open(out, "w", encoding="utf-8", newline="\n") as f:
    f.write(tpl.replace("/*LISTS*/", lists))
print(out)
