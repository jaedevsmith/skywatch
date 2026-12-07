"""Command line entry point."""
import argparse
import os

import pygame

from .state import load_settings
from .ui.common import VIEWS
from .app import App


def main():
    ap = argparse.ArgumentParser(description="SkyWatch aircraft tracker")
    ap.add_argument("--windowed", action="store_true", help="run in a window instead of fullscreen")
    ap.add_argument("--kms", action="store_true", help="use SDL's KMS driver instead of /dev/fb0")
    ap.add_argument("--demo", action="store_true", help="fake aircraft, for testing")
    ap.add_argument("--web", type=int, metavar="PORT", nargs="?", const=8080,
                    default=int(os.environ.get("SKYWATCH_WEB_PORT", 0) or 0) or None,
                    help="headless: serve the screen to browsers on this port (default 8080); used by Docker")
    ap.add_argument("--view", choices=VIEWS + ["places"], default="wxmap", help="starting view")
    ap.add_argument("--move", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--screenshot", help=argparse.SUPPRESS)
    ap.add_argument("--shot-delay", type=float, default=6, help=argparse.SUPPRESS)
    args = ap.parse_args()
    load_settings()
    try:
        app = App(args)
        if args.web:            # the mobile web UI's JSON API, next to the classic stream
            from .api import WebApi
            app.fb.api = WebApi(app)
        app.move_mode = args.move
        app.run()
    except KeyboardInterrupt:
        pass
    finally:
        pygame.quit()
