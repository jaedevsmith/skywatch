#!/usr/bin/env python3
"""
SkyWatch - ADS-B aircraft tracker for a Raspberry Pi + 7" 1024x600 touchscreen.

  Positions : adsb.lol  (falls back to adsb.fi)
  Routes    : adsbdb.com (airline, origin -> destination, aircraft type, photo)
  Map       : Esri dark gray canvas, cached to disk

Usage:
  python3 skywatch.py              fullscreen (normal)
  python3 skywatch.py --windowed   in a window, for testing on a desktop
  python3 skywatch.py --demo       fake planes, no aircraft data needed

Touch: tap the tabs at the bottom to switch views, tap a plane (on the radar
or in a list) to open its detail card, tap the detail card for the next plane,
tap an alert banner to jump to that aircraft.  Keys: 1/2/3, arrows, Esc/q.
"""
# The code lives in the skywatch_app/ package next to this file.
from skywatch_app.main import main

if __name__ == "__main__":
    main()
