# projector-dashboard

A full-screen page for a projector or wall display: live ÖBB departures on top, the Yr.no weather forecast below.
An HTTP API lets Home Assistant switch the display on and off or show another page.

Python standard library only, no build step.

| File | Purpose |
| :--- | :--- |
| `server.py` | Serves the page and the API |
| `index.html` | The page |
| `xinitrc` | X session that shows the page in Chromium (kiosk mode) |

## Configuration

Environment variables of `server.py`:

| Variable | Default | Meaning |
| :--- | :--- | :--- |
| `DASHBOARD_API_TOKEN` | none, **required** | Token for the API |
| `LISTEN_HOST`, `LISTEN_PORT` | `127.0.0.1`, `8090` | Address of the server |
| `DASHBOARD_TITLE` | `Abfahrten & Wetter` | Heading |
| `OEBB_URL` | Wien Hbf | ÖBB live departure board; `evaId` is the station |
| `YRNO_SVG_URL` | Vienna | Yr.no meteogram; the location ID is in the address of its yr.no page |
| `SCREEN_ROTATE` | `normal` | `normal`, `left`, `right` or `inverted` |

Environment variables of `xinitrc`: `DASHBOARD_HOST`, `DASHBOARD_PORT`, `SCREEN_ROTATE` (same values as above) and
`DASHBOARD_API_USER` (default `projector-dashboard`), the system user running `server.py`, which gets access to the display.

## Run

Try the page in a browser at <http://127.0.0.1:8090/>:

```bash
DASHBOARD_API_TOKEN=test python3 server.py
```

On the display, with `xinit`, `openbox`, `unclutter`, `x11-xserver-utils` and `chromium` installed:

```bash
xinit ./xinitrc -- :0 vt7 -nolisten tcp -keeptty
```

Run the server and the X session as two different unprivileged users, so that the browser cannot read the API token.

## API

Every request needs `Authorization: Bearer <token>` or `X-API-Token: <token>`.

| Request | Effect |
| :--- | :--- |
| `GET /api/status` | Power state, outputs and current page |
| `POST /api/power/on`, `POST /api/power/off` | Switch the display on or off |
| `POST /api/url` with `{"url": "https://…"}` | Show another page |
| `POST /api/url` with `{"url": "dashboard"}` | Back to the dashboard |

Home Assistant example:

```yaml
rest_command:
  projector_power_on:
    url: "http://dashboard.example:8090/api/power/on"
    method: POST
    headers:
      Authorization: !secret projector_dashboard_bearer
```

## Tests

```bash
python3 -m unittest discover tests
```
