"""Official NBA injury report (PDF) and daily starting lineups -> SQLite."""
from __future__ import annotations

import collections
import datetime as dt
import logging
import re
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pdfplumber
from nba_api.stats.static import teams as static_teams

from app import store
from app.config import BROWSER_UA, NBA_RETRIES, NBA_TIMEOUT_S, ROOT
from app.names import match_player, player_index

log = logging.getLogger(__name__)
ET = ZoneInfo("America/New_York")
PDF_BASE = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_"
LINEUPS_URL = "https://stats.nba.com/js/data/leaders/00_daily_lineups_{ymd}.json"
RAW_INJ = ROOT / "data" / "raw" / "injuries"
STATUSES = ("Out", "Doubtful", "Questionable", "Probable", "Available")


def today_et() -> dt.date:
    return dt.datetime.now(ET).date()


def client() -> httpx.Client:
    return httpx.Client(headers={"User-Agent": BROWSER_UA}, timeout=NBA_TIMEOUT_S,
                        follow_redirects=True)


def _get(c: httpx.Client, url: str, **kw) -> httpx.Response:
    last: Exception | None = None
    for attempt in range(1, NBA_RETRIES + 1):
        try:
            r = c.get(url, **kw)
            r.raise_for_status()
            return r
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < NBA_RETRIES:
                time.sleep(2 ** attempt)
    raise last  # type: ignore[misc]


# --------------------------------------------------------------------------- teams
def _team_lookup() -> tuple[dict[str, str], list[tuple[str, str]]]:
    full = {t["full_name"].lower(): t["abbreviation"] for t in static_teams.get_teams()}
    nick = [(t["nickname"].lower(), t["abbreviation"]) for t in static_teams.get_teams()]
    return full, nick


def team_abbr(name: str) -> str | None:
    """'LA Clippers' / 'Los Angeles Clippers' / 'Portland Trail Blazers' -> abbreviation."""
    full, nick = _team_lookup()
    n = re.sub(r"\s+", " ", name or "").strip().lower()
    if n in full:
        return full[n]
    hits = [a for k, a in nick if n.endswith(k)]
    return hits[0] if len(hits) == 1 else None


# --------------------------------------------------------------------------- injury report
def report_url(t: dt.datetime) -> str:
    return f"{PDF_BASE}{t.strftime('%Y-%m-%d_%I_%M%p')}.pdf"


def find_latest_report(c: httpx.Client, max_tries: int = 96, sleep_s: float = 0.2) -> str | None:
    """Newest report URL, walking back from now (ET) on the 15-minute grid.

    Reports list today's AND tomorrow's games, so a report from late yesterday is still a
    valid source for today's games if nothing newer exists.
    """
    now = dt.datetime.now(ET).replace(tzinfo=None)
    t = now.replace(minute=now.minute - now.minute % 15, second=0, microsecond=0)
    for _ in range(max_tries):
        url = report_url(t)
        try:
            r = c.head(url)
            if r.status_code == 200 and "pdf" in r.headers.get("content-type", ""):
                return url
        except httpx.HTTPError as exc:
            log.warning("HEAD %s failed: %s", url, exc)
        time.sleep(sleep_s)
        t -= dt.timedelta(minutes=15)
    return None


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _flip_name(raw: str) -> str:
    """'Lively II, Dereck' -> 'Dereck Lively II'."""
    raw = _clean(raw)
    if "," in raw:
        last, first = raw.split(",", 1)
        return f"{first.strip()} {last.strip()}".strip()
    return raw


