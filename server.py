#!/usr/bin/env python3
"""Projector/kiosk dashboard with an HTTP API for Home Assistant. Configuration: environment variables, see README.md."""

import hmac
import html
import json
import os
import pathlib
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

APP_DIR = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))  # "python3 -I" leaves it out

import trains  # noqa: E402
import weather  # noqa: E402
from feeds import Feed  # noqa: E402

LISTEN_HOST = os.environ.get("LISTEN_HOST", "127.0.0.1").strip()
LISTEN_PORT = int(os.environ.get("LISTEN_PORT", "8090"))
API_TOKEN = os.environ.get("DASHBOARD_API_TOKEN", "").strip()
TITLE = os.environ.get("DASHBOARD_TITLE", "Abfahrten & Wetter")
TIMEZONE = ZoneInfo(os.environ.get("TIMEZONE", "Europe/Vienna"))
USER_AGENT = "projector-dashboard/1.0"
MET_CONTACT = os.environ.get("MET_CONTACT", "")  # sent to MET Norway only
TRAIN_COUNT = int(os.environ.get("TRAIN_COUNT", "2"))
# Defaults: Wien Hbf and Vienna
TRAINS = Feed(
    "trains",
    trains.url(os.environ.get("OEBB_STATION_ID", "1290401"), os.environ.get("OEBB_TOWARDS", "")),
    trains.parse,
    interval=60,
    user_agent=USER_AGENT,
)
WEATHER = Feed(
    "weather",
    weather.url(
        float(os.environ.get("WEATHER_LAT", "48.21")),
        float(os.environ.get("WEATHER_LON", "16.37")),
        int(os.environ["WEATHER_ALTITUDE"]) if os.environ.get("WEATHER_ALTITUDE") else None,
    ),
    weather.parse,
    interval=1800,
    user_agent=f"{USER_AGENT} {MET_CONTACT}".strip(),
    jitter=300,
)
TRAINS_STALE = 300  # seconds without news from ÖBB before the page warns
WEATHER_STALE = 3 * 3600
SCREEN_ROTATE = os.environ.get("SCREEN_ROTATE", "normal").strip()
if SCREEN_ROTATE not in ("normal", "left", "right", "inverted"):
    raise RuntimeError("SCREEN_ROTATE must be normal, left, right or inverted")

ALLOWED_ORIGINS = {
    f"http://{LISTEN_HOST}:{LISTEN_PORT}",
    f"http://127.0.0.1:{LISTEN_PORT}",
    f"http://localhost:{LISTEN_PORT}",
}

STATE = {
    "mode": "dashboard",
    "custom_url": "",
    "last_action": int(time.time()),
}


PAGE = (APP_DIR / "index.html").read_text(encoding="utf-8").replace("__TITLE__", html.escape(TITLE)).encode("utf-8")
ICONS = {f"/icons/{p.name}": p for p in (APP_DIR / "icons").glob("*.svg")}


def board_data() -> dict:
    now = time.time()
    today = datetime.now(TIMEZONE).strftime("%d.%m.%Y")
    result: dict = {"trains": None, "weather": None}
    if TRAINS.data is not None:
        result["trains"] = {
            "station": TRAINS.data["station"],
            "next": [{**t, "today": t["date"] == today} for t in TRAINS.data["trains"][:TRAIN_COUNT]],
            "stale_since": clock(TRAINS.updated) if now - TRAINS.updated > TRAINS_STALE else None,
        }
    if WEATHER.data is not None:
        result["weather"] = weather.summarize(WEATHER.data, datetime.now(timezone.utc), TIMEZONE)
        if result["weather"]:
            old = now - WEATHER.updated > WEATHER_STALE
            result["weather"]["stale_since"] = clock(WEATHER.updated) if old else None
    return result


def clock(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, TIMEZONE).strftime("%H:%M")


def run_x11(args: list[str]) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DISPLAY"] = ":0"
    # No Xauthority: the kiosk session grants this service's user access (xhost +si:localuser in xinitrc).
    return subprocess.run(args, check=False, env=env, capture_output=True, text=True)


def get_connected_outputs() -> tuple[list[str], bool]:
    res = run_x11(["xrandr", "--query"])
    outputs: list[str] = []
    active = False
    if res.returncode == 0:
        for line in res.stdout.splitlines():
            if " connected" in line:
                out_name = line.split()[0]
                outputs.append(out_name)
                if "+" in line.split("connected", 1)[1]:
                    active = True
    return outputs, active


def get_dpms_state() -> str:
    res = run_x11(["xset", "q"])
    if res.returncode == 0:
        for line in res.stdout.splitlines():
            if "Monitor is " in line:
                return line.strip().split("Monitor is ")[-1].lower()
    return "unknown"


