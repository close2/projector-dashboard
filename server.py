#!/usr/bin/env python3
"""Projector/kiosk dashboard with an HTTP API for Home Assistant. Configuration: environment variables, see README.md."""

import hmac
import html
import json
import os
import pathlib
import socket
import subprocess
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse

APP_DIR = pathlib.Path(__file__).resolve().parent
LISTEN_HOST = os.environ.get("LISTEN_HOST", "127.0.0.1").strip()
LISTEN_PORT = int(os.environ.get("LISTEN_PORT", "8090"))
API_TOKEN = os.environ.get("DASHBOARD_API_TOKEN", "").strip()
TITLE = os.environ.get("DASHBOARD_TITLE", "Abfahrten & Wetter")
# Defaults: Wien Hbf and Vienna
OEBB_URL = os.environ.get(
    "OEBB_URL",
    "https://fahrplan.oebb.at/bin/stboard.exe/dn?L=vs_scotty.vs_liveticker"
    "&evaId=1290401&boardType=dep&productsFilter=1011111111011&dirInput="
    "&tickerID=dep&start=yes&eqstops=true&showJourneys=12&additionalTime=0",
)
YRNO_SVG_URL = os.environ.get(
    "YRNO_SVG_URL",
    "https://www.yr.no/en/content/2-2761369/meteogram.svg",
)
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


def js_string(value: str) -> str:
    # "<" would allow a value to close the script element
    return json.dumps(value).replace("<", "\\u003c")


def load_dashboard_html() -> bytes:
    page = (APP_DIR / "index.html").read_text(encoding="utf-8")
    for name, value in (("TITLE", TITLE), ("OEBB_URL", OEBB_URL), ("YRNO_SVG_URL", YRNO_SVG_URL)):
        page = page.replace(f"__{name}_JS__", js_string(value)).replace(f"__{name}__", html.escape(value))
    return page.encode("utf-8")


DASHBOARD_BYTES = load_dashboard_html()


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
    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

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
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(DASHBOARD_BYTES)))
            self.end_headers()
            self.wfile.write(DASHBOARD_BYTES)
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
    server = FreebindHTTPServer((LISTEN_HOST, LISTEN_PORT), Handler)
    server.serve_forever()
