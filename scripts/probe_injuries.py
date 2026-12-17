"""Milestone 1 probe: official NBA injury report PDF + starting lineups.

Run:  .venv\\Scripts\\python.exe scripts\\probe_injuries.py

Findings baked in (verified 2026-12-17):
  * Injury PDFs live at
      https://ak-static.cms.nba.com/referee/injury/Injury-Report_YYYY-MM-DD_HH_MMAM|PM.pdf
    posted every 15 minutes around the clock (HH is 12-hour, zero-padded; MM in 00/15/30/45).
    The hour-only form (..._05PM.pdf) was last season's format and now 403s.
  * official.nba.com/nba-injury-report-2026-27-season/ 301s to
    https://www.nba.com/players/injury-report, whose HTML lists today's PDF links.
  * Lineups JSON: https://stats.nba.com/js/data/leaders/00_daily_lineups_YYYYMMDD.json
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import re
import sys
import time
import traceback
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pdfplumber

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.config import BROWSER_UA, NBA_MIN_INTERVAL_S, NBA_TIMEOUT_S  # noqa: E402

ET = ZoneInfo("America/New_York")
INJ_DIR = ROOT / "data" / "raw" / "injuries"
LU_DIR = ROOT / "data" / "raw" / "lineups"
PDF_BASE = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_"
INJURY_PAGE = "https://www.nba.com/players/injury-report"
LINEUPS_URL = "https://stats.nba.com/js/data/leaders/00_daily_lineups_{ymd}.json"
STATUSES = ("Out", "Doubtful", "Questionable", "Probable", "Available")

SUMMARY: list[tuple[str, str, str]] = []


def client() -> httpx.Client:
    return httpx.Client(headers={"User-Agent": BROWSER_UA}, timeout=NBA_TIMEOUT_S,
                        follow_redirects=True)


# --------------------------------------------------------------------------- injury report
def report_url(t: dt.datetime) -> str:
    return f"{PDF_BASE}{t.strftime('%Y-%m-%d_%I_%M%p')}.pdf"


def find_latest_report(date: dt.date, c: httpx.Client | None = None, max_tries: int = 40,
                       sleep_s: float = 0.2) -> str | None:
    """Newest injury-report URL for `date` (ET).

    Walks back from now (or 23:45 for past dates) in 15-minute steps with HEAD requests;
    if nothing is found, also tries last season's hour-only format (..._05PM.pdf).
    """
    c = c or client()
    now = dt.datetime.now(ET).replace(tzinfo=None)
    start = dt.datetime.combine(date, dt.time(23, 45))
    if date == now.date():
        start = now.replace(minute=now.minute - now.minute % 15, second=0, microsecond=0)
    elif date > now.date():
        return None
    t = start
    for _ in range(max_tries):
        if t.date() != date:
            break
        for url in (report_url(t), f"{PDF_BASE}{t.strftime('%Y-%m-%d_%I%p')}.pdf"
                    if t.minute == 0 else None):
            if not url:
                continue
            r = c.head(url)
            if r.status_code == 200 and "pdf" in r.headers.get("content-type", ""):
                return url
            time.sleep(sleep_s)
        t -= dt.timedelta(minutes=15)
    return None


def links_from_injury_page(c: httpx.Client) -> list[str]:
    """PDF links listed on nba.com's injury-report page (where official.nba.com redirects)."""
    html = c.get(INJURY_PAGE).text
    return sorted(set(re.findall(r"https://ak-static\.cms\.nba\.com/referee/injury/"
                                 r"Injury-Report_[\w-]+\.pdf", html)))


def link_sort_key(url: str) -> dt.datetime:
    m = re.search(r"Injury-Report_(\d{4}-\d{2}-\d{2})_(\d{2})_?(\d{2})?(AM|PM)", url)
    d, h, mi, ap = m.groups()
    return dt.datetime.strptime(f"{d} {h}:{mi or '00'} {ap}", "%Y-%m-%d %I:%M %p")


