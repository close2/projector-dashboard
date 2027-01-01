"""Next trains of one station from the ÖBB live departure board."""

import html
import json
import re
from urllib.parse import urlencode


def url(station_id, towards=""):
    """towards: name of a station; only trains that stop there later are listed."""
    return "https://fahrplan.oebb.at/bin/stboard.exe/dn?" + urlencode(
        {
            "dirInput": towards,
            "L": "vs_scotty.vs_liveticker",
            "evaId": station_id,
            "boardType": "dep",
            "productsFilter": "1011110000000",  # trains only: no bus, tram or underground
            "tickerID": "dep",
            "start": "yes",
            "eqstops": "true",
            "showJourneys": 12,
            "maxJourneys": 12,  # without it, only trains of the next hour
            "additionalTime": 0,
            "outputMode": "tickerDataOnly",
        },
        encoding="latin-1",
    )


def parse(body):
    """{'station': name, 'trains': [{time, date, line, to, track, state, minutes, new_time}]}

    state: "planned" (no delay reported), "late" or "cancelled".
    """
    board = json.loads(body.decode("latin-1").split("=", 1)[1])
    trains = []
    for j in board.get("journey", []):
        live = j.get("rt") or {}
        minutes = int(live["dlm"]) if str(live.get("dlm") or "").isdigit() else 0
        if "ausfall" in (live.get("status") or "").lower():
            state = "cancelled"
        elif minutes > 0:
            state = "late"
        else:
            state = "planned"
        trains.append(
            {
                "time": j["ti"],
                "date": j["da"],
                "line": j["pr"],
                "to": html.unescape(j["st"]),
                "track": j.get("tr", ""),
                "state": state,
                "minutes": minutes,
                "new_time": live.get("dlt") or j["ti"],
            }
        )
    name = re.sub(r"\s+(Bahnhst|Bahnhof|\(U\))$", "", html.unescape(board.get("stationName", "")))
    return {"station": name, "trains": trains}
