# Lenovo-OSD

Lightweight on-screen display daemon and CLI for Lenovo laptops (Legion, IdeaPad, LOQ, Yoga) on Linux.

Uses built-in kernel interfaces with zero external Python dependencies and no custom kernel modules. Shows native KDE Plasma OSD popups via D-Bus, with `notify-send` fallback on other desktops.

![Lenovo-OSD preview](assets/osd-preview.png)

## Supported Toggles

- **Fn-Lock** (`/sys/bus/platform/drivers/ideapad_acpi/*/fn_lock`)
- **Camera E-Shutter** (auto-detected `/dev/video*` V4L2 `privacy` control)
- **RGB Keyboard Modes** (`Ideapad extra buttons` `MSC_SCAN` `0x120`–`0x125`)
- **CapsLock & NumLock** (`/sys/class/leds/*::capslock`, `*::numlock`)
- **Battery Conservation Mode** (`/sys/bus/platform/drivers/ideapad_acpi/*/conservation_mode`)

## Requirements

- Python 3.10+
- Optional: `libnotify` (`notify-send`) for non-KDE desktops
- Your user in the `input` and `video` groups (for reading evdev button events and `/dev/video*` without root):
  ```bash
  sudo usermod -aG input,video "$USER"
  ```
  **Log out and back in** after running this so the new group membership takes effect.

## Install (local user)

```bash
git clone https://github.com/aayankc0210/Lenovo-OSD.git
cd Lenovo-OSD

mkdir -p ~/.local/bin ~/.config/systemd/user
ln -sf "$(pwd)/lenovo_osd.py" ~/.local/bin/lenovo-osd
cp lenovo-osd.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now lenovo-osd.service
```

### Uninstall

```bash
systemctl --user disable --now lenovo-osd.service
rm -f ~/.config/systemd/user/lenovo-osd.service ~/.local/bin/lenovo-osd
systemctl --user daemon-reload
```

## CLI Usage

Changes made via the CLI are saved to `~/.config/lenovo-osd/config.json` and hot-reloaded by the running daemon automatically.

```bash
lenovo-osd status                  # show enabled OSDs and live hardware states
lenovo-osd disable capslock        # turn off CapsLock OSD
lenovo-osd enable capslock         # turn it back on
lenovo-osd toggle numlock rgb      # flip one or more features
lenovo-osd test fn_lock            # preview an OSD popup
```

Available features: `fn_lock`, `camera`, `rgb`, `capslock`, `numlock`, `conservation`, `all`.

## Configuration

`~/.config/lenovo-osd/config.json` is created on first run and can be edited directly to customize enabled toggles, RGB mode labels, or icon names:

```json
{
  "enabled": {
    "fn_lock": true,
    "camera": true,
    "rgb": true,
    "capslock": true,
    "numlock": true,
    "conservation": true
  },
  "rgb_modes": {
    "0x120": "RGB Mode 1",
    "0x121": "RGB Mode 2",
    "0x122": "RGB Mode 3",
    "0x123": "RGB Mode 4",
    "0x124": "RGB Mode 5",
    "0x125": "RGB Mode 6"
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
    "conservation_off": "battery-good-charging"
  }
}
```
