# LenovoOSD

Lightweight on-screen display daemon and CLI for Lenovo laptops (Legion, IdeaPad, LOQ, Yoga) on Linux.

Uses built-in kernel interfaces with zero external Python dependencies and no custom kernel modules. Shows native KDE Plasma OSD popups via D-Bus, with `notify-send` fallback on other desktops.

## Supported Toggles

- **Fn-Lock** (`/sys/bus/platform/drivers/ideapad_acpi/*/fn_lock`)
- **Camera E-Shutter** (`/dev/video0` V4L2 `privacy` control)
- **RGB Keyboard Modes** (`Ideapad extra buttons` `MSC_SCAN` `0x120`–`0x125`)
- **CapsLock & NumLock** (`/sys/class/leds/*::capslock`, `*::numlock`)

## Requirements

- Python 3.10+
- Your user in the `input` and `video` groups (for reading evdev button events and `/dev/video0` without root):
  ```bash
  sudo usermod -aG input,video "$USER"
  ```

## Install (local user)

```bash
mkdir -p ~/.local/bin ~/.config/systemd/user
ln -sf "$(pwd)/lenovo_osd.py" ~/.local/bin/lenovo-osd
cp lenovo-osd.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now lenovo-osd.service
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

You can also edit `~/.config/lenovo-osd/config.json` directly to customize icon names or RGB mode labels.
