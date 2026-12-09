"""Surface fronts, troughs and H/L pressure centers from NOAA WPC's coded surface bulletin (CODSUS).

WPC redraws the North American surface analysis every 3 hours (the map the TV weather uses) and sends it as
text too: the high-resolution bulletin gives every feature as 0.1-degree points. Points come in the order
WPC drew them, and the front's symbols (cold triangles, warm half-circles) go on the LEFT of that direction,
i.e. the side the front is moving toward. Stationary fronts: triangles left, half-circles right.

Shared by the Pi's WX MAP (overlays/ui) and the web API (/api/fronts).
"""
import re
import threading
import time

from .config import FRONTS_REFRESH_S, FRONTS_URLS

FRONT_KINDS = ("COLD", "WARM", "STNRY", "OCFNT", "TROF")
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
    out["fronts"] = [f for f in out["fronts"] if len(f["pts"]) >= 2]
    return out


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
            last = None
            for url in FRONTS_URLS:   # NWS gateway first, Iowa State's text archive as the backup
                try:
                    r = self.session.get(url, timeout=20)
                    r.raise_for_status()
                    d = parse_codsus(r.text)
                    if d["fronts"] or d["highs"] or d["lows"]:
                        self.data, self.fetched, self.error = d, time.time(), None
                        return
                    last = "empty bulletin"
                except Exception as e:  # noqa: BLE001
                    last = type(e).__name__
            self.error = last
            self.retry_at = time.time() + 300
            print(f"fronts: fetch failed ({last}); retrying in 5 min")
        finally:
            self._busy = False
