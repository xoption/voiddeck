# voiddeck

## Install
1. In Game Mode, open Decky (the `...` button) → Settings (gear) → General, and turn on **Developer mode**.
2. Open the new **Developer** tab → **Install Plugin from URL** and enter:
   `https://github.com/xoption/voiddeck/releases/latest/download/voiddeck.zip`
3. Confirm the install. voiddeck appears in the Decky plugin list.

A Decky Loader plugin with fan speed presets for SteamOS handhelds.

## Fan
Six presets: **Silent** (10%), **25%**, **50%**, **75%**, **100%** of max fan speed, and **Auto** (the device's own temperature-based control).

The panel has four collapsible sections: **Fan**, **Sensors**, **Battery Management** and **About**, all closed at start. Tap a section header to open or close it. **Battery Management** only appears on GPD devices, so on a Steam Deck the plugin doesn't touch the battery settings Steam already manages.

Supported fan drivers:
- **GPD** (Win 5, Win 4, Win Mini, Win Max 2, Duo, Pocket 4) through the kernel's `gpd-fan` driver, plus OneXPlayer and AYANEO handhelds whose kernel driver uses the standard hwmon `pwm1` / `pwm1_enable` interface. Only the drivers listed in `PWM_NAMES` are used; any other fan chip is left alone.
- **Steam Deck** (LCD and OLED) through `fan1_target` and Valve's `jupiter-fan-control` service.

How it behaves:
- A manual preset switches the fan to manual mode and re-applies the speed every 2 s, in case the firmware or another tool takes control back.
- **Safety:** if the CPU or GPU reaches 90 °C on a manual preset, the plugin switches to Auto and shows a notification. It does the same if it gets no temperature readings for 3 checks in a row. A switch to Auto that fails is retried until it works.
- When the plugin unloads, is uninstalled, crashes or stops responding, the fan goes back to Auto.
- If no supported fan is found, the Fan section lists the sensors it saw. Include that list when reporting a device.
- Other fan tools (Fantastic, Handheld Daemon, and so on) will fight over the fan. Use only one at a time.

## Sensors
Shows fan speed (RPM), CPU temperature (`k10temp` Tctl), GPU temperature (`amdgpu` edge), SSD temperature (`nvme` Composite, when present), APU power, and, while unplugged, battery draw and estimated battery time left (remaining energy divided by the average draw over the last minute).

## Battery Management
Sets the battery charge limit: **60%**, **70%**, **80%**, **90%** or **100%** (the same options as the GPD Win 5 BIOS *Battery Full Charge Settings*). steamos-manager has no `BatteryChargeLimit1` support for the Win 5's embedded controller, so voiddeck sets the limit itself, through the first method that works:

1. **Kernel attribute:** `charge_control_end_threshold` on the battery, when a kernel driver exposes it.
2. **GPD Win 5 embedded controller:** EC RAM byte `0x1D` holds the BIOS charge limit as a percentage. voiddeck writes it through the kernel's `ec_sys` module (its `write_support` switch is on only during the write, and off otherwise), and only when:
   - the DMI model is on the verified list (`GPD_EC_MODELS` in `py_modules/voiddeck_root.py`),
   - the byte holds one of the BIOS values (60, 70, 80, 90, 100) just before the write, and
   - the value written is one of those values. voiddeck reads it back after each write.

Notes:
- If neither method is available, the section says so and lists the battery's `charge_*` attributes and the DMI model. Include that list when reporting a device. The BIOS setting still works either way.
- While the charger is plugged in, the section shows the **charge rate** (power going into the battery, from `power_now`). It reads 0 W while the limit holds the battery, and the status shows *Held at limit (powered by charger)*, because the Win 5 EC reports "Charging" whenever the charger is connected.
- After you change the limit, the charge rate may take a bit to update, because the charger and battery don't renegotiate instantly. The section says so above the limit buttons.
- The chosen limit is saved and re-applied at startup and every 30 s, in case the firmware resets it after a reboot or sleep.
- Until you pick a limit, voiddeck leaves the existing BIOS/EC setting alone. Unloading the plugin does not change the limit.

`SAFETY_TEMP_C` is at the top of `main.py`, and `FAN_PRESETS` at the top of `py_modules/voiddeck_root.py`.

## Root access
Setting the fan and the charge limit needs root, so Decky starts voiddeck as root. At startup voiddeck splits in two:
- **The plugin** (`main.py`) permanently switches to the normal user. It runs the panel, sensors, settings and safety check.
- **The root helper** (`py_modules/voiddeck_root.py`) accepts only a fan preset or an approved charge limit, plus requests to read what it found. It finds the files to write by itself and never takes a path or a command from the plugin.

The helper puts the fan back on Auto by itself if the plugin exits, crashes or stops sending the preset for 10 s.

## Build
```
pnpm install
pnpm build
```

Test the backend against a fake device, with the real root helper:
```
sudo python3 -m unittest discover tests
```
