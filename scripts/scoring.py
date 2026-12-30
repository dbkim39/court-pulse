"""Fantasy points scoring, rolling window stats, and period projection math."""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from typing import Any

# Generic default scoring weights (overridable via LEAGUE_CONFIG_JSON secret)
DEFAULT_SCORING: dict[str, float] = {
    "pts": 1.0,
    "reb": 1.2,
    "ast": 1.5,
    "stl": 3.0,
    "blk": 3.0,
    "to": -1.0,
    "fgm": 0.0,
    "fga": 0.0,
    "ftm": 0.0,
    "fta": 0.0,
    "tpm": 0.5,
}

SUFFIX_RE = re.compile(r"\b(jr|sr|ii|iii|iv|v)\b\.?", re.IGNORECASE)
NON_ALNUM_RE = re.compile(r"[^a-z0-9 ]+")


def normalize_name(name: str) -> str:
    """Normalize player names across Fantrax and ESPN (diacritics, suffixes, punctuation)."""
    if not name:
        return ""
    decomposed = unicodedata.normalize("NFKD", name)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    lowered = ascii_only.lower().strip()
    lowered = lowered.replace("-", " ").replace("'", "").replace(".", "")
    lowered = SUFFIX_RE.sub("", lowered)
    lowered = NON_ALNUM_RE.sub(" ", lowered)
    return " ".join(lowered.split())


def compute_fpts(stat_line: dict[str, float], weights: dict[str, float]) -> float:
    """Compute fantasy points for a single game box score."""
    total = 0.0
    for key, mult in weights.items():
        if mult:
            total += float(stat_line.get(key, 0.0)) * float(mult)
    return round(total, 4)


def semi_weekly_windows(today: dt.date) -> dict[str, Any]:
    """Return current and next semi-weekly periods (Mon-Thu, Fri-Sun) and next Mon-Sun week."""
    wd = today.weekday()  # Mon=0 .. Sun=6
    if wd <= 3:
        # Mon-Thu period
        curr_start = today - dt.timedelta(days=wd)
        curr_end = curr_start + dt.timedelta(days=3)
        next_start = curr_end + dt.timedelta(days=1)  # Fri
        next_end = next_start + dt.timedelta(days=2)  # Sun
    else:
        # Fri-Sun period
        curr_start = today - dt.timedelta(days=wd - 4)
        curr_end = curr_start + dt.timedelta(days=2)
        next_start = curr_end + dt.timedelta(days=1)  # Mon
        next_end = next_start + dt.timedelta(days=3)  # Thu

    # Remaining dates in current period (today through curr_end inclusive)
    curr_remaining_start = max(today, curr_start)

    # Next full Mon-Sun week (starts on upcoming Monday; if today is Monday, today..Sun)
    days_to_mon = (7 - wd) % 7
    next_week_start = today + dt.timedelta(days=days_to_mon)
    next_week_end = next_week_start + dt.timedelta(days=6)

    def _fmt(start: dt.date, end: dt.date) -> str:
        return f"{start.strftime('%a %m/%d')} – {end.strftime('%a %m/%d')}"

    return {
        "as_of": today.isoformat(),
        "current": {
            "start": curr_remaining_start.isoformat(),
            "end": curr_end.isoformat(),
            "label": _fmt(curr_start, curr_end),
        },
        "next": {
            "start": next_start.isoformat(),
            "end": next_end.isoformat(),
            "label": _fmt(next_start, next_end),
        },
        "week": {
            "start": next_week_start.isoformat(),
            "end": next_week_end.isoformat(),
            "label": _fmt(next_week_start, next_week_end),
        },
    }


def _avg(values: list[float]) -> float:
    return round(sum(values) / len(values), 3) if values else 0.0


