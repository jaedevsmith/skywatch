"""The App: startup, sleep/wake, input and the main loop. Each tab's code is a mixin in ui/."""
import os
import queue
import time

import pygame

from . import config
from .config import (
    AUTO_CYCLE_SECONDS,
    ELL,
    FONT_DIR,
    MAP_TILES,
    RADAR_FPS,
    SCREEN_H,
    SCREEN_W,
    SHIP_CENTER,
    SHIP_RANGE_MI,
    WIDE_FPS,
    WXMAP_RANGE_MI,
)
from .fmt import wide_view
from .state import CENTER, FEED_WAKE, SLEEPING, SLEEP_STEPS, UI, make_session, save_settings
from .maps import MapLayer
from .aircraft import DemoFeed, Feed, FollowWatcher, Lookups, POLL_FAST, Store
from .astro import SkyCatalog
from .satellites import Satellites
from .weather import WxService
from .logbook import Logbook
from .fronts import Fronts
from .overlays import Weather, WxMapData
from .ships import ShipFeed
from .display import FB_PATH, FrameBuffer, TouchReader
from .web import WebDisplay
from .ui.common import Common, PLANE_VIEWS, TABS
from .ui.frame import Frame
from .ui.maps import MapControls
from .ui.radar import RadarTab
from .ui.plane_list import ListTab
from .ui.detail import DetailTab
from .ui.follow import FollowTab
from .ui.logbook import LogbookTab
from .ui.sky import SkyTab
from .ui.weather import WeatherTab
from .ui.wxmap import WxMapTab
from .ui.ships import ShipsTab
from .ui.places import PlacesTab
from .ui.settings import SettingsTab


