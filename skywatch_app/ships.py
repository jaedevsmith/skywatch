"""Ships (AIS) for the SHIPS tab."""
import calendar
import threading
import time

from .config import (
    AISCATCHER_URL,
    MIL,
    SHIP_BBOX,
    SHIP_MAX_AGE_HOURS,
    SHIP_POLL_SECONDS,
    SHIP_SOURCE,
    SHIP_STALE_MIN,
)
from .state import wait_awake


# ------------------------------------------------------------------ ships (AIS)
SHIP_KINDS = [   # (AIS type codes, label, color)
    (range(70, 80), "Cargo", (80, 200, 110)),
    (range(80, 90), "Tanker", (235, 80, 80)),
    (range(60, 70), "Passenger", (80, 150, 255)),
    ((31, 32, 52, 53), "Tug", (0, 210, 230)),
    ((50,), "Pilot", (255, 140, 200)),
    ((51,), "Search & rescue", (255, 200, 0)),
    ((55,), "Law enforcement", (255, 200, 0)),
    ((35,), "Military", MIL),
    ((33,), "Dredger", (190, 150, 90)),
    ((30,), "Fishing", (230, 160, 70)),
    ((36, 37), "Pleasure/sail", (190, 120, 255)),
    (range(40, 50), "High-speed craft", (80, 150, 255)),
    ((57, 58, 59, 34), "Special", (150, 160, 175)),
]
NAV_STATUS = {0: "Underway", 1: "At anchor", 2: "Not under command", 3: "Restricted maneuverability",
              4: "Constrained by draught", 5: "Moored", 6: "Aground", 7: "Fishing", 8: "Sailing"}
FLAGS = {"US": "USA", "LR": "Liberia", "MH": "Marshall Is.", "PA": "Panama", "MT": "Malta", "SG": "Singapore",
         "HK": "Hong Kong", "BS": "Bahamas", "GR": "Greece", "CY": "Cyprus", "NO": "Norway", "DK": "Denmark",
         "GB": "UK", "NL": "Netherlands", "DE": "Germany", "JP": "Japan", "CN": "China", "KR": "S. Korea",
         "IT": "Italy", "PT": "Portugal", "AG": "Antigua & Barbuda", "BB": "Barbados", "BM": "Bermuda",
         "KY": "Cayman Is.", "IN": "India", "TR": "Turkey", "CA": "Canada", "MX": "Mexico", "BE": "Belgium",
         "FR": "France", "ES": "Spain", "SE": "Sweden", "FI": "Finland", "IM": "Isle of Man", "GI": "Gibraltar",
         "VC": "St Vincent", "KN": "St Kitts", "TG": "Togo", "CK": "Cook Is.", "PH": "Philippines", "VN": "Vietnam"}
LOCODES = {"USMOB": "Mobile", "USNOL": "New Orleans", "USMSY": "New Orleans", "USHOU": "Houston",
           "USTPA": "Tampa", "USPCL": "Pascagoula", "USGPT": "Gulfport", "USPNS": "Pensacola", "USBTR": "Baton Rouge",
           "USCRP": "Corpus Christi", "USSAV": "Savannah", "USNYC": "New York", "USBAL": "Baltimore",
           "MXVER": "Veracruz", "MXATM": "Altamira", "BRSSZ": "Santos", "NLRTM": "Rotterdam", "BEANR": "Antwerp"}


def ship_kind(t):
    for codes, label, col in SHIP_KINDS:
        if t in codes:
            return label, col
    return ("Other" if t else "Unknown"), (150, 160, 175)


def clean_destination(d):
    d = (d or "").strip().strip("@").strip()
    if not d or d in ("0", "-") or any(c in d for c in "^>@<\\"):
        return ""
    key = d.replace(" ", "").upper()
    return LOCODES.get(key, d.title() if d.isupper() and len(d) > 5 else d)


def fmt_age(sec):
    if sec < 90:
        return "now"
    if sec < 3600:
        return f"{sec / 60:.0f}m ago"
    if sec < 86400:
        return f"{sec / 3600:.0f}h ago"
    return f"{sec / 86400:.0f}d ago"


