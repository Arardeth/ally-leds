"""Ally LEDs - joystick ring control for ROG (Xbox) Ally X on Bazzite.

Two ways to drive the rings:
  * Solid colour: kernel LED class device /sys/class/leds/ally:rgb:joystick_rings
    (multi_intensity = one 0xRRGGBB per zone, brightness 0-255).
  * Hardware effects (breathe / rainbow / spiral): ASUS Aura feature reports sent
    straight to the N-KEY MCU on USB interface 2; the MCU animates them itself,
    so they cost no CPU.
The MCU also has its own lighting brightness (0-3) that Windows can leave at 0,
which makes every colour invisible; it is raised whenever we apply.

Anything else that writes the rings (e.g. the Armoury Crate profile flash in
~/.local/bin/ally-power-cycle.py) can touch TRIGGER afterwards to make this
plugin re-apply the configured state.
"""
import asyncio
import fcntl
import json
import math
import os
import time

import decky

LED = "/sys/class/leds/ally:rgb:joystick_rings"
SETTINGS = os.path.join(decky.DECKY_PLUGIN_SETTINGS_DIR, "settings.json")
TRIGGER = os.path.join(decky.DECKY_USER_HOME, ".cache", "ally-leds", "reapply")
# Touched by the Armoury Crate flash script while it owns the rings.
PAUSE = os.path.join(decky.DECKY_USER_HOME, ".cache", "ally-leds", "pause")
# Breathe is animated here (the MCU's own breathe fades out, sits dark, then snaps on).
BREATHE_PERIOD = {0: 5.0, 1: 3.2, 2: 1.8}  # seconds per breath: slow, medium, fast
BREATHE_HZ = 30
MODES = {"solid": 0x00, "breathe": 0x01, "rainbow": 0x02, "spiral": 0x03}
SPEEDS = {0: 0xE1, 1: 0xEB, 2: 0xF5}  # slow, medium, fast
DEFAULTS = {"enabled": False, "mode": "solid", "color": 0x8000FF, "color_right": None,
            "brightness": 255, "speed": 1}
# multi_intensity zone indexes per stick (verified on RC73XA)
ZONES_LEFT = (0, 1)
ZONES_RIGHT = (2, 3)
REPORT_SIZE = 64

_last_hw = {"key": None}
_breathe = {"s": None, "t0": 0.0}


def _hidiocsfeature(n):
    return (3 << 30) | (n << 16) | (ord("H") << 8) | 0x06


def _find_lighting_hidraw():
    for name in sorted(os.listdir("/sys/class/hidraw")):
        dev = os.path.realpath(f"/sys/class/hidraw/{name}/device")
        try:
            with open(os.path.join(dev, "uevent")) as f:
                uevent = f.read().upper()
        except OSError:
            continue
        if "0B05:00001B4C" in uevent and ":1.2/" in dev + "/":
            return f"/dev/{name}"
    return None


def _mcu_send(reports):
    path = _find_lighting_hidraw()
    if not path:
        decky.logger.warning("lighting hidraw not found")
        return False
    fd = os.open(path, os.O_RDWR)
    try:
        for r in reports:
            fcntl.ioctl(fd, _hidiocsfeature(REPORT_SIZE), bytes(r) + bytes(REPORT_SIZE - len(r)))
    finally:
        os.close(fd)
    return True


def _mcu_level(brightness):
    return 1 if brightness <= 85 else 2 if brightness <= 170 else 3


def _aura(mode, color, speed, level, persist):
    r, g, b = (color >> 16) & 255, (color >> 8) & 255, color & 255
    reports = [
        [0x5D, 0xBA, 0xC5, 0xC4, level],                                    # MCU brightness 0-3
        [0x5A, 0xB3, 0x00, mode, r, g, b, speed, 0x01 if mode == 0x03 else 0x00, 0x00, 0, 0, 0],
        [0x5A, 0xB5, 0x00, 0x00, 0x00],                                     # set
    ]
    if persist:
        reports.append([0x5A, 0xB4])                                        # apply (saved in MCU)
    return _mcu_send(reports)


def _scale(color, bright):
    f = max(0, min(255, bright)) / 255
    r, g, b = (color >> 16) & 255, (color >> 8) & 255, color & 255
    return (round(r * f) << 16) | (round(g * f) << 8) | round(b * f)


def _write(name, value):
    with open(os.path.join(LED, name), "w") as f:
        f.write(value)


def _zones():
    try:
        with open(os.path.join(LED, "multi_index")) as f:
            return max(1, len(f.read().split()))
    except OSError:
        return 4


def load_settings():
    try:
        with open(SETTINGS) as f:
            s = json.load(f)
        s = {**DEFAULTS, **{k: s[k] for k in DEFAULTS if k in s}}
    except (OSError, ValueError):
        s = dict(DEFAULTS)
    if s["mode"] not in MODES:
        s["mode"] = "solid"
    if s["color_right"] is None:
        s["color_right"] = s["color"]
    return s


def save_settings(s):
    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    tmp = SETTINGS + ".tmp"
    with open(tmp, "w") as f:
        json.dump(s, f)
    os.replace(tmp, SETTINGS)


