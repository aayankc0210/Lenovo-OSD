#!/usr/bin/env python3
"""On-screen display daemon and CLI for Lenovo laptop hardware toggles."""

import argparse
import fcntl
import glob
import json
import os
import selectors
import shutil
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path

__version__ = "1.1.0"
POLL_INTERVAL = 0.25
CONFIG_PATH = (
    Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    / "lenovo-osd"
    / "config.json"
)

FEATURES = (
    "fn_lock",
    "camera",
    "rgb",
    "capslock",
    "numlock",
    "conservation",
)

DEFAULT_CONFIG = {
    "enabled": {f: True for f in FEATURES},
    # RGB keys send raw hex scan codes (0x120-0x125) instead of real keycodes
    "rgb_modes": {
        "0x120": "RGB Mode 1",
        "0x121": "RGB Mode 2",
        "0x122": "RGB Mode 3",
        "0x123": "RGB Mode 4",
        "0x124": "RGB Mode 5",
        "0x125": "RGB Mode 6",
    },
    "icons": {
        "fn_on": "object-locked",
        "fn_off": "object-unlocked",
        "cam_open": "camera-on",
        "cam_closed": "camera-off",
        "rgb": "input-keyboard-color",
        "caps_on": "keyboard-caps-enabled",
        "caps_off": "keyboard-caps-disabled",
        "num_on": "input-num-on",
        "num_off": "object-unlocked",
        "conservation_on": "battery-good",
        "conservation_off": "battery-good-charging",
    },
}

# Linux ioctl and input_event constants (64-bit)
VIDIOC_G_CTRL = 0xC008561B     # V4L2 ioctl to query a camera control
V4L2_CID_PRIVACY = 0x009A0910  # hardware camera e-shutter control ID
EV_MSC = 0x04
MSC_SCAN = 0x04
EVENT_FMT = "llHHi"            # struct input_event: sec, usec, type, code, value
EVENT_SIZE = struct.calcsize(EVENT_FMT)

IS_KDE = "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
HAS_BUSCTL = shutil.which("busctl") is not None
HAS_NOTIFY = shutil.which("notify-send") is not None


def load_config() -> dict:
    cfg = {k: dict(v) for k, v in DEFAULT_CONFIG.items()}
    if not CONFIG_PATH.exists():
        return cfg

    try:
        raw = json.loads(CONFIG_PATH.read_text())
        for section in ("enabled", "rgb_modes", "icons"):
            if isinstance(raw.get(section), dict):
                cfg[section].update(raw[section])
    except (OSError, json.JSONDecodeError) as err:
        print(f"lenovo-osd: failed to read {CONFIG_PATH}: {err}", file=sys.stderr)
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n")


def parse_rgb_modes(cfg: dict) -> dict[int, str]:
    modes = {}
    for code, label in cfg["rgb_modes"].items():
        try:
            modes[int(code, 0)] = str(label)
        except ValueError:
            pass
    return modes


def show_osd(icon: str, text: str) -> None:
    if IS_KDE and HAS_BUSCTL:
        cmd = [
            "busctl", "--user", "call",
            "org.kde.plasmashell", "/org/kde/osdService",
            "org.kde.osdService", "showText", "ss",
            icon, text,
        ]
    elif HAS_NOTIFY:
        cmd = [
            "notify-send", "-a", "LenovoOSD", "-i", icon,
            "-h", "string:x-canonical-private-synchronous:lenovo-osd",
            "-t", "1500", text,
        ]
    else:
        print(f"[{icon}] {text}", flush=True)
        return

    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def find_ideapad_sysfs(attr: str) -> str | None:
    matches = glob.glob(f"/sys/bus/platform/drivers/ideapad_acpi/*/{attr}")
    return matches[0] if matches else None


def read_text(path: str | None) -> str | None:
    if not path:
        return None
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def read_int(path: str | None) -> int | None:
    val = read_text(path)
    if val is None:
        return None
    try:
        return int(val)
    except ValueError:
        return None


