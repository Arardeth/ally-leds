#!/usr/bin/python3 -I
"""Send ROG Ally lighting feature reports directly to the N-KEY MCU (USB interface 2).

usage: ally-rgb-mcu.py <hidraw path | auto> <cmd>...
  cmds: bright:<0-3>   -> 5D BA C5 C4 <level>
        static:<RRGGBB> -> 5A B3 00 00 R G B 00 00 00 00 00 00   (all zones, solid)
        set             -> 5A B5 00 00 00
        apply           -> 5A B4
        sleep:<sec>
"""
import fcntl, os, sys, time

SIZE = 64


def hidiocsfeature(n):
    return (3 << 30) | (n << 16) | (ord("H") << 8) | 0x06


def send(fd, data):
    buf = bytearray(data) + bytearray(SIZE - len(data))
    fcntl.ioctl(fd, hidiocsfeature(SIZE), bytes(buf))
    print("sent", " ".join(f"{b:02x}" for b in data), flush=True)


def find_hidraw():
    """hidraw node of the ROG Ally N-KEY MCU, USB interface 2 (lighting)."""
    for name in sorted(os.listdir("/sys/class/hidraw")):
        dev = os.path.realpath(f"/sys/class/hidraw/{name}/device")
        try:
            uevent = open(os.path.join(dev, "uevent")).read()
        except OSError:
            continue
        if "0B05:00001B4C" in uevent.upper() and ":1.2/" in dev + "/":
            return f"/dev/{name}"
    raise SystemExit("ally lighting hidraw not found")


def main():
    path, cmds = sys.argv[1], sys.argv[2:]
    if path == "auto":
        path = find_hidraw()
    fd = os.open(path, os.O_RDWR)
    try:
        for c in cmds:
            if c.startswith("bright:"):
                send(fd, [0x5D, 0xBA, 0xC5, 0xC4, int(c.split(":")[1])])
            elif c.startswith("static:"):
                v = int(c.split(":")[1], 16)
                send(fd, [0x5A, 0xB3, 0x00, 0x00, v >> 16 & 255, v >> 8 & 255, v & 255, 0, 0, 0, 0, 0, 0])
            elif c == "set":
                send(fd, [0x5A, 0xB5, 0x00, 0x00, 0x00])
            elif c == "apply":
                send(fd, [0x5A, 0xB4])
            elif c.startswith("sleep:"):
                time.sleep(float(c.split(":")[1]))
            else:
                raise SystemExit(f"unknown cmd {c}")
    finally:
        os.close(fd)


main()