def parse_injury_pdf(path: Path) -> tuple[list[dict], list[str]]:
    """Parse the report by word x-positions (the PDF has no ruled table).

    Each player row is one text line; wrapped reasons are attached to the nearest anchor
    line. Game/team cells appear only on a block's first row and are carried forward
    (also across pages).
    """
    rows: list[dict] = []
    problems: list[str] = []
    carry = {"game_date": "", "game_time": "", "matchup": "", "team": ""}
    cols = ["game_date", "game_time", "matchup", "team", "player", "status", "reason"]
    with pdfplumber.open(path) as pdf:
        bounds = None
        body_top = 0.0
        for pno, page in enumerate(pdf.pages, 1):
            words = page.extract_words(x_tolerance=1.5, keep_blank_chars=False)
            hdr = {w["text"]: w for w in words if w["text"] in
                   ("Game", "Matchup", "Team", "Player", "Current", "Reason")}
            if "Matchup" in hdr:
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
                if w["top"] < body_top:
                    continue
                if re.fullmatch(r"Page|\d+|of", w["text"]) and w["top"] > page.height - 40:
                    continue
                if re.match(r"Page\d+of\d+", w["text"].replace(" ", "")):
                    continue
                col = (cols[max(i for i, b in enumerate(bounds) if w["x0"] >= b)]
                       if w["x0"] >= bounds[0] else cols[0])
                key = next((k for k in lines if abs(k - w["top"]) < 2.5), w["top"])
                lines.setdefault(key, collections.defaultdict(list))[col].append(w)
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
            extra: dict[float, list] = collections.defaultdict(list)
            for k, t in text.items():
                if k not in anchors:
                    extra[min(anchors, key=lambda a: abs(a - k))].append((k, t))
            for a in anchors:
                parts = sorted([(a, text[a])] + extra[a], key=lambda p: p[0])
                merged = {c: _clean(" ".join(p[1].get(c, "") for p in parts)) for c in cols}
                for c in ("game_date", "game_time", "matchup", "team"):
                    if merged[c]:
                        carry[c] = merged[c]
                    else:
                        merged[c] = carry[c]
                reason = re.sub(r"\s*-\s*", " - ", merged["reason"], count=1)
                status = merged["status"]
                if status and status not in STATUSES:
                    problems.append(f"page {pno}: odd status {status!r} for {merged['player']!r}")
                rows.append({
                    "game_date": merged["game_date"],
                    "game_time": re.sub(r"\s*\(ET\)", " ET", merged["game_time"]).strip(),
                    "matchup": merged["matchup"],
                    "team": merged["team"],
                    "player": _flip_name(merged["player"]) if merged["player"] else "",
                    "status": status,
                    "reason": reason,
                })
    return rows, problems


def refresh_injuries(day: dt.date | None = None) -> dict:
    """Latest report's rows for `day` (default today). Reports cover today AND tomorrow."""
    store.init_db()
    day = day or today_et()
    try:
        with client() as c:
            url = find_latest_report(c)
            if not url:
                raise RuntimeError("no injury report found in the last 24h")
            RAW_INJ.mkdir(parents=True, exist_ok=True)
            path = RAW_INJ / url.rsplit("/", 1)[1]
            path.write_bytes(_get(c, url).content)
        rows, problems = parse_injury_pdf(path)
        today_str = day.strftime("%m/%d/%Y")
        idx = player_index()
        out, unmatched = [], []
        for r in rows:
            if r["game_date"] != today_str or not r["player"]:
                continue  # other dates' games and "NOT YET SUBMITTED" rows
            abbr = team_abbr(r["team"])
            team_idx = player_index([abbr]) if abbr else {}
            pid = match_player(r["player"], team_idx) or match_player(r["player"], idx)
            if pid is None:
                unmatched.append(r["player"])
            out.append({
                "game_date": day.isoformat(),
                "game_time": r["game_time"], "matchup": r["matchup"],
                "team_abbr": abbr, "team_name": r["team"],
                "player": r["player"], "player_id": pid,
                "status": r["status"], "reason": r["reason"], "report_url": url,
            })
        store.replace_rows("injuries", out, "game_date=?", (day.isoformat(),))
        matched = sum(1 for o in out if o["player_id"] is not None)
        msg = (f"{url.rsplit('/', 1)[1]}: {len(out)} rows for {day:%b %d}, matched {matched}/{len(out)}"
               + (f"; unmatched: {', '.join(unmatched)}" if unmatched else "")
               + (f"; {len(problems)} parse warnings" if problems else ""))
        store.mark_refresh("injuries", True, msg)
        return {"ok": True, "message": msg, "rows": len(out), "matched": matched}
    except Exception as exc:  # noqa: BLE001
        msg = f"{type(exc).__name__}: {exc}"
        store.mark_refresh("injuries", False, msg)
        return {"ok": False, "message": msg}


def status_for(player_id: int, day: dt.date | None = None) -> str | None:
    day = day or today_et()
    r = store.query("SELECT status FROM injuries WHERE player_id=? AND game_date=? LIMIT 1",
                    (player_id, day.isoformat()))
    return (r[0]["status"] or None) if r else None