def normalize_name(raw: str) -> str:
    """'Lively II, Dereck' -> 'Dereck Lively II'."""
    raw = re.sub(r"\s+", " ", raw).strip()
    if "," in raw:
        last, first = raw.split(",", 1)
        return f"{first.strip()} {last.strip()}".strip()
    return raw


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def parse_injury_pdf(path: Path) -> tuple[list[dict], list[str]]:
    """Parse the report by word coordinates (the PDF has no ruled table).

    Each player row is one text line; long reasons wrap onto lines just above/below the
    player's line, so non-anchor lines are attached to the nearest anchor line.
    Game/team cells only appear on the first row of a block and are carried forward,
    including across pages.
    """
    rows: list[dict] = []
    problems: list[str] = []
    carry = {"game_date": "", "game_time": "", "matchup": "", "team": ""}
    cols = ["game_date", "game_time", "matchup", "team", "player", "status", "reason"]
    with pdfplumber.open(path) as pdf:
        bounds = None
        for pno, page in enumerate(pdf.pages, 1):
            words = page.extract_words(x_tolerance=1.5, keep_blank_chars=False)
            hdr = {w["text"]: w for w in words if w["text"] in
                   ("Game", "Matchup", "Team", "Player", "Current", "Reason")}
            if "Matchup" in hdr:  # header repeats on every page; recompute bounds
                game_ws = sorted((w for w in words if w["text"] == "Game"), key=lambda w: w["x0"])
                xs = [game_ws[0]["x0"], game_ws[1]["x0"], hdr["Matchup"]["x0"], hdr["Team"]["x0"],
                      hdr["Player"]["x0"], hdr["Current"]["x0"], hdr["Reason"]["x0"]]
                bounds = [x - 3 for x in xs]
                body_top = hdr["Matchup"]["bottom"] + 2
            if bounds is None:
                problems.append(f"page {pno}: no header found")
                continue
            lines: dict[float, dict[str, list]] = {}
            for w in words:
                if w["top"] < body_top or re.fullmatch(r"Page|\d+|of", w["text"]) and w["top"] > page.height - 40:
                    continue
                if re.match(r"Page\d+of\d+", w["text"].replace(" ", "")):
                    continue
                col = cols[max(i for i, b in enumerate(bounds) if w["x0"] >= b)] if w["x0"] >= bounds[0] else cols[0]
                key = next((k for k in lines if abs(k - w["top"]) < 2.5), w["top"])
                lines.setdefault(key, collections.defaultdict(list))[col].append(w)
            # drop footer line "Page 1 of 10"
            lines = {k: v for k, v in lines.items()
                     if not re.fullmatch(r"Page\s*\d+\s*of\s*\d+",
                                         " ".join(x["text"] for c in v.values() for x in c))}
            text = {k: {c: _clean(" ".join(x["text"] for x in sorted(ws, key=lambda x: x["x0"])))
                        for c, ws in v.items()} for k, v in lines.items()}
            anchors = sorted(k for k, t in text.items()
                             if t.get("player") or t.get("status")
                             or "NOT YET SUBMITTED" in t.get("reason", "").upper())
            if not anchors:
                continue
            extra: dict[float, list[tuple[float, dict]]] = collections.defaultdict(list)
            for k, t in text.items():
                if k in anchors:
                    continue
                nearest = min(anchors, key=lambda a: abs(a - k))
                extra[nearest].append((k, t))
            for a in anchors:
                parts = sorted([(a, text[a])] + extra[a], key=lambda p: p[0])
                merged = {c: _clean(" ".join(p[1].get(c, "") for p in parts)) for c in cols}
                for c in ("game_date", "game_time", "matchup", "team"):
                    if merged[c]:
                        carry[c] = merged[c]
                        if c == "game_date":  # new date resets everything below it
                            pass
                    merged[c] = carry[c] if not merged[c] else merged[c]
                reason = re.sub(r"\s*-\s*", " - ", merged["reason"], count=1)
                status = merged["status"]
                if status and status not in STATUSES:
                    problems.append(f"page {pno}: odd status {status!r} for {merged['player']!r}")
                if not merged["player"] and "NOT YET SUBMITTED" not in reason.upper():
                    problems.append(f"page {pno}: row with no player: {merged}")
                rows.append({
                    "game_date": merged["game_date"],
                    "game_time": re.sub(r"\s*\(ET\)", " ET", merged["game_time"]).strip(),
                    "matchup": merged["matchup"],
                    "team": merged["team"],
                    "player": normalize_name(merged["player"]) if merged["player"] else "",
                    "player_raw": merged["player"],
                    "status": status,
                    "reason": reason,
                })
    return rows, problems


