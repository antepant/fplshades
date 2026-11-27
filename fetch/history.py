"""Past seasons' games and per-player FPL rows, for "previous meetings" tooltips.

The FPL API only serves the current season, so this reads the community archive
github.com/vaastav/Fantasy-Premier-League (one CSV of every player's gameweek
rows per season, plus fixtures and teams). Finished seasons never change, so
each file is downloaded once and kept in fetch/cache/history/.

Teams and players are matched to this season's ids through FPL's permanent
`code` fields, so players who have changed club keep their history.
"""
from __future__ import annotations

import csv
import io
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

BASE = "https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/master/data"
CACHE = Path(__file__).resolve().parent / "cache" / "history"
SEASONS_BACK = 3
GAME_FIELDS = ["s", "gw", "ko", "h", "a", "hs", "as", "xh", "xa"]
ROW_FIELDS = ["gi", "home", "min", "pts", "g", "a", "xg", "xa", "cs", "gc", "bon", "dc", "dch"]
DC_THRESHOLD = {"DEF": 10, "MID": 12, "FWD": 12}


def read_csv(season: str, name: str) -> list[dict]:
    path = CACHE / season / name.replace("/", "_")
    if not path.exists():
        req = urllib.request.Request(f"{BASE}/{season}/{name}", headers={"User-Agent": "fpl-shades"})
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))))


def num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def fetch(season_start: int, boot: dict) -> dict | None:
    """Return {"seasons", "gameFields", "games", "others", "rowFields", "players"} or None."""
    team_by_code = {t["code"]: t["id"] for t in boot["teams"]}
    player_by_code = {p["code"]: p["id"] for p in boot["elements"]}
    seasons = [f"{y}-{(y + 1) % 100:02d}" for y in range(season_start - SEASONS_BACK, season_start)]
    games, others, other_idx = [], [], {}
    players: dict[int, list] = defaultdict(list)
    try:
        for si, season in enumerate(seasons):
            teams = read_csv(season, "teams.csv")
            fixtures = read_csv(season, "fixtures.csv")
            raw = read_csv(season, "players_raw.csv")
            rows = read_csv(season, "gws/merged_gw.csv")

            # Season team id -> this season's id, or a negative index into `others` for teams not in the league now
            team_ref = {}
            for t in teams:
                cur = team_by_code.get(int(t["code"]))
                if cur is None:
                    if t["short_name"] not in other_idx:
                        other_idx[t["short_name"]] = len(others)
                        others.append(t["short_name"])
                    cur = -(other_idx[t["short_name"]] + 1)
                team_ref[int(t["id"])] = cur
            pid_of = {int(p["id"]): player_by_code.get(int(p["code"])) for p in raw}

            # Team xG per fixture = sum of its players' xG, as for this season
            xg = defaultdict(float)
            for r in rows:
                xg[(int(r["fixture"]), r["was_home"] == "True")] += num(r.get("expected_goals"))
            game_idx = {}
            for f in fixtures:
                if f.get("finished") != "True" or f["team_h_score"] in ("", None):
                    continue
                fid = int(f["id"])
                game_idx[fid] = len(games)
                games.append([si, int(num(f["event"])), f["kickoff_time"],
                              team_ref[int(f["team_h"])], team_ref[int(f["team_a"])],
                              int(num(f["team_h_score"])), int(num(f["team_a_score"])),
                              round(xg[(fid, True)], 2), round(xg[(fid, False)], 2)])

            n = 0
            for r in rows:
                pid, gi = pid_of.get(int(r["element"])), game_idx.get(int(r["fixture"]))
                if pid is None or gi is None or num(r["minutes"]) <= 0:
                    continue
                dc = int(num(r["defensive_contribution"])) if r.get("defensive_contribution") not in (None, "") else None
                dch = int(dc >= DC_THRESHOLD[r["position"]]) if dc is not None and r.get("position") in DC_THRESHOLD else None
                players[pid].append([gi, int(r["was_home"] == "True"), int(num(r["minutes"])), int(num(r["total_points"])),
                                     int(num(r["goals_scored"])), int(num(r["assists"])),
                                     round(num(r.get("expected_goals")), 2), round(num(r.get("expected_assists")), 2),
                                     int(num(r["clean_sheets"])), int(num(r["goals_conceded"])), int(num(r["bonus"])), dc, dch])
                n += 1
            print(f"  {season}: {len(game_idx)} games, {n} player rows")
    except Exception as e:  # noqa: BLE001 - history is optional
        print(f"  history unavailable ({e}); previous meetings skipped", file=sys.stderr)
        return None
    return {"seasons": seasons, "gameFields": GAME_FIELDS, "games": games, "others": others,
            "rowFields": ROW_FIELDS, "players": players}
