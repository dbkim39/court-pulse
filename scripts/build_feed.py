"""Main daily pipeline: sync NBA stats, merge Fantrax rosters, encrypt static feed."""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from crypto_util import encrypt_payload
from espn_nba import fetch_injuries, fetch_upcoming_schedule, sync_gamelogs
from fantrax import FantraxClient, FantraxError, load_rosters_from_csv
from scoring import DEFAULT_SCORING, _map_fantasy_positions, normalize_name, semi_weekly_windows, summarize_player

ET = ZoneInfo("America/New_York")


def load_league_config() -> dict[str, Any]:
    """Load optional LEAGUE_CONFIG_JSON from environment (never committed to git)."""
    raw = os.environ.get("LEAGUE_CONFIG_JSON", "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid LEAGUE_CONFIG_JSON: {exc}") from None


def load_cache(cache_path: Path) -> dict[str, Any]:
    if cache_path.exists():
        try:
            return json.loads(cache_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"players": {}, "synced_dates": []}


def save_cache(cache_path: Path, cache: dict[str, Any]) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache, separators=(",", ":")), encoding="utf-8")


def build_feed() -> dict[str, Any]:
    now_et = dt.datetime.now(ET)
    today = now_et.date()
    config = load_league_config()

    weights = {**DEFAULT_SCORING, **(config.get("scoring") or {})}
    season_start_str = str(config.get("seasonStart") or "2026-10-20")
    season_start = dt.date.fromisoformat(season_start_str)

    # Optional quick backfill override for testing
    backfill_days = os.environ.get("BACKFILL_DAYS", "").strip()
    if backfill_days.isdigit():
        season_start = max(season_start, today - dt.timedelta(days=int(backfill_days)))

    cache_path = ROOT_DIR / "cache" / "gamelogs.json"
    cache = load_cache(cache_path)
    cache = sync_gamelogs(cache, season_start=season_start, today=today, verbose=True)
    save_cache(cache_path, cache)

    print("[espn] Fetching upcoming 14-day NBA schedule & injury report...")
    schedule = fetch_upcoming_schedule(today, days=14)
    injuries_by_id, injuries_by_name = fetch_injuries()
    windows = semi_weekly_windows(today)

    # Fetch league rosters (Fantrax API -> optional CSV fallback -> unconnected mode)
    league_snapshot: dict[str, Any] = {
        "source": "none",
        "rostered": {},
        "teams": [],
        "standings": [],
        "playerPosMap": {},
    }
    fx_key = os.environ.get("FANTRAX_API_KEY", "").strip()
    fx_league = os.environ.get("FANTRAX_LEAGUE_ID", "").strip()
    csv_override = os.environ.get("ROSTER_CSV_PATH", "").strip()

    if fx_key and fx_league:
        print("[fantrax] Fetching live league rosters & standings...")
        try:
            client = FantraxClient(api_key=fx_key, league_id=fx_league)
            league_snapshot = client.fetch_league_snapshot()
            print(
                f"[fantrax] Synced {len(league_snapshot['rostered'])} rostered players "
                f"across {len(league_snapshot['teams'])} teams."
            )
        except FantraxError as exc:
            print(f"[fantrax] Warning: {exc}. Continuing without live roster sync.")
    elif csv_override and Path(csv_override).exists():
        print(f"[fantrax] Loading rosters from CSV: {csv_override}")
        league_snapshot = load_rosters_from_csv(csv_override)
    else:
        print("[fantrax] No FANTRAX_API_KEY/FANTRAX_LEAGUE_ID set; running in stats-only mode.")

    rostered = league_snapshot["rostered"]
    fx_pos_map = league_snapshot.get("playerPosMap", {})
    my_team_key = str(config.get("myTeam") or "").strip().lower()
    player_tags: dict[str, list[str]] = {
        k.lower(): v for k, v in (config.get("tags") or {}).items() if isinstance(v, list)
    }

    players_out: list[dict[str, Any]] = []
    matched_rostered: set[str] = set()
    matched_injuries = 0
    for pid, entry in cache.get("players", {}).items():
        games_list = list((entry.get("games") or {}).values())
        if not games_list:
            continue

        norm_name = normalize_name(entry.get("name", ""))
        inj = injuries_by_id.get(pid) or injuries_by_name.get(norm_name)
        if inj:
            matched_injuries += 1

        summary = summarize_player(
            player_id=pid,
            meta=entry,
            games=games_list,
            weights=weights,
            today=today,
            team_schedule=schedule,
            windows=windows,
            injury=inj,
        )

        norm = summary["norm"]
        # Prefer Fantrax multi-position eligibility when available
        fx_pos = fx_pos_map.get(norm)
        if fx_pos:
            summary["posRaw"] = fx_pos
            summary["pos"] = _map_fantasy_positions(fx_pos)

        roster_info = rostered.get(norm)
        if roster_info:
            matched_rostered.add(norm)
            summary["owner"] = roster_info["owner"]
            summary["fxSlot"] = roster_info.get("slot") or ""
            summary["salary"] = roster_info.get("salary")
            summary["contract"] = roster_info.get("contract")
            if roster_info.get("posRaw"):
                summary["posRaw"] = roster_info["posRaw"]
                summary["pos"] = _map_fantasy_positions(roster_info["posRaw"])

        if norm in player_tags:
            summary["tags"] = player_tags[norm]

        players_out.append(summary)

    print(f"[espn] Matched {matched_injuries} injury flags onto active player pool.")

    # Also include rostered players with 0 games played this season (e.g. long-term IR)
    for norm, roster_info in rostered.items():
        if norm in matched_rostered:
            continue
        pos_raw = roster_info.get("posRaw") or fx_pos_map.get(norm) or "F"
        inj = injuries_by_name.get(norm) or {"status": "Out", "note": "No games played this season"}
        stub = summarize_player(
            player_id=f"fx_{roster_info.get('fxId') or norm}",
            meta={"name": roster_info.get("name", norm.title()), "team": "", "pos": pos_raw},
            games=[],
            weights=weights,
            today=today,
            team_schedule=schedule,
            windows=windows,
            injury=inj,
        )
        stub["owner"] = roster_info["owner"]
        stub["fxSlot"] = roster_info.get("slot") or ""
        stub["salary"] = roster_info.get("salary")
        stub["contract"] = roster_info.get("contract")
        if norm in player_tags:
            stub["tags"] = player_tags[norm]
        players_out.append(stub)

    # Sort primarily by Hot Score descending
    players_out.sort(key=lambda p: (p["hot"], p["fp7"], p["sFp"]), reverse=True)

    # Determine user's waiver pick order if standings & myTeam are known
    my_waiver_pick: int | None = None
    standings = league_snapshot.get("standings", [])
    if my_team_key and standings:
        total_teams = len(standings)
        for row in standings:
            if my_team_key in row.get("teamName", "").lower():
                my_waiver_pick = total_teams - int(row["rank"]) + 1
                break

    return {
        "meta": {
            "generatedAt": now_et.isoformat(),
            "asOf": today.isoformat(),
            "rosterSource": league_snapshot["source"],
            "rosteredCount": len(rostered),
            "playerCount": len(players_out),
            "teamCount": len(league_snapshot.get("teams", [])),
            "myTeam": config.get("myTeam") or "",
            "myWaiverPick": my_waiver_pick,
            "windows": windows,
            "scoring": weights,
        },
        "standings": standings,
        "players": players_out,
    }


def main() -> None:
    passcode = os.environ.get("SITE_PASSCODE", "").strip()
    if not passcode:
        raise SystemExit("ERROR: SITE_PASSCODE environment variable is required to encrypt output.")

    feed = build_feed()
    envelope = encrypt_payload(feed, passcode)

    out_path = ROOT_DIR / "docs" / "data" / "feed.enc.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(envelope, separators=(",", ":")), encoding="utf-8")
    print(
        f"[build] Encrypted {feed['meta']['playerCount']} players "
        f"({feed['meta']['rosteredCount']} rostered) -> {out_path.relative_to(ROOT_DIR)}"
    )


if __name__ == "__main__":
    main()
