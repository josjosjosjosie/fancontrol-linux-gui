# fancontrol-gui

Modern GTK + CLI control surface for Linux fan tuning with `lm_sensors` and `fancontrol`.

[![Platform](https://img.shields.io/badge/platform-linux-black)](#)
[![Python](https://img.shields.io/badge/python-3.11%2B-3776AB)](#)
[![GUI](https://img.shields.io/badge/gtk-4-4A86CF)](#)
[![License](https://img.shields.io/badge/license-NC--NoRemix-red)](LICENSE)

## What It Does

- Edits `/etc/fancontrol` with both GUI and terminal workflows.
- Keeps GUI and CLI synced through one backend parser/writer.
- Shows service state for `fancontrol.service`.
- Reads live hwmon sensor values.
- Lets you edit channel mappings (`FCTEMPS`, `FCFANS`, `MINTEMP`, `MAXTEMP`, `MINSTART`, `MINSTOP`, `MINPWM`, `MAXPWM`) safely in a dedicated Channels view.

## Quick Start

### 1) Install Linux dependencies

You need packages that provide:

- Python 3.11+
- GTK 4 Python bindings (`gi` / `python-gobject`)
- `lm_sensors`
- `fancontrol`
- `systemd`

On Arch-based systems:

```bash
sudo pacman -S python python-gobject gtk4 lm_sensors fancontrol
```

### 2) Run

```bash
python3 -m fancontrol_gui gui
python3 -m fancontrol_gui status
python3 -m fancontrol_gui sensors
python3 -m fancontrol_gui channels
```

## CLI Commands

```bash
python3 -m fancontrol_gui gui
python3 -m fancontrol_gui status
python3 -m fancontrol_gui sensors
python3 -m fancontrol_gui show-config
python3 -m fancontrol_gui validate
python3 -m fancontrol_gui channels
python3 -m fancontrol_gui service start
python3 -m fancontrol_gui service stop
python3 -m fancontrol_gui service restart
python3 -m fancontrol_gui service reload
```

## Config + Privileges

- Default config path is `/etc/fancontrol`.
- Saving config and service actions may require root.
- The app uses `pkexec` first, then `sudo` as fallback.
- If no config exists yet, run `pwmconfig` first or create one from GUI and save.

## Project Layout

```text
fancontrol_gui/
	backend.py      # fancontrol parsing/writing, service control, sensors
	cli.py          # terminal interface
	gtk_app.py      # GTK 4 application
	__main__.py     # module entrypoint
	main.py         # script-compatible entrypoint
tests/
```

## Contribution Policy

Pull requests are welcome.

This repository is intentionally **non-commercial** and **no-remix** for public redistribution. See [LICENSE](LICENSE) and [CONTRIBUTING.md](CONTRIBUTING.md) for exact terms and the PR contribution exception.

## Safety Notice

Incorrect fan curves can overheat or damage hardware. Validate every change, monitor temperatures during testing, and apply conservative values first.

