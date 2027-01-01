"""ESPN public NBA JSON API client for box scores, upcoming schedule, and injuries."""

from __future__ import annotations

import datetime as dt
import json
import re
import time
import urllib.error
import urllib.request
from typing import Any

from scoring import normalize_name

USER_AGENT = "CourtPulse/1.0 (personal-nba-analytics)"
BASE_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"

ESPN_TEAM_MAP = {
    "GS": "GSW",
    "NO": "NOP",
    "NY": "NYK",
    "SA": "SAS",
    "UTAH": "UTA",
    "WSH": "WAS",
    "PHO": "PHX",
    "BK": "BKN",
}


def normalize_team(abbr: str) -> str:
    code = (abbr or "").upper().strip()
    return ESPN_TEAM_MAP.get(code, code)


def _http_get_json(url: str, retries: int = 3, timeout: int = 20) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_err = exc
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"ESPN GET failed after {retries} attempts: {type(last_err).__name__}") from None


def _parse_made_att(raw: str) -> tuple[int, int]:
    if not raw or "-" not in raw:
        return 0, 0
    left, right = raw.split("-", 1)
    try:
        return int(left), int(right)
    except ValueError:
        return 0, 0


def _parse_minutes(raw: str) -> float:
    if not raw or raw in ("--", "DNP"):
        return 0.0
    if ":" in raw:
        parts = raw.split(":", 1)
        try:
            return round(int(parts[0]) + int(parts[1]) / 60.0, 2)
        except ValueError:
            return 0.0
    try:
        return float(raw)
    except ValueError:
        return 0.0


def _parse_int(raw: str) -> int:
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        return 0


def fetch_scoreboard(day: dt.date) -> dict[str, Any]:
    date_str = day.strftime("%Y%m%d")
    return _http_get_json(f"{BASE_URL}/scoreboard?dates={date_str}")


def fetch_game_boxscore(event_id: str, game_date: str) -> list[dict[str, Any]]:
    """Fetch a single completed game's player box-score rows."""
    payload = _http_get_json(f"{BASE_URL}/summary?event={event_id}")
    box_teams = payload.get("boxscore", {}).get("players", [])
    if not box_teams:
        return []

    # Determine opponent map from the two participating teams
    team_abbrs = [normalize_team(t.get("team", {}).get("abbreviation", "")) for t in box_teams]
    opp_map: dict[str, str] = {}
    if len(team_abbrs) == 2:
        opp_map[team_abbrs[0]] = team_abbrs[1]
        opp_map[team_abbrs[1]] = team_abbrs[0]

    rows: list[dict[str, Any]] = []
    for team_block in box_teams:
        team_abbr = normalize_team(team_block.get("team", {}).get("abbreviation", ""))
        opp_abbr = opp_map.get(team_abbr, "")
        stats_groups = team_block.get("statistics", [])
        if not stats_groups:
            continue

        group = stats_groups[0]
        headers = [str(h).upper() for h in (group.get("names") or group.get("labels") or [])]
        header_idx = {name: i for i, name in enumerate(headers)}

        for entry in group.get("athletes", []):
            if entry.get("didNotPlay"):
                continue
            vals = entry.get("stats") or []
            if not vals:
                continue

            athlete = entry.get("athlete") or {}
            pid = str(athlete.get("id") or "").strip()
            name = str(athlete.get("displayName") or athlete.get("shortName") or "").strip()
            if not pid or not name:
                continue

            def _get(col: str) -> str:
                idx = header_idx.get(col)
                return str(vals[idx]) if idx is not None and idx < len(vals) else ""

            minutes = _parse_minutes(_get("MIN"))
            if minutes <= 0:
                continue

            fgm, fga = _parse_made_att(_get("FG"))
            tpm, tpa = _parse_made_att(_get("3PT"))
            ftm, fta = _parse_made_att(_get("FT"))

            pos = (athlete.get("position") or {}).get("abbreviation") or ""

            rows.append(
                {
                    "player_id": pid,
                    "name": name,
                    "team": team_abbr,
                    "pos": pos,
                    "game": {
                        "event_id": str(event_id),
                        "date": game_date,
                        "team": team_abbr,
                        "opp": opp_abbr,
                        "min": minutes,
                        "pts": _parse_int(_get("PTS")),
                        "reb": _parse_int(_get("REB")),
                        "ast": _parse_int(_get("AST")),
                        "stl": _parse_int(_get("STL")),
                        "blk": _parse_int(_get("BLK")),
                        "to": _parse_int(_get("TO")),
                        "fgm": fgm,
                        "fga": fga,
                        "tpm": tpm,
                        "tpa": tpa,
                        "ftm": ftm,
                        "fta": fta,
                    },
                }
            )
    return rows


