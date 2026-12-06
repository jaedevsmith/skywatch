"""Settings: display, filters, WiFi & power, on-screen keyboard."""
import os
import threading
import time

import pygame

from ..config import ACCENT, DIM, ELL, EMERG, GOOD, GRID, MIL, PANEL, PANEL2, SCREEN_W, TEXT
from ..state import CAT_GROUPS, FILT, MAX_ALT_STEPS, MIN_ALT_STEPS, UI
from ..system import device_info, nm_split, nmcli, run, wifi_status


class SettingsTab:
    """Settings: display, filters, WiFi & power, on-screen keyboard. Mixed into App (app.py)."""

    # ---------------------------------------------------------- system screen: wifi + power
    def open_system(self):
        self.view = "system"
        if time.time() - self.sys["scanned"] > 30 and not self.sys["busy"]:
            self.wifi_scan()

    def _bg(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def wifi_scan(self):
        def work():
            self.sys["busy"] = True
            self.sys["msg"] = "Scanning" + ELL
            r = nmcli(["-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "dev", "wifi", "list", "--rescan", "yes"], 30)
            nets = {}
            if r.returncode == 0:
                for line in r.stdout.splitlines():
                    f = nm_split(line)
                    if len(f) < 4 or not f[1]:
                        continue
                    inuse, ssid, sig, sec = f[0] == "*", f[1], int(f[2] or 0), f[3]
                    old = nets.get(ssid)
                    if not old or sig > old["signal"] or inuse:
                        nets[ssid] = {"ssid": ssid, "signal": sig, "secure": sec not in ("", "--"),
                                      "inuse": inuse or (old or {}).get("inuse", False)}
                self.sys["networks"] = sorted(nets.values(), key=lambda n: (not n["inuse"], -n["signal"]))
                self.sys["msg"] = f"Found {len(nets)} networks"
            else:
                self.sys["msg"] = "Scan failed: " + (r.stderr.strip().splitlines() or ["?"])[-1][:80]
            self.sys["status"] = wifi_status()
            self.sys["scanned"] = time.time()
            self.sys["busy"] = False
        self._bg(work)

    def wifi_pick(self, net):
        if net is None:                              # hidden network
            self.open_keyboard("Network name (SSID)", lambda ssid: self.open_keyboard(
                f"Password for {ssid} (leave empty if open)", lambda pw: self.wifi_connect(ssid, pw, True)))
        elif net["secure"]:
            self.open_keyboard(f"Password for {net['ssid']}", lambda pw: self.wifi_connect(net["ssid"], pw))
        else:
            self.wifi_connect(net["ssid"], "")

    def wifi_connect(self, ssid, pw, hidden=False):
        self.view = "system"

        def work():
            self.sys["busy"] = True
            self.sys["msg"] = f"Connecting to {ssid}" + ELL
            args = ["dev", "wifi", "connect", ssid] + (["password", pw] if pw else []) + \
                   (["hidden", "yes"] if hidden else [])
            r = nmcli(args, 60)
            if r.returncode == 0:
                self.sys["msg"] = f"Connected to {ssid}"
            else:
                err = (r.stderr or r.stdout).strip().splitlines() or ["unknown error"]
                self.sys["msg"] = "Failed: " + err[-1].replace("Error: ", "")[:90]
            time.sleep(2)
            self.sys["status"] = wifi_status()
            self.sys["busy"] = False
        self._bg(work)

    def power(self, action):
        c = self.sys["confirm"]
        if not c or c[0] != action or time.time() - c[1] > 4:
            self.sys["confirm"] = (action, time.time())       # first tap arms, second tap within 4 s fires
            return
        self.sys["confirm"] = None
        if action == "restart":
            os._exit(0)                                       # systemd restarts the app
        self.sys["power"] = "Shutting down" + ELL if action == "poweroff" else "Rebooting" + ELL

        def work():
            time.sleep(1.5)
            r = run(["sudo", "-n", "/usr/bin/systemctl", action], 20)
            if r.returncode != 0:
                self.sys["power"] = None
                self.sys["msg"] = f"{action} failed: " + (r.stderr.strip().splitlines() or ["?"])[-1][:80]
        self._bg(work)

    def draw_system(self, area):
        scr = self.screen
        pages = [("display", "DISPLAY"), ("filters", "FILTERS"), ("system", "WIFI & POWER")]
        for i, (key, label) in enumerate(pages):
            r = pygame.Rect(24 + i * 250, area.y + 8, 238, 40)
            on = self.sys_page == key
            pygame.draw.rect(scr, (0, 70, 95) if on else PANEL, r, border_radius=10)
            pygame.draw.rect(scr, ACCENT if on else GRID, r, 2 if on else 1, border_radius=10)
            self.text(label, "sb", TEXT if on else DIM, r.center, "center")
            self.hit(r, lambda k=key: setattr(self, "sys_page", k))
        body = pygame.Rect(area.x, area.y + 56, area.w, area.h - 56)
        {"display": self.draw_settings_display, "filters": self.draw_settings_filters,
         "system": self.draw_settings_system}[self.sys_page](body)

    @staticmethod
    def fmt_hour(h):
        return f"{(h % 12) or 12} {'AM' if h < 12 else 'PM'}"

    def draw_settings_display(self, area):
        x, y = 24, area.y + 10
        self.text("SCREEN", "sb", DIM, (x, y))
        y += 34
        for key, label in (("sweep", "Radar sweep"),
                           ("rings", "Range rings & mile labels"),
                           ("radar_ships", "Show the last few ships on the radar"),
                           ("quiet_auto", "Switch the radar to the clock & forecast when the sky is empty"),
                           ("iss", "ISS pass countdown banner"),
                           ("wx_wake", "Severe weather warnings wake it from sleep"),
                           ("ghost_ships", "Ghost ships on the Ships map (silent 1 hr+)")):
            self.checkbox(x, y, label, UI[key], lambda k=key: self.toggle(UI, k), font="m", maxw=560)
            y += 46
        rx, rw = 650, SCREEN_W - 650 - 24
        y = area.y + 10
        self.text("SLEEP", "sb", DIM, (rx, y))
        y += 32
        mins = UI["sleep_min"]
        sl = pygame.Rect(rx, y, rw // 2 - 6, 50)
        self.value_button(sl, "AUTO-SLEEP", f"after {mins} min idle" if mins else "Off", self.cycle_sleep, bool(mins))
        sn = pygame.Rect(sl.right + 12, y, rw - sl.w - 12, 50)
        pygame.draw.rect(self.screen, (30, 40, 90), sn, border_radius=8)
        self.text("SLEEP NOW", "mb", (190, 200, 255), sn.center, "center")
        self.hit(sn, lambda: self.go_to_sleep())
        y += 70
        self.checkbox(rx, y, "Sleep on a schedule", UI["sched"], lambda: self.toggle(UI, "sched"))
        y += 42
        on = UI["sched"]
        hours = list(range(24))
        a = pygame.Rect(rx, y, rw // 2 - 6, 50)
        self.value_button(a, "SLEEP AT", self.fmt_hour(UI["sched_start"]),
                          lambda: self.cycle(UI, "sched_start", hours), on)
        b = pygame.Rect(a.right + 12, y, rw - a.w - 12, 50)
        self.value_button(b, "WAKE AT", self.fmt_hour(UI["sched_end"]), lambda: self.cycle(UI, "sched_end", hours), on)
        y += 60
        for i, ln in enumerate(self.wrap("Tap a time to step it forward an hour. A touch during the schedule "
                                         "wakes it; it goes back to sleep after 2 idle minutes.", "xs", rw)):
            self.text(ln, "xs", DIM, (rx, y + i * 17))

    def draw_settings_filters(self, area):
        x, y = 24, area.y + 10
        self.text("SHOW THESE AIRCRAFT", "sb", DIM, (x, y))
        y += 34
        for key, label, _ in CAT_GROUPS:
            self.checkbox(x, y, label, FILT[key], lambda k=key: self.toggle(FILT, k), font="m")
            y += 46
        self.checkbox(x, y + 6, "Hide planes with no known route", FILT["no_route"],
                      lambda: self.toggle(FILT, "no_route"), font="m")
        rx, rw = 650, SCREEN_W - 650 - 24
        y = area.y + 10
        self.text("ALTITUDE", "sb", DIM, (rx, y))
        y += 32
        a = pygame.Rect(rx, y, rw // 2 - 6, 50)
        self.value_button(a, "LOWEST", f"{FILT['min_alt']:,} ft" if FILT["min_alt"] else "Ground",
                          lambda: self.cycle(FILT, "min_alt", MIN_ALT_STEPS))
        b = pygame.Rect(a.right + 12, y, rw - a.w - 12, 50)
        self.value_button(b, "HIGHEST", f"{FILT['max_alt']:,} ft", lambda: self.cycle(FILT, "max_alt", MAX_ALT_STEPS))
        y += 74
        for para in ("Emergencies, followed aircraft and the plane you're tracking always show, whatever the "
                     "filters.", "Categories come from each plane's own ADS-B broadcast. Some small planes don't "
                     "send one and land in Other / unknown."):
            for ln in self.wrap(para, "s", rw):
                self.text(ln, "s", DIM, (rx, y))
                y += 23
            y += 14

    def draw_settings_system(self, area):
        scr = self.screen
        sy = self.sys
        lx, lw = 24, 600
        self.text("WIFI", "sb", DIM, (lx, area.y + 12))
        self.text(sy["status"] or "Checking" + ELL, "s", TEXT, (lx + 60, area.y + 12), maxw=lw - 170)
        sc = pygame.Rect(lx + lw - 100, area.y + 4, 100, 36)
        pygame.draw.rect(scr, PANEL2, sc, border_radius=8)
        self.text("SCAN", "sb", ACCENT if not sy["busy"] else (60, 70, 85), sc.center, "center")
        if not sy["busy"]:
            self.hit(sc, self.wifi_scan)
        y = area.y + 46
        rows = list(sy["networks"][:5]) + [None]
        for net in rows:
            r = pygame.Rect(lx, y, lw, 48)
            pygame.draw.rect(scr, (0, 55, 75) if net and net["inuse"] else PANEL2, r, border_radius=8)
            if net:
                self.text(net["ssid"], "mb", TEXT, (r.x + 14, r.centery), "midleft", maxw=lw - 200)
                bars = 1 + min(3, net["signal"] // 25)
                for b in range(4):
                    h = 6 + b * 5
                    pygame.draw.rect(scr, ACCENT if b < bars else (60, 70, 85),
                                     (r.right - 150 + b * 9, r.centery + 10 - h, 6, h))
                tag = "connected" if net["inuse"] else ("locked" if net["secure"] else "open")
                self.text(tag, "xs", GOOD if net["inuse"] else DIM, (r.right - 14, r.centery), "midright")
            else:
                self.text("Other network (hidden SSID)" + ELL, "m", DIM, (r.x + 14, r.centery), "midleft")
            if not sy["busy"]:
                self.hit(r, lambda n=net: self.wifi_pick(n))
            y += 53
        self.text(sy["msg"], "s", GOOD if sy["msg"].startswith("Connected") else DIM, (lx, area.bottom - 24),
                  maxw=lw)

        rx, rw = 650, SCREEN_W - 650 - 24
        self.text("DEVICE", "sb", DIM, (rx, area.y + 12))
        info = device_info()
        yy = area.y + 42
        for i, (k, v) in enumerate(info):
            cx_ = rx + (i % 2) * (rw // 2)
            cy_ = yy + (i // 2) * 44
            self.text(k, "xs", DIM, (cx_, cy_))
            self.text(v, "sb", TEXT, (cx_, cy_ + 16), maxw=rw // 2 - 8)
        c = sy["confirm"] if sy["confirm"] and time.time() - sy["confirm"][1] < 4 else None
        btns = [("restart", "RESTART APP", PANEL2, ACCENT), ("reboot", "REBOOT", PANEL2, MIL),
                ("poweroff", "SHUT DOWN", (90, 20, 20), (255, 150, 150))]
        by = area.bottom - 3 * 60 + 4
        for action, label, bg, fg in btns:
            r = pygame.Rect(rx, by, rw, 52)
            armed = c and c[0] == action
            pygame.draw.rect(scr, EMERG if armed else bg, r, border_radius=10)
            self.text("TAP AGAIN TO CONFIRM" if armed else label, "mb", (255, 255, 255) if armed else fg,
                      r.center, "center")
            self.hit(r, lambda a=action: self.power(a))
            by += 60

    # ---------------------------------------------------------- on-screen keyboard
    KB_ROWS = ["1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"]
    KB_SYM = ["1234567890", "!@#$%^&*()", "-_=+[]{}\\|", ";:'\",.<>/?"]

    def open_keyboard(self, prompt, on_done, back="system", shift=False):
        self.kb = {"prompt": prompt, "text": "", "shift": shift, "sym": False, "show": True, "done": on_done,
                   "back": back}
        self.view = "keyboard"

    def draw_keyboard(self, area):
        scr, kb = self.screen, self.kb
        if not kb:
            self.view = "system"
            return
        self.text(kb["prompt"], "sb", DIM, (24, area.y + 10), maxw=900)
        field = pygame.Rect(24, area.y + 36, SCREEN_W - 48 - 120, 50)
        pygame.draw.rect(scr, PANEL2, field, border_radius=8)
        pygame.draw.rect(scr, ACCENT, field, 2, border_radius=8)
        shown = kb["text"] if kb["show"] else "*" * len(kb["text"])
        cur = "|" if int(time.time() * 2) % 2 else " "
        self.text(shown + cur, "lb", TEXT, (field.x + 12, field.centery), "midleft", maxw=field.w - 24)
        sh = pygame.Rect(field.right + 10, field.y, 110, 50)
        pygame.draw.rect(scr, PANEL2, sh, border_radius=8)
        self.text("HIDE" if kb["show"] else "SHOW", "sb", ACCENT, sh.center, "center")
        self.hit(sh, lambda: kb.update(show=not kb["show"]))

        def key(r, label, fn, bg=PANEL2, fg=TEXT, font="mb"):
            pygame.draw.rect(scr, bg, r, border_radius=8)
            self.text(label, font, fg, r.center, "center")
            self.hit(r, fn)

        def add(ch):
            kb["text"] += ch

        rows = self.KB_SYM if kb["sym"] else self.KB_ROWS
        y, kh, gap, W = area.y + 98, 60, 6, SCREEN_W - 40
        for ri, row in enumerate(rows):
            x = 20
            if ri == 3:
                sw_ = 120
                key(pygame.Rect(x, y, sw_, kh), "SHIFT", lambda: kb.update(shift=not kb["shift"]),
                    (0, 70, 95) if kb["shift"] else PANEL2, ACCENT, "sb")
                x += sw_ + gap
                kw = (W - 2 * (sw_ + gap) - (len(row) - 1) * gap) / len(row)
            else:
                kw = (W - (len(row) - 1) * gap) / len(row)
            for ch in row:
                c = ch.upper() if kb["shift"] and not kb["sym"] else ch
                key(pygame.Rect(int(x), y, int(kw), kh), c, lambda c=c: add(c))
                x += kw + gap
            if ri == 3:
                key(pygame.Rect(int(x), y, 120, kh), "DEL", lambda: kb.update(text=kb["text"][:-1]),
                    PANEL2, ACCENT, "sb")
            y += kh + gap
        x = 20
        bottom = [(110, "ABC" if kb["sym"] else "?123", lambda: kb.update(sym=not kb["sym"]), PANEL2, ACCENT)]
        if kb["sym"]:
            bottom += [(70, "`", lambda: add("`"), PANEL2, TEXT), (70, "~", lambda: add("~"), PANEL2, TEXT)]
        rest = W - sum(b[0] for b in bottom) - 2 * 150 - (len(bottom) + 2) * gap
        bottom += [(rest, "space", lambda: add(" "), PANEL2, DIM),
                   (150, "CANCEL", lambda: (setattr(self, "view", kb["back"]), setattr(self, "kb", None)),
                    PANEL2, DIM),
                   (150, "DONE", lambda: self._kb_done(), (0, 90, 120), TEXT)]
        for w_, label, fn, bg, fg in bottom:
            key(pygame.Rect(int(x), y, int(w_), kh), label, fn, bg, fg, "sb")
            x += w_ + gap

    def _kb_done(self):
        kb = self.kb
        self.kb = None
        self.view = kb["back"]
        kb["done"](kb["text"])
