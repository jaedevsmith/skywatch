"""Current conditions, NWS forecast and alerts, FAA airport status."""
import calendar
import threading
import time
from collections import deque

from .config import HOME_LAT, HOME_LON, WU_API_KEY, WU_STATION, WX_CONDITIONS_SECONDS, WX_SOURCES
from .state import SLEEPING, UI


# ------------------------------------------------------------------ NWS forecast + warnings, FAA airport status
NWS_SEVERITY = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3, "Unknown": 4}


def parse_iso(s):
    """'2026-12-06T06:00:00-06:00' -> epoch seconds."""
    try:
        t = calendar.timegm(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S"))
        if len(s) >= 25 and s[19] in "+-":
            sign = 1 if s[19] == "+" else -1
            t -= sign * (int(s[20:22]) * 3600 + int(s[23:25]) * 60)
        return t
    except (ValueError, TypeError, IndexError):
        return None


# Current-conditions providers. Each returns a dict in imperial units (any field may be None):
# temp, feels, humidity, dewpt, wind, gust, wind_dir, pressure, precip_rate, precip_today, uv, solar,
# label (where it's from), time (epoch of the observation).
class WUProvider:
    name = "Weather Underground"

    def available(self):
        return bool(WU_STATION and WU_API_KEY)

    def fetch(self, session, svc):
        r = session.get("https://api.weather.com/v2/pws/observations/current",
                        params={"stationId": WU_STATION, "format": "json", "units": "e",
                                "numericPrecision": "decimal", "apiKey": WU_API_KEY}, timeout=20)
        if r.status_code == 204:
            raise RuntimeError(f"{WU_STATION} hasn't reported in the last hour")
        r.raise_for_status()
        o = r.json()["observations"][0]
        im = o.get("imperial") or {}
        t = im.get("temp")
        feels = im.get("heatIndex") if t is not None and t >= 80 else im.get("windChill") if t is not None \
            and t <= 50 else t
        return {"temp": t, "feels": feels, "humidity": o.get("humidity"), "dewpt": im.get("dewpt"),
                "wind": im.get("windSpeed"), "gust": im.get("windGust"), "wind_dir": o.get("winddir"),
                "pressure": im.get("pressure"), "precip_rate": im.get("precipRate"),
                "precip_today": im.get("precipTotal"), "uv": o.get("uv"), "solar": o.get("solarRadiation"),
                "label": f"{o.get('neighborhood') or WU_STATION} ({WU_STATION})",
                "time": o.get("epoch") or parse_iso(o.get("obsTimeUtc", ""))}


class NWSObsProvider:
    name = "National Weather Service"

    def available(self):
        return True

    def fetch(self, session, svc):
        if not svc.nws_station:
            p = svc._get(f"https://api.weather.gov/points/{HOME_LAT:.4f},{HOME_LON:.4f}").json()["properties"]
            st = svc._get(p["observationStations"]).json()["features"][0]["properties"]
            svc.nws_station = (st["stationIdentifier"], st["name"])
        sid, sname = svc.nws_station
        pr = svc._get(f"https://api.weather.gov/stations/{sid}/observations/latest").json()["properties"]

        def v(k, conv=lambda x: x):
            x = (pr.get(k) or {}).get("value")
            return None if x is None else conv(x)
        c2f = lambda c: c * 9 / 5 + 32                               # noqa: E731
        kmh = lambda k: k * 0.621371                                 # noqa: E731
        t = v("temperature", c2f)
        feels = v("heatIndex", c2f) or v("windChill", c2f) or t
        return {"temp": t, "feels": feels, "humidity": v("relativeHumidity"), "dewpt": v("dewpoint", c2f),
                "wind": v("windSpeed", kmh), "gust": v("windGust", kmh), "wind_dir": v("windDirection"),
                "pressure": v("barometricPressure", lambda pa: pa / 3386.389),
                "precip_rate": None, "precip_today": None, "uv": None, "solar": None,
                "label": f"NWS {sid} {sname}", "time": parse_iso(pr.get("timestamp", "")),
                "text": pr.get("textDescription")}


class EcowittProvider:
    """Placeholder for an Ecowitt station. Three ways it can feed SkyWatch once it's set up:
      1. Have the gateway upload to Weather Underground. You then own a PWS and get your own free WU API key,
         so set WU_STATION / WU_API_KEY and the "wu" provider just works. No code needed.
      2. Ecowitt's cloud API (api.ecowitt.net, free application + API keys from an ecowitt.net account).
      3. The gateway's local HTTP API (no internet needed; the Pi must be on the same network as the gateway).
    """
    name = "Ecowitt"

    def available(self):
        return False

    def fetch(self, session, svc):
        raise RuntimeError("Ecowitt isn't set up yet")


WX_PROVIDERS = {"wu": WUProvider(), "nws": NWSObsProvider(), "ecowitt": EcowittProvider()}


class WxService(threading.Thread):
    """NWS forecast and alerts for home (api.weather.gov) plus FAA airport delays (nasstatus.faa.gov)."""

    def __init__(self, session):
        super().__init__(daemon=True)
        self.session = session
        self.forecast, self.now, self.alerts, self.faa = [], None, [], {}
        self.daily, self.hourly = [], []
        self.cond, self.cond_error, self.nws_station = None, None, None
        self.pressure_hist = deque(maxlen=200)
        self.urls = None
        self.wake_request = False
        self._seen_warnings = set()

    def run(self):
        due = {"alerts": 0, "forecast": 0, "faa": 0, "conditions": 0}
        while True:
            now = time.time()
            asleep = SLEEPING.is_set()
            for job, every in (("alerts", 120), ("forecast", 1800), ("faa", 300),
                               ("conditions", WX_CONDITIONS_SECONDS)):
                if asleep and not (job == "alerts" and UI["wx_wake"]):
                    continue          # sleeping = no network, except opted-in warning checks
                if now >= due[job]:
                    try:
                        getattr(self, "_" + job)()
                        due[job] = now + every
                    except Exception as e:  # noqa: BLE001
                        print(f"{job} failed:", e)
                        due[job] = now + 60
            time.sleep(10)

    def _get(self, url, **kw):
        r = self.session.get(url, timeout=20, headers={"Accept": "application/geo+json"}, **kw)
        r.raise_for_status()
        return r

    def _forecast(self):
        if not self.urls:
            p = self._get(f"https://api.weather.gov/points/{HOME_LAT:.4f},{HOME_LON:.4f}").json()["properties"]
            self.urls = (p["forecast"], p["forecastHourly"])
        periods = self._get(self.urls[0]).json()["properties"]["periods"]
        self.daily = self._days(periods)
        self.hourly = [{"t": parse_iso(x["startTime"]), "temp": x["temperature"],
                        "pop": (x.get("probabilityOfPrecipitation") or {}).get("value") or 0,
                        "short": x["shortForecast"]}
                       for x in self._get(self.urls[1]).json()["properties"]["periods"][:25]]
        self.forecast = [{"name": x["name"], "temp": x["temperature"], "unit": x["temperatureUnit"],
                          "short": x["shortForecast"], "day": x.get("isDaytime", True),
                          "pop": (x.get("probabilityOfPrecipitation") or {}).get("value")} for x in periods[:4]]
        h = self._get(self.urls[1]).json()["properties"]["periods"][0]
        self.now = {"temp": h["temperature"], "unit": h["temperatureUnit"], "short": h["shortForecast"],
                    "wind": f"{h.get('windDirection', '')} {h.get('windSpeed', '')}".strip()}

    @staticmethod
    def _days(periods):
        """Pair NWS day/night periods into [{name, hi, lo, short, pop}]."""
        days = []
        for x in periods:
            pop = (x.get("probabilityOfPrecipitation") or {}).get("value") or 0
            nm = x["name"]
            if x.get("isDaytime", True):
                short = "Today" if nm in ("Today", "This Afternoon", "This Morning") else nm[:3]
                days.append({"name": short, "hi": x["temperature"], "lo": None, "short": x["shortForecast"],
                             "pop": pop})
            elif days and days[-1]["hi"] is not None and days[-1]["lo"] is None:     # that day's night
                days[-1]["lo"] = x["temperature"]
                days[-1]["pop"] = max(days[-1]["pop"], pop)
            else:
                days.append({"name": "Tonight" if nm in ("Tonight", "Overnight") else nm[:3], "hi": None,
                             "lo": x["temperature"], "short": x["shortForecast"], "pop": pop})
        return days[:7]

    def _conditions(self):
        errors = []
        for key in WX_SOURCES:
            prov = WX_PROVIDERS.get(key)
            if not prov or not prov.available():
                continue
            try:
                c = prov.fetch(self.session, self)
                c["source"] = prov.name
                if c.get("pressure"):
                    self.pressure_hist.append((time.time(), c["pressure"]))
                self.cond, self.cond_error = c, ("; ".join(errors) or None)   # earlier sources that failed
                return
            except Exception as e:  # noqa: BLE001
                msg = str(e).split(" for url:")[0]
                errors.append(f"{prov.name}: {msg.replace(WU_API_KEY, '***') if WU_API_KEY else msg}")
        self.cond_error = "; ".join(errors) or "no conditions source configured"

    def pressure_trend(self):
        """+1 rising, -1 falling, 0 steady (0.02 inHg over ~3 hours), None if not enough history."""
        h = [x for x in self.pressure_hist if time.time() - x[0] < 3.5 * 3600]
        if len(h) < 2 or h[-1][0] - h[0][0] < 1800:
            return None
        d = h[-1][1] - h[0][1]
        return 1 if d > 0.02 else -1 if d < -0.02 else 0

    def _alerts(self):
        feats = self._get(f"https://api.weather.gov/alerts/active?point={HOME_LAT:.4f},{HOME_LON:.4f}").json()
        out = []
        for f in feats.get("features", []):
            pr = f["properties"]
            out.append({"id": pr.get("id"), "event": pr.get("event", "Alert"), "severity": pr.get("severity"),
                        "headline": pr.get("headline") or "", "desc": pr.get("description") or "",
                        "instr": pr.get("instruction") or "", "expires": parse_iso(pr.get("ends") or pr.get("expires"))})
        out.sort(key=lambda a: (NWS_SEVERITY.get(a["severity"], 4), "Warning" not in a["event"]))
        self.alerts = out
        for a in out:
            if a["event"].endswith("Warning") and a["severity"] in ("Extreme", "Severe") \
                    and a["id"] not in self._seen_warnings:
                self._seen_warnings.add(a["id"])
                self.wake_request = True

    def _faa(self):
        import xml.etree.ElementTree as ET
        root = ET.fromstring(self.session.get("https://nasstatus.faa.gov/api/airport-status-information",
                                              timeout=20).content)
        out = {}
        for dt in root.findall("Delay_type"):
            name = (dt.findtext("Name") or "").strip()
            if "Closure" in name:
                continue                                   # mostly long-running NOTAMs, not delays
            for el in dt.iter():
                arpt = el.findtext("ARPT")
                if not arpt or el.find("ARPT") is None:
                    continue
                reason = (el.findtext("Reason") or "").replace("WX:", "weather: ").strip().lower()
                if "Ground Stop" in name:
                    txt = "Ground stop" + (f" until {el.findtext('End_Time')}" if el.findtext("End_Time") else "")
                elif "Ground Delay" in name:
                    txt = f"Ground delay program, avg {el.findtext('Avg') or '?'}"
                else:
                    ad = el.find("Arrival_Departure")
                    if ad is not None:
                        txt = f"{ad.get('Type', 'Arrival/departure')} delays {ad.findtext('Min') or ''}" \
                              f"-{ad.findtext('Max') or ''}"
                    else:
                        txt = name
                out.setdefault(arpt.strip().upper(), []).append(txt + (f" ({reason})" if reason else ""))
        self.faa = out
