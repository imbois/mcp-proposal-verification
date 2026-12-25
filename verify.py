"""Offline release verification, including a separate set-union check."""

import hashlib
import os
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent


def main():
    if not __debug__:
        raise SystemExit("Re-run without Python optimization mode")
    for line in (root / "SHA256SUMS").read_text(encoding="utf8").splitlines():
        digest, relpath = line.split("  ", 1)
        if hashlib.sha256((root / relpath).read_bytes()).hexdigest() != digest:
            raise SystemExit("Checksum mismatch: " + relpath)
    env = dict(os.environ, PYTHONUTF8="1")
    for argv in (
        ["v5/verify.py"],
        ["check_proposition.py", "--small"],
        ["comparisons/compare.py"],
    ):
        subprocess.run([sys.executable, "-B", *argv], cwd=root, env=env, check=True)
    print("All release checks passed.")


if __name__ == "__main__":
    main()
