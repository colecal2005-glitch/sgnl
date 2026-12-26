"""Publish an update that everyone's SGNL picks up the next time they open it.

    python scripts/release.py                 # commit first; builds and publishes a GitHub release
    python scripts/release.py --seed          # also attach fresh starter NBA data (first release, or now and then)
    python scripts/release.py --local DIR     # build into DIR instead (for testing an install without GitHub)

A release holds:
    sgnl-app.zip   the code: every file git tracks (never .env, data/, keys)
    launcher.py    the desktop launcher (it updates itself)
    seed.db        with --seed: your NBA cache minus your positions, so a new install skips the slow first build
    seed-nfl.db    ...and the same for the NFL
    seed-nhl.db    ...and the NHL
The tag is v<date>.<n>, e.g. v2026.12.21.1.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
PERSONAL_TABLES = ("board_entry", "board_leg")     # your positions stay yours


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout


def tracked_files(include_uncommitted: bool) -> list[str]:
    args = ["ls-files", "-z"] + (["-co", "--exclude-standard"] if include_uncommitted else [])
    return [f for f in git(*args).split("\0") if f and (ROOT / f).is_file()]


def build_zip(dest: Path, include_uncommitted: bool) -> int:
    files = tracked_files(include_uncommitted)
    bad = [f for f in files if Path(f).name == ".env" or f.endswith((".pem", ".db")) or f.startswith("data/")]
    if bad:
        sys.exit(f"Refusing to package private-looking files: {bad[:5]}")
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(ROOT / f, f)
    return len(files)


def build_seed(dest: Path, db: Path | None = None) -> None:
    from app.config import DB_PATH
    src = sqlite3.connect(db or DB_PATH)
    if dest.exists():
        dest.unlink()
    out = sqlite3.connect(dest)
    src.backup(out)
    src.close()
    for t in PERSONAL_TABLES:
        out.execute(f"DROP TABLE IF EXISTS {t}")
    out.commit()
    out.execute("VACUUM")
    out.close()


def next_tag(local: bool) -> str:
    base = "v" + dt.date.today().strftime("%Y.%m.%d")
    existing = set()
    if not local:   # tags live on GitHub (gh release create makes them), so ask the remote
        existing = {l.split("refs/tags/")[-1] for l in git("ls-remote", "--tags", "origin", base + ".*").splitlines()}
    n = 1
    while f"{base}.{n}" in existing:
        n += 1
    return f"{base}.{n}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", action="store_true", help="attach starter NBA data")
    ap.add_argument("--local", metavar="DIR", help="write the release to DIR instead of GitHub")
    ap.add_argument("--notes", default="", help="what changed (shown on GitHub)")
    a = ap.parse_args()
    sys.path.insert(0, str(ROOT))

    dirty = git("status", "--porcelain").strip()
    if dirty and not a.local:
        sys.exit("Commit your changes first: a release is built from what git has.\n" + dirty)
    out = Path(a.local) if a.local else DIST
    out.mkdir(parents=True, exist_ok=True)
    tag = (a.local and "local-" + dt.datetime.now().strftime("%Y%m%d%H%M%S")) or next_tag(False)

    n = build_zip(out / "sgnl-app.zip", include_uncommitted=bool(a.local))
    shutil.copyfile(ROOT / "installer" / "launcher.py", out / "launcher.py")
    files = {"app": "sgnl-app.zip", "launcher": "launcher.py"}
    if a.seed:
        build_seed(out / "seed.db")
        files["seed"] = "seed.db"
        from app.config import NFL_DB_PATH
        if NFL_DB_PATH.exists():
            build_seed(out / "seed-nfl.db", NFL_DB_PATH)
            files["seed_nfl"] = "seed-nfl.db"
        from app.config import NHL_DB_PATH
        if NHL_DB_PATH.exists():
            build_seed(out / "seed-nhl.db", NHL_DB_PATH)
            files["seed_nhl"] = "seed-nhl.db"
    print(f"Built {tag}: {n} files" + (", starter data" if a.seed else ""))

    if a.local:
        (out / "latest.json").write_text(json.dumps({"tag": tag, "files": files}), encoding="utf-8")
        print(f"Local release in {out}")
        return
    git("push", "--follow-tags", "origin", "HEAD")
    # the installer too, so .../releases/latest/download/SGNL-Setup.cmd always works
    repo = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"], cwd=ROOT,
                          check=True, capture_output=True, text=True).stdout.strip()
    subprocess.run([sys.executable, str(ROOT / "scripts" / "make_setup.py"), "--repo", repo, "--out", str(out / "SGNL-Setup.cmd")], check=True)
    files["setup"] = "SGNL-Setup.cmd"
    subprocess.run(["gh", "release", "create", tag, *[str(out / f) for f in files.values()],
                    "--title", f"SGNL {tag}", "--notes", a.notes or "Update."], cwd=ROOT, check=True)
    print(f"Published {tag}. Everyone gets it the next time they open SGNL.")


if __name__ == "__main__":
    main()
