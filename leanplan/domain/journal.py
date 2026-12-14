"""Pure chronological projections and current-period aggregates."""

from __future__ import annotations

from collections import deque
from datetime import date, timedelta
from statistics import mean

from .energy import calculate_day
from .numbers import rounded, rounded_difference


def build_state(
    entries: list[dict],
    settings: dict,
    today: date | None = None,
    *,
    baseline=None,
    estimate_today=True,
) -> dict:
    today = today or date.today()
    settings = dict(settings)
    ordered = sorted(
        (row for row in entries if row["date"] <= today.isoformat()), key=lambda row: row["date"]
    )
    baseline = baseline or {}
    effective_weight = baseline.get("weight")
    effective_date = baseline.get("date")
    computed = []
    window = deque()
    for entry in ordered:
        if entry["weight"] is not None:
            effective_weight, effective_date = entry["weight"], entry["date"]
            window.append((entry["date"], entry["weight"]))
        cutoff = (date.fromisoformat(entry["date"]) - timedelta(days=6)).isoformat()
        while window and window[0][0] < cutoff:
            window.popleft()
        day = calculate_day(
            entry,
            settings,
            effective_weight,
            assume_empty_intake=estimate_today and entry["date"] == today.isoformat(),
        )
        day["weight_source_date"] = effective_date
        day["weight_average"] = rounded(mean(value for _, value in window)) if window else None
        day["weight_average_samples"] = len(window)
        computed.append(day)
    today_entry = next((row for row in computed if row["date"] == today.isoformat()), None)
    current = today_entry or calculate_day(
        {"date": today.isoformat()}, settings, effective_weight, assume_empty_intake=estimate_today
    )
    current["weight_source_date"] = effective_date
    weights = [row for row in computed if row["weight"] is not None]
    calories = [row["calories"] for row in computed if row["calories"] is not None]
    deficits = [
        row["deficit"] for row in computed if row["has_data"] and row["deficit"] is not None
    ]
    recent = [
        row["weight"]
        for row in weights
        if today - timedelta(days=6) <= date.fromisoformat(row["date"]) <= today
    ]
    previous = [
        row["weight"]
        for row in weights
        if today - timedelta(days=13)
        <= date.fromisoformat(row["date"])
        <= today - timedelta(days=7)
    ]
    recent_average = mean(recent) if recent else None
    previous_average = mean(previous) if previous else None
    start = baseline.get("weight", weights[0]["weight"] if weights else None)
    latest = weights[-1]["weight"] if weights else baseline.get("weight")
    goal = settings["goal_weight"]
    progress = None
    if goal is not None and start is not None:
        if goal == start:
            progress = 100 if latest == goal else 0
        else:
            progress = max(0, min(100, 100 * (latest - start) / (goal - start)))
    dates_with_data = {
        row["date"]
        for row in computed
        if row["weight"] is not None
        or any(row.get(key) is not None for key in ("protein", "fat", "carbs", "calorie_override"))
    }
    cursor = today if today.isoformat() in dates_with_data else today - timedelta(days=1)
    streak = 0
    while cursor.isoformat() in dates_with_data:
        streak += 1
        cursor -= timedelta(days=1)
    return {
        "today": today.isoformat(),
        "settings": settings,
        "entries": computed,
        "today_stats": current,
        "summary": {
            "entry_count": sum(row["has_data"] for row in computed),
            "weight_count": len(weights),
            "calorie_count": len(calories),
            "latest_weight": latest,
            "latest_weight_date": weights[-1]["date"] if weights else baseline.get("date"),
            "start_weight": start,
            "start_date": baseline.get("date", weights[0]["date"] if weights else None),
            "weight_change": rounded_difference(latest, start)
            if weights and (len(weights) >= 2 or baseline.get("weight") is not None)
            else None,
            "average_calories": rounded(mean(calories)) if calories else None,
            "total_deficit": rounded(sum(deficits)) if deficits else None,
            "deficit_days": len(deficits),
            "streak": streak,
            "recent_average": rounded(recent_average),
            "previous_average": rounded(previous_average),
            "recent_samples": len(recent),
            "previous_samples": len(previous),
            "trend_change": rounded_difference(recent_average, previous_average),
            "goal_progress": rounded(progress),
        },
    }
