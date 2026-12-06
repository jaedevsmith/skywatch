"""System helpers: WiFi, power, device info."""
import os
import subprocess
import time

from .config import DEG


# ------------------------------------------------------------------ system helpers (wifi, power, info)
def run(args, timeout=20):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except Exception as e:  # noqa: BLE001
        return subprocess.CompletedProcess(args, 1, "", str(e))


def nmcli(args, timeout=20):
    """nmcli via passwordless sudo (install.sh sets that up), falling back to plain nmcli."""
    r = run(["sudo", "-n", "/usr/bin/nmcli"] + args, timeout)
    if r.returncode != 0 and ("sudo" in r.stderr or "password" in r.stderr or "No such file" in r.stderr):
        r = run(["nmcli"] + args, timeout)
    return r


def nm_split(line):
    """Split nmcli -t output on unescaped colons."""
    out, cur, esc = [], "", False
    for ch in line:
        if esc:
            cur += ch
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def wifi_status():
    r = run(["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL", "dev", "wifi"], 10)
    for line in r.stdout.splitlines():
        f = nm_split(line)
        if len(f) >= 3 and f[0] == "yes":
            return f"Connected to {f[1]}  ({f[2]}%)"
    return "Not connected to WiFi" if r.returncode == 0 else "WiFi status unavailable"


_info_cache = [0.0, []]


def device_info():
    if time.time() - _info_cache[0] < 5:
        return _info_cache[1]
    ip = (run(["hostname", "-I"], 5).stdout.split() or ["-"])[0]
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            t = int(f.read()) / 1000
        temp = f"{t:.0f}{DEG}C / {t * 9 / 5 + 32:.0f}{DEG}F"
    except (OSError, ValueError):
        temp = "-"
    try:
        with open("/proc/uptime") as f:
            up = float(f.read().split()[0])
        uptime = f"{int(up // 86400)}d {int(up % 86400 // 3600)}h {int(up % 3600 // 60)}m"
    except (OSError, ValueError):
        uptime = "-"
    _info_cache[:] = [time.time(), [("HOSTNAME", os.uname().nodename), ("IP ADDRESS", ip),
                                    ("CPU TEMP", temp), ("UPTIME", uptime)]]
    return _info_cache[1]