def read_camera_privacy(device: str | None) -> int | None:
    # Query the camera shutter via ioctl directly instead of spawning v4l2-ctl
    if not device:
        return None
    try:
        with open(device, "rb") as fd:
            buf = struct.pack("Ii", V4L2_CID_PRIVACY, 0)
            _, val = struct.unpack("Ii", fcntl.ioctl(fd, VIDIOC_G_CTRL, buf))
            return val
    except OSError:
        return None


def find_camera_device() -> str | None:
    """Find the first /dev/video* device that exposes V4L2_CID_PRIVACY."""
    for dev in sorted(glob.glob("/dev/video*")):
        if read_camera_privacy(dev) is not None:
            return dev
    return None


def read_led(kind: str) -> int | None:
    paths = glob.glob(f"/sys/class/leds/*::{kind}/brightness")
    if not paths:
        return None
    return 1 if any((read_int(p) or 0) > 0 for p in paths) else 0


def find_button_devices() -> list[str]:
    # Match by name and open all matching nodes since event numbers can swap on reboot
    devices = []
    for path in sorted(glob.glob("/sys/class/input/event*/device/name")):
        try:
            name = Path(path).read_text().strip().lower()
        except OSError:
            continue
        if "ideapad extra buttons" in name:
            dev = f"/dev/input/{path.split('/')[4]}"
            if os.access(dev, os.R_OK):
                devices.append(dev)
    return devices


def run_daemon() -> None:
    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    cfg = load_config()
    if not CONFIG_PATH.exists():
        save_config(cfg)
    rgb_modes = parse_rgb_modes(cfg)
    cfg_mtime = CONFIG_PATH.stat().st_mtime if CONFIG_PATH.exists() else 0.0

    sel = selectors.DefaultSelector()
    fds = []
    for dev in find_button_devices():
        try:
            fd = os.open(dev, os.O_RDONLY | os.O_NONBLOCK)
            sel.register(fd, selectors.EVENT_READ)
            fds.append(fd)
        except OSError:
            pass

    fn_path = find_ideapad_sysfs("fn_lock")
    cons_path = find_ideapad_sysfs("conservation_mode")
    cam_dev = find_camera_device()

    last = {
        "fn": read_int(fn_path),
        "cam": read_camera_privacy(cam_dev),
        "caps": read_led("capslock"),
        "num": read_led("numlock"),
        "cons": read_int(cons_path),
    }

    last_poll = time.monotonic()
    try:
        while running:
            # Wait up to 0.1s for instant RGB key events, then fall through to poll
            for key, _ in sel.select(timeout=0.1):
                try:
                    data = os.read(key.fd, EVENT_SIZE * 16)
                except BlockingIOError:
                    continue

                for i in range(0, len(data) - EVENT_SIZE + 1, EVENT_SIZE):
                    _, _, ev_type, code, val = struct.unpack(
                        EVENT_FMT, data[i : i + EVENT_SIZE]
                    )
                    if (
                        ev_type == EV_MSC
                        and code == MSC_SCAN
                        and val in rgb_modes
                        and cfg["enabled"].get("rgb", True)
                    ):
                        show_osd(cfg["icons"]["rgb"], rgb_modes[val])

            now = time.monotonic()
            if now - last_poll < POLL_INTERVAL:
                continue
            last_poll = now

            # Reload config.json if it was changed via the CLI or edited manually
            try:
                mtime = CONFIG_PATH.stat().st_mtime
                if mtime != cfg_mtime:
                    cfg_mtime = mtime
                    cfg = load_config()
                    rgb_modes = parse_rgb_modes(cfg)
            except OSError:
                pass

            enabled = cfg["enabled"]
            icons = cfg["icons"]

            checks = [
                ("fn", "fn_lock", read_int(fn_path),
                 icons["fn_on"], "Fn Lock: ON", icons["fn_off"], "Fn Lock: OFF"),
                ("cam", "camera", read_camera_privacy(cam_dev),
                 icons["cam_closed"], "Camera Shutter: CLOSED", icons["cam_open"], "Camera Shutter: OPEN"),
                ("caps", "capslock", read_led("capslock"),
                 icons["caps_on"], "Caps Lock: ON", icons["caps_off"], "Caps Lock: OFF"),
                ("num", "numlock", read_led("numlock"),
                 icons["num_on"], "Num Lock: ON", icons["num_off"], "Num Lock: OFF"),
                ("cons", "conservation", read_int(cons_path),
                 icons["conservation_on"], "Battery Conservation: ON",
                 icons["conservation_off"], "Battery Conservation: OFF"),
            ]

            for key, feat, val, on_icon, on_text, off_icon, off_text in checks:
                if val is not None and val != last[key]:
                    last[key] = val
                    if enabled.get(feat, True):
                        show_osd(on_icon if val else off_icon, on_text if val else off_text)
    finally:
        sel.close()
        for fd in fds:
            os.close(fd)


