import subprocess
import sys
from pathlib import Path

base = Path(__file__).resolve().parent
if not __debug__:
    raise SystemExit("Run without -O")
for folder, script in [
    (base.parent / "v4", "verify.py"),
    (base, "checks.py"),
    (base, "study.py"),
    (base, "diagnostics.py"),
]:
    subprocess.run([sys.executable, "-B", script], cwd=folder, check=True)
print("Verified main and supplemental results.")
