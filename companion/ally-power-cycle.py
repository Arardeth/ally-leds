#!/usr/bin/python3 -I
"""Cycle Steam's performance profile (quiet -> balanced -> performance) when the
Armoury Crate button is pressed.

The InputPlumber profile ~/.config/inputplumber/ally-power-cycle.yaml maps the
button to F19 on the "InputPlumber Keyboard" device. This script:
  * keeps that profile loaded on every InputPlumber composite device,
  * watches the keyboard device for F19 presses,
  * asks Steam (via its local CEF debug port) to set the client setting
    steamos_platform_performance_profile to the next profile, exactly like the
    Quick Access menu does, so Steam's UI stays in sync and Steam keeps it;
    falls back to steamos-manager over D-Bus if Steam is unreachable,
  * flashes the joystick LED rings for 2 s (quiet=blue, balanced=purple,
    performance=red), then restores the rings' previous colour/brightness.
"""
import base64, json, os, re, select, socket, struct, subprocess, sys, threading, time, urllib.request

PROFILE = os.path.expanduser("~/.config/inputplumber/ally-power-cycle.yaml")
ORDER = ["quiet", "balanced", "performance"]
KEY_F19 = 189
EV_KEY = 1
IP = "org.shadowblip.InputPlumber"
SOM = ["com.steampowered.SteamOSManager1", "/com/steampowered/SteamOSManager1",
       "com.steampowered.SteamOSManager1.PerformanceProfile1", "PerformanceProfile"]
EVENT = struct.Struct("llHHi")


def log(*a):
    print(*a, flush=True)


def run(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=10)


def ensure_profile():
    tree = run("busctl", "tree", "--list", IP).stdout.split()
    for path in tree:
        if not re.fullmatch(r"/org/shadowblip/InputPlumber/CompositeDevice\d+", path):
            continue
        cur = run("busctl", "get-property", IP, path,
                  "org.shadowblip.Input.CompositeDevice", "ProfilePath").stdout
        if PROFILE not in cur:
            r = run("busctl", "call", IP, path, "org.shadowblip.Input.CompositeDevice",
                    "LoadProfilePath", "s", PROFILE)
            log(f"loaded profile on {path}: rc={r.returncode} {r.stderr.strip()}")


def find_keyboard():
    name = None
    for line in open("/proc/bus/input/devices"):
        if line.startswith("N:"):
            name = line.split("=", 1)[1].strip().strip('"')
        elif line.startswith("H:") and name == "InputPlumber Keyboard":
            m = re.search(r"\bevent(\d+)", line)
            if m:
                return f"/dev/input/event{m.group(1)}"
    return None


LED = "/sys/class/leds/ally:rgb:joystick_rings"
MCU_TOOL = os.path.expanduser("~/.local/bin/ally-rgb-mcu.py")
COLORS = {"quiet": 0x0000FF, "balanced": 0x8000FF, "performance": 0xFF0000}


_flash = {"thread": None, "stop": None}


def flash(profile):
    """Start a flash in the background, cancelling (and restoring after) any running one."""
    old_t, old_stop = _flash["thread"], _flash["stop"]
    if old_t and old_t.is_alive():
        old_stop.set()
        old_t.join(timeout=3)
    stop = threading.Event()
    t = threading.Thread(target=_flash_run, args=(profile, stop), daemon=True)
    _flash.update(thread=t, stop=stop)
    t.start()


def _flash_run(profile, stop, seconds=2.0, period=0.5):
    """Blink the joystick rings in the profile's colour, then restore their previous state."""
    def rd(f):
        with open(f"{LED}/{f}") as fh:
            return fh.read().strip()

    def wr(f, v):
        with open(f"{LED}/{f}", "w") as fh:
            fh.write(v)

    # Tell the Ally LEDs plugin to pause its own animation (breathe) while we flash.
    pause = os.path.expanduser("~/.cache/ally-leds/pause")
    if os.path.isdir(os.path.dirname(pause)):
        try:
            with open(pause, "w") as fh:
                fh.write(str(time.time()))
        except OSError as e:
            log("led pause:", e)

    try:
        saved_b, saved_m = rd("brightness"), rd("multi_intensity")
    except OSError as e:
        log("led read:", e)
        return
    # The MCU has its own lighting brightness (0-3); Windows left it at 0, which makes
    # every colour invisible. Make sure it is up before flashing (cheap, idempotent).
    r = run("sudo", "-n", "/usr/bin/python3", "-I", MCU_TOOL, "auto", "bright:3")
    if r.returncode != 0:
        log("mcu brightness:", r.stderr.strip()[:200])
    zones = len(saved_m.split())
    on = " ".join([str(COLORS[profile])] * zones)
    off = " ".join(["0"] * zones)
    try:
        wr("brightness", "255")
        end = time.monotonic() + seconds
        while time.monotonic() < end and not stop.is_set():
            wr("multi_intensity", on)
            if stop.wait(period / 2):
                break
            wr("multi_intensity", off)
            stop.wait(period / 2)
    except OSError as e:
        log("led write:", e)
    finally:
        try:
            wr("multi_intensity", saved_m)
            wr("brightness", saved_b)
        except OSError as e:
            log("led restore:", e)
        # If the Ally LEDs Decky plugin is installed, ask it to re-apply its
        # configured state (needed to restart hardware effects like rainbow).
        try:
            os.remove(pause)
        except OSError:
            pass
        trig = os.path.expanduser("~/.cache/ally-leds/reapply")
        if os.path.isdir(os.path.dirname(trig)):
            try:
                with open(trig, "w") as fh:
                    fh.write(str(time.time()))
            except OSError as e:
                log("led trigger:", e)


