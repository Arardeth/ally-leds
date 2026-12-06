# Ally LEDs

A small [Decky Loader](https://decky.xyz) plugin to control the joystick ring lights on the
**ASUS ROG Xbox Ally X** (RC73XA) running **Bazzite** / SteamOS-like systems.

## Features

- Turn the rings on or off
- **Solid** colour, with a different colour for each stick if you want (Both / Left / Right)
- **Breathe** (smooth fade in and out), **Rainbow** and **Spiral** effects
- Speed control for effects (slow / medium / fast)
- Brightness in 10% steps
- Remembers your choice and re-applies it after a reboot and after waking from sleep
- Fixes rings that stay dark after using Windows (the controller's own lighting brightness
  can be left at 0)

## Requirements

- ROG Xbox Ally X (other Ally models are untested)
- [Decky Loader](https://decky.xyz) 3.x installed

## Installation

### Option 1: install from URL (easiest, on the handheld)

1. Open the Quick Access menu, go to **Decky** (plug icon) and open the **settings** (gear icon).
2. Under **General**, turn on **Developer mode**.
3. Open the new **Developer** tab and choose **Install Plugin from URL**.
4. Paste the link to the zip from the [latest release](../../releases/latest), for example:
   `https://github.com/Arardeth/ally-leds/releases/latest/download/ally-leds.zip`
5. Confirm the install. **Ally LEDs** appears in the Decky menu.

### Option 2: install from a zip file

1. Download `ally-leds.zip` from the [latest release](../../releases/latest) onto the handheld.
2. In Decky settings, turn on **Developer mode**, then in the **Developer** tab choose
   **Install Plugin from ZIP File** and pick the downloaded zip.

### Option 3: build it yourself

    git clone https://github.com/Arardeth/ally-leds.git
    cd ally-leds
    npm install
    npm run build

Then copy `plugin.json`, `package.json`, `main.py`, `LICENSE` and `dist/index.js` (keeping the `dist`
folder) to `~/homebrew/plugins/ally-leds/` on the handheld and restart Decky:

    sudo chown -R root:root ~/homebrew/plugins/ally-leds
    sudo systemctl restart plugin_loader

## Usage

Open **Quick Access → Decky → Ally LEDs**.

| Control | What it does |
|---|---|
| **Lights on** | Turns the rings on or off |
| **Solid / Breathe / Rainbow / Spiral** | Lighting mode |
| **Both / Left / Right** | (Solid only) which stick the colour swatches apply to |
| **Colour swatches** | Pick a colour; the active one has a check mark |
| **Speed** | (Breathe / Rainbow / Spiral) slow, medium or fast |
| **Brightness** | 10% steps; Rainbow and Spiral only have three levels (low, medium, high) |

Notes:

- Changing the speed of Rainbow or Spiral restarts the colour cycle. That is how the controller
  firmware works.
- The plugin runs with root rights because changing effects requires writing directly to the
  controller.

## Uninstall

Decky settings → **Plugins** → Ally LEDs → **Uninstall**.

## Optional: Armoury Crate button power profiles

The `companion/` folder contains a separate, optional add-on (not part of the Decky plugin):
pressing the **Armoury Crate** button cycles Steam's power profile Quiet → Balanced → Performance and
flashes the rings blue / purple / red for 2 seconds, then the plugin restores your lighting.
It needs InputPlumber and steamos-manager (default on Bazzite handheld images).

| File | Install to |
|---|---|
| `ally-power-cycle.yaml` | `~/.config/inputplumber/` (InputPlumber profile: Armoury Crate → F19) |
| `ally-power-cycle.py` | `~/.local/bin/` |
| `ally-rgb-mcu.py` | `~/.local/bin/` (needs passwordless `sudo` for this script) |
| `ally-power-cycle.service` | `~/.config/systemd/user/`, then `systemctl --user enable --now ally-power-cycle` |

## Optional: rings off while asleep

When the Ally sleeps, the controller drops back to a single colour on both sticks (your left
colour), so the rings stay lit in the wrong colour. `companion/ally-leds-sleep.service` turns
them off right before sleep, and the plugin restores your lighting when it wakes up.

1. Put `ally-rgb-mcu.py` somewhere (e.g. `~/.local/bin/`) and fix the path in the service file.
2. `sudo cp companion/ally-leds-sleep.service /etc/systemd/system/`
3. `sudo systemctl daemon-reload && sudo systemctl enable ally-leds-sleep`

Note: hooks in `/etc/systemd/system-sleep/` don't run on Bazzite (systemd only reads
`/usr/lib/systemd/system-sleep/`, which is read-only), hence the service.

## Technical notes

- **Solid / Breathe:** `/sys/class/leds/ally:rgb:joystick_rings/multi_intensity`, four zones of
  decimal `0xRRGGBB` (zones 0-1 left stick, 2-3 right stick). The driver ignores the LED class
  `brightness` file, so brightness is applied by scaling the colour. Breathe is animated by the
  plugin at 30 Hz, because the controller's own breathe mode fades out, stays dark for several
  seconds and then snaps back on. The animation pauses while `~/.cache/ally-leds/pause` is less
  than 3 seconds old, and the plugin re-applies its settings when `~/.cache/ally-leds/reapply`
  is touched.
- **Rainbow / Spiral:** ASUS Aura HID feature reports (64 bytes, `HIDIOCSFEATURE`) sent to the
  controller MCU on USB interface 2 of `0b05:1b4c`:
  - `5D BA C5 C4 <0-3>` lighting brightness
  - `5A B3 00 <mode> R G B <speed> <direction> 00 00 00 00`: mode 0 solid, 2 rainbow, 3 spiral;
    speed `E1` slow, `EB` medium, `F5` fast
  - `5A B5 00 00 00` set, `5A B4` apply (saved in the MCU; only sent when the mode changes)
- `plugin.json` must use the `root` flag (`_root` does not grant root).

## License

BSD 3-Clause, based on the
[Decky plugin template](https://github.com/SteamDeckHomebrew/decky-plugin-template).
