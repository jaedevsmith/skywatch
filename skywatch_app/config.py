"""Settings (edit these, or override them in local_config.py) and fixed constants."""
import os


# ============================ SETTINGS - edit these ============================
HOME_LAT = 30.6936            # your house (the "Home" button on the location screen) - set these!
HOME_LON = -88.0431           # (defaults to downtown Mobile, AL)
HOME_NAME = "Home"

RANGE_MI = 25                 # starting range; change it on screen with the - / + buttons
RANGE_STEPS = [10, 15, 25, 30, 40, 50, 58, 75, 100, 150, 200, 285]   # 58 mi = 50 nm; 285 mi = the feeds' 250 nm limit
LOCAL_RANGE_MI = 58           # "near home" distance for followed planes and the web's local feed (58 mi = 50 nm)
WIDE_MI = 100                 # past this range: airliners and important planes only, drawn small, no labels
WIDE_FPS = 8                  # frame-rate cap at wide range (keeps a Pi 3 responsive with hundreds of planes)
LOG_MAX_MI = 100              # the logbook only records planes within this distance of home
BIG_CATEGORIES = {"A3", "A4", "A5"}   # ADS-B emitter category: large, B757-class, heavy
BIG_TYPE_PREFIXES = ("A19", "A20", "A21", "A22", "A30", "A31", "A32", "A33", "A34", "A35", "A38", "BCS",
                     "B37", "B38", "B39", "B3X", "B70", "B71", "B72", "B73", "B74", "B75", "B76", "B77", "B78",
                     "E17", "E19", "E29", "E75", "CRJ", "DH8D", "AT7", "AT4", "MD8", "MD9", "MD11", "DC10")
BIG_TYPES = {"C17", "C5", "C5M", "KC10", "KC46", "K35R", "K35E", "B52", "E3TF", "E3CF", "E6", "P8", "C130",
             "C30J", "A400", "IL76", "A124", "C2", "R135", "E8", "VC25"}   # exact codes (C17 != C172)
HELI_CATEGORIES = {"A7"}      # ADS-B emitter category: rotorcraft
HELI_TYPES = {   # ICAO type codes for helicopters, for the many that don't send category A7
    "R22", "R44", "R66", "B06", "B06T", "B47G", "B47J", "B204", "B205", "B206", "B212", "B214", "B222", "B230",
    "B407", "B412", "B427", "B429", "B430", "B505", "B525", "UH1", "UH1Y", "H1", "AH1", "H60", "S70", "S61",
    "S61R", "S64", "S76", "S92", "H47", "H53", "H53S", "H64", "H72", "H500", "H269", "H160", "H175", "MD52",
    "MD60", "MD90", "EC20", "EC25", "EC30", "EC35", "EC45", "EC55", "EC75", "EC155", "AS32", "AS3B", "AS50",
    "AS55", "AS65", "AS350", "BK17", "A109", "A119", "A129", "A139", "A149", "A169", "A189", "AW09", "NH90",
    "EH10", "LYNX", "PUMA", "GAZL", "ALO3", "ALH", "MI8", "MI17", "MI24", "MI26", "MI28", "KA27", "KA32", "KA52",
    "EN28", "EN48", "HUCO", "SCHW", "CABR", "G2CA", "EXEC", "MM16", "H2", "H25", "H46", "H58", "TH57", "TH73"}