def rumble(times):
    target = "/org/shadowblip/InputPlumber/devices/target/dbus0"
    for i in range(times):
        run("busctl", "call", IP, target, "org.shadowblip.Output.ForceFeedback", "Rumble", "d", "0.6")
        time.sleep(0.12)
        run("busctl", "call", IP, target, "org.shadowblip.Output.ForceFeedback", "Stop")
        if i < times - 1:
            time.sleep(0.15)


def cef_eval(expr, title="SharedJSContext"):
    """Evaluate JS in Steam's CEF context via the local devtools websocket."""
    tabs = json.load(urllib.request.urlopen("http://127.0.0.1:8080/json", timeout=3))
    url = next(t["webSocketDebuggerUrl"] for t in tabs if t["title"] == title)
    path = url.split("127.0.0.1:8080", 1)[1]
    s = socket.create_connection(("127.0.0.1", 8080), timeout=5)
    try:
        key = base64.b64encode(os.urandom(16)).decode()
        s.send(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:8080\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                raise ConnectionError("handshake closed")
            buf += chunk
        data = buf.split(b"\r\n\r\n", 1)[1]
        payload = json.dumps({"id": 1, "method": "Runtime.evaluate",
                              "params": {"expression": expr, "returnByValue": True, "awaitPromise": True}}).encode()
        mask = os.urandom(4)
        n = len(payload)
        hdr = bytes([0x81, 0x80 | n]) if n < 126 else bytes([0x81, 0x80 | 126]) + struct.pack(">H", n)
        s.send(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        while True:
            while len(data) >= 2:
                l, off = data[1] & 0x7f, 2
                if l == 126:
                    if len(data) < 4:
                        break
                    l, off = struct.unpack(">H", data[2:4])[0], 4
                elif l == 127:
                    if len(data) < 10:
                        break
                    l, off = struct.unpack(">Q", data[2:10])[0], 10
                if len(data) < off + l:
                    break
                msg = json.loads(data[off:off + l])
                data = data[off + l:]
                if msg.get("id") == 1:
                    res = msg.get("result", {})
                    if "exceptionDetails" in res:
                        raise RuntimeError(str(res["exceptionDetails"])[:300])
                    return res.get("result", {}).get("value")
            chunk = s.recv(65536)
            if not chunk:
                raise ConnectionError("websocket closed")
            data += chunk
    finally:
        s.close()


# Same thing Steam's UI does: serialize CMsgClientSettings{steamos_platform_performance_profile (22010): v}
# and pass it to SteamClient.Settings.SetSetting.
SET_JS = ("(()=>{const v=%s;const e=[];const w=n=>{while(n>127){e.push((n&127)|128);n>>>=7;}e.push(n);};"
          "const s=new TextEncoder().encode(v);w((22010<<3)|2);w(s.length);for(const x of s)e.push(x);"
          "let t='';for(const x of e)t+=String.fromCharCode(x);"
          "return Promise.resolve(SteamClient.Settings.SetSetting(btoa(t))).then(r=>JSON.stringify(r));})()")


def set_profile(name):
    try:
        res = cef_eval(SET_JS % json.dumps(name))
        return f"steam:{res}"
    except Exception as e:
        r = run("busctl", "--user", "set-property", *SOM, "s", name)
        return f"steam unreachable ({e}); dbus rc={r.returncode}"


def cycle():
    out = run("busctl", "--user", "get-property", *SOM).stdout
    m = re.search(r'"(\w+)"', out)
    cur = m.group(1) if m else ORDER[-1]
    nxt = ORDER[(ORDER.index(cur) + 1) % len(ORDER)] if cur in ORDER else ORDER[0]
    how = set_profile(nxt)
    log(f"{cur} -> {nxt} via {how}")
    flash(nxt)


def main():
    fd, dev, last_check, last_press = None, None, 0.0, 0.0
    while True:
        now = time.monotonic()
        if now - last_check > 5:
            last_check = now
            try:
                ensure_profile()
            except Exception as e:
                log("ensure_profile:", e)
            if fd is None:
                dev = find_keyboard()
                if dev:
                    try:
                        fd = os.open(dev, os.O_RDONLY | os.O_NONBLOCK)
                        log("watching", dev)
                    except OSError as e:
                        log("open", dev, e)
        if fd is None:
            time.sleep(1)
            continue
        r, _, _ = select.select([fd], [], [], 1)
        if not r:
            continue
        try:
            data = os.read(fd, EVENT.size * 64)
        except BlockingIOError:
            continue
        except OSError:
            os.close(fd)
            fd = None
            last_check = 0
            continue
        for off in range(0, len(data) - EVENT.size + 1, EVENT.size):
            _, _, etype, code, value = EVENT.unpack_from(data, off)
            if etype == EV_KEY and code == KEY_F19 and value == 1:
                t = time.monotonic()
                if t - last_press > 0.4:
                    last_press = t
                    try:
                        cycle()
                    except Exception as e:
                        log("cycle:", e)


if __name__ == "__main__":
    sys.exit(main())