class ShipFeed(threading.Thread):
    """Polls ship positions into self.ships (mmsi -> dict)."""

    def __init__(self, session):
        super().__init__(daemon=True)
        self.session = session
        self.ships = {}
        self.last_ok = 0.0
        self.error = None

    def _openwaters(self):
        b = SHIP_BBOX
        r = self.session.get(f"https://ais.openwaters.io/v1/vessels?bbox={b[0]},{b[1]},{b[2]},{b[3]}", timeout=20)
        r.raise_for_status()
        out = []
        for f in r.json().get("features", []):
            pr, (lon, lat) = f.get("properties", {}), f["geometry"]["coordinates"]
            try:
                seen = calendar.timegm(time.strptime(pr["seen"][:19], "%Y-%m-%dT%H:%M:%S"))
            except (KeyError, ValueError):
                seen = 0
            out.append(dict(mmsi=pr.get("mmsi"), name=pr.get("name"), lat=lat, lon=lon, type=pr.get("type"),
                            sog=pr.get("sog"), cog=pr.get("cog"), heading=pr.get("heading"),
                            status=pr.get("nav_status"), dest=pr.get("destination"), eta=pr.get("eta"),
                            length=pr.get("length"), beam=pr.get("beam"), draught=pr.get("draught"),
                            flag=pr.get("flag"), imo=pr.get("imo"), callsign=pr.get("callsign"),
                            seen=seen, source=pr.get("source") or "openwaters"))
        return out

    def _aiscatcher(self):
        """AIS-catcher's web server JSON (untested until you have a receiver running)."""
        r = self.session.get(AISCATCHER_URL, timeout=10)
        r.raise_for_status()
        now, out = time.time(), []
        for sh in r.json().get("ships", []):
            if sh.get("lat") is None or sh.get("lon") is None:
                continue
            bow, stern = sh.get("to_bow") or 0, sh.get("to_stern") or 0
            port, stbd = sh.get("to_port") or 0, sh.get("to_starboard") or 0
            out.append(dict(mmsi=sh.get("mmsi"), name=sh.get("shipname"), lat=sh["lat"], lon=sh["lon"],
                            type=sh.get("shiptype"), sog=sh.get("speed"), cog=sh.get("cog"),
                            heading=sh.get("heading"), status=sh.get("status"), dest=sh.get("destination"),
                            eta=None, length=(bow + stern) or None, beam=(port + stbd) or None,
                            draught=sh.get("draught"), flag=sh.get("country"), imo=sh.get("imo"),
                            callsign=sh.get("callsign"), seen=now - (sh.get("last_signal") or 0), source="local"))
        return out

    def run(self):
        while True:
            wait_awake()
            try:
                ships = self._aiscatcher() if SHIP_SOURCE == "aiscatcher" else self._openwaters()
                self.ships = {s_["mmsi"]: s_ for s_ in ships if s_.get("mmsi")}
                self.last_ok, self.error = time.time(), None
            except Exception as e:  # noqa: BLE001
                self.error = f"ships: {type(e).__name__}"
            time.sleep(SHIP_POLL_SECONDS)

    def snapshot(self):
        now = time.time()
        out = []
        for sh in self.ships.values():
            age = now - sh["seen"]
            if age > SHIP_MAX_AGE_HOURS * 3600:
                continue
            q = dict(sh)
            q["age"] = age
            q["stale"] = age > SHIP_STALE_MIN * 60
            q["kind"], q["color"] = ship_kind(sh.get("type"))
            q["moving"] = (sh.get("sog") or 0) >= 1.0 and sh.get("status") not in (1, 5, 6)
            q["dir"] = ""
            # in the main ship channel (~-88.06..-87.97) and moving: northbound = inbound to the port
            if q["moving"] and -88.07 < sh["lon"] < -87.96 and sh["lat"] < 30.72 and sh.get("cog") is not None:
                c = sh["cog"] % 360
                q["dir"] = "Inbound" if (c > 300 or c < 60) else ("Outbound" if 120 < c < 240 else "")
            out.append(q)
        out.sort(key=lambda q: (q["stale"], not q["moving"], q["age"]))
        return out
