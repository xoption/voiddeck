# voiddeck

## Install
1. In Game Mode, open Decky (the `...` button) → Settings (gear) → General, and turn on **Developer mode**.
2. Open the new **Developer** tab → **Install Plugin from URL** and enter:
   `https://github.com/xoption/voiddeck/releases/latest/download/voiddeck.zip`
3. Confirm the install. voiddeck appears in the Decky plugin list.

A Decky Loader plugin with fan speed presets for SteamOS handhelds.

## Fan
Six presets: **Silent** (10%), **25%**, **50%**, **75%**, **100%** of max fan speed, and **Auto** (the device's own temperature-based control).

The panel has three collapsible sections: **Fan** (open by default), **Sensors** and **About**. Tap a section header to open or close it.

Supported fan drivers:
- **GPD** (Win 5, Win 4, Win Mini, Win Max 2, Duo, Pocket 4) through the kernel's `gpd-fan` driver, plus other handhelds whose fan driver uses the standard hwmon `pwm1` / `pwm1_enable` interface.
- **Steam Deck** (LCD and OLED) through `fan1_target` and Valve's `jupiter-fan-control` service.

How it behaves:
- A manual preset switches the fan to manual mode and re-applies the speed every 2 s, in case the firmware or another tool takes control back.
- **Safety:** if the CPU or GPU reaches 90 °C on a manual preset, the plugin switches to Auto and shows a notification.
- When the plugin unloads or is uninstalled, the fan goes back to Auto.
- If no supported fan is found, the Fan section lists the sensors it saw. Include that list when reporting a device.
- Other fan tools (Fantastic, Handheld Daemon, and so on) will fight over the fan. Use only one at a time.

## Sensors
Shows fan speed (RPM), CPU temperature (`k10temp` Tctl), GPU temperature (`amdgpu` edge), SSD temperature (`nvme` Composite, when present), the current TDP, APU power, and, while unplugged, battery draw and estimated battery time left (remaining energy divided by the average draw over the last minute).

TDP is read from the kernel's firmware-attributes `ppt_pl1_spl` (for example `amd-dptc`), falling back to amdgpu's power cap. A value shows as `–` when the system doesn't expose it.

Values are constants at the top of `main.py` (`FAN_PRESETS`, `SAFETY_TEMP_C`).

## Build
```
pnpm install
pnpm build
```
