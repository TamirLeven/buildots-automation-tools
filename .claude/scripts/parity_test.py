"""Check the PowerShell engine still produces exactly what the Python one does.

Both engines are shipped - Python backs the agent, PowerShell backs the
shareable .bat - so they must not drift. Run after changing either:

    python -I .claude/scripts/parity_test.py <classification> <row config> [...]

Compares the two outputs byte for byte and reports the first difference.
"""

import argparse
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY_ENGINE = HERE / "name_classification_groups.py"
PS_ENGINE = HERE / "name_classification_groups.ps1"
ENTRY = "SystemClassificationGroupDefinitions.json"


def read_entry(zip_path: Path) -> bytes:
    with zipfile.ZipFile(zip_path) as zf:
        return zf.read(ENTRY)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inputs", nargs="+", help="classification + row configs")
    args = ap.parse_args()

    inputs = [str(Path(p).resolve()) for p in args.inputs]
    for p in inputs:
        if not Path(p).exists():
            print(f"ERROR: not found: {p}", file=sys.stderr)
            return 2

    with tempfile.TemporaryDirectory(prefix="ncg_parity_") as tmp:
        py_out = Path(tmp) / "py.zip"
        ps_out = Path(tmp) / "ps.zip"

        py = subprocess.run(
            [sys.executable, "-I", str(PY_ENGINE), *inputs,
             "-o", str(py_out), "--overwrite", "--allow-incomplete", "--write-anyway"],
            capture_output=True, text=True)
        ps = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PS_ENGINE),
             "-Output", str(ps_out), "-OverwriteOutput", "-AllowIncomplete", "-WriteAnyway",
             *inputs],
            capture_output=True, text=True)

        for name, proc, out in (("python", py, py_out), ("powershell", ps, ps_out)):
            if not out.exists():
                print(f"ERROR: the {name} engine produced no file (exit {proc.returncode})")
                print((proc.stdout or "")[-2000:])
                print((proc.stderr or "")[-2000:], file=sys.stderr)
                return 2

        a, b = read_entry(py_out), read_entry(ps_out)
        if a == b:
            print(f"PARITY OK - both engines produced the same {len(a):,} bytes")
            return 0

        print(f"PARITY FAILED - python {len(a):,} bytes, powershell {len(b):,} bytes")
        for i, (x, y) in enumerate(zip(a, b)):
            if x != y:
                lo = max(0, i - 60)
                print(f"first difference at byte {i}:")
                print(f"  python     : ...{a[lo:i + 60].decode('utf-8', 'replace')}")
                print(f"  powershell : ...{b[lo:i + 60].decode('utf-8', 'replace')}")
                break
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
