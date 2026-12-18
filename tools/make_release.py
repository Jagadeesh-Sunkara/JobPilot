"""Build the zip you send to friends:  python tools/make_release.py
Creates dist/JobPilot-<version>.zip with a single 'JobPilot' folder inside. It leaves out your own data, the
Python environment and caches, so it is small and contains nothing personal.
Before each new release: bump VERSION in app/__init__.py and add a line to CHANGELOG.md.
"""
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".venv", "data", "docs", "__pycache__", "dist", "tools", ".git", ".claude", "browser_profile"}
SKIP_FILES = {".DS_Store", "Thumbs.db"}


def main():
    version = re.search(r'VERSION = "([^"]+)"', (ROOT / "app" / "__init__.py").read_text()).group(1)
    out = ROOT / "dist" / f"JobPilot-{version}.zip"
    out.parent.mkdir(exist_ok=True)
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(ROOT.rglob("*")):
            rel = p.relative_to(ROOT)
            if any(part in SKIP_DIRS for part in rel.parts) or p.name in SKIP_FILES or p.suffix == ".pyc" or not p.is_file():
                continue
            info = zipfile.ZipInfo.from_file(p, f"JobPilot/{rel.as_posix()}")
            if p.suffix == ".command":
                info.external_attr = (0o100755 << 16)  # keep the Mac start file double-clickable
            data = p.read_bytes()
            if p.suffix in (".command", ".sh"):
                data = data.replace(b"\r\n", b"\n")  # a Windows line ending breaks the Mac start file
            elif p.suffix == ".bat":
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            z.writestr(info, data, zipfile.ZIP_DEFLATED)
            n += 1
    print(f"Built {out} ({n} files, {out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    sys.exit(main())