def summarize_player(
    player_id: str,
    meta: dict[str, Any],
    games: list[dict[str, Any]],
    weights: dict[str, float],
    today: dt.date,
    team_schedule: dict[str, list[str]],
    windows: dict[str, Any],
    injury: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute season, L14d, L7d, L3g averages, trends, and period projections."""
    # Sort games newest-first
    played = [g for g in games if float(g.get("min", 0)) > 0]
    played.sort(key=lambda g: g["date"], reverse=True)

    scored_logs: list[dict[str, Any]] = []
    for g in played:
        fp = compute_fpts(g, weights)
        scored_logs.append({**g, "fp": round(fp, 2)})

    cutoff_7d = (today - dt.timedelta(days=7)).isoformat()
    cutoff_14d = (today - dt.timedelta(days=14)).isoformat()

    g_season = scored_logs
    g_14d = [g for g in scored_logs if g["date"] >= cutoff_14d]
    g_7d = [g for g in scored_logs if g["date"] >= cutoff_7d]
    g_3g = scored_logs[:3]

    season_fp = _avg([g["fp"] for g in g_season])
    l14_fp = _avg([g["fp"] for g in g_14d])
    l7_fp = _avg([g["fp"] for g in g_7d])
    l3_fp = _avg([g["fp"] for g in g_3g])

    season_min = _avg([float(g.get("min", 0)) for g in g_season])
    l7_min = _avg([float(g.get("min", 0)) for g in g_7d])
    l14_min = _avg([float(g.get("min", 0)) for g in g_14d])

    # Use L7d if player has >= 2 games in last 7d, else fall back to L14d or L3g for trend stability
    recent_fp = l7_fp if len(g_7d) >= 2 else (l14_fp if g_14d else l3_fp)
    recent_min = l7_min if len(g_7d) >= 2 else (l14_min if g_14d else season_min)

    trend_7d = round(l7_fp - season_fp, 2) if g_7d else 0.0
    trend_14d = round(l14_fp - season_fp, 2) if g_14d else 0.0
    min_delta = round(recent_min - season_min, 1) if (g_7d or g_14d) else 0.0

    # Upcoming games count, day labels, and B2B flags per window
    team = meta.get("team", "")
    dates = team_schedule.get(team, [])
    curr_dates = [d for d in dates if windows["current"]["start"] <= d <= windows["current"]["end"]]
    next_dates = [d for d in dates if windows["next"]["start"] <= d <= windows["next"]["end"]]
    week_dates = [d for d in dates if windows["week"]["start"] <= d <= windows["week"]["end"]]

    curr_g = len(curr_dates)
    next_g = len(next_dates)
    week_g = len(week_dates)

    # Projection formula: ((season + recent) / 2) * games
    blended = (season_fp + recent_fp) / 2.0 if (season_fp or recent_fp) else 0.0
    proj_curr = round(blended * curr_g, 2)
    proj_next = round(blended * next_g, 2)

    # Hot score prioritizes strong recent FP/G + upward trend + real playing time
    sample_factor = min(1.0, len(g_7d) / 2.0) if g_7d else (0.5 if g_14d else 0.0)
    min_bonus = max(-0.25, min(0.4, min_delta * 0.04))
    hot_score = round((recent_fp * 0.65 + season_fp * 0.25 + max(0.0, trend_7d) * 0.35 + min_bonus) * (0.5 + 0.5 * sample_factor), 3)

    # Compact stat averages for last 7d (or 14d if <2 games in 7d)
    stat_slice = g_7d if g_7d else g_14d
    recent_box = {
        "pts": round(_avg([float(g.get("pts", 0)) for g in stat_slice]), 1),
        "reb": round(_avg([float(g.get("reb", 0)) for g in stat_slice]), 1),
        "ast": round(_avg([float(g.get("ast", 0)) for g in stat_slice]), 1),
        "stl": round(_avg([float(g.get("stl", 0)) for g in stat_slice]), 1),
        "blk": round(_avg([float(g.get("blk", 0)) for g in stat_slice]), 1),
        "tpm": round(_avg([float(g.get("tpm", 0)) for g in stat_slice]), 1),
        "to": round(_avg([float(g.get("to", 0)) for g in stat_slice]), 1),
    }

    last5 = [
        {
            "d": g["date"][5:],  # MM-DD
            "opp": g.get("opp", ""),
            "min": int(round(float(g.get("min", 0)))),
            "pts": int(g.get("pts", 0)),
            "reb": int(g.get("reb", 0)),
            "ast": int(g.get("ast", 0)),
            "stl": int(g.get("stl", 0)),
            "blk": int(g.get("blk", 0)),
            "to": int(g.get("to", 0)),
            "fg": f"{int(g.get('fgm', 0))}-{int(g.get('fga', 0))}",
            "tp": int(g.get("tpm", 0)),
            "ft": f"{int(g.get('ftm', 0))}-{int(g.get('fta', 0))}",
            "fp": g["fp"],
        }
        for g in scored_logs[:5]
    ]

    pos_raw = meta.get("pos", "")
    positions = _map_fantasy_positions(pos_raw)

    return {
        "id": player_id,
        "name": meta.get("name", "Unknown"),
        "norm": normalize_name(meta.get("name", "")),
        "team": team,
        "pos": positions,
        "posRaw": pos_raw,
        "gp": len(g_season),
        "gp7": len(g_7d),
        "gp14": len(g_14d),
        "sFp": round(season_fp, 2),
        "fp14": round(l14_fp, 2),
        "fp7": round(l7_fp, 2),
        "fp3": round(l3_fp, 2),
        "blend": round(blended, 3),
        "tr7": trend_7d,
        "tr14": trend_14d,
        "sMin": round(season_min, 1),
        "min7": round(recent_min, 1),
        "minD": min_delta,
        "hot": hot_score,
        "gCurr": curr_g,
        "gNext": next_g,
        "gWeek": week_g,
        "dCurr": _day_labels(curr_dates),
        "dNext": _day_labels(next_dates),
        "b2bCurr": _has_b2b(curr_dates),
        "b2bNext": _has_b2b(next_dates),
        "pCurr": proj_curr,
        "pNext": proj_next,
        "box": recent_box,
        "inj": injury,
        "logs": last5,
        "owner": None,
        "fxSlot": None,
        "salary": None,
        "contract": None,
        "tags": [],
    }


def _day_labels(iso_dates: list[str]) -> list[str]:
    """Convert sorted ISO dates into compact weekday labels (e.g., ['Fri', 'Sun'])."""
    return [dt.date.fromisoformat(d).strftime("%a") for d in iso_dates]


def _has_b2b(iso_dates: list[str]) -> bool:
    """Return True if any two dates in sorted iso_dates are consecutive calendar days."""
    if len(iso_dates) < 2:
        return False
    parsed = [dt.date.fromisoformat(d) for d in sorted(iso_dates)]
    return any((parsed[i + 1] - parsed[i]).days == 1 for i in range(len(parsed) - 1))


def _map_fantasy_positions(pos_raw: str) -> list[str]:
    """Map NBA positions (PG, SG, SF, PF, C, G, F) to fantasy slots (G, F, C)."""
    if not pos_raw:
        return ["G"]
    tokens = re.split(r"[/,\-\s]+", pos_raw.upper())
    mapped: list[str] = []
    for tok in tokens:
        if tok in ("PG", "SG", "G"):
            if "G" not in mapped:
                mapped.append("G")
        elif tok in ("SF", "PF", "F"):
            if "F" not in mapped:
                mapped.append("F")
        elif tok == "C":
            if "C" not in mapped:
                mapped.append("C")
    return mapped or ["F"]
