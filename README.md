# SkyWatch

A touchscreen aircraft and ship tracker for a Raspberry Pi with a 7" 1024×600 HDMI display. It shows live planes overhead on a dark radar-style map, with routes, flight progress and ETAs, aircraft photos, military and emergency alerts, a follow list that tracks chosen planes anywhere in the world, a logbook of everything that's flown over, ships in Mobile Bay, NEXRAD radar and GOES satellite overlays, NWS warnings, ISS passes, and a live night-sky chart. Everything comes from free internet data, with no API keys and no SDR needed.

![Radar view](docs/radar.png)

![Weather tab](docs/weather.png)

| | |
|---|---|
| ![List view](docs/list.png) | ![Detail view](docs/detail.png) |
| ![Ships view](docs/ships.png) | ![Places screen](docs/places.png) |
| ![Logbook](docs/logbook.png) | ![Night sky](docs/sky.png) |
| ![Quiet-sky screen](docs/quiet.png) | ![Settings](docs/settings.png) |

## Features

The tabs, left to right: WX MAP, WEATHER, RADAR, LIST, SHIPS, FOLLOW, LOGBOOK, SKY. It opens on WX MAP.

- **WX MAP**: a full-screen, weather-only map with no aircraft. Its own center (drag it) and range (25 to 500 mi). Layer buttons in the bottom-right corner: Radar, Loop (animates radar and satellite), Sat, Wind (arrows colored by speed, gusts when notable), Temps, Fronts (cold, warm, stationary and occluded fronts with their triangles and half-circles, dashed troughs, and H/L pressure centers, from NOAA WPC's surface analysis, updated every 3 hours), and Warnings (NWS warning outlines). Wind and temps come from Open-Meteo (60 points, refreshed every 30 minutes to stay well inside its free limits), warning outlines from NWS via Iowa Environmental Mesonet; no keys needed. Conditions, rain chances and alerts are on the WEATHER tab.
- **WEATHER**: an always-on weather dashboard. Current conditions come from a Weather Underground personal station if you set one up, falling back to the nearest NWS station. It shows temperature and feels-like, humidity, dew point, wind and gusts, pressure with its 3-hour trend, rain today, UV and solar, a 24-hour temperature and rain-chance chart, the 7-day NWS forecast, and the clock, moon, sun, ISS, weather alerts and airport delays.
- **RADAR**: tapping the RADAR (or LIST) tab re-centers on home and keeps the range you last set. It's a dark map with range rings and a sweep (both can be turned off in Settings > DISPLAY). Drag the map with a finger to pan it. A Google-Maps-style chip in the top-right corner of the map flips between the dark street map and satellite imagery (Ships map too). The last few ships heard (ghosts included, greyed) show under the planes; tap one to open it on the Ships tab. Planes are colored by altitude, point along their heading and leave trails; helicopters (emitter category A7, or a known helicopter type code such as the Coast Guard's MH-65 and MH-60) get a side-view helicopter icon instead of an airplane, facing the way they're flying (east-ish or west-ish). The nearest planes are listed on the right.
- **LIST**: every plane in range, nearest first, with type, route, altitude, speed, distance and direction.
- **Plane detail** (tap any plane on the radar or list): callsign, airline, route (e.g. ATL → MOB), a **progress bar with miles to go and ETA**, any FAA delay or ground stop at either airport, altitude, speed, heading, climb rate, squawk, aircraft type, registration, owner and a photo when one exists. Tap the card to step to the next plane.
- **SHIPS**: AIS ship positions in Mobile Bay, with type, status, inbound or outbound in the ship channel, destination and size. Only ships heard in the last hour appear on the map. Drag the map to pan, or tap an empty spot to center there.
- **FOLLOW**: tap **☆ FOLLOW** on any plane's detail card, or add a tail number (or ICAO hex) on the FOLLOW tab. Followed aircraft are checked worldwide every 30 seconds and starred in gold everywhere. When one is airborne, SkyWatch **auto-tracks** it: the radar jumps to wherever it is and follows it, stepping the map along as it moves, with a gold banner and a **STOP** button. Tracking ends by itself when the plane lands. STOP pauses auto-tracking for every followed plane currently in the air, until each one lands. You can also TRACK one manually from the list or turn auto-track off.
- **LOGBOOK**: every plane that passes over home is logged to SQLite (`~/.local/share/skywatch/logbook.db`). It shows today's count, types and busiest hour, a 14-day chart, records (closest pass, farthest origin and destination), and your **aircraft types collected**, with a "New type spotted" pop-up the first time a type flies over. Logging pauses while you're tracking or centered somewhere else.
- **SKY**: a live chart of the sky over home, looking straight up with north at the top. Stars and constellations are at their real positions, plus the sun, the moon with its phase, bright satellites (sunlit ones in white) with the **ISS** in gold, and the planes overhead in red.
- **Quiet-sky screen** (optional, off by default; Settings > DISPLAY): when no planes are in range, the radar turns into a big clock with the NWS forecast, the moon phase, sunrise and sunset, the next ISS pass, weather alerts and FAA airport delays. It switches back as soon as a plane appears. Tap it for the radar. The WEATHER tab shows all of this anytime.
- **NWS warnings**: Warnings get a flashing red banner and Watches an orange one; tap for the full text. Advisories show on the quiet-sky screen. Optionally, severe warnings wake the screen from sleep.
- **ISS passes**: a countdown banner 10 minutes before a pass of 20° or higher (marked *visible* when it'll be sunlit in a dark sky). The ISS is drawn on the radar map when it's in view.
- **Range** − / + in the top bar: 10 to 285 mi for aircraft (285 mi is the feeds' 250 nm limit), 3 to 35 mi for ships.
- **Regional view** (past 100 mi): only airliners and other big jets show, as small arrows with no labels or trails; small planes are dropped. Emergency, military, followed and selected planes keep full icons and labels. The frame rate drops to 8 fps there so the Pi stays responsive, and the logbook only records planes within 100 mi.
- **Location** button: one-tap presets for home, local airports and bases, 24 major US airports and 18 world hubs, plus "tap the map to move".
- **Radar / Sat** checkboxes: NOAA NEXRAD precipitation and NASA GOES-East satellite (true color by day, infrared at night), overlaid on the maps.
- **Loop** checkbox: animates whatever overlay is on. Radar plays the last 45 minutes (10 frames, 5 minutes apart); satellite plays the last 10 GOES frames (10 minutes apart, about an hour behind real time). It pauses on the newest frame, with a time strip in the corner of the map. Aircraft replay along with it, drawn where they were at each frame's time (from history the Pi keeps in memory, so it fills in over the first 45 minutes after a restart).
- **Ghost ships** (not heard in the last hour) can be shown or hidden on the Ships map from Settings > DISPLAY.
- **Alerts:** emergency squawks (7500, 7600, 7700) get a red banner until you tap it. A new military aircraft gets an amber banner for 20 seconds and stays highlighted in the lists.
- **Route sanity check:** route databases match by flight number and are often stale. If the plane's position and heading don't fit the listed route, it shows "Route unverified" instead of a wrong route.
- **⚙ Settings**, in three pages:
  - **DISPLAY**: radar sweep, range rings, ships on the radar, the quiet-sky screen, the ISS banner, waking for severe warnings, auto-sleep, SLEEP NOW, and **sleep on a schedule** (e.g. 10 PM to 7 AM; a touch wakes it temporarily).
  - **FILTERS**: show or hide airliners, regional and business jets, light aircraft, helicopters and "other", by each plane's ADS-B category; hide planes with no known route; lowest and highest altitude. Emergencies, followed planes and the tracked plane always show.
  - **WIFI & POWER**: WiFi scan and connect with an on-screen keyboard, device info, and Restart app / Reboot / Shut down. Each of those three needs a second tap to confirm.
- **Sleep mode:** **SLEEP NOW** or **AUTO-SLEEP** after 5, 15, 30 or 60 minutes with no touch. The HDMI output turns off and all network activity pauses (aircraft, routes, ships, follow list, weather). Any touch wakes it and refreshes. The waking touch never presses a button. Follow-list auto-tracking is paused while asleep too.
- All settings are remembered across reboots (`~/.config/skywatch/settings.json`).

## Hardware

- Raspberry Pi 3 Model B (or newer)
- 7" HDMI display, 1024×600, with USB touch
- A micro-USB cable **that carries data**, from the display's touch port to the Pi. Charge-only cables are a classic gotcha.
- A real 2.5 A power supply

## Install

1. Flash **Raspberry Pi OS Lite (64-bit)** with Raspberry Pi Imager. In its settings, set the hostname (e.g. `skywatch`), user, WiFi and SSH.
2. Connect HDMI, and run the touch USB cable to the Pi.
3. On the Pi:
   ```
   sudo apt install -y git
   git clone https://github.com/jaedevsmith/skywatch.git
   cd skywatch
   printf 'HOME_LAT = 30.0000\nHOME_LON = -88.0000\n' > local_config.py   # your coordinates
   bash install.sh
   ```
   The install script:
   - adds the packages it needs
   - gives your user access to the screen and touchscreen
   - grants passwordless sudo for `nmcli` and `systemctl poweroff/reboot` only (for the System screen)
   - sets SkyWatch to start on boot (a systemd service on Lite; a desktop autostart entry on the Desktop image)

To update later: `git pull && sudo systemctl restart skywatch`.

## Docker (any server, view it in a browser)

SkyWatch also runs headless in a container and serves a web app made for phones, tablets and desktops:
WX MAP (radar loop, satellite, fronts, NWS warnings, wind and temperatures on a pinch-zoom map), WEATHER, RADAR
(planes with trails; tap one for its route, photo and details), LIST, and under MORE the ships, follow list,
logbook and sky. Every viewer gets their own map and settings. The Pi's own screen, streamed, is at `/classic`.

```
git clone https://github.com/jaedevsmith/skywatch.git
cd skywatch
cp .env.example .env        # set SKYWATCH_HOME_LAT / _LON, weather station, TZ, port
docker compose up -d --build
```
Then open `http://<server>:8095/`. To update: `git pull && docker compose up -d --build`.

- **Settings:** settings in `skywatch_app/config.py` can be set as `SKYWATCH_<NAME>` in `.env`, for example `SKYWATCH_RANGE_MI=40`. You can also mount a `local_config.py` (see the comment in `docker-compose.yml`).
- **Port:** `SKYWATCH_PORT` in `.env` (default 8095).
- **Data:** settings, the logbook and the map cache are kept in the `skywatch-data` volume.
- **Add to Home Screen** on a phone and it opens full screen like an app.
- **The classic stream** (`/classic`) is one shared screen: everyone viewing it sees and controls the same screen, like a remote desktop. Frames are only encoded while someone is watching, and only when the picture changes.
- **Map data** (tiles, radar, satellite, warnings, wind) loads in the browser straight from Esri, Iowa State/NOAA, NASA and Open-Meteo. Planes, routes, weather, ships, the logbook and the sky come from the container (`/api/...`).
- **Not in the container:** the WiFi, reboot and shutdown buttons on the System screen. They manage the Pi, not a container.
- **Other URLs:** `/snapshot.jpg` returns the current screen, and `/healthz` is the health check.
- **No Docker?** `python3 skywatch.py --web 8095` does the same thing directly.
- **On the Pi's own screen:** `docker compose --profile pi up -d --build` runs the framebuffer and touchscreen version in a container. Stop the systemd service first (`sudo systemctl disable --now skywatch`). If your `video`/`input` group IDs aren't 44/105, set `VIDEO_GID` and `INPUT_GID` in `.env` (`getent group video input`).
- **Remote viewing:** there's no login on the page. Keep the port on your LAN or reach it over Tailscale (`http://<server's tailscale name>:8095/`); don't forward it on the router.

## Settings

Defaults are at the top of `skywatch_app/config.py`. Put your own values in **`local_config.py`** (same folder, git-ignored). Any setting there overrides the default, and `git pull` won't touch it.

| Setting | Default | What it does |
|---|---|---|
| `HOME_LAT`, `HOME_LON`, `HOME_NAME` | downtown Mobile, AL | your location: where Home goes and the radar starts |
| `PLACES`, `US_AIRPORTS`, `WORLD_AIRPORTS` | Gulf Coast presets | the places screen; add your own `(name, lat, lon)` |
| `RANGE_MI`, `RANGE_STEPS` | 25 | starting aircraft range and the − / + steps |
| `MAX_ALT_FT` / `MIN_ALT_FT` / `SHOW_GROUND` | 40000 / 0 / False | altitude filters |
| `POLL_SECONDS`, `POLL_IDLE_SECONDS` | 5, 30 | how often aircraft positions refresh on the plane screens, and on WX MAP / WEATHER / SHIPS / LOGBOOK. A feed that answers 429 (rate limited) is left alone for 5 to 60 minutes while the other one carries on |
| `FOLLOW_POLL_SECONDS` | 60 | how often each followed aircraft is checked worldwide |
| `AUTO_CYCLE_SECONDS` | 0 | e.g. 20 to rotate views when nobody's touching it |
| `RADAR_FPS`, `SWEEP_DEG_PER_SEC` | 20, 45 | sweep smoothness and speed; lower the FPS if the Pi struggles |
| `MIL_BANNER_SECONDS` | 20 | how long the military banner shows |
| `WX_SOURCES` | `["wu", "nws"]` | where current conditions come from, first that answers wins |
| `WU_STATION`, `WU_API_KEY` | empty | a Weather Underground station ID and API key. Keys are free for PWS owners at wunderground.com/member/api-keys. **Put these in `local_config.py`**, never in the repo |
| `SHIP_SOURCE` | `openwaters` | set to `aiscatcher` to use your own RTL-SDR AIS receiver (`AISCATCHER_URL`) |
| `SHIP_BBOX`, `SHIP_CENTER` | Mobile Bay | the area for ships |

After editing: `sudo systemctl restart skywatch`.

## Data sources

All free and keyless. Please be nice to them; the default poll rates are polite.

- Aircraft positions: [adsb.lol](https://adsb.lol), with [adsb.fi](https://adsb.fi) as fallback
- Routes, aircraft info and photos: [adsbdb.com](https://www.adsbdb.com)
- Ships: [Open Waters AIS](https://openwaters.io/ais/). Free AIS coverage of some ports, Mobile included, is spotty. Running your own receiver (RTL-SDR + [AIS-catcher](https://github.com/jvde-github/AIS-catcher)) gives much better results.
- Weather radar: NOAA NEXRAD composite via the [Iowa Environmental Mesonet](https://mesonet.agron.iastate.edu) (US only)
- Satellite: NASA [GIBS](https://www.earthdata.nasa.gov/gibs) GOES-East GeoColor (Americas only)
- Forecast and warnings: [National Weather Service API](https://www.weather.gov/documentation/services-web-api) (US only)
- Airport delays: [FAA NAS Status](https://nasstatus.faa.gov)
- Satellite orbits: [CelesTrak](https://celestrak.org) "visual" group, with [AMSAT](https://www.amsat.org) and [ARISS](https://live.ariss.org) as fallbacks, propagated locally with [sgp4](https://pypi.org/project/sgp4/)
- Star chart: [d3-celestial](https://github.com/ofrohn/d3-celestial) star, constellation and name data (BSD), downloaded once and cached
- Base map: Esri World Dark Gray Canvas

## Development

Run it on any computer in a window, with fake aircraft:
```
pip install pygame requests
python3 skywatch.py --windowed --demo
```
Keys: `1`–`8` switch views, `-` / `=` change range, `Esc` quits.

Code layout: `skywatch.py` is a small launcher; the code is in `skywatch_app/`.

| File | What's in it |
|---|---|
| `config.py` | every setting and constant (`local_config.py` overrides apply here) |
| `state.py` | shared runtime state: center, range, display options, filters, follow list, settings file |
| `aircraft.py` | the position store, feed polling, route/photo lookups, demo feed, follow watcher |
| `weather.py`, `overlays.py` | conditions/forecast/alerts, and the radar/satellite/warning/wind map layers |
| `maps.py`, `geo.py`, `fmt.py` | map tiles, distance/projection math, formatting |
| `ships.py`, `logbook.py`, `astro.py`, `satellites.py` | the SHIPS, LOGBOOK and SKY data |
| `display.py`, `system.py` | Pi framebuffer + touchscreen, WiFi/power helpers |
| `app.py`, `main.py` | the App (startup, sleep, input, main loop) and the command line |
| `ui/*.py` | one file per screen (radar, list, detail, wxmap, weather, ships, follow, logbook, sky, places, settings) plus the shared frame, map controls and drawing helpers; App inherits them all |

## How it draws (and troubleshooting)

- On Pi OS Lite, SkyWatch writes frames straight to `/dev/fb0` and reads touch with evdev. SDL's KMS driver gave a black screen on a Pi 3 with Debian 13; `--kms` tries it anyway.
- **"Out of range" or a black screen:** add `video=HDMI-A-1:1024x600@60` to the start of the single line in `/boot/firmware/cmdline.txt`.
- **Touch does nothing:** check `lsusb` for the touch controller. If it isn't listed, use a data USB cable or the display's other micro-USB port.
- **Logs:** `journalctl -u skywatch -f`. The first lines report the framebuffer and the touchscreen it found.
- **Using your own ADS-B receiver:** run readsb or tar1090, and add `("local", "http://localhost/tar1090/data/aircraft.json")` to the top of `SOURCES` in `skywatch_app/config.py`.

## License

Public domain via [the Unlicense](LICENSE): use it, change it, sell it, no attribution needed. The data sources and map tiles have their own terms; see [Data sources](#data-sources).