# One-tap presets on the location screen (Home is always first). Add your own: (name, lat, lon)
PLACES = [
    ("Mobile Regional (MOB)", 30.6912, -88.2428),
    ("Brookley (BFM)", 30.6268, -88.0681),
    ("Downtown Mobile", 30.6936, -88.0431),
    ("Gulf Shores", 30.2460, -87.7008),
    ("Pensacola (PNS)", 30.4734, -87.1866),
    ("NAS Pensacola", 30.3527, -87.3186),
    ("NAS Whiting Field", 30.7244, -87.0219),
    ("Keesler AFB / Biloxi", 30.4104, -88.9244),
    ("Gulfport (GPT)", 30.4073, -89.0701),
    ("New Orleans (MSY)", 29.9934, -90.2580),
    ("Eglin AFB", 30.4832, -86.5254),
]
US_AIRPORTS = [
    ("ATL  Atlanta", 33.6407, -84.4277), ("DFW  Dallas/Fort Worth", 32.8998, -97.0403),
    ("DEN  Denver", 39.8561, -104.6737), ("ORD  Chicago O'Hare", 41.9742, -87.9073),
    ("LAX  Los Angeles", 33.9416, -118.4085), ("JFK  New York JFK", 40.6413, -73.7781),
    ("LGA  New York LaGuardia", 40.7769, -73.8740), ("EWR  Newark", 40.6895, -74.1745),
    ("LAS  Las Vegas", 36.0840, -115.1537), ("MCO  Orlando", 28.4312, -81.3081),
    ("MIA  Miami", 25.7959, -80.2870), ("CLT  Charlotte", 35.2144, -80.9473),
    ("SEA  Seattle", 47.4502, -122.3088), ("PHX  Phoenix", 33.4342, -112.0116),
    ("SFO  San Francisco", 37.6213, -122.3790), ("IAH  Houston", 29.9902, -95.3368),
    ("BOS  Boston", 42.3656, -71.0096), ("MSP  Minneapolis", 44.8848, -93.2223),
    ("DTW  Detroit", 42.2162, -83.3554), ("PHL  Philadelphia", 39.8744, -75.2424),
    ("DCA  Washington National", 38.8512, -77.0402), ("BNA  Nashville", 36.1263, -86.6774),
    ("SLC  Salt Lake City", 40.7899, -111.9791), ("HNL  Honolulu", 21.3245, -157.9251),
]
WORLD_AIRPORTS = [
    ("LHR  London Heathrow", 51.4700, -0.4543), ("CDG  Paris", 49.0097, 2.5479),
    ("FRA  Frankfurt", 50.0379, 8.5622), ("AMS  Amsterdam", 52.3105, 4.7683),
    ("MAD  Madrid", 40.4983, -3.5676), ("IST  Istanbul", 41.2753, 28.7519),
    ("DXB  Dubai", 25.2532, 55.3657), ("DOH  Doha", 25.2731, 51.6081),
    ("HND  Tokyo Haneda", 35.5494, 139.7798), ("ICN  Seoul", 37.4602, 126.4407),
    ("HKG  Hong Kong", 22.3080, 113.9185), ("SIN  Singapore", 1.3644, 103.9915),
    ("SYD  Sydney", -33.9399, 151.1753), ("YYZ  Toronto", 43.6777, -79.6248),
    ("MEX  Mexico City", 19.4361, -99.0719), ("CUN  Cancun", 21.0365, -86.8771),
    ("GRU  Sao Paulo", -23.4356, -46.4731), ("NAS  Nassau", 25.0390, -77.4662),
]

TRACK_LOST_MINUTES = 20       # stop tracking if the plane hasn't been heard from this long
MIL_BANNER_SECONDS = 20       # military banner shows this long when a new military plane appears
                              # (emergency squawk banners stay until you tap them)
MAX_ALT_FT = 40000            # hide anything above this altitude
MIN_ALT_FT = 0                # raise (e.g. 1000) to hide low traffic
SHOW_GROUND = False           # show aircraft sitting on the ground

POLL_SECONDS = 5              # how often to pull positions on the plane screens (keep >= 3, be nice)
POLL_IDLE_SECONDS = 30        # ...and on WX MAP / WEATHER / SHIPS / LOGBOOK, which don't show planes
                              # (the logbook, alerts and tracking keep working, just updated less often)
FOLLOW_POLL_SECONDS = 60      # how often each followed aircraft is checked worldwide
AUTO_CYCLE_SECONDS = 0        # 0 = views change only when tapped; e.g. 20 = rotate
SCREEN_W, SCREEN_H = 1024, 600
MAP_TILES = True              # dark street map under the radar
RADAR_FPS = 20                # radar view frame rate (smooth sweep); drop to 12-15 if the Pi struggles
SWEEP_DEG_PER_SEC = 45        # sweep speed (45 = one turn every 8 seconds)

