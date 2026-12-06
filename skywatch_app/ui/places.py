"""Places / location picker."""

import pygame

from ..config import (
    ACCENT,
    DIM,
    GRID,
    HOME,
    HOME_LAT,
    HOME_LON,
    HOME_NAME,
    PANEL,
    PANEL2,
    PLACES,
    TEXT,
    US_AIRPORTS,
    WORLD_AIRPORTS,
)
from ..state import CENTER


class PlacesTab:
    """Places / location picker. Mixed into App (app.py)."""

    # ---------------------------------------------------------- places / location view
    def draw_places(self, area):
        scr = self.screen
        self.text("LOCATION", "sb", DIM, (24, area.y + 12))
        self.text(f"Centered on {CENTER['name']}   ({CENTER['lat']:.4f}, {CENTER['lon']:.4f})",
                  "s", TEXT, (130, area.y + 12), maxw=860)
        groups = [("LOCAL", [(HOME_NAME, HOME_LAT, HOME_LON)] + list(PLACES)),
                  ("US AIRPORTS", US_AIRPORTS), ("WORLD AIRPORTS", WORLD_AIRPORTS)]
        for gi, (gname, _) in enumerate(groups):
            r = pygame.Rect(24 + gi * 250, area.y + 42, 238, 44)
            on = gi == self.place_group
            pygame.draw.rect(scr, (0, 70, 95) if on else PANEL, r, border_radius=10)
            pygame.draw.rect(scr, ACCENT if on else GRID, r, 2 if on else 1, border_radius=10)
            self.text(gname, "sb", TEXT if on else DIM, r.center, "center")
            self.hit(r, lambda gi=gi: (setattr(self, "place_group", gi), setattr(self, "place_page", 0)))
        places = groups[self.place_group][1]
        cols, rows_, bw, bh, gap = 3, 4, 318, 54, 10
        per = cols * rows_
        pages = max(1, (len(places) + per - 1) // per)
        self.place_page = min(self.place_page, pages - 1)
        x0, y0 = 24, area.y + 100
        for k, (name, lat, lon) in enumerate(places[self.place_page * per:(self.place_page + 1) * per]):
            r = pygame.Rect(x0 + (k % cols) * (bw + gap), y0 + (k // cols) * (bh + gap), bw, bh)
            here = abs(lat - CENTER["lat"]) < 1e-4 and abs(lon - CENTER["lon"]) < 1e-4
            pygame.draw.rect(scr, (0, 70, 95) if here else PANEL2, r, border_radius=10)
            pygame.draw.rect(scr, ACCENT if here else GRID, r, 2 if here else 1, border_radius=10)
            self.text(name, "mb", HOME if name == HOME_NAME else TEXT, r.center, "center", maxw=bw - 20)
            self.hit(r, lambda n=name, la=lat, lo=lon: self.go_place(n.split("  ")[-1] if "  " in n else n, la, lo))
        by = area.bottom - 62
        mv = pygame.Rect(24, by, 410, 54)
        pygame.draw.rect(scr, (0, 90, 120), mv, border_radius=10)
        pygame.draw.rect(scr, ACCENT, mv, 2, border_radius=10)
        self.text("TAP THE MAP TO MOVE", "mb", TEXT, mv.center, "center")
        self.hit(mv, self.start_move)
        for d, bx, lbl in ((-1, 450, "PREV"), (1, 690, "NEXT")):
            b = pygame.Rect(bx, by, 110, 54)
            ok = 0 <= self.place_page + d < pages
            pygame.draw.rect(scr, PANEL2, b, border_radius=10)
            self.text(lbl, "sb", ACCENT if ok else (60, 70, 85), b.center, "center")
            if ok:
                self.hit(b, lambda d=d: setattr(self, "place_page", self.place_page + d))
        self.text(f"{self.place_page + 1} / {pages}", "s", DIM, (625, by + 27), "center")
        bk = pygame.Rect(816, by, 184, 54)
        pygame.draw.rect(scr, PANEL2, bk, border_radius=10)
        self.text("BACK", "mb", DIM, bk.center, "center")
        self.hit(bk, lambda: setattr(self, "view", "radar"))
