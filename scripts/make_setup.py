"""Make SGNL-Setup.cmd: the one file you send. Double-click installs SGNL and puts it on the desktop.

    python scripts/make_setup.py --repo owner/name          # installs from GitHub releases
    python scripts/make_setup.py --local DIR                # installs from a local test release (scripts/release.py --local)
"""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "installer" / "setup_template.cmd"


def main() -> None:
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--repo")
    src.add_argument("--local")
    ap.add_argument("--out", default=str(ROOT / "dist" / "SGNL-Setup.cmd"))
    a = ap.parse_args()
    for v in (a.repo, a.local):
        if v and "'" in v:
            raise SystemExit("no quotes allowed")
    text = TEMPLATE.read_text(encoding="utf-8")
    text = text.replace("__REPO__", a.repo or "").replace("__LOCAL__", str(Path(a.local).resolve()) if a.local else "")
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))
    print("wrote", out)


if __name__ == "__main__":
    main()
