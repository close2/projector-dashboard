"""Three-day forecast from MET Norway (Locationforecast 2.0), reduced to what the page shows."""

import json
import math
from collections import Counter
from datetime import datetime, timedelta

WEEKDAYS = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
WET = 0.1  # mm per hour; less is shown as dry


def url(lat, lon, altitude=None):
    # MET Norway refuses more than 4 decimals
    result = f"https://api.met.no/weatherapi/locationforecast/2.0/complete?lat={lat:.4f}&lon={lon:.4f}"
    return result if altitude is None else f"{result}&altitude={altitude}"


def parse(body):
    series = json.loads(body)["properties"]["timeseries"]
    if not series:
        raise ValueError("empty forecast")
    return series


def whole(value):
    return math.floor(value + 0.5)  # an int, so never "-0"


def periods(series, start, end, tz):
    """Hourly periods, and 6-hour periods where the forecast has nothing finer."""
    result, covered = [], start
    for entry in series:
        begin = datetime.fromisoformat(entry["time"].replace("Z", "+00:00")).astimezone(tz)
        data = entry["data"]
        hours = 1 if "next_1_hours" in data else 6 if "next_6_hours" in data else 0
        if not hours or begin >= end or begin + timedelta(hours=hours) <= start or (result and begin < covered):
            continue
        block, now = data[f"next_{hours}_hours"], data["instant"]["details"]
        temp = now["air_temperature"]
        details = block["details"]
        result.append(
            {
                "begin": begin,
                "hours": hours,
                "temp": temp,
                "high": max(temp, details.get("air_temperature_max", temp)) if hours == 6 else temp,
                "low": min(temp, details.get("air_temperature_min", temp)) if hours == 6 else temp,
                "rain": details.get("precipitation_amount", 0.0),
                "symbol": block["summary"]["symbol_code"],
                "wind": now["wind_speed"] * 3.6,
                "feels": now.get("apparent_air_temperature"),
            }
        )
        covered = begin + timedelta(hours=hours)
    return result


def is_wet(p):
    return p["rain"] / p["hours"] >= WET


def kind(wet):
    """Name of the precipitation that falls in most of the given periods."""
    def name(symbol):
        return "Schneeregen" if "sleet" in symbol else "Schnee" if "snow" in symbol else "Regen"

    return Counter(name(p["symbol"]) for p in wet).most_common(1)[0][0]


def end_of(p):
    return p["begin"] + timedelta(hours=p["hours"])


def spells(points):
    """Wet spells as lists of periods; up to two dry hours in between do not split one."""
    result = []
    for p in filter(is_wet, points):
        if result and p["begin"] - end_of(result[-1][-1]) <= timedelta(hours=2):
            result[-1].append(p)
        else:
            result.append([p])
    return result


def day_rain(points):
    found = spells(points)
    if not found:
        return None
    what = kind([p for s in found for p in s])
    if len(found) > 1:
        return f"{what} zeitweise"
    begin, end = found[0][0]["begin"], end_of(found[0][-1])
    if end - begin >= timedelta(hours=18):
        return f"{what} ganztags"
    return f"{what} {begin.hour}–{end.hour or 24} h"


def day_symbol(points):
    wet = [p for p in points if is_wet(p)]
    if sum(p["hours"] for p in wet) >= 3 or sum(p["rain"] for p in wet) >= 1:
        chosen = wet
    else:
        chosen = [p for p in points if 7 <= p["begin"].hour < 19] or points
    return Counter(p["symbol"] for p in chosen).most_common(1)[0][0]


def outlook(points):
    """One line about the next twelve hours."""
    soon = [p for p in points if p["begin"] < points[0]["begin"] + timedelta(hours=12)]
    found = spells(soon)
    if not found:
        return "Bleibt trocken"
    what, first = kind(found[0]), found[0]
    if first[0] is not soon[0]:
        return f"{what} ab {first[0]['begin']:%H:%M}"
    if first[-1] is soon[-1]:
        return f"Anhaltender {what}"
    return f"{what} bis {end_of(first[-1]):%H:%M}"


def summarize(series, now, tz):
    """What the page shows at the time `now`, or None if the forecast does not reach that far."""
    now = now.astimezone(tz)
    hour = now.replace(minute=0, second=0, microsecond=0)
    midnight = hour.replace(hour=0)
    points = periods(series, hour, midnight + timedelta(days=3), tz)
    if not points or points[0]["begin"] > now + timedelta(hours=1):
        return None
    days = []
    for offset in range(3):
        date = (midnight + timedelta(days=offset)).date()
        own = [p for p in points if p["begin"].date() == date]
        if not own:
            continue
        name = WEEKDAYS[date.weekday()] if offset else "Heute" if now.hour < 18 else "Heute Abend"
        days.append(
            {
                "name": name,
                "symbol": day_symbol(own),
                "high": whole(max(p["high"] for p in own)),
                "low": whole(min(p["low"] for p in own)),
                "rain": day_rain(own),
            }
        )
    first = points[0]
    return {
        "now": {
            "temp": whole(first["temp"]),
            "feels": None if first["feels"] is None else whole(first["feels"]),
            "wind": whole(first["wind"]),
            "symbol": first["symbol"],
            "outlook": outlook(points),
        },
        "days": days,
        "points": [
            {
                "at": (p["begin"] - points[0]["begin"]).total_seconds() / 3600,
                "hours": p["hours"],
                "hour": p["begin"].hour,
                "weekday": WEEKDAYS[p["begin"].weekday()],
                "day": (p["begin"].date() - midnight.date()).days,
                "temp": p["temp"],
                "rain": round(p["rain"], 1),
            }
            for p in points
        ],
    }
