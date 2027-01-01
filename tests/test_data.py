import pathlib
import sys
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from unittest import mock
from zoneinfo import ZoneInfo

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import feeds  # noqa: E402
import trains  # noqa: E402
import weather  # noqa: E402

VIENNA = ZoneInfo("Europe/Vienna")
BOARD = """journeysObj = {
"stationName":"M&#246;dling Bahnhst",
"journey":[
{"id":"1","ti":"20:01","da":"01.01.2027","pr":"S 2","st":"Wien Floridsdorf","tr":"1","rt":{"status":null,"dlm":"15","dlt":"20:16","dld":"01.01.2027"}}
,{"id":"2","ti":"20:29","da":"01.01.2027","pr":"S 2","st":"M&#252;nchen Hbf","tr":"2","rt":{"status":"Ausfall","dlm":"","dlt":"","dld":""}}
,{"id":"3","ti":"20:31","da":"01.01.2027","pr":"S 2","st":"Wien Floridsdorf","tr":"1","rt":false}
],
"maxJ":3
}
"""


def entry(begin, temp=5.0, rain=0.0, symbol="cloudy", hours=1):
    block = {"summary": {"symbol_code": symbol}, "details": {"precipitation_amount": rain}}
    return {
        "time": begin.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data": {
            "instant": {"details": {"air_temperature": temp, "wind_speed": 2.0}},
            f"next_{hours}_hours": block,
        },
    }


class TrainsTest(unittest.TestCase):
    def test_direction(self):
        self.assertIn("dirInput=M%F6dling&", trains.url("1", "Mödling"))

    def test_states(self):
        board = trains.parse(BOARD.encode("latin-1"))
        self.assertEqual(board["station"], "Mödling")
        late, cancelled, planned = board["trains"]
        self.assertEqual((late["state"], late["minutes"], late["new_time"]), ("late", 15, "20:16"))
        self.assertEqual((cancelled["state"], cancelled["to"]), ("cancelled", "München Hbf"))
        self.assertEqual((planned["state"], planned["new_time"]), ("planned", "20:31"))


class WeatherTest(unittest.TestCase):
    start = datetime(2027, 1, 1, 9, tzinfo=VIENNA)

    def summary(self, rain_at=(), symbol="rain", temp=5.0):
        series = []
        for i in range(63):
            wet = i in rain_at
            series.append(entry(self.start + timedelta(hours=i), temp, 0.5 if wet else 0, symbol if wet else "cloudy"))
        return weather.summarize(series, self.start + timedelta(minutes=20), VIENNA)

    def test_real_forecast(self):
        series = weather.parse((HERE / "met.json").read_bytes())
        result = weather.summarize(series, datetime(2027, 1, 1, 18, 20, tzinfo=timezone.utc), VIENNA)
        self.assertEqual([d["name"] for d in result["days"]], ["Heute Abend", "Samstag", "Sonntag"])
        self.assertEqual(result["days"][1]["rain"], "Regen 2–5 h")
        self.assertEqual(result["now"]["outlook"], "Regen ab 02:00")

    def test_six_hour_periods_fill_the_last_day(self):
        series = weather.parse((HERE / "met.json").read_bytes())
        result = weather.summarize(series, datetime(2027, 1, 3, 5, 20, tzinfo=timezone.utc), VIENNA)
        self.assertEqual(len(result["days"]), 3)
        at = [(p["at"], p["hours"]) for p in result["points"]]
        self.assertEqual(at[-1][1], 6)
        for (a, hours), (b, _) in zip(at, at[1:]):
            self.assertEqual(a + hours, b)

    def test_outlook(self):
        self.assertEqual(self.summary()["now"]["outlook"], "Bleibt trocken")
        self.assertEqual(self.summary(range(0, 3))["now"]["outlook"], "Regen bis 12:00")
        self.assertEqual(self.summary(range(0, 20))["now"]["outlook"], "Anhaltender Regen")
        self.assertEqual(self.summary(range(2, 5), "lightsnow")["now"]["outlook"], "Schnee ab 11:00")

    def test_rain_text(self):
        self.assertEqual(self.summary((1, 2, 5))["days"][0]["rain"], "Regen 10–15 h")
        self.assertEqual(self.summary((1, 8))["days"][0]["rain"], "Regen zeitweise")
        self.assertEqual(self.summary(range(10, 15))["days"][0]["rain"], "Regen 19–24 h")

    def test_no_minus_zero(self):
        self.assertEqual(str(self.summary(temp=-0.3)["now"]["temp"]), "0")

    def test_outdated_forecast(self):
        self.assertIsNone(weather.summarize([entry(self.start)], self.start + timedelta(days=2), VIENNA))


class FeedTest(unittest.TestCase):
    def test_failure_keeps_the_last_answer(self):
        feed = feeds.Feed("test", "https://example.org/", lambda b: b, 60, "test")
        feed.data, feed.updated = b"old", 1.0
        refused = urllib.error.HTTPError(feed.url, 429, "slow down", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=refused), mock.patch("sys.stderr"):
            self.assertEqual(feed.poll(), 3600)
        self.assertEqual((feed.data, feed.updated), (b"old", 1.0))


if __name__ == "__main__":
    unittest.main()
