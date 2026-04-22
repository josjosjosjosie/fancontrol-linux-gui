from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk

try:
    from . import backend
except ImportError:  # Support running as a plain script from this directory.
    import backend


@dataclass
class ChannelEditorRow:
    box: Gtk.Box
    pwm: Gtk.Entry
    temp_input: Gtk.Entry
    fan_input: Gtk.Entry
    mintemp: Gtk.SpinButton
    maxtemp: Gtk.SpinButton
    minstart: Gtk.SpinButton
    minstop: Gtk.SpinButton
    minpwm: Gtk.SpinButton
    maxpwm: Gtk.SpinButton


class FancontrolWindow(Gtk.ApplicationWindow):
    def __init__(self, app: "FancontrolApplication") -> None:
        super().__init__(application=app, title="Fancontrol GUI")
        self.set_default_size(1080, 760)
        self._app = app
        self._config = backend.read_config(app.config_path)
        self._dirty = False

        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        main.set_margin_top(12)
        main.set_margin_bottom(12)
        main.set_margin_start(12)
        main.set_margin_end(12)
        self.set_child(main)

        warning = Gtk.Label(
            label="Fan control can damage hardware if unsafe temperatures or PWM values are set. Keep an eye on the live readings.",
            xalign=0,
        )
        warning.set_wrap(True)
        main.append(warning)

        self._state_label = Gtk.Label(label="", xalign=0)
        self._state_label.set_wrap(True)
        main.append(self._state_label)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        main.append(controls)

        self._refresh_button = Gtk.Button(label="Refresh")
        self._refresh_button.connect("clicked", self.on_refresh_clicked)
        controls.append(self._refresh_button)

        self._save_button = Gtk.Button(label="Save config")
        self._save_button.connect("clicked", self.on_save_clicked)
        controls.append(self._save_button)

        self._apply_button = Gtk.Button(label="Save + restart")
        self._apply_button.connect("clicked", self.on_apply_clicked)
        controls.append(self._apply_button)

        self._start_button = Gtk.Button(label="Start")
        self._start_button.connect("clicked", lambda *_: self.on_service_action("start"))
        controls.append(self._start_button)

        self._stop_button = Gtk.Button(label="Stop")
        self._stop_button.connect("clicked", lambda *_: self.on_service_action("stop"))
        controls.append(self._stop_button)

        self._restart_button = Gtk.Button(label="Restart")
        self._restart_button.connect("clicked", lambda *_: self.on_service_action("restart"))
        controls.append(self._restart_button)

        stack = Gtk.Stack()
        stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        stack.set_vexpand(True)
        stack.set_hexpand(True)

        switcher = Gtk.StackSwitcher(stack=stack)
        main.append(switcher)
        main.append(stack)

        sensor_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._sensor_list = Gtk.ListBox()
        self._sensor_list.set_selection_mode(Gtk.SelectionMode.NONE)
        sensor_scroller = Gtk.ScrolledWindow()
        sensor_scroller.set_vexpand(True)
        sensor_scroller.set_hexpand(True)
        sensor_scroller.set_child(self._sensor_list)
        sensor_box.append(sensor_scroller)
        stack.add_titled(sensor_box, "sensors", "Sensors")

        config_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._config_text = Gtk.TextView()
        self._config_text.set_monospace(True)
        self._config_buffer = self._config_text.get_buffer()
        self._config_buffer.connect("changed", self.on_config_changed)
        config_scroller = Gtk.ScrolledWindow()
        config_scroller.set_vexpand(True)
        config_scroller.set_hexpand(True)
        config_scroller.set_child(self._config_text)
        config_box.append(config_scroller)
        stack.add_titled(config_box, "config", "Config")

        channel_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        channel_toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        channel_box.append(channel_toolbar)

        channel_toolbar.append(Gtk.Label(label="Interval (s):", xalign=0))
        self._interval_spin = Gtk.SpinButton.new_with_range(1, 600, 1)
        self._interval_spin.set_width_chars(5)
        channel_toolbar.append(self._interval_spin)

        add_channel_button = Gtk.Button(label="Add channel")
        add_channel_button.connect("clicked", self.on_add_channel_clicked)
        channel_toolbar.append(add_channel_button)

        load_channels_button = Gtk.Button(label="Load from config")
        load_channels_button.connect("clicked", self.on_load_channels_clicked)
        channel_toolbar.append(load_channels_button)

        apply_channels_button = Gtk.Button(label="Apply channels to config")
        apply_channels_button.connect("clicked", self.on_apply_channels_clicked)
        channel_toolbar.append(apply_channels_button)

        self._channel_rows: list[ChannelEditorRow] = []
        self._channel_list = Gtk.ListBox()
        self._channel_list.set_selection_mode(Gtk.SelectionMode.NONE)
        channel_scroller = Gtk.ScrolledWindow()
        channel_scroller.set_vexpand(True)
        channel_scroller.set_hexpand(True)
        channel_scroller.set_child(self._channel_list)
        channel_box.append(channel_scroller)
        stack.add_titled(channel_box, "channels", "Channels")

        self._summary = Gtk.TextView()
        self._summary.set_editable(False)
        self._summary.set_cursor_visible(False)
        self._summary.set_monospace(True)
        summary_scroller = Gtk.ScrolledWindow()
        summary_scroller.set_vexpand(False)
        summary_scroller.set_min_content_height(160)
        summary_scroller.set_child(self._summary)
        main.append(summary_scroller)

        self._status_label = Gtk.Label(label="", xalign=0)
        self._status_label.set_wrap(True)
        main.append(self._status_label)

        self.refresh_all()
        GLib.timeout_add_seconds(5, self._periodic_refresh)

    def set_status(self, text: str) -> None:
        self._status_label.set_text(text)

    def on_config_changed(self, *_args: object) -> None:
        self._dirty = self._config_buffer.get_modified()

    def _buffer_text(self) -> str:
        start, end = self._config_buffer.get_bounds()
        return self._config_buffer.get_text(start, end, True)

    def refresh_all(self) -> None:
        self._config = backend.read_config(self._app.config_path)
        self._config_buffer.set_text(self._config.text, -1)
        self._config_buffer.set_modified(False)
        self._dirty = False
        self._load_channels_from_config(self._config)
        self.refresh_service()
        self.refresh_sensors()
        self.refresh_summary()
        self.set_status("Ready")

    def _make_spin(self, lower: int, upper: int, step: int, value: int) -> Gtk.SpinButton:
        spin = Gtk.SpinButton.new_with_range(lower, upper, step)
        spin.set_value(value)
        spin.set_width_chars(5)
        return spin

    def _remove_channel_row(self, row: ChannelEditorRow) -> None:
        self._channel_rows = [item for item in self._channel_rows if item is not row]
        widget_to_remove = row.box
        parent = row.box.get_parent()
        if parent is not None and parent is not self._channel_list:
            widget_to_remove = parent
        self._channel_list.remove(widget_to_remove)
        self._dirty = True
        self.set_status("Channel removed. Save to persist.")

    def _append_channel_row(self, channel: backend.ChannelConfig | None = None) -> None:
        source = channel or backend.ChannelConfig(
            pwm="",
            temp_input="",
            fan_input="",
            mintemp=30,
            maxtemp=70,
            minstart=150,
            minstop=120,
            minpwm=0,
            maxpwm=255,
        )

        row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

        pwm = Gtk.Entry()
        pwm.set_placeholder_text("pwm key e.g. hwmon2/pwm1")
        pwm.set_text(source.pwm)
        pwm.set_width_chars(18)
        row_box.append(pwm)

        temp_input = Gtk.Entry()
        temp_input.set_placeholder_text("temp input e.g. hwmon1/temp2_input")
        temp_input.set_text(source.temp_input)
        temp_input.set_width_chars(20)
        row_box.append(temp_input)

        fan_input = Gtk.Entry()
        fan_input.set_placeholder_text("fan input e.g. hwmon2/fan1_input")
        fan_input.set_text(source.fan_input)
        fan_input.set_width_chars(20)
        row_box.append(fan_input)

        mintemp = self._make_spin(0, 150, 1, source.mintemp)
        maxtemp = self._make_spin(1, 150, 1, source.maxtemp)
        minstart = self._make_spin(0, 255, 1, source.minstart)
        minstop = self._make_spin(0, 255, 1, source.minstop)
        minpwm = self._make_spin(0, 255, 1, source.minpwm)
        maxpwm = self._make_spin(0, 255, 1, source.maxpwm)

        for label, widget in (
            ("MinT", mintemp),
            ("MaxT", maxtemp),
            ("Start", minstart),
            ("Stop", minstop),
            ("MinPWM", minpwm),
            ("MaxPWM", maxpwm),
        ):
            row_box.append(Gtk.Label(label=label, xalign=0))
            row_box.append(widget)

        row = ChannelEditorRow(
            box=row_box,
            pwm=pwm,
            temp_input=temp_input,
            fan_input=fan_input,
            mintemp=mintemp,
            maxtemp=maxtemp,
            minstart=minstart,
            minstop=minstop,
            minpwm=minpwm,
            maxpwm=maxpwm,
        )

        remove_button = Gtk.Button(label="Remove")
        remove_button.connect("clicked", lambda *_: self._remove_channel_row(row))
        row_box.append(remove_button)

        self._channel_rows.append(row)
        self._channel_list.append(row_box)

    def _parse_interval_value(self, settings: dict[str, str]) -> int:
        raw = settings.get("INTERVAL", "10").strip('"')
        try:
            parsed = int(raw)
        except ValueError:
            return 10
        return max(1, min(parsed, 600))

    def _load_channels_from_config(self, config: backend.ConfigFile) -> None:
        self._interval_spin.set_value(self._parse_interval_value(config.settings))

        while child := self._channel_list.get_first_child():
            self._channel_list.remove(child)
        self._channel_rows.clear()

        channels = backend.channel_configs(config.settings)
        for channel in channels:
            self._append_channel_row(channel)
        if not channels:
            self._append_channel_row()

    def _channel_rows_to_model(self) -> list[backend.ChannelConfig]:
        rows: list[backend.ChannelConfig] = []
        for row in self._channel_rows:
            pwm = row.pwm.get_text().strip()
            if not pwm:
                continue
            rows.append(
                backend.ChannelConfig(
                    pwm=pwm,
                    temp_input=row.temp_input.get_text().strip(),
                    fan_input=row.fan_input.get_text().strip(),
                    mintemp=row.mintemp.get_value_as_int(),
                    maxtemp=row.maxtemp.get_value_as_int(),
                    minstart=row.minstart.get_value_as_int(),
                    minstop=row.minstop.get_value_as_int(),
                    minpwm=row.minpwm.get_value_as_int(),
                    maxpwm=row.maxpwm.get_value_as_int(),
                )
            )
        return rows

    def on_add_channel_clicked(self, *_args: object) -> None:
        self._append_channel_row()

    def on_load_channels_clicked(self, *_args: object) -> None:
        try:
            text = self._buffer_text()
            config = backend.ConfigFile(path=self._app.config_path, text=text, settings=backend.parse_settings(text))
            self._load_channels_from_config(config)
            self.set_status("Channel form loaded from config text")
        except Exception as exc:
            self._show_error("Load channels failed", str(exc))

    def on_apply_channels_clicked(self, *_args: object) -> None:
        try:
            updated = backend.apply_channel_configs(
                self._buffer_text(),
                self._channel_rows_to_model(),
                interval=self._interval_spin.get_value_as_int(),
            )
            self._config_buffer.set_text(updated, -1)
            self._config_buffer.set_modified(True)
            self._dirty = True
            self._config = backend.ConfigFile(
                path=self._app.config_path,
                text=updated,
                settings=backend.parse_settings(updated),
            )
            self.refresh_summary()
            self.set_status("Channel settings applied to config text. Save to persist.")
        except Exception as exc:
            self._show_error("Apply channels failed", str(exc))

    def refresh_service(self) -> None:
        try:
            state = backend.service_state(self._app.service_name)
            self._state_label.set_text(
                f"Service: {self._app.service_name} | active={state.active_state} | substate={state.sub_state} | enabled={state.unit_file_state}"
            )
        except Exception as exc:  # surfaced in dialog below when action is requested
            self._state_label.set_text(f"Service: {self._app.service_name} | {exc}")

    def refresh_sensors(self) -> None:
        while child := self._sensor_list.get_first_child():
            self._sensor_list.remove(child)
        rows = backend.read_hwmon_sensors()
        for row in rows:
            line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            group = Gtk.Label(label=row.group, xalign=0)
            group.set_width_chars(18)
            group.set_selectable(True)
            name = Gtk.Label(label=row.name, xalign=0)
            name.set_hexpand(True)
            name.set_selectable(True)
            value = Gtk.Label(label=row.value, xalign=1)
            value.set_selectable(True)
            line.append(group)
            line.append(name)
            line.append(value)
            self._sensor_list.append(line)
        if not rows:
            empty = Gtk.Label(label="No hwmon sensors found under /sys/class/hwmon", xalign=0)
            self._sensor_list.append(empty)

    def refresh_summary(self) -> None:
        summary_buffer = self._summary.get_buffer()
        summary_buffer.set_text("\n".join(backend.format_config_summary(self._config)), -1)

    def _show_error(self, title: str, message: str) -> None:
        dialog = Gtk.Dialog(title=title, transient_for=self, modal=True)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        area = dialog.get_content_area()
        label = Gtk.Label(label=message, xalign=0)
        label.set_wrap(True)
        label.set_selectable(True)
        area.append(label)
        dialog.connect("response", lambda dlg, *_: dlg.destroy())
        dialog.present()

    def _save_config(self) -> None:
        text = self._buffer_text()
        backend.save_config(text, self._app.config_path)
        self._config = backend.read_config(self._app.config_path)
        self._config_buffer.set_modified(False)
        self._dirty = False
        self.refresh_summary()
        self.set_status(f"Saved {self._app.config_path}")

    def on_save_clicked(self, *_args: object) -> None:
        try:
            self._save_config()
        except Exception as exc:
            self._show_error("Save failed", str(exc))

    def on_apply_clicked(self, *_args: object) -> None:
        try:
            self._save_config()
            backend.control_service("restart", self._app.service_name)
            self.refresh_service()
            self.set_status("Configuration saved and service restarted")
        except Exception as exc:
            self._show_error("Apply failed", str(exc))

    def on_service_action(self, action: str) -> None:
        try:
            backend.control_service(action, self._app.service_name)
            self.refresh_service()
            self.set_status(f"Service {action} requested")
        except Exception as exc:
            self._show_error(f"Service {action} failed", str(exc))

    def on_refresh_clicked(self, *_args: object) -> None:
        self.refresh_all()

    def _periodic_refresh(self) -> bool:
        self.refresh_service()
        self.refresh_sensors()
        if not self._dirty:
            self._config = backend.read_config(self._app.config_path)
            self.refresh_summary()
        return True


class FancontrolApplication(Gtk.Application):
    def __init__(self, *, config_path=backend.DEFAULT_CONFIG_PATH, service_name=backend.SERVICE_NAME) -> None:
        super().__init__(
            application_id="local.fancontrol.gui",
            flags=Gio.ApplicationFlags.HANDLES_OPEN,
        )
        self.config_path = config_path
        self.service_name = service_name

    def do_activate(self) -> None:  # noqa: N802
        window = FancontrolWindow(self)
        window.present()

    def do_open(self, files, n_files, hint):  # noqa: N802
        if n_files > 0:
            first = files[0]
            path = first.get_path()
            if path:
                candidate = Path(path)
                if candidate.is_file():
                    self.config_path = candidate
        self.do_activate()

    def run_app(self, argv: list[str] | None = None) -> int:
        return self.run(argv or [])

