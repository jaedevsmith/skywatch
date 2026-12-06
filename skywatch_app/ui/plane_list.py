"""LIST tab."""

import pygame

from ..config import ACCENT, DIM, EMERG, MIL, PANEL, PANEL2, SCREEN_W, TEXT
from ..geo import cardinal
from ..fmt import alt_color, alt_text_color, fmt_alt, fmt_speed, label_of
from ..state import GOLD, STAR


class ListTab:
    """LIST tab. Mixed into App (app.py)."""

    # ---------------------------------------------------------- list view
    def draw_list(self, planes, area):
        scr = self.screen
        cols = [("CALLSIGN", 22), ("TYPE", 190), ("ROUTE", 290), ("ALTITUDE", 500),
                ("SPEED", 660), ("DIST", 790), ("DIR", 905)]
        hy = area.y + 8
        for name, x in cols:
            self.text(name, "sb", DIM, (x, hy))
        pygame.draw.line(scr, PANEL2, (10, hy + 28), (SCREEN_W - 10, hy + 28), 2)
        row_h = 46
        y = hy + 34
        max_rows = (area.bottom - y) // row_h
        for i, p in enumerate(planes[:max_rows]):
            r = pygame.Rect(10, y, SCREEN_W - 20, row_h - 4)
            if p["emerg"]:
                pygame.draw.rect(scr, (90, 12, 12), r, border_radius=6)
            elif p["hex"] == self.selected:
                pygame.draw.rect(scr, (0, 55, 75), r, border_radius=6)
            elif i % 2 == 0:
                pygame.draw.rect(scr, PANEL, r, border_radius=6)
            col = alt_color(p)
            pygame.draw.rect(scr, col, (r.x + 2, r.y + 8, 5, r.h - 16), border_radius=2)
            name_col = EMERG if p["emerg"] else (MIL if p["mil"] else TEXT)
            cy = r.centery
            self.text((STAR + " " if self.followed(p) else "") + label_of(p), "mb",
                      GOLD if self.followed(p) and not p["emerg"] else name_col, (cols[0][1], cy), "midleft", maxw=160)
            self.text(p["type"] or "?", "m", TEXT, (cols[1][1], cy), "midleft", maxw=95)
            self.text(self.route_codes(p) or "-", "m", ACCENT, (cols[2][1], cy), "midleft", maxw=200)
            self.text(fmt_alt(p), "m", alt_text_color(p), (cols[3][1], cy), "midleft")
            self.text(fmt_speed(p), "m", TEXT, (cols[4][1], cy), "midleft")
            self.text(f"{p['dist']:.1f} mi", "m", TEXT, (cols[5][1], cy), "midleft")
            self.text(cardinal(p["brg"]), "m", TEXT, (cols[6][1], cy), "midleft")
            self.hit(r, lambda p=p: self.select(p))
            y += row_h
        if not planes:
            self.text("No aircraft in range", "lb", DIM, area.center, "center")
        elif len(planes) > max_rows:
            self.text(f"+{len(planes) - max_rows} more farther out", "s", DIM,
                      (SCREEN_W // 2, area.bottom - 4), "midbottom")
