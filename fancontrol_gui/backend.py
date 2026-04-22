from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
from typing import Iterable


SERVICE_NAME = "fancontrol.service"
DEFAULT_CONFIG_PATH = Path("/etc/fancontrol")
DEFAULT_HWMON_ROOT = Path("/sys/class/hwmon")


class FancontrolError(RuntimeError):
    pass


@dataclass(frozen=True)
class ServiceState:
    active_state: str
    sub_state: str
    unit_file_state: str


@dataclass(frozen=True)
class SensorRow:
    group: str
    name: str
    value: str


@dataclass(frozen=True)
class ConfigFile:
    path: Path
    text: str
    settings: dict[str, str]


@dataclass(frozen=True)
class ChannelConfig:
    pwm: str
    temp_input: str
    fan_input: str
    mintemp: int
    maxtemp: int
    minstart: int
    minstop: int
    minpwm: int
    maxpwm: int


def _run(argv: list[str], *, check: bool = True, timeout: int = 20) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise FancontrolError(f"Missing command: {argv[0]}") from exc

    if check and result.returncode != 0:
        details = result.stderr.strip() or result.stdout.strip() or f"exit code {result.returncode}"
        raise FancontrolError(f"{' '.join(argv)} failed: {details}")
    return result


def command_exists(name: str) -> bool:
    return shutil.which(name) is not None


def _privileged_prefix() -> list[str]:
    if os.geteuid() == 0:
        return []
    if command_exists("pkexec"):
        return ["pkexec"]
    if command_exists("sudo"):
        return ["sudo"]
    raise FancontrolError("Need root access and neither pkexec nor sudo is available")