def probe_injuries(c: httpx.Client, today: dt.date) -> list[dict]:
    print("=" * 80, "\nINJURY REPORT\n" + "=" * 80)
    page_links: list[str] = []
    try:
        page_links = links_from_injury_page(c)
        print(f"{INJURY_PAGE}: {len(page_links)} PDF links; newest: "
              f"{max(page_links, key=link_sort_key) if page_links else None}")
        SUMMARY.append(("nba.com injury-report page links", "ok", f"{len(page_links)} links"))
    except Exception as e:  # noqa: BLE001
        SUMMARY.append(("nba.com injury-report page links", "failed", repr(e)))

    t0 = time.time()
    url = find_latest_report(today, c)
    print(f"find_latest_report({today}) -> {url}  ({time.time() - t0:.1f}s)")
    if not url and page_links:
        url = max(page_links, key=link_sort_key)
    if not url:
        SUMMARY.append(("injury PDF", "failed", "no report found"))
        return []
    INJ_DIR.mkdir(parents=True, exist_ok=True)
    path = INJ_DIR / url.rsplit("/", 1)[1]
    r = c.get(url)
    r.raise_for_status()
    path.write_bytes(r.content)
    print(f"saved {path} ({len(r.content):,} bytes)")

    rows, problems = parse_injury_pdf(path)
    print(f"\nrows: {len(rows)}")
    print("status counts:", dict(collections.Counter(r["status"] or "(none)" for r in rows)))
    print("games:", sorted({r["matchup"] for r in rows}))
    print("teams:", len({r["team"] for r in rows}))
    if problems:
        print(f"\nPARSE PROBLEMS ({len(problems)}):")
        for p in problems[:20]:
            print("  ", p)
    step = max(1, len(rows) // 15)
    print("\nsample rows:")
    for row in rows[::step][:15]:
        print(f"  {row['game_date']} {row['game_time']:9} {row['matchup']:8} {row['team'][:24]:24} "
              f"{row['player'][:24]:24} {row['status']:12} {row['reason'][:60]}")
    (INJ_DIR / (path.stem + ".parsed.json")).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    SUMMARY.append(("injury PDF", "ok" if not problems else "ok (with parse warnings)",
                    f"{url.rsplit('/', 1)[1]}: {len(rows)} rows, {len(problems)} problems"))
    return rows


# --------------------------------------------------------------------------- lineups
def probe_lineups(c: httpx.Client, today: dt.date, injuries: list[dict]) -> bool:
    print("\n" + "=" * 80, "\nSTARTING LINEUPS\n" + "=" * 80)
    url = LINEUPS_URL.format(ymd=today.strftime("%Y%m%d"))
    r = c.get(url, headers={"Referer": "https://www.nba.com/"})
    r.raise_for_status()
    data = r.json()
    LU_DIR.mkdir(parents=True, exist_ok=True)
    out = LU_DIR / f"daily_lineups_{today:%Y%m%d}.json"
    out.write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(f"{url} -> {len(data.get('games', []))} games; saved {out}")
    shown = set()
    for g in data.get("games", []):
        away, home = g["awayTeam"], g["homeTeam"]
        print(f"\n{away['teamAbbreviation']} @ {home['teamAbbreviation']}  "
              f"({g['gameStatusText']}, gameId {g['gameId']})")
        for t in (away, home):
            shown.add(t["teamAbbreviation"])
            starters = [p for p in t["players"] if p.get("position")]
            inactive = [p["playerName"] for p in t["players"] if p.get("rosterStatus") == "Inactive"]
            n_conf_roster = sum(1 for p in t["players"] if not p.get("position"))
            kind = collections.Counter(p["lineupStatus"] for p in starters)
            print(f"  {t['teamAbbreviation']}: starters {dict(kind) or 'none listed'}; "
                  f"{n_conf_roster} roster entries without position (active/inactive list)")
            for p in starters:
                print(f"     {p['position']:3} {p['playerName']:26} {p['lineupStatus']:10} "
                      f"(roster {p['rosterStatus']}, ts {p.get('timestamp')})")
            if inactive:
                print(f"     inactive: {', '.join(inactive)}")
    # the PDF also lists tomorrow's games; only compare against today's
    inj_games = {r["matchup"] for r in injuries
                 if r["matchup"] and r["game_date"] == today.strftime("%m/%d/%Y")}
    missing = sorted(m for m in inj_games if not set(m.split("@")) <= shown)
    if missing:
        print(f"\nGames on the injury report but missing from lineups JSON: {missing}")
    SUMMARY.append(("lineups JSON (stats.nba.com daily_lineups)", "ok",
                    f"{len(data.get('games', []))} games" + (f"; missing {missing}" if missing else "")))
    return True


def probe_fallback(team_abbrs: list[str], injuries: list[dict], n_games: int = 3) -> None:
    """Fallback: starters = most starts in the team's last N games, minus Out players."""
    print("\n" + "=" * 80, f"\nFALLBACK STARTERS (last {n_games} games, BoxScoreTraditionalV3)\n" + "=" * 80)
    from nba_api.stats.endpoints import boxscoretraditionalv3, teamgamelog
    from nba_api.stats.static import teams as static_teams
    from app.config import SEASON

    out_names = {r["player"] for r in injuries if r["status"] == "Out"}
    for abbr in team_abbrs:
        team = static_teams.find_team_by_abbreviation(abbr)
        time.sleep(NBA_MIN_INTERVAL_S)
        log = teamgamelog.TeamGameLog(team_id=team["id"], season=SEASON,
                                      timeout=NBA_TIMEOUT_S).get_data_frames()[0]
        starts: collections.Counter = collections.Counter()
        pos: dict[str, str] = {}
        for gid in log["Game_ID"].head(n_games):
            time.sleep(NBA_MIN_INTERVAL_S)
            ps = boxscoretraditionalv3.BoxScoreTraditionalV3(game_id=gid, timeout=NBA_TIMEOUT_S) \
                .player_stats.get_data_frame()
            ps = ps[(ps["teamId"] == team["id"]) & (ps["position"].fillna("") != "")]
            for _, p in ps.iterrows():
                name = f"{p['firstName']} {p['familyName']}"
                starts[name] += 1
                pos[name] = p["position"]
        ranked = [(n, k) for n, k in starts.most_common() if n not in out_names]
        dropped = [n for n in starts if n in out_names]
        print(f"\n{abbr}: starts in last {n_games}: {dict(starts)}")
        if dropped:
            print(f"  removed (Out on injury report): {dropped}")
        print("  projected starters:", ", ".join(f"{n} ({pos[n]})" for n, _ in ranked[:5]))
    SUMMARY.append(("fallback starters (nba_api BoxScoreTraditionalV3)", "ok", ",".join(team_abbrs)))


# --------------------------------------------------------------------------- main
def main() -> None:
    today = dt.datetime.now(ET).date()
    print(f"today (ET): {today}")
    c = client()
    injuries: list[dict] = []
    try:
        injuries = probe_injuries(c, today)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        SUMMARY.append(("injury PDF", "failed", repr(e)))
    lineups_ok = False
    try:
        lineups_ok = probe_lineups(c, today, injuries)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        SUMMARY.append(("lineups JSON", "failed", repr(e)))
    # Always demonstrate the fallback on a couple of teams (also needed for games the
    # lineups JSON hasn't published yet).
    try:
        todays = [r for r in injuries if r["game_date"] == today.strftime("%m/%d/%Y")]
        teams = sorted({m for r in todays for m in r["matchup"].split("@") if m})
        if lineups_ok:
            data = json.loads((LU_DIR / f"daily_lineups_{today:%Y%m%d}.json").read_text(encoding="utf-8"))
            have = {g[t]["teamAbbreviation"] for g in data["games"] for t in ("homeTeam", "awayTeam")}
            missing = [t for t in teams if t not in have]
            # demo on teams the JSON lacks; else on today's teams so it can be compared with the JSON
            teams = missing or [t for t in ("DAL", "PHI") if t in teams] or teams
        teams = (teams or ["SAC", "NOP"])[:2]
        probe_fallback(teams, injuries)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        SUMMARY.append(("fallback starters", "failed", repr(e)))

    print("\n" + "=" * 80, "\nSUMMARY\n" + "=" * 80)
    for src, status, why in SUMMARY:
        print(f"  {src:55} {status:8} {why}")


if __name__ == "__main__":
    main()
