"""Surface fronts, troughs and H/L pressure centers from NOAA WPC's coded surface bulletin (CODSUS).

WPC redraws the North American surface analysis every 3 hours (the map the TV weather uses) and sends it as
text too: the high-resolution bulletin gives every feature as 0.1-degree points. Points come in the order
WPC drew them, and the front's symbols (cold triangles, warm half-circles) go on the LEFT of that direction,
i.e. the side the front is moving toward. Stationary fronts: triangles left, half-circles right.

IMPORTANT: WPC sends its FORECAST fronts (12 h to 3+ days ahead) under the same CODSUS / ASUS02 KWBC header,
so "the latest CODSUS" is often a forecast. Every bulletin's VALID time is checked and only the newest one
that isn't in the future (the current analysis) is drawn; if nothing current turns up, nothing is drawn.

Shared by the Pi's WX MAP (overlays/ui) and the web API (/api/fronts).
"""
import calendar
import re
import threading
import time

from .config import FRONTS_MAX_AGE_H, FRONTS_REFRESH_S, FRONTS_URLS

FRONT_KINDS = ("COLD", "WARM", "STNRY", "OCFNT", "TROF")
SHOWN_KINDS = ("COLD", "WARM", "STNRY", "OCFNT")
_PT = re.compile(r"^\d{7}$")         # LLLllll: lat and west longitude, tenths of a degree


def _pt(tok):
    lat = int(tok[:3]) / 10.0
    lon = -int(tok[3:]) / 10.0       # past 180 W stays below -180, so lines crossing the dateline stay unbroken
    return lat, lon


def parse_codsus(text):
    """Coded surface bulletin -> {"valid": "MMDDHHZ", "fronts": [{"kind", "pts": [(lat, lon)]}],
    "highs": [(mb, lat, lon)], "lows": [...]}. Unknown words (intensity WK/MDT/STG etc.) are skipped."""
    out = {"valid": None, "fronts": [], "highs": [], "lows": []}
    cur = None                        # the feature the current tokens belong to (lines wrap)
    pending_mb = None
    for line in text.splitlines():
        toks = line.split()
        if not toks:
            continue
        head = toks[0].upper()
        if head == "VALID" and len(toks) > 1:
            out["valid"] = toks[1]
            cur = None
            continue
        if head in ("HIGHS", "LOWS"):
            cur, pending_mb, toks = head, None, toks[1:]
        elif head in FRONT_KINDS:
            cur = {"kind": head, "pts": []}
            out["fronts"].append(cur)
            toks = toks[1:]
        elif not toks[0].isdigit():
            cur = None                # header/trailer text ($$, CODED SURFACE..., dates)
            continue
        if cur is None:
            continue
        for t in toks:
            if cur in ("HIGHS", "LOWS"):
                if _PT.match(t):
                    if pending_mb is not None:
                        lat, lon = _pt(t)
                        out[cur.lower()].append((pending_mb, lat, lon))
                    pending_mb = None
                elif t.isdigit() and len(t) <= 4:
                    pending_mb = int(t)
            elif _PT.match(t):
                cur["pts"].append(_pt(t))
    # troughs (TROF) are parsed but not shown: only real fronts go on the map
    out["fronts"] = [f for f in out["fronts"] if len(f["pts"]) >= 2 and f["kind"] in SHOWN_KINDS]
    return out


def valid_epoch(valid, now=None):
    """'MMDDHHZ' -> epoch seconds (UTC), picking the year that puts it nearest to now. None if unreadable."""
    m = re.match(r"^(\d\d)(\d\d)(\d\d)Z?$", valid or "")
    if not m:
        return None
    now = time.time() if now is None else now
    yr = time.gmtime(now).tm_year
    best = None
    for y in (yr - 1, yr, yr + 1):
        try:
            t = calendar.timegm((y, int(m.group(1)), int(m.group(2)), int(m.group(3)), 0, 0))
        except (ValueError, OverflowError):
            continue
        if best is None or abs(t - now) < abs(best - now):
            best = t
    return best


def split_bulletins(text):
    """A text that may hold several bulletins (Iowa State returns the last N) -> one chunk per VALID line."""
    chunks, cur = [], None
    for line in text.splitlines():
        if line.strip().upper().startswith("VALID"):
            cur = [line]
            chunks.append(cur)
        elif cur is not None:
            cur.append(line)
    return ["\n".join(c) for c in chunks]


def pick_current(texts, now=None, max_age_h=FRONTS_MAX_AGE_H):
    """The newest analysis among these bulletin texts: VALID not in the future (10 min slack) and no older
    than max_age_h. Forecast bulletins (VALID ahead of now) are skipped. Returns a parsed bulletin or None."""
    now = time.time() if now is None else now
    best = None
    for text in texts:
        for chunk in split_bulletins(text):
            d = parse_codsus(chunk)
            t = valid_epoch(d["valid"], now)
            if t is None or t > now + 600 or now - t > max_age_h * 3600:
                continue
            if not (d["fronts"] or d["highs"] or d["lows"]):
                continue
            if best is None or t > best["valid_ts"]:
                d["valid_ts"] = t
                best = d
    return best


class Fronts:
    """Latest bulletin, fetched in the background and refreshed every FRONTS_REFRESH_S."""

    def __init__(self, session):
        self.session = session
        self.data = None              # parsed bulletin
        self.fetched = 0.0
        self.retry_at = 0.0
        self.error = None
        self._lock = threading.Lock()
        self._busy = False

    def get(self):
        """The latest parsed bulletin (or None while the first fetch runs). Never blocks."""
        now = time.time()
        if now - self.fetched > FRONTS_REFRESH_S and now >= self.retry_at:
            with self._lock:
                if not self._busy:
                    self._busy = True
                    threading.Thread(target=self._fetch, daemon=True).start()
        return self.data

    def _fetch(self):
        try:
            last, texts = None, []
            for url in FRONTS_URLS:   # Iowa State's last N bulletins + NWS gateway's newest; keep the analysis
                try:
                    r = self.session.get(url, timeout=20)
                    r.raise_for_status()
                    texts.append(r.text)
                except Exception as e:  # noqa: BLE001
                    last = type(e).__name__
            d = pick_current(texts)
            if d:
                self.data, self.fetched, self.error = d, time.time(), None
                return
            if texts:
                last = "no current analysis (only forecasts)"
                self.data = None      # never leave an old/forecast picture up
            self.error = last
            self.retry_at = time.time() + 300
            print(f"fronts: fetch failed ({last}); retrying in 5 min")
        finally:
            self._busy = False
