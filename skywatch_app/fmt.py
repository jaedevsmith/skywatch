"""Formatting helpers: altitude, colors, labels, times."""
import time

import pygame

from . import config
from .config import BIG_CATEGORIES, BIG_TYPES, BIG_TYPE_PREFIXES, DN, HELI_CATEGORIES, HELI_TYPES, KT_TO_MPH, UP, WIDE_MI


# ------------------------------------------------------------------ formatting
def fmt_alt(p, short=False):
    if p["ground"]:
        return "GND"
    if p["alt"] is None:
        return "?"
    arrow = ""
    if p["rate"] is not None and p["rate"] > 300:
        arrow = " " + UP
    elif p["rate"] is not None and p["rate"] < -300:
        arrow = " " + DN
    if short:
        return (f"{p['alt'] / 1000:.1f}k" if p["alt"] >= 1000 else f"{p['alt']}") + arrow
    return f"{p['alt']:,} ft{arrow}"


def fmt_speed(p):
    return f"{p['gs'] * KT_TO_MPH:.0f} mph" if p["gs"] is not None else "?"


def is_big(p):
    """Airliner-sized (or a big military type), going by emitter category or type code."""
    t = (p.get("type") or "").upper()
    return p.get("category") in BIG_CATEGORIES or t in BIG_TYPES or bool(t and t.startswith(BIG_TYPE_PREFIXES))


def is_heli(p):
    """Helicopter, going by emitter category (A7) or ICAO type code."""
    return p.get("category") in HELI_CATEGORIES or (p.get("type") or "").upper() in HELI_TYPES


def wide_view():
    return config.RANGE_MI > WIDE_MI


def label_of(p):
    return p["callsign"] or p["reg"] or p["hex"].upper()


_ALT_RGBA = {}                # altitude -> (plain color, text color) as RGBA tuples; the HSV math runs once


def _alt_rgba(p):
    key = None if (p["ground"] or p["alt"] is None) else p["alt"]
    v = _ALT_RGBA.get(key)
    if v is None:
        if key is None:
            c = pygame.Color(150, 150, 150)
        else:
            c = pygame.Color(0, 0, 0)
            h = 20 + 260 * min(max(p["alt"], 0), 40000) / 40000.0
            c.hsva = (h, 80, 100, 100)
        t = pygame.Color(c.r + (255 - c.r) * 45 // 100, c.g + (255 - c.g) * 45 // 100, c.b + (255 - c.b) * 45 // 100)
        if len(_ALT_RGBA) >= 50000:
            _ALT_RGBA.clear()
        v = _ALT_RGBA[key] = (tuple(c), tuple(t))
    return v


def alt_color(p):
    return pygame.Color(*_alt_rgba(p)[0])


def alt_text_color(p):
    """Altitude color lightened so blue/purple stays readable on the dark background."""
    return pygame.Color(*_alt_rgba(p)[1])


def fmt_clock(t):
    return time.strftime("%I:%M %p", time.localtime(t)).lstrip("0")


def fmt_duration(sec):
    m = max(0, int(sec // 60))
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m} min"