class App(Common, Frame, MapControls, RadarTab, ListTab, DetailTab, FollowTab, LogbookTab, SkyTab, WeatherTab, WxMapTab, ShipsTab, PlacesTab, SettingsTab):
    TOP_H, TAB_H, BANNER_H = 44, 64, 42

    def __init__(self, args):
        os.environ.setdefault("SDL_VIDEO_CENTERED", "1")
        # On the Pi console (no desktop) draw straight to /dev/fb0; SDL's own KMS driver
        # shows a black screen on some Pi/OS combos.
        self.fb = None
        self.taps = queue.Queue()
        web = args.web and not args.screenshot
        use_fb = (not web and not args.windowed and not args.kms and not args.screenshot
                  and os.path.exists(FB_PATH)
                  and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"))
        if use_fb or web:
            os.environ["SDL_VIDEODRIVER"] = "dummy"
        pygame.display.init()   # no audio needed
        pygame.font.init()
        if web:                 # headless server: browsers are the screen (see web.py)
            self.display = pygame.display.set_mode((SCREEN_W, SCREEN_H))
            self.fb = WebDisplay(args.web, self.taps)
        elif use_fb:
            self.display = pygame.display.set_mode((SCREEN_W, SCREEN_H))
            self.fb = FrameBuffer()
            TouchReader(self.taps).start()
        else:
            flags = 0 if args.windowed else pygame.FULLSCREEN
            self.display = pygame.display.set_mode((0, 0) if flags else (SCREEN_W, SCREEN_H), flags)
        # Draw to a fixed 1024x600 canvas; if the screen came up at another size, scale to fit.
        self.screen = self.display if self.display.get_size() == (SCREEN_W, SCREEN_H) \
            else pygame.Surface((SCREEN_W, SCREEN_H))
        pygame.display.set_caption("SkyWatch")
        pygame.mouse.set_visible(bool(args.windowed))
        self.args = args

        def font(size, bold=False, cond=False):
            name = "DejaVuSans" + ("Condensed" if cond else "") + ("-Bold" if bold else "") + ".ttf"
            path = FONT_DIR + name
            return pygame.font.Font(path if os.path.exists(path) else None, size)

        self.f = {
            "xs": font(14), "s": font(17), "sb": font(17, True), "m": font(21), "mb": font(22, True),
            "lb": font(28, True), "xl": font(44, True), "xxl": font(60, True), "lc": font(20, True, True),
            "huge": font(124, True), "xsb": font(14, True),
        }
        session = make_session()
        self.store = Store()
        self.lookups = Lookups(session, offline=args.demo)
        self.shipfeed = ShipFeed(session)
        self.shipfeed.start()
        self.weather = Weather(session)
        self.wxdata = WxMapData(session)
        self.fronts = Fronts(session)
        self.weather.start()
        self.follow = FollowWatcher(session)
        self.follow.start()
        self.wx = WxService(session)
        self.wx.start()
        self.satellites = Satellites(session)
        self.satellites.start()
        self.sky = SkyCatalog(session)
        self.sky.start()
        self.sky_layer = None          # (made_at, surface, named-star labels)
        self.sky_sats = (0, [])
        self.wx_dismissed = set()
        self.wx_open = None
        self.last_plane_seen = time.time()
        self.quiet_suppress = 0
        self.logbook = Logbook()
        if not args.demo:                 # don't pollute the real logbook with fake planes
            self.logbook.start()
        self.last_log = 0
        self.asleep = False
        self.sched_slept = False
        self.sys_page = "display"
        self.track = None
        self.track_dismissed = {}
        self.toast = None
        self.follow_page = 0
        self.follow_confirm = None
        self.alert_first, self.alert_dismissed = {}, set()
        self.place_group, self.place_page = 0, 0
        self.sys = {"networks": [], "status": "", "msg": "", "busy": False, "scanned": 0, "confirm": None,
                    "power": None}
        self.kb = None
        self.ship_range = SHIP_RANGE_MI
        self.wxm_center = None          # WX MAP follows the radar's center until you drag it
        self.wxm_range = WXMAP_RANGE_MI
        self.ship_center = SHIP_CENTER
        self.ship_sel = None
        self.ship_page = 0
        if args.demo:
            DemoFeed(self.store, self.lookups).start()
        else:
            Feed(self.store, session).start()
            self.lookups.start()

        content_h = SCREEN_H - self.TOP_H - self.TAB_H
        self.radar_rect = pygame.Rect(0, self.TOP_H, 660, content_h)
        self.wxm_rect = pygame.Rect(0, self.TOP_H, SCREEN_W, content_h)     # WX MAP: full width
        self.wxm_ctr = self.wxm_rect.center
        self.side_rect = pygame.Rect(660, self.TOP_H, SCREEN_W - 660, content_h)
        self.center = (self.radar_rect.centerx, self.radar_rect.centery)
        self.radius = content_h // 2 - 16
        self.session = session
        self.maps = {}
        self.move_mode = False

        self.view = args.view
        self.selected = None
        self.hits = []
        self._followed_memo = None   # per-frame answers for followed(); see Frame.draw
        self._shape_cache = {}       # (heading, scale) -> rotated plane-icon offsets for the radar
        self.last_touch = time.time()
        self.last_cycle = time.time()
        self.last_tap = 0.0
        self.gest = None             # finger currently on the glass: {"start", "drag"}
        self.drag_off = None         # (dx, dy) while dragging a map
        self.map_fallback = {}       # "radar"/"ships" -> (old surface, offset) until the new map loads
        self.photo_cache = {}
        self.banner_on = False
        self._text_cache = {}

    @property
    def map(self):
        """Map layer for the current center + range (cached, so flipping back is instant)."""
        key = (round(CENTER["lat"], 4), round(CENTER["lon"], 4), config.RANGE_MI, UI["basemap"])
        m = self.maps.get(key)
        if m is None:
            if len(self.maps) >= 6:
                self.maps.pop(next(iter(self.maps)))
            m = self.maps[key] = MapLayer(self.session, self.radar_rect, self.center, self.radius, MAP_TILES,
                                          style=UI["basemap"])
        return m

    @property
    def ship_map(self):
        key = ("ships", self.ship_center, self.ship_range, UI["basemap"])
        m = self.maps.get(key)
        if m is None:
            if len(self.maps) >= 6:
                self.maps.pop(next(iter(self.maps)))
            m = self.maps[key] = MapLayer(self.session, self.radar_rect, self.center, self.radius, MAP_TILES,
                                          lat=self.ship_center[0], lon=self.ship_center[1],
                                          range_mi=self.ship_range, style=UI["basemap"])
        return m

    @property
    def wxm_map(self):
        lat, lon = self.wxm_center or (CENTER["lat"], CENTER["lon"])
        key = ("wxm", round(lat, 4), round(lon, 4), self.wxm_range, UI["basemap"])
        m = self.maps.get(key)
        if m is None:
            if len(self.maps) >= 6:
                self.maps.pop(next(iter(self.maps)))
            m = self.maps[key] = MapLayer(self.session, self.wxm_rect, self.wxm_ctr, self.radius, MAP_TILES,
                                          lat=lat, lon=lon, range_mi=self.wxm_range, style=UI["basemap"])
        return m

    def go_to_sleep(self, scheduled=False):
        if self.asleep or getattr(self.args, "web", None):    # web mode: phones still need fresh data
            return
        self.sched_slept = scheduled
        self.asleep = True
        self.slept_at = time.time()
        SLEEPING.set()
        self.screen.fill((0, 0, 0))
        self.present()
        if self.fb:
            self.fb.blank(True)

    def wake(self):
        if not self.asleep:
            return
        if self.fb:
            self.fb.blank(False)
        with self.store.lock:                  # don't show hour-old planes while the first fetch runs
            self.store.planes = {}
            self.store.trails = {}
            self.store.last_ok = 0
        self.shipfeed.ships = {}
        if self.track:
            self.track["last"] = time.time()
        SLEEPING.clear()
        FEED_WAKE.set()
        self.asleep = False
        self.sched_slept = False
        self.last_touch = self.last_tap = time.time()
        self.show_toast("Waking up - refreshing data" + ELL, 3)

    def cycle_sleep(self):
        i = SLEEP_STEPS.index(UI["sleep_min"]) if UI["sleep_min"] in SLEEP_STEPS else 0
        UI["sleep_min"] = SLEEP_STEPS[(i + 1) % len(SLEEP_STEPS)]
        save_settings()

    def present(self):
        if self.fb:
            self.fb.show(self.screen)
        else:
            if self.screen is not self.display:
                pygame.transform.smoothscale(self.screen, self.display.get_size(), self.display)
            pygame.display.flip()

    @staticmethod
    def in_sleep_window(t=None):
        h = time.localtime(t).tm_hour
        a, b = UI["sched_start"], UI["sched_end"]
        return (a <= h < b) if a < b else (h >= a or h < b) if a != b else False

    # ---------------------------------------------------------- input + loop
    def tap(self, pos):
        if self.asleep:
            if time.time() - self.slept_at > 1.0:   # ignore the tail of the touch that hit SLEEP NOW
                self.wake()                          # the waking touch doesn't press anything
            return
        now = time.time()
        if now - self.last_tap < 0.15:      # debounce double-fired touch events
            return
        self.last_tap = self.last_touch = now
        for rect, fn in reversed(self.hits):
            if rect.collidepoint(pos):
                if fn is None:          # radar in move mode
                    self.recenter_at(pos)
                elif fn == "ship-recenter":
                    self.ship_center = self.ship_map.unproject(*pos)
                else:
                    fn()
                return

    def run(self):
        clock = pygame.time.Clock()
        start = time.time()
        while True:
            if isinstance(self.fb, WebDisplay):
                self.fb.pump_keys()
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    return
                if e.type == pygame.KEYDOWN:
                    if e.key in (pygame.K_ESCAPE, pygame.K_q):
                        return
                    if self.asleep:
                        self.wake()
                        continue
                    if e.unicode and e.unicode in "123456789"[:len(TABS)]:
                        self.view = TABS[int(e.unicode) - 1]
                    if e.key in (pygame.K_RIGHT, pygame.K_LEFT):
                        step = 1 if e.key == pygame.K_RIGHT else -1
                        cur = TABS.index(self.view) if self.view in TABS else 0
                        self.view = TABS[(cur + step) % len(TABS)]
                    if e.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                        self.step_range(-1)
                    if e.key in (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS):
                        self.step_range(1)
                elif e.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.MOUSEMOTION) \
                        and not getattr(e, "touch", False):
                    dw, dh = self.display.get_size()
                    pos = (int(e.pos[0] * SCREEN_W / dw), int(e.pos[1] * SCREEN_H / dh))
                    if e.type == pygame.MOUSEMOTION:
                        if e.buttons[0]:
                            self.touch_move(pos)
                    elif e.button == 1:
                        (self.touch_down if e.type == pygame.MOUSEBUTTONDOWN else self.touch_up)(pos)
                elif e.type in (pygame.FINGERDOWN, pygame.FINGERMOTION, pygame.FINGERUP):
                    pos = (int(e.x * SCREEN_W), int(e.y * SCREEN_H))
                    {pygame.FINGERDOWN: self.touch_down, pygame.FINGERMOTION: self.touch_move,
                     pygame.FINGERUP: self.touch_up}[e.type](pos)
            while not self.taps.empty():
                kind, tx, ty = self.taps.get()
                pos = (int(tx * SCREEN_W), int(ty * SCREEN_H))
                {"down": self.touch_down, "move": self.touch_move, "up": self.touch_up}[kind](pos)

            now_ = time.time()
            in_window = UI["sched"] and self.in_sleep_window(now_)
            if not self.asleep:
                self.wx.wake_request = False          # only warnings issued while asleep wake it
            if self.asleep and UI["wx_wake"] and self.wx.wake_request:
                self.wx.wake_request = False
                self.wake()
                self.view = "wxmap"
            if self.asleep:
                if self.sched_slept and not in_window:
                    self.wake()                       # schedule over: good morning
                clock.tick(5)
                continue
            if in_window and now_ - self.last_touch > 120:
                self.go_to_sleep(scheduled=True)
                continue
            if UI["sleep_min"] and now_ - self.last_touch > UI["sleep_min"] * 60:
                self.go_to_sleep()
                continue

            fast = self.view in PLANE_VIEWS or bool(self.track)
            if fast and not POLL_FAST.is_set():
                POLL_FAST.set()
                FEED_WAKE.set()                       # back on a plane screen: fresh positions now
            elif not fast and POLL_FAST.is_set():
                POLL_FAST.clear()

            planes, trails, source, last_ok, error = self.store.snapshot()
            self.log_sample(planes, last_ok)
            while not self.logbook.events.empty():
                new = self.logbook.events.get()
                self.show_toast("New type spotted: " + ", ".join(
                    f"{r['typedesc'] or r['type']} ({r['type']})" for r in new[:2]), 8)
            planes = self.apply_filters(planes)
            self.update_tracking(planes)
            sel, _ = self.detail_target(planes)
            for i, p in enumerate(planes[:12]):
                self.lookups.want(p, 0 if p is sel else 1 + i)

            if AUTO_CYCLE_SECONDS and time.time() - self.last_touch > 60 \
                    and time.time() - self.last_cycle > AUTO_CYCLE_SECONDS:
                if self.view in TABS:
                    self.view = TABS[(TABS.index(self.view) + 1) % len(TABS)]
                self.last_cycle = time.time()

            self.draw(planes, trails, source, last_ok, error)
            self.present()
            fps = RADAR_FPS if self.view == "radar" and UI["sweep"] else 10
            clock.tick(min(fps, WIDE_FPS) if wide_view() and self.view == "radar" else fps)

            if self.args.screenshot and time.time() - start > self.args.shot_delay:
                pygame.image.save(self.screen, self.args.screenshot)
                return