def apply(s, force_persist=False, force_send=False):
    """Push settings to the rings. MCU reports are only sent when something the MCU
    owns changes (mode, effect speed/level): re-sending the effect command restarts
    its animation, and skipping it keeps colour/brightness tweaks fast."""
    bright = max(0, min(255, int(s["brightness"])))
    left = int(s["color"]) & 0xFFFFFF
    right = int(s["color_right"]) & 0xFFFFFF
    hw_mode = s["mode"] if s["enabled"] else "off"
    sw = hw_mode in ("solid", "off", "breathe")
    level = 3 if sw else _mcu_level(bright)
    speed = SPEEDS.get(int(s["speed"]), 0xEB)
    mcu_mode = "solid" if hw_mode == "breathe" else hw_mode
    key = (mcu_mode,) if sw else (mcu_mode, level, speed)
    last = _last_hw["key"]
    if force_persist or force_send or key != last:
        persist = force_persist or last is None or last[0] != mcu_mode
        aura_color = _scale(left, bright) if hw_mode == "solid" else 0
        try:
            _aura(MODES.get(mcu_mode, 0x00), aura_color, speed, level, persist)
            _last_hw["key"] = key
        except OSError as e:
            decky.logger.error(f"aura: {e}")
    if hw_mode == "breathe":
        if _breathe["s"] is None or _breathe["s"]["mode"] != "breathe":
            _breathe["t0"] = time.monotonic()
        _breathe["s"] = dict(s)
        return
    _breathe["s"] = None
    if sw:
        # The driver ignores the LED class 'brightness' for these rings, so dim by
        # scaling the colour itself and keep brightness at max.
        on = hw_mode == "solid"
        lv, rv = (_scale(left, bright), _scale(right, bright)) if on else (0, 0)
        _write_zones(lv, rv)


def _write_zones(lv, rv):
    vals = [str(lv if i in ZONES_LEFT else rv) for i in range(_zones())]
    _write("brightness", "255")
    _write("multi_intensity", " ".join(vals))


def _paused():
    try:
        return time.time() - os.stat(PAUSE).st_mtime < 3.0
    except OSError:
        return False


async def _breathe_loop():
    last = None
    while True:
        await asyncio.sleep(1 / BREATHE_HZ)
        s = _breathe["s"]
        if s is None or _paused():
            last = None
            continue
        period = BREATHE_PERIOD.get(int(s["speed"]), 3.2)
        phase = ((time.monotonic() - _breathe["t0"]) % period) / period
        v = (1 - math.cos(2 * math.pi * phase)) / 2  # 0..1..0, smooth
        v = v * v                                   # perceptual: LEDs look too bright at low duty
        bright = int(int(s["brightness"]) * v)
        c = _scale(int(s["color"]) & 0xFFFFFF, bright)
        if c == last:
            continue
        last = c
        try:
            _write_zones(c, c)
        except OSError as e:
            decky.logger.error(f"breathe: {e}")
            await asyncio.sleep(1)


def _trigger_mtime():
    try:
        return os.stat(TRIGGER).st_mtime
    except OSError:
        return 0.0


class Plugin:
    async def get_settings(self):
        return load_settings()

    async def set_settings(self, enabled: bool, mode: str, color: int, color_right: int,
                           brightness: int, speed: int):
        s = {"enabled": bool(enabled), "mode": mode if mode in MODES else "solid",
             "color": int(color) & 0xFFFFFF, "color_right": int(color_right) & 0xFFFFFF,
             "brightness": max(0, min(255, int(brightness))),
             "speed": max(0, min(2, int(speed)))}
        save_settings(s)
        try:
            apply(s)
        except OSError as e:
            decky.logger.error(f"apply: {e}")
            return False
        return True

    async def _main(self):
        try:
            os.makedirs(os.path.dirname(TRIGGER), exist_ok=True)
            os.chown(os.path.dirname(TRIGGER), int(os.environ.get("DECKY_USER_ID", 1000)), -1)
        except OSError:
            pass
        try:
            apply(load_settings(), force_persist=True)
        except OSError as e:
            decky.logger.error(f"initial apply: {e}")
        asyncio.get_event_loop().create_task(_breathe_loop())
        trig = _trigger_mtime()
        # CLOCK_BOOTTIME keeps counting during suspend while CLOCK_MONOTONIC does not,
        # so a growing gap means we just resumed.
        gap = time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()
        while True:
            await asyncio.sleep(0.5)
            g = time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()
            t = _trigger_mtime()
            if g - gap > 2:
                gap = g
                decky.logger.info("resume detected, re-applying LEDs")
                await asyncio.sleep(3)
                reason = "resume"
            elif t != trig:
                trig = t
                reason = "trigger"
            else:
                continue
            try:
                if reason == "resume":
                    _last_hw["key"] = None
                apply(load_settings(), force_persist=(reason == "resume"), force_send=True)
            except OSError as e:
                decky.logger.error(f"{reason} apply: {e}")

    async def _unload(self):
        pass

    async def _uninstall(self):
        pass
