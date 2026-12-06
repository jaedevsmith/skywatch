# SkyWatch

A touchscreen aircraft and ship tracker for a Raspberry Pi with a 7" 1024×600 HDMI display. It shows live planes overhead on a dark radar-style map, with routes, aircraft details and photos, military and emergency alerts, ships in Mobile Bay, and NEXRAD radar and GOES satellite weather overlays. Everything comes from free internet data, with no API keys and no SDR needed.

![Radar view](docs/radar.png)

| | |
|---|---|
| ![List view](docs/list.png) | ![Detail view](docs/detail.png) |
| ![Ships view](docs/ships.png) | ![Places screen](docs/places.png) |

## Features

- **RADAR**: a dark map with range rings and a sweep. Planes are colored by altitude, point along their heading and leave trails. The nearest planes are listed on the right.
- **LIST**: every plane in range, nearest first, with type, route, altitude, speed, distance and direction.
- **DETAIL**: callsign, airline, route (e.g. ATL → MOB), altitude, speed, heading, climb rate, squawk, aircraft type, registration, owner and a photo when one exists. Tap the card to step to the next plane.
- **SHIPS**: AIS ship positions in Mobile Bay, with type, status, inbound or outbound in the ship channel, destination and size. Only ships heard in the last hour appear on the map.
- **FOLLOW**: tap **☆ FOLLOW** on any plane's detail card, or add a tail number (or ICAO hex) on the FOLLOW tab. Followed aircraft are checked worldwide every 30 seconds and starred in gold everywhere. When one is airborne, SkyWatch **auto-tracks** it: the radar jumps to wherever it is and follows it, stepping the map along as it moves, with a gold banner and a **STOP** button. Tracking ends by itself when the plane lands. STOP pauses auto-tracking for every followed plane currently in the air, until each one lands. You can also TRACK one manually from the list or turn auto-track off.
- **Range** − / + in the top bar: 10 to 100 mi for aircraft, 3 to 35 mi for ships.
- **Location** button: one-tap presets for home, local airports and bases, 24 major US airports and 18 world hubs, plus "tap the map to move".
- **Radar / Sat** checkboxes: NOAA NEXRAD precipitation and NASA GOES-East satellite (true color by day, infrared at night), overlaid on the maps.
- **Alerts:** emergency squawks (7500, 7600, 7700) get a red banner until you tap it. A new military aircraft gets an amber banner for 20 seconds and stays highlighted in the lists.
- **Route sanity check:** route databases match by flight number and are often stale. If the plane's position and heading don't fit the listed route, it shows "Route unverified" instead of a wrong route.
- **⚙ System screen:** WiFi scan and connect with an on-screen keyboard, device info, a **Radar sweep** on/off checkbox (off also lowers CPU use), **sleep mode**, and Restart app / Reboot / Shut down. Each of those three needs a second tap to confirm.
- **Sleep mode:** **SLEEP NOW** or **AUTO-SLEEP** after 5, 15, 30 or 60 minutes with no touch. The HDMI output turns off and all network activity pauses (aircraft, routes, ships, follow list, weather). Any touch wakes it and refreshes. The waking touch never presses a button. Follow-list auto-tracking is paused while asleep too.
- Range, location and overlay choices are remembered across reboots (`~/.config/skywatch/settings.json`).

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

## Settings

Defaults are at the top of `skywatch.py`. Put your own values in **`local_config.py`** (same folder, git-ignored). Any setting there overrides the default, and `git pull` won't touch it.

| Setting | Default | What it does |
|---|---|---|
| `HOME_LAT`, `HOME_LON`, `HOME_NAME` | downtown Mobile, AL | your location: where Home goes and the radar starts |
| `PLACES`, `US_AIRPORTS`, `WORLD_AIRPORTS` | Gulf Coast presets | the places screen; add your own `(name, lat, lon)` |
| `RANGE_MI`, `RANGE_STEPS` | 25 | starting aircraft range and the − / + steps |
| `MAX_ALT_FT` / `MIN_ALT_FT` / `SHOW_GROUND` | 40000 / 0 / False | altitude filters |
| `POLL_SECONDS` | 5 | how often aircraft positions refresh |
| `AUTO_CYCLE_SECONDS` | 0 | e.g. 20 to rotate views when nobody's touching it |
| `RADAR_FPS`, `SWEEP_DEG_PER_SEC` | 20, 45 | sweep smoothness and speed; lower the FPS if the Pi struggles |
| `MIL_BANNER_SECONDS` | 20 | how long the military banner shows |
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
- Base map: Esri World Dark Gray Canvas

## Development

Run it on any computer in a window, with fake aircraft:
```
pip install pygame requests
python3 skywatch.py --windowed --demo
```
Keys: `1`–`4` switch views, `-` / `=` change range, `Esc` quits.

## How it draws (and troubleshooting)

- On Pi OS Lite, SkyWatch writes frames straight to `/dev/fb0` and reads touch with evdev. SDL's KMS driver gave a black screen on a Pi 3 with Debian 13; `--kms` tries it anyway.
- **"Out of range" or a black screen:** add `video=HDMI-A-1:1024x600@60` to the start of the single line in `/boot/firmware/cmdline.txt`.
- **Touch does nothing:** check `lsusb` for the touch controller. If it isn't listed, use a data USB cable or the display's other micro-USB port.
- **Logs:** `journalctl -u skywatch -f`. The first lines report the framebuffer and the touchscreen it found.
- **Using your own ADS-B receiver:** run readsb or tar1090, and add `("local", "http://localhost/tar1090/data/aircraft.json")` to the top of `SOURCES`.

## License

Public domain via [the Unlicense](LICENSE): use it, change it, sell it, no attribution needed. The data sources and map tiles have their own terms; see [Data sources](#data-sources).