# ---- Ships tab (AIS) ----
SHIP_SOURCE = "openwaters"    # "openwaters" (internet, no key) or "aiscatcher" (your own RTL-SDR receiver)
AISCATCHER_URL = "http://localhost:8100/ships.json"   # AIS-catcher's web server, if you set one up
SHIP_BBOX = (29.9, -88.45, 30.85, -87.75)   # min lat, min lon, max lat, max lon: Mobile Bay + port
SHIP_CENTER = (30.38, -88.03)               # map center for the Ships tab: docks down to the Gulf anchorage
SHIP_RANGE_MI = 25                          # starting zoom for the Ships tab (- / + change it there)
SHIP_RANGE_STEPS = [3, 6, 10, 15, 25, 35]
SHIP_POLL_SECONDS = 60
SHIP_STALE_MIN = 60                         # older than this = greyed out "ghost"
SHIP_MAX_AGE_HOURS = 96                     # older than this = not shown at all
SHIP_MAP_SHOW_STALE = False                 # stale ships stay in the list but are hidden on the map
SHIPS_ON_RADAR = 8                          # the most recently heard ships (ghosts too) shown on the radar
# ===============================================================================

# ---- Weather tab: current conditions, from the first source in this list that answers ----
WX_SOURCES = ["wu", "nws"]    # "wu" = a Weather Underground station, "nws" = nearest NWS station; "ecowitt" later
WU_STATION = ""               # e.g. "KALMOBIL99" - set this in local_config.py, not here
WU_API_KEY = ""               # free for PWS owners: wunderground.com/member/api-keys - local_config.py only!
WX_CONDITIONS_SECONDS = 150   # how often current conditions refresh (WU allows 1,500 calls a day)

# Personal overrides live in local_config.py next to this file (git-ignored), e.g.
#   HOME_LAT = 30.1234
#   HOME_LON = -88.1234
# so you can `git pull` updates without merge conflicts or committing your location.
try:
    from local_config import *  # noqa: F401,F403
except ImportError:
    pass


def _env_overrides():
    """Docker-friendly config: SKYWATCH_<SETTING>=value overrides any setting above, e.g.
    SKYWATCH_HOME_LAT=30.12  SKYWATCH_WU_STATION=KALMOBIL99  SKYWATCH_RANGE_MI=40.
    Values are read as Python literals (numbers, lists, True/False); anything else is a plain string."""
    import ast
    g = globals()
    for key, raw in os.environ.items():
        name = key[len("SKYWATCH_"):] if key.startswith("SKYWATCH_") else None
        if not name or not name.isupper() or name not in g or callable(g[name]):
            continue
        try:
            g[name] = ast.literal_eval(raw)
        except (ValueError, SyntaxError):
            g[name] = raw


_env_overrides()

SOURCES = [
    ("adsb.lol", "https://api.adsb.lol/v2/point/{lat:.4f}/{lon:.4f}/{nm}"),
    ("adsb.fi", "https://opendata.adsb.fi/api/v3/lat/{lat:.4f}/lon/{lon:.4f}/dist/{nm}"),
]
ROUTE_URL = "https://api.adsbdb.com/v0/callsign/{}"
AIRCRAFT_URL = "https://api.adsbdb.com/v0/aircraft/{}"
TILE_LAYERS = [   # Esri dark gray canvas: base map + labels on top (no API key needed)
    ("base", "jpg", "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}"),
    ("labels", "png", "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}"),
]
SAT_TILE_LAYERS = [   # Esri World Imagery + roads and place names (no API key needed)
    ("imagery", "jpg", "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"),
    ("roads", "png", "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}"),
    ("places", "png", "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}"),
]
BASEMAPS = {"dark": (TILE_LAYERS, 40), "sat": (SAT_TILE_LAYERS, 70)}   # layers, darkening (0-255)
SAT_MAP_CREDIT = "Imagery: Esri, Maxar, Earthstar Geographics"
MAP_CREDIT = "Map: Esri, HERE, Garmin, OpenStreetMap contributors"
# Weather overlays (toggled with the Radar / Sat checkboxes in the top bar)
WX_RADAR_URL = "https://mesonet.agron.iastate.edu/cache/tile.py/1.0.0/nexrad-n0q-900913/{z}/{x}/{y}.png"
RADAR_LOOP_MINUTES = list(range(45, 0, -5))   # past frames for the animated loop (+ the live one = 10)
RADAR_LOOP_FRAME_S, RADAR_LOOP_HOLD_S = 0.45, 1.8
WX_SAT_URL = ("https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/GOES-East_ABI_GeoColor/default/default/"
              "GoogleMapsCompatible_Level7/{z}/{y}/{x}.png")
