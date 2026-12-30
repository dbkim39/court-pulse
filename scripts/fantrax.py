"""Fantrax official external API (fxea v1.8) client + CSV fallback parser.

API key handling:
- Always sent in POST JSON body (`apiKey`), never in URL query strings.
- Never logged or included in exception text.
"""

from __future__ import annotations

import csv
import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from scoring import normalize_name

FXEA_BASE = "https://www.fantrax.com/fxea/general"
USER_AGENT = "CourtPulse/1.0 (personal-fantasy-tracker)"


class FantraxError(RuntimeError):
    """Sanitized Fantrax API error that never exposes secret credentials."""


class FantraxClient:
    """Read-only client for Fantrax's official fxea external API."""

    def __init__(self, api_key: str, league_id: str) -> None:
        if not api_key or not api_key.strip():
            raise FantraxError("Missing FANTRAX_API_KEY")
        if not league_id or not league_id.strip():
            raise FantraxError("Missing FANTRAX_LEAGUE_ID")
        self._api_key = api_key.strip()
        self.league_id = league_id.strip()

    def _scrub(self, text: str) -> str:
        return text.replace(self._api_key, "[REDACTED]") if self._api_key else text

    def _post(self, endpoint: str, params: dict[str, Any]) -> Any:
        # Non-secret params go in query string AND POST body; apiKey stays strictly in POST body
        query_items = [
            f"{urllib.parse.quote_plus(str(k))}={urllib.parse.quote_plus(str(v))}"
            for k, v in params.items()
            if k != "apiKey" and v is not None
        ]
        url = f"{FXEA_BASE}/{endpoint}" + (f"?{'&'.join(query_items)}" if query_items else "")
        body = {**params, "apiKey": self._api_key}
        raw = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=raw,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                text = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="ignore")[:240]
            except Exception:
                pass
            raise FantraxError(
                f"Fantrax {endpoint} HTTP {exc.code}: {self._scrub(err_body)}"
            ) from None
        except urllib.error.URLError as exc:
            raise FantraxError(
                f"Fantrax {endpoint} network error: {self._scrub(str(exc.reason))}"
            ) from None

        if self._api_key in text:
            raise FantraxError(f"Fantrax {endpoint} echoed credential; aborting.")

        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            raise FantraxError(f"Fantrax {endpoint} returned non-JSON payload.") from None

        if isinstance(parsed, dict):
            if parsed.get("pageError"):
                msg = str(parsed["pageError"].get("title") or parsed["pageError"])
                raise FantraxError(f"Fantrax {endpoint} API error: {self._scrub(msg)}")
            if parsed.get("error") or parsed.get("errorMessage"):
                msg = str(parsed.get("error") or parsed.get("errorMessage"))
                raise FantraxError(f"Fantrax {endpoint} error: {self._scrub(msg)}")

        return parsed

    def get_player_ids(self, sport: str = "NBA") -> dict[str, dict[str, Any]]:
        """Return Fantrax player universe keyed by Fantrax player ID."""
        data = self._post("getPlayerIds", {"sport": sport})
        if not isinstance(data, dict):
            return {}
        out: dict[str, dict[str, Any]] = {}
        for fx_id, info in data.items():
            if not isinstance(info, dict):
                continue
            raw_name = str(info.get("name") or "").strip()
            # Fantrax sometimes formats names as "Last, First"
            display_name = _flip_comma_name(raw_name)
            out[str(fx_id)] = {
                "fxId": str(fx_id),
                "name": display_name,
                "norm": normalize_name(display_name),
                "team": str(info.get("team") or "").upper(),
                "pos": str(info.get("position") or "").upper(),
            }
        return out

    def get_league_info(self) -> dict[str, Any]:
        return self._post("getLeagueInfo", {"leagueId": self.league_id, "excludePlayerInfo": True})

    def get_team_rosters(self, period: int | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"leagueId": self.league_id}
        if period is not None:
            params["period"] = period
        return self._post("getTeamRosters", params)

    def get_standings(self) -> Any:
        return self._post("getStandings", {"leagueId": self.league_id})

    def fetch_league_snapshot(self) -> dict[str, Any]:
        """Pull players, team rosters, and standings into a normalized league snapshot."""
        player_map = self.get_player_ids("NBA")
        rosters_raw = self.get_team_rosters()
        standings_raw = self.get_standings()

        # Safe structural diagnostics (keys & counts only; zero player/team/secret values)
        r_keys = list(rosters_raw.keys())[:10] if isinstance(rosters_raw, dict) else type(rosters_raw).__name__
        s_desc = f"list[{len(standings_raw)}]" if isinstance(standings_raw, list) else (
            list(standings_raw.keys())[:10] if isinstance(standings_raw, dict) else type(standings_raw).__name__
        )
        print(f"[fantrax] Shapes -> playerIds={len(player_map)}, rosters={r_keys}, standings={s_desc}")

        # Parse rosters
        rostered_by_norm: dict[str, dict[str, Any]] = {}
        teams: dict[str, dict[str, Any]] = {}
        slot_statuses: set[str] = set()
        team_blocks = (
            rosters_raw.get("rosters") or rosters_raw.get("teamRosters")
            if isinstance(rosters_raw, dict)
            else {}
        )

        if isinstance(team_blocks, dict):
            for team_id, block in team_blocks.items():
                if not isinstance(block, dict):
                    continue
                team_name = str(block.get("teamName") or team_id).strip()
                items = block.get("rosterItems") or []
                teams[str(team_id)] = {"id": str(team_id), "name": team_name, "count": len(items)}
                for item in items:
                    fx_id = str(item.get("id") or "")
                    p_info = player_map.get(fx_id, {})
                    name = p_info.get("name") or _flip_comma_name(str(item.get("name") or ""))
                    norm = normalize_name(name)
                    if not norm:
                        continue
                    slot_status = str(item.get("status") or "").upper()
                    if slot_status:
                        slot_statuses.add(slot_status)
                    # Prefer full eligibility from playerIds (e.g. G,F) over single active slot position
                    pos_raw = str(p_info.get("pos") or item.get("position") or "").upper()
                    rostered_by_norm[norm] = {
                        "fxId": fx_id,
                        "name": name,
                        "norm": norm,
                        "owner": team_name,
                        "teamId": str(team_id),
                        "slot": slot_status,
                        "posRaw": pos_raw,
                        "salary": item.get("salary"),
                        "contract": item.get("contract"),
                    }
        if slot_statuses:
            print(f"[fantrax] Roster slot statuses: {sorted(slot_statuses)}")

        # Parse standings & waiver order (reverse standings)
        standings: list[dict[str, Any]] = []
        if isinstance(standings_raw, list):
            for row in standings_raw:
                if not isinstance(row, dict):
                    continue
                standings.append(
                    {
                        "rank": int(row.get("rank") or len(standings) + 1),
                        "teamId": str(row.get("teamId") or ""),
                        "teamName": str(row.get("teamName") or ""),
                        "record": str(row.get("points") or ""),
                        "fpts": float(row.get("totalPointsFor") or row.get("pointsFor") or 0.0),
                        "gb": str(row.get("gamesBack") or "0"),
                    }
                )
        standings.sort(key=lambda r: r["rank"])

        return {
            "source": "fantrax_api",
            "rostered": rostered_by_norm,
            "teams": list(teams.values()),
            "standings": standings,
            "playerPosMap": {
                info["norm"]: info["pos"]
                for info in player_map.values()
                if info.get("norm") and info.get("pos")
            },
        }