def run_privileged(argv: list[str], *, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return _run(_privileged_prefix() + argv, timeout=timeout)


def read_config(path: Path = DEFAULT_CONFIG_PATH) -> ConfigFile:
    if path.exists():
        text = path.read_text(encoding="utf-8", errors="replace")
    else:
        text = "# /etc/fancontrol not found yet\n"
    return ConfigFile(path=path, text=text, settings=parse_settings(text))


def parse_settings(text: str) -> dict[str, str]:
    settings: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = re.match(r"^([A-Z0-9_]+)=(.*)$", stripped)
        if match:
            settings[match.group(1)] = match.group(2)
    return settings


def parse_mapping(value: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for token in value.split():
        if "=" not in token:
            continue
        left, right = token.split("=", 1)
        left = left.strip()
        right = right.strip()
        if left and right:
            mapping[left] = right
    return mapping


def parse_int_mapping(value: str) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for key, raw in parse_mapping(value).items():
        try:
            mapping[key] = int(raw)
        except ValueError:
            continue
    return mapping


def channel_configs(settings: dict[str, str]) -> list[ChannelConfig]:
    fctemps = parse_mapping(settings.get("FCTEMPS", ""))
    fcfans = parse_mapping(settings.get("FCFANS", ""))
    mintemp = parse_int_mapping(settings.get("MINTEMP", ""))
    maxtemp = parse_int_mapping(settings.get("MAXTEMP", ""))
    minstart = parse_int_mapping(settings.get("MINSTART", ""))
    minstop = parse_int_mapping(settings.get("MINSTOP", ""))
    minpwm = parse_int_mapping(settings.get("MINPWM", ""))
    maxpwm = parse_int_mapping(settings.get("MAXPWM", ""))

    keys = sorted(
        set(fctemps)
        | set(fcfans)
        | set(mintemp)
        | set(maxtemp)
        | set(minstart)
        | set(minstop)
        | set(minpwm)
        | set(maxpwm)
    )
    rows: list[ChannelConfig] = []
    for key in keys:
        rows.append(
            ChannelConfig(
                pwm=key,
                temp_input=fctemps.get(key, ""),
                fan_input=fcfans.get(key, ""),
                mintemp=mintemp.get(key, 30),
                maxtemp=maxtemp.get(key, 70),
                minstart=minstart.get(key, 150),
                minstop=minstop.get(key, 120),
                minpwm=minpwm.get(key, 0),
                maxpwm=maxpwm.get(key, 255),
            )
        )
    return rows


def _encode_mapping(mapping: dict[str, str]) -> str:
    return " ".join(f"{key}={value}" for key, value in sorted(mapping.items()))


def _upsert_setting_lines(text: str, updates: dict[str, str]) -> str:
    lines = text.splitlines()
    seen: set[str] = set()
    out: list[str] = []

    for line in lines:
        match = re.match(r"^([A-Z0-9_]+)=(.*)$", line.strip())
        if match and match.group(1) in updates:
            key = match.group(1)
            out.append(f"{key}={updates[key]}")
            seen.add(key)
        else:
            out.append(line)

    for key in sorted(updates):
        if key not in seen:
            out.append(f"{key}={updates[key]}")

    return "\n".join(out).rstrip("\n") + "\n"


def apply_channel_configs(text: str, channels: list[ChannelConfig], interval: int | None = None) -> str:
    fctemps: dict[str, str] = {}
    fcfans: dict[str, str] = {}
    mintemp: dict[str, str] = {}
    maxtemp: dict[str, str] = {}
    minstart: dict[str, str] = {}
    minstop: dict[str, str] = {}
    minpwm: dict[str, str] = {}
    maxpwm: dict[str, str] = {}

    for channel in channels:
        if not channel.pwm:
            continue
        fctemps[channel.pwm] = channel.temp_input
        fcfans[channel.pwm] = channel.fan_input
        mintemp[channel.pwm] = str(channel.mintemp)
        maxtemp[channel.pwm] = str(channel.maxtemp)
        minstart[channel.pwm] = str(channel.minstart)
        minstop[channel.pwm] = str(channel.minstop)
        minpwm[channel.pwm] = str(channel.minpwm)
        maxpwm[channel.pwm] = str(channel.maxpwm)

    updates = {
        "FCTEMPS": _encode_mapping(fctemps),
        "FCFANS": _encode_mapping(fcfans),
        "MINTEMP": _encode_mapping(mintemp),
        "MAXTEMP": _encode_mapping(maxtemp),
        "MINSTART": _encode_mapping(minstart),
        "MINSTOP": _encode_mapping(minstop),
        "MINPWM": _encode_mapping(minpwm),
        "MAXPWM": _encode_mapping(maxpwm),
    }
    if interval is not None:
        updates["INTERVAL"] = str(interval)

    return _upsert_setting_lines(text, updates)


def validate_config(text: str) -> list[str]:
    settings = parse_settings(text)
    warnings: list[str] = []
    for key in ("INTERVAL", "FCTEMPS", "FCFANS"):
        if key not in settings:
            warnings.append(f"Missing required setting: {key}")
    if "INTERVAL" in settings:
        try:
            if int(settings["INTERVAL"].strip('"')) <= 0:
                warnings.append("INTERVAL should be greater than zero")
        except ValueError:
            warnings.append("INTERVAL should be an integer")

    fctemps = parse_mapping(settings.get("FCTEMPS", ""))
    fcfans = parse_mapping(settings.get("FCFANS", ""))
    if fctemps and fcfans and set(fctemps) != set(fcfans):
        missing_fans = sorted(set(fctemps) - set(fcfans))
        missing_temps = sorted(set(fcfans) - set(fctemps))
        if missing_fans:
            warnings.append("FCFANS missing pwm entries: " + ", ".join(missing_fans))
        if missing_temps:
            warnings.append("FCTEMPS missing pwm entries: " + ", ".join(missing_temps))

    for label in ("MINTEMP", "MAXTEMP", "MINSTART", "MINSTOP", "MINPWM", "MAXPWM"):
        parsed = parse_int_mapping(settings.get(label, ""))
        raw = parse_mapping(settings.get(label, ""))
        if raw and len(parsed) != len(raw):
            warnings.append(f"{label} should contain only integer values")

    channels = channel_configs(settings)
    for channel in channels:
        if channel.maxtemp <= channel.mintemp:
            warnings.append(f"{channel.pwm}: MAXTEMP should be greater than MINTEMP")
        if channel.maxpwm < channel.minpwm:
            warnings.append(f"{channel.pwm}: MAXPWM should be >= MINPWM")
        if channel.minstart < channel.minstop:
            warnings.append(f"{channel.pwm}: MINSTART should be >= MINSTOP")
        if not channel.temp_input:
            warnings.append(f"{channel.pwm}: missing temp sensor mapping")
        if not channel.fan_input:
            warnings.append(f"{channel.pwm}: missing fan sensor mapping")
    return warnings


def _write_local(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def save_config(text: str, path: Path = DEFAULT_CONFIG_PATH) -> None:
    if os.geteuid() == 0:
        _write_local(path, text)
        return

    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8") as handle:
        handle.write(text)
        temp_path = Path(handle.name)

    try:
        run_privileged(["install", "-m", "0644", str(temp_path), str(path)])
    finally:
        temp_path.unlink(missing_ok=True)


def service_state(service: str = SERVICE_NAME) -> ServiceState:
    show = _run(
        [
            "systemctl",
            "show",
            service,
            "--property=ActiveState",
            "--property=SubState",
            "--property=UnitFileState",
        ],
        check=False,
    )
    values: dict[str, str] = {}
    for line in show.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key] = value
    return ServiceState(
        active_state=values.get("ActiveState", "unknown"),
        sub_state=values.get("SubState", "unknown"),
        unit_file_state=values.get("UnitFileState", "unknown"),
    )


def control_service(action: str, service: str = SERVICE_NAME) -> None:
    if action not in {"start", "stop", "restart", "reload"}:
        raise FancontrolError(f"Unsupported service action: {action}")
    run_privileged(["systemctl", action, service])


def _read_int(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def read_hwmon_sensors(root: Path = DEFAULT_HWMON_ROOT) -> list[SensorRow]:
    rows: list[SensorRow] = []
    if not root.exists():
        return rows

    for hwmon_dir in sorted(root.glob("hwmon*")):
        chip = _read_int(hwmon_dir / "name") or hwmon_dir.name
        chip_rows: list[SensorRow] = []

        for item in sorted(hwmon_dir.iterdir()):
            name = item.name
            if not item.is_file():
                continue

            if name.startswith("temp") and name.endswith("_input"):
                base = name[:-6]
                label = _read_int(hwmon_dir / f"{base}_label") or base
                raw = _read_int(item)
                if raw is None:
                    continue
                try:
                    value = f"{int(raw) / 1000:.1f} °C"
                except ValueError:
                    value = raw
                chip_rows.append(SensorRow(chip, label, value))
            elif name.startswith("fan") and name.endswith("_input"):
                base = name[:-6]
                raw = _read_int(item)
                if raw is not None:
                    chip_rows.append(SensorRow(chip, base, f"{raw} RPM"))
            elif name.startswith("pwm") and name[3:].isdigit():
                raw = _read_int(item)
                if raw is not None:
                    chip_rows.append(SensorRow(chip, name, raw))
            elif name.startswith("pwm") and name.endswith("_enable"):
                raw = _read_int(item)
                if raw is not None:
                    chip_rows.append(SensorRow(chip, name, raw))

        rows.extend(chip_rows)

    return rows


def format_config_summary(config: ConfigFile) -> list[str]:
    settings = config.settings
    lines = [f"Config: {config.path}"]
    if not config.path.exists():
        lines.append("Config file does not exist yet. Create it with pwmconfig or save one from the GUI.")
        return lines

    for key in ("INTERVAL", "DEVPATH", "DEVNAME", "FCTEMPS", "FCFANS", "MINTEMP", "MAXTEMP", "MINSTART", "MINSTOP", "MINPWM", "MAXPWM"):
        value = settings.get(key)
        if value:
            lines.append(f"{key}={value}")
    warnings = validate_config(config.text)
    if warnings:
        lines.append("")
        lines.extend(f"Warning: {warning}" for warning in warnings)

    channels = channel_configs(settings)
    if channels:
        lines.append("")
        lines.append("Channels:")
        for channel in channels:
            lines.append(
                f"{channel.pwm}: temp={channel.temp_input} fan={channel.fan_input} "
                f"mintemp={channel.mintemp} maxtemp={channel.maxtemp} "
                f"minstart={channel.minstart} minstop={channel.minstop} "
                f"minpwm={channel.minpwm} maxpwm={channel.maxpwm}"
            )
    return lines


def format_sensors(rows: Iterable[SensorRow]) -> list[str]:
    lines: list[str] = []
    current_chip = None
    for row in rows:
        if row.group != current_chip:
            current_chip = row.group
            lines.append(f"[{current_chip}]")
        lines.append(f"{row.name}: {row.value}")
    if not lines:
        lines.append("No hwmon sensors found under /sys/class/hwmon")
    return lines

