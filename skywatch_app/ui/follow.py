"""FOLLOW tab and aircraft tracking."""
import re
import time

import pygame

from .. import config
from ..config import (
    ACCENT,
    DIM,
    ELL,
    EMERG,
    FOLLOW_POLL_SECONDS,
    GOOD,
    GRID,
    HOME_LAT,
    HOME_LON,
    PANEL2,
    SCREEN_W,
    TEXT,
    TRACK_LOST_MINUTES,
)
from ..geo import bearing_deg, cardinal, haversine_mi
from ..state import (
    CENTER,
    FEED_WAKE,
    FOLLOW,
    GOLD,
    STAR,
    STAR_OPEN,
    TRACK_SAVED,
    follow_key,
    is_followed_raw,
    save_settings,
)
from ..ships import fmt_age


class FollowTab:
    """FOLLOW tab and aircraft tracking. Mixed into App (app.py)."""

    # ---------------------------------------------------------- follow / tracking
    def followed(self, p):
        memo = self._followed_memo
        if memo is None:
            return is_followed_raw(p.get("reg"), p.get("hex"))
        key = (p.get("reg"), p.get("hex"))
        f = memo.get(key)
        if f is None:
            f = memo[key] = is_followed_raw(*key)
        return f

    def toggle_follow(self, p):
        reg = (p.get("reg") or (self.lookups.aircraft.get(p["hex"]) or {}).get("reg") or "").upper()
        if self.followed(p):
            FOLLOW["list"] = [e for e in FOLLOW["list"]
                              if not ((reg and (e.get("reg") or "").upper() == reg) or e.get("hex") == p["hex"])]
            self.show_toast(f"Stopped following {reg or p['hex'].upper()}")
        else:
            e = {"reg": reg, "hex": p["hex"]}
            FOLLOW["list"].append(e)
            self.follow.check_now(e)
            self.show_toast(f"Following {reg or p['hex'].upper()}. It'll be tracked whenever it's flying")
        save_settings()

    def add_follow(self, text):
        t = text.strip().replace(" ", "")
        if not t:
            return
        if re.fullmatch(r"[0-9A-Fa-f]{6}", t) and not t.upper().startswith("N"):
            e = {"reg": "", "hex": t.lower()}
        else:
            e = {"reg": t.upper(), "hex": ""}
        if follow_key(e) not in {follow_key(x) for x in FOLLOW["list"]}:
            FOLLOW["list"].append(e)
            save_settings()
            self.follow.check_now(e)
        self.show_toast(f"Following {follow_key(e)}")

    def remove_follow(self, key):
        c = self.follow_confirm
        if not c or c[0] != key or time.time() - c[1] > 4:
            self.follow_confirm = (key, time.time())
            return
        self.follow_confirm = None
        FOLLOW["list"] = [e for e in FOLLOW["list"] if follow_key(e) != key]
        if self.track and self.track["key"] == key:
            self.stop_track(manual=True)
        save_settings()

    def start_track(self, key, ac):
        if not self.track:
            TRACK_SAVED.clear()
            TRACK_SAVED.update(CENTER)
        hx = (ac.get("hex") or "").lower()
        label = key
        self.track = {"key": key, "hex": hx, "label": label, "started": time.time(), "last": time.time()}
        CENTER.update(lat=ac["lat"], lon=ac["lon"], name=f"{STAR} {label}")
        FEED_WAKE.set()
        self.view = "radar"
        self.selected = hx
        self.move_mode = False
        self.show_toast(f"{label} is flying - tracking it")

    def stop_track(self, manual=False, reason="", quiet=False):
        t = self.track
        if not t:
            return
        if manual:      # don't yank the view to another plane that's already up; re-arm after they land
            now = time.time()
            self.track_dismissed[t["key"]] = now
            for k, st in self.follow.status.items():
                if st.get("airborne"):
                    self.track_dismissed[k] = now
        self.track = None
        if TRACK_SAVED:
            CENTER.update(TRACK_SAVED)
            TRACK_SAVED.clear()
        FEED_WAKE.set()
        self.selected = None
        if not quiet:
            self.show_toast(f"Stopped tracking {t['label']}" + (f" - {reason}" if reason else ""))

    def update_tracking(self, planes):
        now = time.time()
        st = self.follow.status
        for k in list(self.track_dismissed):      # re-arm once the plane has landed (or after 6 h)
            s = st.get(k)
            if (s and s["checked"] > self.track_dismissed[k] + 5 and not s["airborne"]) \
                    or now - self.track_dismissed[k] > 6 * 3600:
                del self.track_dismissed[k]
        if not self.track:
            if FOLLOW["auto"] and not self.move_mode:
                for e in FOLLOW["list"]:
                    k = follow_key(e)
                    s = st.get(k)
                    if s and s["airborne"] and s["ac"] and k not in self.track_dismissed:
                        self.start_track(k, s["ac"])
                        break
            return
        t = self.track
        p = next((q for q in planes if q["hex"] == t["hex"]), None)
        if p:
            t["last"] = now
            if p["dist"] > config.RANGE_MI * 0.35:                 # step the map along with the plane
                CENTER.update(lat=p["lat"], lon=p["lon"])
                FEED_WAKE.set()
        else:
            s = st.get(t["key"])
            if s and s["checked"] > t["started"] + 20 and not s["airborne"]:
                self.stop_track(reason="landed")
                return
            if s and s["airborne"] and s["ac"] and s["checked"] > t.get("moved", 0):
                CENTER.update(lat=s["ac"]["lat"], lon=s["ac"]["lon"])
                t["moved"] = s["checked"]
                t["last"] = max(t["last"], s["checked"])
                FEED_WAKE.set()
            if now - t["last"] > TRACK_LOST_MINUTES * 60:
                self.stop_track(reason="signal lost")
                return
        self.selected = t["hex"]

    def draw_follow(self, area):
        scr = self.screen
        st = self.follow.status
        self.text("FOLLOWING", "sb", DIM, (24, area.y + 14))
        self.text(f"{len(FOLLOW['list'])} aircraft, checked worldwide every {FOLLOW_POLL_SECONDS}s", "s", DIM,
                  (150, area.y + 15))
        cb = pygame.Rect(SCREEN_W - 360, area.y + 10, 24, 24)
        on = FOLLOW["auto"]
        pygame.draw.rect(scr, (0, 90, 120) if on else PANEL2, cb, border_radius=5)
        pygame.draw.rect(scr, ACCENT if on else GRID, cb, 2, border_radius=5)
        if on:
            pygame.draw.lines(scr, (255, 255, 255), False,
                              [(cb.x + 5, cb.y + 12), (cb.x + 10, cb.y + 17), (cb.x + 19, cb.y + 6)], 3)
        lr = self.text("Auto-track when airborne", "sb", TEXT if on else DIM, (cb.right + 8, cb.centery), "midleft")
        self.hit(pygame.Rect(cb.x - 6, cb.y - 8, lr.right - cb.x + 12, 40),
                 lambda: (FOLLOW.update(auto=not FOLLOW["auto"]), save_settings()))

        entries = FOLLOW["list"]
        row_h, y0 = 64, area.y + 46
        per = (area.h - 46 - 70) // row_h
        pages = max(1, (len(entries) + per - 1) // per)
        self.follow_page = min(self.follow_page, pages - 1)
        if not entries:
            self.text(f"Nothing followed yet. Tap {STAR_OPEN} FOLLOW on any plane's detail card,", "m", DIM,
                      (SCREEN_W // 2, area.y + 160), "center")
            self.text("or add a tail number below.", "m", DIM, (SCREEN_W // 2, area.y + 192), "center")
        y = y0
        for e in entries[self.follow_page * per:(self.follow_page + 1) * per]:
            k = follow_key(e)
            s = st.get(k)
            r = pygame.Rect(16, y, SCREEN_W - 32, row_h - 8)
            tracking = self.track and self.track["key"] == k
            pygame.draw.rect(scr, (60, 48, 10) if tracking else PANEL2, r, border_radius=10)
            self.text(STAR, "lb", GOLD, (r.x + 14, r.centery), "midleft")
            self.text(k, "mb", TEXT, (r.x + 50, r.y + 6))
            if s is None:
                info, col = "Checking" + ELL, DIM
            elif s["airborne"] and s["ac"]:
                a = s["ac"]
                d = haversine_mi(HOME_LAT, HOME_LON, a["lat"], a["lon"])
                b = cardinal(bearing_deg(HOME_LAT, HOME_LON, a["lat"], a["lon"]))
                alt = a.get("alt_baro")
                alt = f"{alt:,} ft" if isinstance(alt, (int, float)) else ""
                fl = (a.get("flight") or "").strip()
                info = "  ".join(x for x in ["In the air", fl if fl != k else "", a.get("t") or "", alt,
                                              f"{d:,.0f} mi {b} of home"] if x)
                col = GOOD
            else:
                la = s.get("last_air")
                info = "Not flying" + (f"   last seen airborne {fmt_age(time.time() - la)}" if la else "")
                col = DIM
            self.text(info, "s", col, (r.x + 50, r.y + 33), maxw=r.w - 330)
            bx = r.right - 10
            rm = pygame.Rect(bx - 120, r.y + 8, 120, r.h - 16)
            armed = self.follow_confirm and self.follow_confirm[0] == k and time.time() - self.follow_confirm[1] < 4
            pygame.draw.rect(scr, EMERG if armed else (70, 25, 25), rm, border_radius=8)
            self.text("CONFIRM" if armed else "REMOVE", "sb", (255, 220, 220), rm.center, "center")
            self.hit(rm, lambda k=k: self.remove_follow(k))
            if tracking:
                tb = pygame.Rect(rm.x - 130, rm.y, 120, rm.h)
                pygame.draw.rect(scr, (90, 70, 10), tb, border_radius=8)
                self.text("STOP", "sb", GOLD, tb.center, "center")
                self.hit(tb, lambda: self.stop_track(manual=True))
            elif s and s["airborne"] and s["ac"]:
                tb = pygame.Rect(rm.x - 130, rm.y, 120, rm.h)
                pygame.draw.rect(scr, (0, 90, 120), tb, border_radius=8)
                self.text("TRACK", "sb", TEXT, tb.center, "center")
                self.hit(tb, lambda k=k, a=s["ac"]: (self.stop_track(quiet=True), self.start_track(k, a)))
            y += row_h
        by = area.bottom - 60
        add = pygame.Rect(16, by, 380, 52)
        pygame.draw.rect(scr, (0, 90, 120), add, border_radius=10)
        pygame.draw.rect(scr, ACCENT, add, 2, border_radius=10)
        self.text("+ ADD TAIL NUMBER", "mb", TEXT, add.center, "center")
        self.hit(add, lambda: self.open_keyboard("Tail number (e.g. N942DZ) or 6-character ICAO hex",
                                                 self.add_follow, back="follow", shift=True))
        if pages > 1:
            for d, bx2, lbl in ((-1, 420, "PREV"), (1, 640, "NEXT")):
                b = pygame.Rect(bx2, by, 110, 52)
                ok = 0 <= self.follow_page + d < pages
                pygame.draw.rect(scr, PANEL2, b, border_radius=10)
                self.text(lbl, "sb", ACCENT if ok else (60, 70, 85), b.center, "center")
                if ok:
                    self.hit(b, lambda d=d: setattr(self, "follow_page", self.follow_page + d))
            self.text(f"{self.follow_page + 1} / {pages}", "s", DIM, (585, by + 26), "center")
