from __future__ import annotations

import tempfile
from pathlib import Path
import unittest
from unittest import mock

from fancontrol_gui import backend


class BackendTests(unittest.TestCase):
    def test_parse_settings(self) -> None:
        text = """# comment
INTERVAL=10
FCTEMPS=hwmon1/pwm1=hwmon0/temp1_input
FCFANS=hwmon1/pwm1=hwmon1/fan1_input
"""
        settings = backend.parse_settings(text)
        self.assertEqual(settings["INTERVAL"], "10")
        self.assertEqual(settings["FCTEMPS"], "hwmon1/pwm1=hwmon0/temp1_input")
        self.assertEqual(settings["FCFANS"], "hwmon1/pwm1=hwmon1/fan1_input")

    def test_validate_config_reports_missing_keys(self) -> None:
        warnings = backend.validate_config("INTERVAL=10\n")
        self.assertIn("Missing required setting: FCTEMPS", warnings)
        self.assertIn("Missing required setting: FCFANS", warnings)

    def test_channel_configs_parses_structured_rows(self) -> None:
        text = (
            "INTERVAL=10\n"
            "FCTEMPS=hwmon2/pwm1=hwmon0/temp1_input\n"
            "FCFANS=hwmon2/pwm1=hwmon2/fan1_input\n"
            "MINTEMP=hwmon2/pwm1=30\n"
            "MAXTEMP=hwmon2/pwm1=70\n"
            "MINSTART=hwmon2/pwm1=150\n"
            "MINSTOP=hwmon2/pwm1=120\n"
            "MINPWM=hwmon2/pwm1=0\n"
            "MAXPWM=hwmon2/pwm1=255\n"
        )
        settings = backend.parse_settings(text)
        channels = backend.channel_configs(settings)
        self.assertEqual(len(channels), 1)
        row = channels[0]
        self.assertEqual(row.pwm, "hwmon2/pwm1")
        self.assertEqual(row.temp_input, "hwmon0/temp1_input")
        self.assertEqual(row.fan_input, "hwmon2/fan1_input")
        self.assertEqual(row.mintemp, 30)
        self.assertEqual(row.maxpwm, 255)

    def test_apply_channel_configs_updates_text(self) -> None:
        base = "INTERVAL=5\n# keep\n"
        updated = backend.apply_channel_configs(
            base,
            [
                backend.ChannelConfig(
                    pwm="hwmon1/pwm1",
                    temp_input="hwmon0/temp1_input",
                    fan_input="hwmon1/fan1_input",
                    mintemp=35,
                    maxtemp=75,
                    minstart=160,
                    minstop=120,
                    minpwm=60,
                    maxpwm=200,
                )
            ],
            interval=10,
        )
        settings = backend.parse_settings(updated)
        self.assertEqual(settings["INTERVAL"], "10")
        self.assertEqual(settings["FCTEMPS"], "hwmon1/pwm1=hwmon0/temp1_input")
        self.assertIn("# keep", updated)

    def test_validate_config_reports_bad_ranges(self) -> None:
        text = (
            "INTERVAL=10\n"
            "FCTEMPS=hwmon1/pwm1=hwmon0/temp1_input\n"
            "FCFANS=hwmon1/pwm1=hwmon1/fan1_input\n"
            "MINTEMP=hwmon1/pwm1=80\n"
            "MAXTEMP=hwmon1/pwm1=70\n"
            "MINSTART=hwmon1/pwm1=100\n"
            "MINSTOP=hwmon1/pwm1=120\n"
            "MINPWM=hwmon1/pwm1=200\n"
            "MAXPWM=hwmon1/pwm1=150\n"
        )
        warnings = backend.validate_config(text)
        self.assertIn("hwmon1/pwm1: MAXTEMP should be greater than MINTEMP", warnings)
        self.assertIn("hwmon1/pwm1: MAXPWM should be >= MINPWM", warnings)
        self.assertIn("hwmon1/pwm1: MINSTART should be >= MINSTOP", warnings)

    def test_save_config_writes_local_file_as_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fancontrol"
            with mock.patch("fancontrol_gui.backend.os.geteuid", return_value=0):
                backend.save_config("INTERVAL=10\n", path)
            self.assertEqual(path.read_text(), "INTERVAL=10\n")

    def test_read_hwmon_sensors_from_fake_tree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hwmon0 = root / "hwmon0"
            hwmon0.mkdir()
            (hwmon0 / "name").write_text("coretemp\n")
            (hwmon0 / "temp1_input").write_text("42000\n")
            (hwmon0 / "temp1_label").write_text("Package id 0\n")
            (hwmon0 / "fan1_input").write_text("1200\n")
            rows = backend.read_hwmon_sensors(root)
            lines = backend.format_sensors(rows)
            self.assertIn("[coretemp]", lines[0])
            self.assertIn("Package id 0: 42.0 °C", lines)
            self.assertIn("fan1: 1200 RPM", lines)


if __name__ == "__main__":
    unittest.main()

