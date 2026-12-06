"""SQLite history of every plane that passes over home."""
import math
import os
import queue
import sqlite3
import threading
import time

from .config import LOG_DB, PASS_GAP


# ------------------------------------------------------------------ logbook (sightings history)
class Logbook(threading.Thread):
    """SQLite history of every plane that passes over home. All DB work happens on this thread."""
    SCHEMA = """
    CREATE TABLE IF NOT EXISTS passes(id INTEGER PRIMARY KEY, hex TEXT, reg TEXT, callsign TEXT, airline TEXT,
        type TEXT, typedesc TEXT, category TEXT, mil INTEGER, first_seen REAL, last_seen REAL, min_dist REAL,
        min_alt INTEGER, min_slant REAL, orig TEXT, dest TEXT, orig_dist REAL, dest_dist REAL, day TEXT);
    CREATE INDEX IF NOT EXISTS passes_day ON passes(day);
    CREATE INDEX IF NOT EXISTS passes_hex ON passes(hex, last_seen);
    CREATE TABLE IF NOT EXISTS types(type TEXT PRIMARY KEY, typedesc TEXT, first_seen REAL, example TEXT);
    """

    def __init__(self):
        super().__init__(daemon=True)
        self.q = queue.Queue()
        self.events = queue.Queue()
        self.want_stats = threading.Event()
        self.stats = None
        self.started = time.time()
        self.batches = 0

    def run(self):
        os.makedirs(os.path.dirname(LOG_DB), exist_ok=True)
        db = sqlite3.connect(LOG_DB)
        db.executescript(self.SCHEMA)
        self.fresh = db.execute("SELECT COUNT(*) FROM types").fetchone()[0] == 0
        self.active = {h: {"id": i, "last": ls, "slant": ms, "orig": o}
                       for h, i, ls, ms, o in db.execute(
                           "SELECT hex, id, last_seen, min_slant, orig FROM passes WHERE last_seen > ?",
                           (time.time() - PASS_GAP,))}
        stats_at = 0
        while True:
            try:
                item = self.q.get(timeout=2)
            except queue.Empty:
                item = None
            try:
                if item:
                    self._log(db, *item)
                if self.want_stats.is_set() and time.time() - stats_at > 15:
                    self.stats = self._stats(db)
                    stats_at = time.time()
                    self.want_stats.clear()
            except Exception as e:  # noqa: BLE001 - never let the logbook take the display down
                print("logbook error:", e)

    def _log(self, db, t, rows):
        day = time.strftime("%Y-%m-%d", time.localtime(t))
        new_types = []
        for r in rows:
            slant = math.hypot(r["dist"] * 5280, r["alt"] or 0)
            a = self.active.get(r["hex"])
            if a and t - a["last"] < PASS_GAP:
                a["last"] = t
                sets, args = ["last_seen=?"], [t]
                if slant < a["slant"]:
                    a["slant"] = slant
                    sets += ["min_dist=?", "min_alt=?", "min_slant=?"]
                    args += [r["dist"], r["alt"], slant]
                if r["orig"] and not a["orig"]:
                    a["orig"] = r["orig"]
                    sets += ["orig=?", "dest=?", "orig_dist=?", "dest_dist=?", "airline=?"]
                    args += [r["orig"], r["dest"], r["orig_dist"], r["dest_dist"], r["airline"]]
                if r["type"]:
                    sets += ["type=COALESCE(NULLIF(type,''),?)", "typedesc=COALESCE(NULLIF(typedesc,''),?)"]
                    args += [r["type"], r["typedesc"]]
                db.execute(f"UPDATE passes SET {', '.join(sets)} WHERE id=?", args + [a["id"]])
            else:
                cur = db.execute(
                    "INSERT INTO passes(hex, reg, callsign, airline, type, typedesc, category, mil, first_seen, "
                    "last_seen, min_dist, min_alt, min_slant, orig, dest, orig_dist, dest_dist, day) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (r["hex"], r["reg"], r["callsign"], r["airline"], r["type"], r["typedesc"], r["category"],
                     int(r["mil"]), t, t, r["dist"], r["alt"], slant, r["orig"], r["dest"], r["orig_dist"],
                     r["dest_dist"], day))
                self.active[r["hex"]] = {"id": cur.lastrowid, "last": t, "slant": slant, "orig": r["orig"]}
            if r["type"]:
                cur = db.execute("INSERT OR IGNORE INTO types(type, typedesc, first_seen, example) VALUES (?,?,?,?)",
                                 (r["type"], r["typedesc"], t, r["reg"] or r["callsign"]))
                if cur.rowcount:
                    new_types.append(r)
                elif r["typedesc"]:
                    db.execute("UPDATE types SET typedesc=? WHERE type=? AND COALESCE(typedesc,'')=''",
                               (r["typedesc"], r["type"]))
        db.commit()
        self.batches += 1
        quiet_start = self.batches <= 1 or (self.fresh and time.time() - self.started < 600)
        if new_types and not quiet_start:
            self.events.put(new_types)
        for h in [h for h, a in self.active.items() if t - a["last"] > PASS_GAP]:
            del self.active[h]

    def _stats(self, db):
        q = lambda sql, *a: db.execute(sql, a).fetchall()   # noqa: E731
        today = time.strftime("%Y-%m-%d")
        st = {"today": today}
        st["today_count"], st["today_types"], st["today_mil"] = q(
            "SELECT COUNT(*), COUNT(DISTINCT NULLIF(type,'')), COALESCE(SUM(mil),0) FROM passes WHERE day=?",
            today)[0]
        hours = dict(q("SELECT strftime('%H', first_seen, 'unixepoch', 'localtime'), COUNT(*) FROM passes "
                       "WHERE day=? GROUP BY 1", today))
        st["busiest_hour"] = int(max(hours, key=hours.get)) if hours else None
        per_day = dict(q("SELECT day, COUNT(*) FROM passes WHERE first_seen > ? GROUP BY day",
                         time.time() - 15 * 86400))
        st["days"] = [(time.strftime("%Y-%m-%d", time.localtime(time.time() - i * 86400)),) for i in range(13, -1, -1)]
        st["days"] = [(d, per_day.get(d, 0)) for (d,) in st["days"]]
        st["total"], st["since"] = q("SELECT COUNT(*), MIN(first_seen) FROM passes")[0]
        cols = "COALESCE(NULLIF(callsign,''), reg, hex), type, min_dist, min_alt, first_seen, orig, dest, " \
               "orig_dist, dest_dist"
        st["closest"] = (q(f"SELECT {cols} FROM passes WHERE min_alt > 0 ORDER BY min_slant LIMIT 1") or [None])[0]
        st["far_orig"] = (q(f"SELECT {cols} FROM passes WHERE orig_dist IS NOT NULL ORDER BY orig_dist DESC LIMIT 1")
                          or [None])[0]
        st["far_dest"] = (q(f"SELECT {cols} FROM passes WHERE dest_dist IS NOT NULL ORDER BY dest_dist DESC LIMIT 1")
                          or [None])[0]
        st["types_total"] = q("SELECT COUNT(*) FROM types")[0][0]
        st["newest"] = q("SELECT type, typedesc, first_seen FROM types ORDER BY first_seen DESC LIMIT 6")
        st["top_types"] = q("SELECT type, MAX(typedesc), COUNT(*) FROM passes WHERE type != '' "
                            "GROUP BY type ORDER BY 3 DESC LIMIT 6")
        st["top_airlines"] = q("SELECT COALESCE(MAX(airline), substr(callsign,1,3)), COUNT(*) FROM passes "
                               "WHERE day=? AND callsign GLOB '[A-Z][A-Z][A-Z][0-9]*' GROUP BY substr(callsign,1,3) "
                               "ORDER BY 2 DESC LIMIT 5", today)
        return st