def _flip_comma_name(raw: str) -> str:
    if "," in raw:
        last, first = raw.split(",", 1)
        return f"{first.strip()} {last.strip()}".strip()
    return raw.strip()


def load_rosters_from_csv(csv_path: str | Path) -> dict[str, Any]:
    """Parse a Fantrax exported CSV (Players or Roster export) into rostered_by_norm."""
    path = Path(csv_path)
    rostered_by_norm: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            name = (row.get("Player") or row.get("Name") or "").strip()
            status = (row.get("Status") or row.get("Owner") or row.get("Team") or "").strip()
            if not name or not status:
                continue
            # Fantrax marks free agents as FA or W (Waivers) in the Status column
            if status.upper() in ("FA", "W", "WAIVERS", "FREE AGENT", ""):
                continue
            norm = normalize_name(_flip_comma_name(name))
            if not norm:
                continue
            rostered_by_norm[norm] = {
                "name": _flip_comma_name(name),
                "norm": norm,
                "owner": status,
                "posRaw": (row.get("Position") or row.get("Pos") or "").upper(),
                "salary": row.get("Salary"),
                "contract": row.get("Contract"),
            }
    return {
        "source": "csv",
        "rostered": rostered_by_norm,
        "teams": [],
        "standings": [],
        "playerPosMap": {},
    }