REPLAY_STEP_S, REPLAY_KEEP_MIN = 20, 50    # aircraft position history for the loop replay (radar loop = 45 min)
REPLAY_KEYS = ("hex", "lat", "lon", "track", "alt", "rate", "ground", "emerg", "mil", "callsign", "reg")
WXMAP_RANGE_STEPS = [25, 50, 100, 150, 200, 300, 500]   # the WX MAP tab (no aircraft, so no feed limit)
WXMAP_RANGE_MI = 150
WIND_GRID = (10, 6)           # wind / temperature sample points across the WX MAP (columns, rows)
WIND_REFRESH_S = 1800         # Open-Meteo's free tier counts every point: 60 points / 30 min stays well under it
WARN_REFRESH_S = 300
WARN_WMS = ("https://mesonet.agron.iastate.edu/cgi-bin/wms/us/wwa.cgi?SERVICE=WMS&VERSION=1.1.1&REQUEST=GetMap"
            "&LAYERS=warnings_p&STYLES=&SRS=EPSG:3857&BBOX={bbox}&WIDTH={w}&HEIGHT={h}&FORMAT=image/png&TRANSPARENT=true")
# Fronts, troughs and H/L on the WX MAP: NOAA WPC's coded surface analysis (new every 3 h). WPC's forecast
# fronts share the same product ID, so fetch the last several and keep the newest one that isn't in the future.
FRONTS_URLS = ("https://mesonet.agron.iastate.edu/cgi-bin/afos/retrieve.py?pil=CODSUS&fmt=text&limit=30",
               "https://tgftp.nws.noaa.gov/data/raw/as/asus02.kwbc.cod.sus.txt")
FRONTS_REFRESH_S = 900
FRONTS_MAX_AGE_H = 9          # older than this (missed updates) -> draw nothing rather than stale fronts
SAT_LOOP_FRAMES, SAT_LOOP_STEP_MIN = 10, 10   # GOES frames in the loop, minutes apart (GIBS has one every 10)
WX_CREDIT = {"radar": "Radar: NOAA NEXRAD via Iowa Env. Mesonet", "sat": "Satellite: NASA GOES-East"}
# Backup radar when Iowa State's server is down: NOAA's own MRMS reflectivity mosaic (live frame only, no loop)
WX_RADAR_BACKUP_WMS = ("https://opengeo.ncep.noaa.gov/geoserver/conus/conus_bref_qcd/ows?SERVICE=WMS&VERSION=1.1.1"
                       "&REQUEST=GetMap&LAYERS=conus_bref_qcd&STYLES=&SRS=EPSG:3857&BBOX={bbox}"
                       "&WIDTH=256&HEIGHT=256&FORMAT=image/png&TRANSPARENT=true")
WX_RADAR_BACKUP_CREDIT = "Radar: NOAA MRMS (backup)"
IEM_RETRY_S = 600             # while on the backup, check Iowa State again this often
USER_AGENT = "SkyWatch/1.0 (Raspberry Pi hobby aircraft display)"
CACHE_DIR = os.path.expanduser("~/.cache/skywatch")
SETTINGS_FILE = os.path.expanduser("~/.config/skywatch/settings.json")
LOG_DB = os.path.expanduser("~/.local/share/skywatch/logbook.db")
LOG_EVERY = 10                # seconds between logbook samples
PASS_GAP = 1800               # a plane seen again after 30 min counts as a new pass

EMERGENCY_SQUAWKS = {"7500": "HIJACK", "7600": "RADIO FAILURE", "7700": "EMERGENCY"}
KT_TO_MPH = 1.15078
NM_PER_MI = 0.868976
M_PER_MI = 1609.344

# Colors
BG = (8, 12, 20)
PANEL = (16, 22, 34)
PANEL2 = (24, 32, 48)
GRID = (50, 80, 105)
TEXT = (225, 232, 240)
DIM = (125, 140, 158)
ACCENT = (0, 200, 255)
MIL = (255, 170, 0)
EMERG = (255, 45, 45)
HOME = (0, 255, 190)
GOOD = (60, 220, 120)
BAD = (255, 80, 80)

FONT_DIR = "/usr/share/fonts/truetype/dejavu/"
HAVE_DEJAVU = os.path.exists(FONT_DIR + "DejaVuSans-Bold.ttf")
ARROW = "→" if HAVE_DEJAVU else "->"
UP = "↑" if HAVE_DEJAVU else "^"
DN = "↓" if HAVE_DEJAVU else "v"
DEG = "°" if HAVE_DEJAVU else ""
ELL = "…" if HAVE_DEJAVU else "..."