def sync_gamelogs(
    cache: dict[str, Any],
    season_start: dt.date,
    today: dt.date,
    refresh_recent_days: int = 2,
    verbose: bool = True,
) -> dict[str, Any]:
    """Incrementally sync completed NBA box scores from season_start up to yesterday."""
    players: dict[str, dict[str, Any]] = cache.setdefault("players", {})
    synced_dates: set[str] = set(cache.get("synced_dates", []))

    end_date = today - dt.timedelta(days=1)
    if end_date < season_start:
        return cache

    recent_cutoff = today - dt.timedelta(days=refresh_recent_days)
    dates_to_fetch: list[dt.date] = []
    cursor = season_start
    while cursor <= end_date:
        iso = cursor.isoformat()
        if iso not in synced_dates or cursor >= recent_cutoff:
            dates_to_fetch.append(cursor)
        cursor += dt.timedelta(days=1)

    if verbose:
        print(f"[espn] Syncing {len(dates_to_fetch)} date(s) ({season_start}..{end_date})")

    for day in dates_to_fetch:
        iso = day.isoformat()
        try:
            board = fetch_scoreboard(day)
        except Exception as exc:
            if verbose:
                print(f"[espn] Skipped scoreboard {iso}: {exc}")
            continue

        events = board.get("events", [])
        all_completed = True
        for ev in events:
            # Skip preseason / All-Star games (season type 2 = regular season)
            season_type = (ev.get("season") or {}).get("type")
            if season_type is not None and int(season_type) != 2:
                continue

            status = ((ev.get("status") or {}).get("type") or {})
            if not status.get("completed"):
                all_completed = False
                continue

            event_id = str(ev.get("id", ""))
            if not event_id:
                continue

            try:
                rows = fetch_game_boxscore(event_id, iso)
            except Exception as exc:
                if verbose:
                    print(f"[espn] Skipped boxscore {event_id} ({iso}): {exc}")
                all_completed = False
                continue

            for row in rows:
                pid = row["player_id"]
                p_entry = players.setdefault(
                    pid,
                    {
                        "name": row["name"],
                        "team": row["team"],
                        "pos": row["pos"],
                        "games": {},
                    },
                )
                p_entry["name"] = row["name"]
                p_entry["team"] = row["team"]
                if row["pos"]:
                    p_entry["pos"] = row["pos"]
                p_entry["games"][event_id] = row["game"]

            time.sleep(0.08)

        if all_completed:
            synced_dates.add(iso)

    cache["synced_dates"] = sorted(synced_dates)
    cache["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    return cache


def fetch_upcoming_schedule(today: dt.date, days: int = 14) -> dict[str, list[str]]:
    """Fetch upcoming NBA team schedule for the next `days` dates (inclusive of today)."""
    schedule: dict[str, set[str]] = {}
    for offset in range(days):
        day = today + dt.timedelta(days=offset)
        iso = day.isoformat()
        try:
            board = fetch_scoreboard(day)
        except Exception:
            continue

        for ev in board.get("events", []):
            season_type = (ev.get("season") or {}).get("type")
            if season_type is not None and int(season_type) != 2:
                continue
            comps = ev.get("competitions") or []
            if not comps:
                continue
            for comp in comps[0].get("competitors") or []:
                abbr = normalize_team((comp.get("team") or {}).get("abbreviation", ""))
                if abbr:
                    schedule.setdefault(abbr, set()).add(iso)
        time.sleep(0.05)

    return {team: sorted(dates) for team, dates in schedule.items()}


_ESPN_ID_RE = re.compile(r"/id/(\d+)")


def _extract_athlete_id(athlete: dict[str, Any]) -> str:
    direct = str(athlete.get("id") or "").strip()
    if direct:
        return direct
    for link in athlete.get("links") or []:
        href = str(link.get("href") or "")
        m = _ESPN_ID_RE.search(href)
        if m:
            return m.group(1)
    return ""


def fetch_injuries() -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]]:
    """Fetch league-wide NBA injury statuses keyed by (espn_id_map, normalized_name_map)."""
    by_id: dict[str, dict[str, str]] = {}
    by_name: dict[str, dict[str, str]] = {}
    try:
        payload = _http_get_json(f"{BASE_URL}/injuries")
    except Exception as exc:
        print(f"[espn] Warning: failed to fetch injuries: {exc}")
        return by_id, by_name

    for team_entry in payload.get("injuries", []):
        for item in team_entry.get("injuries", []):
            athlete = item.get("athlete") or {}
            pid = _extract_athlete_id(athlete)
            display_name = str(athlete.get("displayName") or athlete.get("fullName") or "").strip()
            norm = normalize_name(display_name)
            if not pid and not norm:
                continue

            status = str(item.get("status") or "").strip()
            details = item.get("details") or {}
            ret_date = str(details.get("returnDate") or "").strip()
            short_comment = str(item.get("shortComment") or item.get("longComment") or "").strip()
            note = short_comment[:160]
            if ret_date and ret_date not in note:
                note = f"{note} (Est. return: {ret_date})".strip()

            record = {
                "status": status or "Out",
                "note": note,
            }
            if ret_date:
                record["returnDate"] = ret_date
            if pid:
                by_id[pid] = record
            if norm:
                by_name[norm] = record

    print(f"[espn] Loaded {len(by_name)} injury entries ({len(by_id)} with ESPN ID).")
    return by_id, by_name
