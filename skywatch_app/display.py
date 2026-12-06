"""Pi console output: the Linux framebuffer and the USB touchscreen."""
import os
import re
import threading
import time

import pygame

from .config import SCREEN_H, SCREEN_W


# ------------------------------------------------------------------ framebuffer + touch (Pi console mode)
FB_PATH = "/dev/fb0"


class FrameBuffer:
    """Writes finished frames straight to the Linux framebuffer. No X, Wayland or GPU needed."""

    def __init__(self, path=FB_PATH):
        sysd = "/sys/class/graphics/" + os.path.basename(path)

        def rd(name, default):
            try:
                with open(os.path.join(sysd, name)) as f:
                    return f.read().strip()
            except OSError:
                return default

        vw, vh = (int(v) for v in rd("virtual_size", f"{SCREEN_W},{SCREEN_H}").split(","))
        m = re.search(r"(\d+)x(\d+)", rd("modes", ""))
        self.size = (int(m.group(1)), int(m.group(2))) if m else (vw, vh)
        self.bpp = int(rd("bits_per_pixel", "32"))
        self.stride = int(rd("stride", str(vw * self.bpp // 8)))
        self.f = open(path, "r+b", buffering=0)
        self.tmp16 = pygame.Surface(self.size, 0, 16) if self.bpp == 16 else None
        print(f"framebuffer {path}: {self.size[0]}x{self.size[1]} {self.bpp}bpp stride {self.stride}")
        try:   # stop the console cursor blinking through the picture (works when run as root)
            with open("/sys/class/graphics/fbcon/cursor_blink", "w") as f:
                f.write("0")
        except OSError:
            pass

    def blank(self, off):
        """Turn the HDMI output off/on via the fbdev blank control (service makes it writable)."""
        try:
            with open("/sys/class/graphics/" + os.path.basename(FB_PATH) + "/blank", "w") as f:
                f.write("1" if off else "0")
            return True
        except OSError as e:
            print("display blank not available (screen will just go black):", e)
            return False

    def show(self, surf):
        if surf.get_size() != self.size:
            surf = pygame.transform.smoothscale(surf, self.size)
        if self.bpp == 16:
            self.tmp16.blit(surf, (0, 0))
            data, pitch = self.tmp16.get_buffer().raw, self.tmp16.get_pitch()
        else:
            data, pitch = pygame.image.tobytes(surf, "BGRA"), self.size[0] * 4
        if pitch == self.stride:
            self.f.seek(0)
            self.f.write(data)
        else:
            row = self.size[0] * self.bpp // 8
            for y in range(self.size[1]):
                self.f.seek(y * self.stride)
                self.f.write(data[y * pitch:y * pitch + row])


class TouchReader(threading.Thread):
    """Reads the USB touchscreen directly via evdev and queues ("down"|"move"|"up", x, y), x/y in 0..1."""

    def __init__(self, q):
        super().__init__(daemon=True)
        self.q = q

    @staticmethod
    def _find():
        import evdev
        from evdev import ecodes as e
        for path in evdev.list_devices():
            d = evdev.InputDevice(path)
            caps = d.capabilities()
            absc = [c[0] if isinstance(c, tuple) else c for c in caps.get(e.EV_ABS, [])]
            keys = caps.get(e.EV_KEY, [])
            if (e.ABS_X in absc or e.ABS_MT_POSITION_X in absc) and (e.BTN_TOUCH in keys or e.BTN_LEFT in keys):
                return d
            d.close()
        return None

    def run(self):
        try:
            from evdev import ecodes as e
        except ImportError:
            print("python3-evdev not installed - touch disabled (sudo apt install python3-evdev)")
            return
        while True:
            try:
                dev = self._find()
                if not dev:
                    time.sleep(5)
                    continue
                print("touchscreen:", dev.name, dev.path)
                ai = {code: info for code, info in dev.capabilities(absinfo=True)[e.EV_ABS]}

                def norm(code, v):
                    i = ai[code]
                    return (v - i.min) / float((i.max - i.min) or 1)

                x = y = None
                pending = None          # "down" / "up" waiting for the end of this report
                held = moved = False
                for ev in dev.read_loop():
                    if ev.type == e.EV_ABS:
                        if ev.code in (e.ABS_X, e.ABS_MT_POSITION_X):
                            x = norm(ev.code, ev.value)
                            moved = True
                        elif ev.code in (e.ABS_Y, e.ABS_MT_POSITION_Y):
                            y = norm(ev.code, ev.value)
                            moved = True
                    elif ev.type == e.EV_KEY and ev.code in (e.BTN_TOUCH, e.BTN_LEFT):
                        pending = "down" if ev.value else "up"
                    elif ev.type == e.EV_SYN and ev.code == e.SYN_REPORT and x is not None and y is not None:
                        pt = (min(max(x, 0), 1), min(max(y, 0), 1))
                        if pending == "down" and not held:
                            held = True
                            self.q.put(("down",) + pt)
                        elif pending == "up" and held:
                            held = False
                            self.q.put(("up",) + pt)
                        elif held and moved:
                            self.q.put(("move",) + pt)
                        pending, moved = None, False
            except Exception as ex:  # noqa: BLE001 - unplugged etc.; keep retrying
                print("touch error:", ex)
                time.sleep(3)