# --------------------------------------------------------------------------- lineups
def _lineups_from_json(data: dict) -> dict[str, list[dict]]:
    """team_abbr -> lineup rows (starters + roster), deduped by personId."""
    out: dict[str, list[dict]] = {}
    for g in data.get("games", []):
        for side in ("homeTeam", "awayTeam"):
            t = g.get(side) or {}
            abbr = t.get("teamAbbreviation")
            by_pid: dict[int, dict] = {}
            for p in t.get("players", []):
                pid = p.get("personId")
                if pid is None:
                    continue
                if pid not in by_pid or (p.get("position") and not by_pid[pid].get("position")):
                    by_pid[pid] = p
            starters = [p for p in by_pid.values() if p.get("position")]
            if not starters:
                continue
            status = "Confirmed" if all(p.get("lineupStatus") == "Confirmed" for p in starters) \
                else "Expected"
            out[abbr] = [{
                "game_id": g.get("gameId"), "team_id": t.get("teamId"), "team_abbr": abbr,
                "player_id": pid, "player_name": p.get("playerName"),
                "position": p.get("position") or "", "lineup_status": status,
                "is_starter": 1 if p.get("position") else 0,
                "roster_status": p.get("rosterStatus"),
            } for pid, p in by_pid.items()]
    return out


def _fallback_lineup(game_id: str, team_id: int, abbr: str, day: dt.date) -> list[dict]:
    """Top 5 by minutes over the team's last 10 games, minus players Out today."""
    out_ids = {r["player_id"] for r in store.query(
        "SELECT player_id FROM injuries WHERE game_date=? AND status='Out' AND player_id IS NOT NULL",
        (day.isoformat(),))}
    rows = store.query(
        """SELECT l.player_id, p.name, p.position, SUM(l.min) AS mins
           FROM game_logs l JOIN players p ON p.player_id = l.player_id
           WHERE l.team_abbr = ? AND p.team_abbr = ? AND l.game_id IN (
               SELECT game_id FROM (SELECT DISTINCT game_id, game_date FROM game_logs
                                    WHERE team_abbr = ? AND game_date < ?
                                    ORDER BY game_date DESC LIMIT 10))
           GROUP BY l.player_id ORDER BY mins DESC""",
        (abbr, abbr, abbr, day.isoformat()))
    starters = [r for r in rows if r["player_id"] not in out_ids][:5]
    return [{
        "game_id": game_id, "team_id": team_id, "team_abbr": abbr,
        "player_id": r["player_id"], "player_name": r["name"],
        "position": r["position"] or "", "lineup_status": "Fallback",
        "is_starter": 1, "roster_status": None,
    } for r in starters]


def refresh_lineups(day: dt.date | None = None) -> dict:
    store.init_db()
    day = day or today_et()
    games = store.query("SELECT * FROM games WHERE game_date=?", (day.isoformat(),))
    json_err = ""
    by_team: dict[str, list[dict]] = {}
    try:
        with client() as c:
            r = _get(c, LINEUPS_URL.format(ymd=day.strftime("%Y%m%d")),
                     headers={"Referer": "https://www.nba.com/"})
            by_team = _lineups_from_json(r.json())
    except Exception as exc:  # noqa: BLE001
        json_err = f"lineups JSON failed: {type(exc).__name__}: {exc}"
    rows: list[dict] = []
    source: dict[str, str] = {}
    try:
        for g in games:
            for tid, abbr in ((g["away_id"], g["away_abbr"]), (g["home_id"], g["home_abbr"])):
                if abbr in by_team:
                    for row in by_team[abbr]:
                        row["game_id"] = row["game_id"] or g["game_id"]
                    rows += by_team[abbr]
                    source[abbr] = by_team[abbr][0]["lineup_status"]
                else:
                    fb = _fallback_lineup(g["game_id"], tid, abbr, day)
                    rows += fb
                    source[abbr] = f"Fallback({len(fb)})"
        game_ids = [g["game_id"] for g in games]
        if game_ids:
            store.replace_rows("lineups", rows,
                               f"game_id IN ({','.join('?' * len(game_ids))})", tuple(game_ids))
        # drop stale lineups from past days (keep today's and any future slate that's loaded)
        store.replace_rows("lineups", [], "game_id NOT IN (SELECT game_id FROM games WHERE game_date>=?)",
                           (today_et().isoformat(),))
        ok = all(not s.startswith("Fallback(0") for s in source.values())
        msg = (", ".join(f"{a}={s}" for a, s in source.items()) or "no games today") \
            + (f" | {json_err}" if json_err else "")
        store.mark_refresh("lineups", ok, msg)
        return {"ok": ok, "message": msg, "source": source}
    except Exception as exc:  # noqa: BLE001
        msg = f"{type(exc).__name__}: {exc}" + (f" | {json_err}" if json_err else "")
        store.mark_refresh("lineups", False, msg)
        return {"ok": False, "message": msg}