def set_projector_power(turn_on: bool) -> None:
    outputs, _ = get_connected_outputs()
    if not outputs:
        outputs = ["HDMI-2", "HDMI-A-2", "HDMI-1"]
    if turn_on:
        for out in outputs:
            r = run_x11(
                ["xrandr", "--output", out, "--mode", "1920x1080", "--rate", "60", "--rotate", SCREEN_ROTATE]
            )
            if r.returncode != 0:
                run_x11(["xrandr", "--output", out, "--auto", "--rotate", SCREEN_ROTATE])
        run_x11(["xset", "dpms", "force", "on"])
        run_x11(["xset", "s", "off", "-dpms"])
    else:
        run_x11(["xset", "dpms", "force", "off"])
        for out in outputs:
            run_x11(["xrandr", "--output", out, "--off"])
    STATE["last_action"] = int(time.time())


def get_power_status() -> dict:
    outputs, active = get_connected_outputs()
    dpms = get_dpms_state()
    is_on = active and dpms not in ("off", "standby", "suspend")
    return {
        "power": "on" if is_on else "off",
        "is_on": is_on,
        "dpms": dpms,
        "outputs": outputs,
        "mode": STATE["mode"],
        "custom_url": STATE["custom_url"],
    }


class FreebindHTTPServer(HTTPServer):
    allow_reuse_address = True

    def server_bind(self) -> None:
        # IP_FREEBIND (15 on Linux) allows binding the LAN IP even before DHCP finishes at boot.
        self.socket.setsockopt(socket.SOL_IP, 15, 1)
        super().server_bind()


class Handler(BaseHTTPRequestHandler):
    def _send(self, body: bytes, content_type: str, cache: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, payload: dict, status: int = 200) -> None:
        self._send(json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8", "no-store", status)

    def _extract_token(self) -> str:
        auth = self.headers.get("Authorization", "").strip()
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return self.headers.get("X-API-Token", "").strip()

    def _require_auth(self) -> bool:
        origin = self.headers.get("Origin", "").strip()
        if origin and origin not in ALLOWED_ORIGINS:
            self._send_json({"error": "forbidden origin"}, 403)
            return False
        supplied = self._extract_token()
        if not API_TOKEN or not supplied or not hmac.compare_digest(supplied, API_TOKEN):
            self._send_json({"error": "unauthorized"}, 401)
            return False
        return True

    def _is_local_kiosk(self) -> bool:
        return self.client_address[0] in ("127.0.0.1", "::1", LISTEN_HOST)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(PAGE, "text/html; charset=utf-8", "no-cache")
        elif path in ICONS:
            self._send(ICONS[path].read_bytes(), "image/svg+xml", "max-age=86400")
        elif path == "/api/board":
            self._send_json(board_data())
        elif path == "/api/kiosk-state":
            if not self._is_local_kiosk():
                self._send_json({"error": "forbidden"}, 403)
                return
            self._send_json({"mode": STATE["mode"], "custom_url": STATE["custom_url"]})
        elif path == "/api/status":
            if not self._require_auth():
                return
            self._send_json(get_power_status())
        elif path in ("/api/power", "/api/power/on", "/api/power/off", "/api/url"):
            self._send_json({"error": "method not allowed; use POST"}, 405)
        else:
            self._send_json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if not self._require_auth():
            return

        length = int(self.headers.get("Content-Length", "0"))
        if length < 0 or length > 16384:
            self._send_json({"error": "payload too large"}, 413)
            return

        raw = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        try:
            data = json.loads(raw) if raw.strip() else {}
        except Exception:
            self._send_json({"error": "invalid json"}, 400)
            return
        if not isinstance(data, dict):
            self._send_json({"error": "json object required"}, 400)
            return

        if path == "/api/power/on":
            set_projector_power(True)
            self._send_json(get_power_status())
        elif path == "/api/power/off":
            set_projector_power(False)
            self._send_json(get_power_status())
        elif path == "/api/power":
            state = str(data.get("state", "on")).lower()
            set_projector_power(state in ("on", "true", "1"))
            self._send_json(get_power_status())
        elif path == "/api/url":
            url = str(data.get("url", "")).strip()
            if url and url != "dashboard":
                parsed = urlparse(url)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    self._send_json({"error": "url must use http:// or https://"}, 400)
                    return
                STATE["mode"] = "custom"
                STATE["custom_url"] = url
            else:
                STATE["mode"] = "dashboard"
                STATE["custom_url"] = ""
            self._send_json(get_power_status())
        else:
            self._send_json({"error": "not found"}, 404)

    def log_message(self, fmt: str, *args) -> None:
        return


if __name__ == "__main__":
    if not API_TOKEN:
        raise RuntimeError("DASHBOARD_API_TOKEN environment variable must be non-empty")
    TRAINS.start()
    WEATHER.start()
    server = FreebindHTTPServer((LISTEN_HOST, LISTEN_PORT), Handler)
    server.serve_forever()