def cmd_status() -> None:
    cfg = load_config()
    fn = read_int(find_ideapad_sysfs("fn_lock"))
    cons = read_int(find_ideapad_sysfs("conservation_mode"))
    cam_dev = find_camera_device()
    cam = read_camera_privacy(cam_dev)
    caps = read_led("capslock")
    num = read_led("numlock")

    hw = {
        "fn_lock": "ON" if fn else ("OFF" if fn == 0 else "N/A"),
        "camera": f"{'CLOSED' if cam else 'OPEN'} ({cam_dev})" if cam is not None else "N/A",
        "rgb": f"{len(find_button_devices())} device(s)",
        "capslock": "ON" if caps else ("OFF" if caps == 0 else "N/A"),
        "numlock": "ON" if num else ("OFF" if num == 0 else "N/A"),
        "conservation": "ON" if cons else ("OFF" if cons == 0 else "N/A"),
    }

    print(f"Config: {CONFIG_PATH}\n")
    print(f"{'Feature':<15} {'OSD':<10} {'Hardware'}")
    print("-" * 46)
    for feat in FEATURES:
        state = "enabled" if cfg["enabled"].get(feat, True) else "disabled"
        print(f"{feat:<15} {state:<10} {hw[feat]}")


def cmd_set(targets: list[str], action: str) -> None:
    cfg = load_config()
    selected = list(FEATURES) if "all" in targets else targets
    for feat in selected:
        if action == "enable":
            cfg["enabled"][feat] = True
        elif action == "disable":
            cfg["enabled"][feat] = False
        else:
            cfg["enabled"][feat] = not cfg["enabled"].get(feat, True)
        print(f"{feat}: {'enabled' if cfg['enabled'][feat] else 'disabled'}")
    save_config(cfg)


def cmd_test(feature: str) -> None:
    icons = load_config()["icons"]
    samples = {
        "fn_lock": (icons["fn_on"], "Fn Lock: ON"),
        "camera": (icons["cam_closed"], "Camera Shutter: CLOSED"),
        "rgb": (icons["rgb"], "RGB Mode 1"),
        "capslock": (icons["caps_on"], "Caps Lock: ON"),
        "numlock": (icons["num_on"], "Num Lock: ON"),
        "conservation": (icons["conservation_on"], "Battery Conservation: ON"),
    }
    show_osd(*samples[feature])


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="lenovo-osd",
        description="OSD daemon and CLI for Lenovo laptop hardware toggles.",
    )
    parser.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("run", help="run the background daemon")
    sub.add_parser("status", help="show config and live hardware states")

    choices = list(FEATURES) + ["all"]
    for name in ("enable", "disable", "toggle"):
        p = sub.add_parser(name, help=f"{name} OSD for selected features")
        p.add_argument("features", nargs="+", choices=choices)

    p_test = sub.add_parser("test", help="preview an OSD popup")
    p_test.add_argument("feature", choices=list(FEATURES))

    args = parser.parse_args()
    if args.cmd == "run":
        run_daemon()
    elif args.cmd == "status":
        cmd_status()
    elif args.cmd in ("enable", "disable", "toggle"):
        cmd_set(args.features, args.cmd)
    elif args.cmd == "test":
        cmd_test(args.feature)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
