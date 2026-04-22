from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    from . import backend
except ImportError:  # Support running as a plain script from this directory.
    import backend


def _print_lines(lines: list[str]) -> None:
    sys.stdout.write("\n".join(lines) + "\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fanctl", description="GUI and CLI for fancontrol")
    parser.add_argument("--config", default=str(backend.DEFAULT_CONFIG_PATH), help="Path to fancontrol config")
    parser.add_argument("--service", default=backend.SERVICE_NAME, help="Systemd service name")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("gui", help="Open the GTK GUI")
    sub.add_parser("status", help="Show service and config summary")
    sub.add_parser("sensors", help="Show live hwmon sensors")
    sub.add_parser("show-config", help="Print the raw config file")
    sub.add_parser("validate", help="Validate the config file")
    sub.add_parser("channels", help="Show parsed fan channels")

    svc = sub.add_parser("service", help="Control the fancontrol service")
    svc.add_argument("action", choices=["start", "stop", "restart", "reload"])

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    config_path = Path(args.config)

    if args.command in {None, "gui"}:
        try:
            from .gtk_app import FancontrolApplication
        except ImportError:
            from gtk_app import FancontrolApplication

        app = FancontrolApplication(config_path=config_path, service_name=args.service)
        return app.run_app([sys.argv[0]])

    if args.command == "status":
        state = backend.service_state(args.service)
        _print_lines(
            [
                f"Service: {args.service}",
                f"Active: {state.active_state}",
                f"Substate: {state.sub_state}",
                f"Enabled: {state.unit_file_state}",
                "",
                *backend.format_config_summary(backend.read_config(config_path)),
            ]
        )
        return 0

    if args.command == "sensors":
        _print_lines(backend.format_sensors(backend.read_hwmon_sensors()))
        return 0

    if args.command == "show-config":
        config = backend.read_config(config_path)
        sys.stdout.write(config.text)
        if not config.text.endswith("\n"):
            sys.stdout.write("\n")
        return 0

    if args.command == "validate":
        warnings = backend.validate_config(backend.read_config(config_path).text)
        if warnings:
            _print_lines(warnings)
            return 1
        print("Config looks valid")
        return 0

    if args.command == "channels":
        config = backend.read_config(config_path)
        channels = backend.channel_configs(config.settings)
        if not channels:
            print("No channel mappings were parsed from config")
            return 0
        lines = [
            (
                f"{channel.pwm}: temp={channel.temp_input} fan={channel.fan_input} "
                f"mintemp={channel.mintemp} maxtemp={channel.maxtemp} "
                f"minstart={channel.minstart} minstop={channel.minstop} "
                f"minpwm={channel.minpwm} maxpwm={channel.maxpwm}"
            )
            for channel in channels
        ]
        _print_lines(lines)
        return 0

    if args.command == "service":
        backend.control_service(args.action, args.service)
        return 0

    parser.error("unknown command")
    return 2
