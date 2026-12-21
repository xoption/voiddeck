# voiddeck

## Install on Steam Deck
1. In Game Mode, open Decky (the `...` button) → Settings (gear) → General, and turn on **Developer mode**.
2. Open the new **Developer** tab → **Install Plugin from URL** and enter:
   `https://github.com/xoption/voiddeck/releases/latest/download/voiddeck.zip`
3. Confirm the install. voiddeck appears in the Decky plugin list.

A Decky Loader plugin for the Steam Deck with two sections:

## Fan
Six presets: **Silent** (1200 RPM), **25%**, **50%**, **75%**, **100%** of max fan speed (7000 RPM), and **Auto** (SteamOS's own temperature-based control).

- Manual presets stop `jupiter-fan-control.service` and write the target RPM to the fan driver every 2 s.
- **Safety:** if the CPU or GPU reaches 90 °C on a manual preset, the plugin switches to Auto and shows a notification.
- When the plugin unloads or is uninstalled, the fan goes back to Auto.
- The values are constants at the top of `main.py` (`SILENT_RPM`, `DEFAULT_MAX_RPM`, `SAFETY_TEMP_C`).

## Lossless Scaling
An on/off toggle for [lsfg-vk](https://lsfg-vk.dev), the Linux version of Lossless Scaling frame generation. It works with both lsfg-vk v2 and v1.

Requirements:
1. Lossless Scaling owned on Steam, and lsfg-vk installed. lsfg-vk's docs recommend the lsfg-vk Decky plugin or the manual install from builds.lsfg-vk.dev for SteamOS.
2. For each game you want it in, go to **Properties → Launch Options** and set:
   `LSFGVK_PROFILE=voiddeck LSFG_PROCESS=voiddeck %command%`

The toggle edits a `voiddeck` profile in `~/.config/lsfg-vk/conf.toml`: on = 2x frame generation, off = 1x (no generated frames). Your own profiles in that file are not touched. With v2 the change applies while the game is running; with v1 it applies the next time the game starts.

## Build
```
pnpm install
pnpm build
```
