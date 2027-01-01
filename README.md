# projector-dashboard

A full-screen page for a projector or wall display: the next trains of one Austrian station, with delays and
cancellations in large type, and a three-day weather forecast below. The page is in German.
An HTTP API lets Home Assistant switch the display on and off or show another page.

Python standard library only, no build step.

| File | Purpose |
| :--- | :--- |
| `server.py` | Serves the page and the API |
| `trains.py`, `weather.py`, `feeds.py` | Download and condense the data; the last good answer is kept during an outage |
| `index.html`, `icons/` | The page |
| `xinitrc` | X session that shows the page in Chromium (kiosk mode) |

## Configuration

Environment variables of `server.py`:

| Variable | Default | Meaning |
| :--- | :--- | :--- |
| `DASHBOARD_API_TOKEN` | none, **required** | Token for the API |
| `LISTEN_HOST`, `LISTEN_PORT` | `127.0.0.1`, `8090` | Address of the server |
| `DASHBOARD_TITLE` | `Abfahrten & Wetter` | Title of the page |
| `OEBB_STATION_ID` | `1290401` (Wien Hbf) | Station: the `evaId` in the address of an ÖBB live departure board |
| `OEBB_TOWARDS` | – | Name of a station, e.g. `Mödling`: only show trains that stop there later |
| `TRAIN_COUNT` | `2` | Number of trains |
| `WEATHER_LAT`, `WEATHER_LON`, `WEATHER_ALTITUDE` | Vienna | Place of the forecast, altitude in metres (optional) |
| `TIMEZONE` | `Europe/Vienna` | |
| `MET_CONTACT` | – | E-mail address or website, sent to MET Norway with each request; they ask for a way to contact the operator |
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

Every request except `GET /api/board` (the data on the page) needs `Authorization: Bearer <token>` or `X-API-Token: <token>`.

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

## Data and licences

- Weather: [MET Norway](https://api.met.no/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), condensed to three days.
- Weather icons in `icons/`: [metno/weathericons](https://github.com/metno/weathericons), MIT, see `icons/LICENSE`.
- Trains: ÖBB live departure board. This is not an official interface and may change.
- Everything else: Apache-2.0, see `LICENSE`.
