# voiddeck

## Install
1. In Game Mode, open Decky (the `...` button) → Settings (gear) → General, and turn on **Developer mode**.
2. Open the new **Developer** tab → **Install Plugin from URL** and enter:
   `https://github.com/xoption/voiddeck/releases/latest/download/voiddeck.zip`
3. Confirm the install. voiddeck appears in the Decky plugin list.

A Decky Loader plugin with fan speed presets for SteamOS handhelds, plus a battery charge limit and button mapping on GPD devices.

## Fan
Six presets: **Silent** (10%), **25%**, **50%**, **75%**, **100%** of max fan speed, and **Auto** (the device's own temperature-based control).

The panel has five collapsible sections: **Fan**, **Sensors**, **Battery Management**, **Button Mapping** and **About**, all closed at start. Tap a section header to open or close it. **Button Mapping** only appears on the GPD devices listed under it, and **Battery Management** only on GPD devices, so on a Steam Deck the plugin doesn't touch the battery settings Steam already manages.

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

## Button Mapping
Changes what every button of a GPD controller does, in the controller itself. This is [decky-openwincontrols](https://github.com/xoption/decky-openwincontrols) built into voiddeck; the protocol comes from [OpenWinControls](https://github.com/OpenWinControls/OpenWinControls) and [libOpenWinControls](https://github.com/OpenWinControls/libOpenWinControls).

> **Tried on a real GPD Win 5 only.** On the other devices, both the mapping and the button maps are untested on hardware. Use **Try it** first.

| Device | Board | Protocol |
| --- | --- | --- |
| GPD Win 5 | G1618-05 | V2 |
| GPD Win Mini (2025) | G1617-02 / G1617-02-L | V2 |
| GPD Win Max 3 | G1638-01 | V2 |
| GPD Win 4 | G1618-04 | V1 |
| GPD Win Mini (2024) | G1617-01 | V1 |
| GPD Win Max 2 (2022 / 2025) | G1619-04 / G1619-05 | V1 |

**Open button mapping** opens a full-screen editor with an on-screen keyboard:
- **Keyboard & mouse** and, on V2, **Gamepad (Xinput)**: one key for each button in that mode.
- **Back buttons**: macros for L4, R4 and (Win 5, Max 3) R5, with up to 32 keys on V2 and 3 on V1.
- **Settings**: vibration, and stick dead zones and shoulder LEDs on the devices that have them.
- **Profiles**: save and load mappings, in the same format as OpenWinControls, and download [community profiles](https://github.com/OpenWinControls/CommunityProfiles).

### Button maps
The **wireView** section under **Button Mapping** shows the map for the device you are using. Select it to see it full screen.

Blue buttons can be mapped, and carry the names used in the editor. Grey ones can't be mapped. L4, R4 and R5 have one mapping each, not one per mode.

#### GPD Win 5
![GPD Win 5 with every button that can be mapped labeled](assets/gpd-win5-button-map.png)

- Some names differ from the markings on the device: **Select** is marked BACK, **L1** and **R1** are LB and RB, and **L2** and **R2** are LT and RT.
- **R5** is the controller/mouse switch button to the right of the screen (according to the OpenWinControls changelog), although the editor lists it under **Back buttons**. Whether it still switches modes once it is mapped isn't confirmed yet.
- The right stick's directions can only be mapped in gamepad mode. In keyboard and mouse mode the stick is the mouse.

<details>
<summary>GPD Win 4</summary>

![GPD Win 4 with every button that can be mapped labeled](assets/gpd-win4-button-map.png)

</details>

<details>
<summary>GPD Win Mini (2024)</summary>

**L4** and **R4** are above the keyboard, not on the back.

![GPD Win Mini (2024) with every button that can be mapped labeled](assets/gpd-win-mini-2024-button-map.png)

</details>

<details>
<summary>GPD Win Mini (2025)</summary>

The buttons are in the same places as on the 2024 model, but gamepad mode can be mapped too.

![GPD Win Mini (2025) with every button that can be mapped labeled](assets/gpd-win-mini-2025-button-map.png)

</details>

<details>
<summary>GPD Win Max 2 (2022 / 2025)</summary>

**L4** and **R4** are on the underside, near the rear corners.

![GPD Win Max 2 (2022 / 2025) with every button that can be mapped labeled](assets/gpd-win-max2-button-map.png)

</details>

<details>
<summary>GPD Win Max 3</summary>

**R5** is the button marked MODE, and **Select** is marked BACK. **L4**, **R4** and **R5** are above the keyboard, not on the back.

![GPD Win Max 3 with every button that can be mapped labeled](assets/gpd-win-max3-button-map.png)

</details>

### How it behaves
- **Try it** (V2) writes to the controller's temporary memory, which is lost on sleep or reboot. **Save permanently** writes to its flash. V1 devices only have the second.
- The controller is only read when you open the editor, and only written when you press a button that says so.
- The first time you open the editor, voiddeck saves the mapping it finds as the profile *Before voiddeck*. Profiles hold mappings only, not vibration, dead zones or LEDs.
- **Restore controller configuration** (under **Controller**) writes a known working configuration. It is for a controller whose memory was corrupted, and it replaces every mapping.
- Known firmware bugs, from OpenWinControls: mouse actions on back buttons only work after switching to mouse mode once, and L2 and R2 may ignore their key in keyboard mode on V2.
- The separate OpenWinControls plugin isn't needed next to this.

## Development notes
`SAFETY_TEMP_C` is at the top of `main.py`, and `FAN_PRESETS` at the top of `py_modules/voiddeck_root.py`.

## Root access
Setting the fan, the charge limit and the button mapping needs root, so Decky starts voiddeck as root. At startup voiddeck splits up:
- **The plugin** (`main.py`) permanently switches to the normal user. It runs the panel, sensors, settings, profiles, downloads and safety check.
- **The fan helper** (`py_modules/voiddeck_root.py`) accepts only a fan preset or an approved charge limit, plus requests to read what it found. It finds the files to write by itself and never takes a path or a command from the plugin.
- **The controller helper** (`py_modules/owc/helper.py`), only on devices with button mapping, reads the controller and writes changes to it after checking every value (`py_modules/owc/changes.py`). It is a process of its own, so a stuck controller can't hold up the fan's safety switch.

The fan helper puts the fan back on Auto by itself if the plugin exits, crashes or stops sending the preset for 10 s.

## Build
```
pnpm install
pnpm build
```

Test the backend against a fake device, with the real root helpers:
```
sudo python3 -m unittest discover tests
```

`python tools/gen_keymaps.py <libOpenWinControls>/src` regenerates the key tables and reset data from upstream.

## License
GPL-3.0-or-later (`LICENSE`), because the button mapping in `py_modules/owc` and `src/controller` is ported from OpenWinControls and libOpenWinControls, Copyright (C) 2026 kylon. The rest of voiddeck was published under the BSD 3-Clause license, whose notice is kept in `LICENSE.BSD-3-Clause`.
