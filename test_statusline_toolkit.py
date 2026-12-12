#!/usr/bin/env python3
"""
Unit tests for statusline_toolkit.py.

Uses only unittest (standard library) so running the test suite requires
no extra installs, matching the project's zero-dependency goal.

    python -m unittest test_statusline_toolkit.py -v
    # or simply
    python test_statusline_toolkit.py
"""

from __future__ import annotations

import contextlib
import datetime
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import statusline_toolkit as st


class FlattenTests(unittest.TestCase):
    def test_flattens_nested_dict_into_dot_paths(self):
        data = {"a": {"b": {"c": 1}}, "d": 2}
        self.assertEqual(st.flatten(data), {"a.b.c": 1, "d": 2})

    def test_keeps_lists_as_leaf_values(self):
        data = {"a": [1, 2, 3]}
        self.assertEqual(st.flatten(data), {"a": [1, 2, 3]})

    def test_empty_dict_flattens_to_empty_dict(self):
        self.assertEqual(st.flatten({}), {})


class GetFieldTests(unittest.TestCase):
    def setUp(self):
        self.data = {"cost": {"total_cost_usd": 0.5}, "model": {"display_name": "Test Model"}}

    def test_returns_value_at_existing_dot_path(self):
        self.assertEqual(st.get_field(self.data, "cost.total_cost_usd"), 0.5)
        self.assertEqual(st.get_field(self.data, "model.display_name"), "Test Model")

    def test_returns_none_for_missing_path(self):
        self.assertIsNone(st.get_field(self.data, "cost.does_not_exist"))
        self.assertIsNone(st.get_field(self.data, "nope.at.all"))

    def test_returns_none_when_traversing_through_a_non_dict(self):
        self.assertIsNone(st.get_field(self.data, "cost.total_cost_usd.nested"))


class ProjectDirNameTests(unittest.TestCase):
    def test_posix_path(self):
        self.assertEqual(st.project_dir_name("/home/user/my-project"), "my-project")

    def test_windows_path(self):
        self.assertEqual(st.project_dir_name(r"C:\Users\user\my-project"), "my-project")

    def test_strips_trailing_slash(self):
        self.assertEqual(st.project_dir_name("/home/user/cool-project/"), "cool-project")

    def test_single_segment_path(self):
        self.assertEqual(st.project_dir_name("/project"), "project")


class ColorForPercentageTests(unittest.TestCase):
    def test_green_below_50(self):
        self.assertEqual(st.color_for_percentage(0), st.ANSI_GREEN)
        self.assertEqual(st.color_for_percentage(49.9), st.ANSI_GREEN)

    def test_yellow_between_50_and_79(self):
        self.assertEqual(st.color_for_percentage(50), st.ANSI_YELLOW)
        self.assertEqual(st.color_for_percentage(79.9), st.ANSI_YELLOW)

    def test_red_at_80_and_above(self):
        self.assertEqual(st.color_for_percentage(80), st.ANSI_RED)
        self.assertEqual(st.color_for_percentage(100), st.ANSI_RED)


class GradientRgbTests(unittest.TestCase):
    def test_matches_stops_exactly(self):
        self.assertEqual(st.gradient_rgb(0), (46, 204, 64))
        self.assertEqual(st.gradient_rgb(50), (255, 193, 7))
        self.assertEqual(st.gradient_rgb(100), (220, 53, 69))

    def test_interpolates_between_green_and_amber(self):
        self.assertEqual(st.gradient_rgb(25), (150, 198, 36))

    def test_interpolates_between_amber_and_red(self):
        self.assertEqual(st.gradient_rgb(75), (238, 123, 38))

    def test_clamps_out_of_range_percentages(self):
        self.assertEqual(st.gradient_rgb(150), st.gradient_rgb(100))
        self.assertEqual(st.gradient_rgb(-10), st.gradient_rgb(0))


class SupportsTruecolorTests(unittest.TestCase):
    def test_true_when_colorterm_is_truecolor(self):
        with patch.dict("os.environ", {"COLORTERM": "truecolor"}, clear=True):
            self.assertTrue(st.supports_truecolor())

    def test_true_when_windows_terminal_session(self):
        with patch.dict("os.environ", {"WT_SESSION": "some-guid"}, clear=True):
            self.assertTrue(st.supports_truecolor())

    def test_false_on_plain_windows_without_signals(self):
        with patch.dict("os.environ", {}, clear=True), patch("statusline_toolkit._is_windows", return_value=True):
            self.assertFalse(st.supports_truecolor())

    def test_true_on_linux_without_signals(self):
        with patch.dict("os.environ", {}, clear=True), patch("statusline_toolkit._is_windows", return_value=False):
            self.assertTrue(st.supports_truecolor())


class ColorizeTests(unittest.TestCase):
    def test_uses_truecolor_gradient_when_supported(self):
        with patch("statusline_toolkit.supports_truecolor", return_value=True):
            result = st.colorize("42%", 42, use_color=True)
        r, g, b = st.gradient_rgb(42)
        self.assertEqual(result, f"\033[38;2;{r};{g};{b}m42%{st.ANSI_RESET}")

    def test_falls_back_to_basic_ansi_when_truecolor_unsupported(self):
        with patch("statusline_toolkit.supports_truecolor", return_value=False):
            result = st.colorize("42%", 42, use_color=True)
        self.assertEqual(result, f"{st.ANSI_GREEN}42%{st.ANSI_RESET}")

    def test_returns_plain_text_when_color_disabled(self):
        self.assertEqual(st.colorize("42%", 42, use_color=False), "42%")


class ColorizeFixedTests(unittest.TestCase):
    def test_uses_truecolor_when_supported(self):
        with patch("statusline_toolkit.supports_truecolor", return_value=True):
            result = st.colorize_fixed("+156", (46, 204, 64), st.ANSI_GREEN, use_color=True)
        self.assertEqual(result, f"\033[38;2;46;204;64m+156{st.ANSI_RESET}")

    def test_falls_back_to_basic_ansi_when_truecolor_unsupported(self):
        with patch("statusline_toolkit.supports_truecolor", return_value=False):
            result = st.colorize_fixed("-23", (220, 53, 69), st.ANSI_RED, use_color=True)
        self.assertEqual(result, f"{st.ANSI_RED}-23{st.ANSI_RESET}")

    def test_returns_plain_text_when_color_disabled(self):
        self.assertEqual(st.colorize_fixed("+156", (46, 204, 64), st.ANSI_GREEN, use_color=False), "+156")


class ResolveColorTests(unittest.TestCase):
    def test_resolves_known_color_name(self):
        rgb, basic_ansi = st.resolve_color("cyan")
        self.assertEqual(rgb, (0, 188, 212))
        self.assertEqual(basic_ansi, "\033[36m")

    def test_color_name_is_case_and_whitespace_insensitive(self):
        self.assertEqual(st.resolve_color(" Cyan "), st.resolve_color("cyan"))

    def test_resolves_hex_color(self):
        rgb, basic_ansi = st.resolve_color("#00FF00")
        self.assertEqual(rgb, (0, 255, 0))
        self.assertEqual(basic_ansi, "\033[37m")

    def test_returns_none_for_unresolvable_value(self):
        self.assertIsNone(st.resolve_color("not-a-color"))
        self.assertIsNone(st.resolve_color("#GGGGGG"))
        self.assertIsNone(st.resolve_color("#FFF"))


class ColorizeNamedTests(unittest.TestCase):
    def test_uses_truecolor_when_supported(self):
        with patch("statusline_toolkit.supports_truecolor", return_value=True):
            result = st.colorize_named("hi", "cyan", use_color=True)
        self.assertEqual(result, f"\033[38;2;0;188;212mhi{st.ANSI_RESET}")

    def test_falls_back_to_basic_ansi_when_truecolor_unsupported(self):
        with patch("statusline_toolkit.supports_truecolor", return_value=False):
            result = st.colorize_named("hi", "cyan", use_color=True)
        self.assertEqual(result, f"\033[36mhi{st.ANSI_RESET}")

    def test_returns_plain_text_when_color_disabled(self):
        self.assertEqual(st.colorize_named("hi", "cyan", use_color=False), "hi")

    def test_returns_plain_text_for_unresolvable_color(self):
        self.assertEqual(st.colorize_named("hi", "not-a-color", use_color=True), "hi")


class VisibleLengthTests(unittest.TestCase):
    def test_plain_text_length_unchanged(self):
        self.assertEqual(st.visible_length("hello"), 5)

    def test_strips_truecolor_ansi_codes(self):
        text = f"\033[38;2;46;204;64m+156{st.ANSI_RESET}"
        self.assertEqual(st.visible_length(text), 4)

    def test_strips_basic_ansi_codes(self):
        text = f"{st.ANSI_GREEN}42%{st.ANSI_RESET}"
        self.assertEqual(st.visible_length(text), 3)


class BuildBarTests(unittest.TestCase):
    def test_bar_is_fully_filled_at_100_percent(self):
        bar = st.build_bar(100, width=10, use_color=False, style="ascii")
        self.assertEqual(bar, "[##########]")

    def test_bar_is_empty_at_0_percent(self):
        bar = st.build_bar(0, width=10, use_color=False, style="ascii")
        self.assertEqual(bar, "[----------]")

    def test_clamps_out_of_range_percentages(self):
        self.assertEqual(st.build_bar(150, width=10, use_color=False, style="ascii"), "[##########]")
        self.assertEqual(st.build_bar(-20, width=10, use_color=False, style="ascii"), "[----------]")

    def test_default_style_is_blocks(self):
        self.assertEqual(st.build_bar(100, width=4, use_color=False), "▕████▏")

    def test_blocks_style_fills_partial_cell_in_eighths(self):
        # 42% of 10 cells = 33.6 eighths, rounded to 34 = 4 full cells plus a 2/8 cell
        bar = st.build_bar(42, width=10, use_color=False, style="blocks")
        self.assertEqual(bar, "▕" + "█" * 4 + "▎" + " " * 5 + "▏")

    def test_every_style_keeps_the_same_visible_width(self):
        for style in st.BAR_STYLES:
            widths = {st.visible_length(st.build_bar(pct, width=10, use_color=False, style=style)) for pct in range(101)}
            self.assertEqual(len(widths), 1, style)

    def test_half_step_styles_show_half_cell(self):
        self.assertEqual(st.build_bar(25, width=2, use_color=False, style="dots"), "◐○")
        self.assertEqual(st.build_bar(25, width=2, use_color=False, style="braille"), "⡇⣀")

    def test_unknown_style_falls_back_to_default(self):
        self.assertEqual(
            st.build_bar(50, use_color=False, style="nope"), st.build_bar(50, use_color=False, style=st.DEFAULT_BAR_STYLE)
        )


class FormatDurationTests(unittest.TestCase):
    def test_seconds_only(self):
        self.assertEqual(st.format_duration(45_000), "45s")

    def test_minutes_and_seconds(self):
        self.assertEqual(st.format_duration(754_000), "12m34s")

    def test_hours_and_minutes(self):
        self.assertEqual(st.format_duration(3_723_000), "1h02m")

    def test_zero_duration(self):
        self.assertEqual(st.format_duration(0), "0s")


class FormatBurnRateTests(unittest.TestCase):
    def test_extrapolates_short_session_to_hourly_rate(self):
        # $0.1234 over 45s -> 0.1234 / (45/3600) hours = $9.872/hr
        self.assertEqual(st.format_burn_rate(0.1234, 45_000), "$9.87/hr")

    def test_extrapolates_longer_session_to_hourly_rate(self):
        # $1.50 over 1h02m03s -> 1.50 / (3723/3600) hours = $1.45/hr
        self.assertEqual(st.format_burn_rate(1.50, 3_723_000), "$1.45/hr")

    def test_zero_cost_gives_zero_rate(self):
        self.assertEqual(st.format_burn_rate(0, 60_000), "$0.00/hr")


class FormatCurrencyTests(unittest.TestCase):
    def test_format_usd(self):
        self.assertEqual(st.format_usd(0.1234), "$0.1234")

    def test_format_idr_uses_dot_thousands_separator(self):
        self.assertEqual(st.format_idr(2_011_190), "Rp 2.011.190")

    def test_format_currency_idr_delegates_to_format_idr(self):
        self.assertEqual(st.format_currency(2_011_190, "idr"), "Rp 2.011.190")

    def test_format_currency_uses_two_decimals_by_default(self):
        self.assertEqual(st.format_currency(113.6, "eur"), "€113.60")

    def test_format_currency_uses_zero_decimals_for_jpy(self):
        self.assertEqual(st.format_currency(18150.4, "JPY"), "¥18,150")

    def test_format_currency_falls_back_to_code_when_no_symbol_known(self):
        self.assertEqual(st.format_currency(1234.5, "SEK"), "SEK 1,234.50")

    def test_format_currency_falls_back_to_code_for_non_cp1252_symbols(self):
        # KRW/INR/VND/THB/PHP intentionally have no symbol mapped (see
        # CURRENCY_SYMBOLS comment) so they can never crash print() under
        # Windows' legacy cp1252 console encoding.
        self.assertEqual(st.format_currency(1300, "KRW"), "KRW 1,300")
        for code in ("KRW", "INR", "VND", "THB", "PHP"):
            with self.subTest(code=code):
                st.format_currency(100, code).encode("cp1252")


class FormatRateTests(unittest.TestCase):
    def test_large_rate_has_no_decimals(self):
        self.assertEqual(st.format_rate(16300, "IDR"), "16,300 IDR/USD")

    def test_small_rate_keeps_four_decimals(self):
        self.assertEqual(st.format_rate(0.92, "EUR"), "0.9200 EUR/USD")


class ReadRateConfigTests(unittest.TestCase):
    def test_none_when_file_missing(self):
        self.assertIsNone(st.read_rate_config(Path("does-not-exist.json")))

    def test_upgrades_legacy_usd_to_idr_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            rate_file = Path(tmp) / "exchange_rate.json"
            rate_file.write_text(json.dumps({"usd_to_idr": 15000, "updated_at": "2026-01-01"}))
            config = st.read_rate_config(rate_file)
            self.assertIsNotNone(config)
            assert config is not None
            self.assertEqual(config["rates"], {"IDR": 15000})

    def test_reads_multi_currency_rates_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            rate_file = Path(tmp) / "exchange_rate.json"
            rate_file.write_text(json.dumps({"rates": {"eur": 0.92, "GBP": 0.79}, "updated_at": "2026-01-01"}))
            config = st.read_rate_config(rate_file)
            self.assertIsNotNone(config)
            assert config is not None
            self.assertEqual(config["rates"], {"EUR": 0.92, "GBP": 0.79})

    def test_returns_none_when_file_is_not_a_json_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            rate_file = Path(tmp) / "exchange_rate.json"
            rate_file.write_text(json.dumps([1, 2, 3]))
            self.assertIsNone(st.read_rate_config(rate_file))


class ReadDefaultsConfigTests(unittest.TestCase):
    def test_returns_empty_dict_when_file_missing(self):
        self.assertEqual(st.read_defaults_config(Path("does-not-exist.json")), {})

    def test_returns_empty_dict_when_file_malformed(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_file = Path(tmp) / "statusline-toolkit.json"
            config_file.write_text("not valid json")
            self.assertEqual(st.read_defaults_config(config_file), {})

    def test_returns_empty_dict_when_file_is_not_a_json_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_file = Path(tmp) / "statusline-toolkit.json"
            config_file.write_text(json.dumps([1, 2, 3]))
            self.assertEqual(st.read_defaults_config(config_file), {})

    def test_reads_known_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_file = Path(tmp) / "statusline-toolkit.json"
            config_file.write_text(json.dumps({"currency": "EUR", "track": True, "width": 100}))
            config = st.read_defaults_config(config_file)
            self.assertEqual(config, {"currency": "EUR", "track": True, "width": 100})

    def test_ignores_unknown_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_file = Path(tmp) / "statusline-toolkit.json"
            config_file.write_text(json.dumps({"currency": "EUR", "totally_made_up_key": "oops"}))
            config = st.read_defaults_config(config_file)
            self.assertEqual(config, {"currency": "EUR"})


class MergedFlagTests(unittest.TestCase):
    def test_cli_true_wins_regardless_of_config(self):
        self.assertTrue(st.merged_flag(True, {"track": False}, "track"))

    def test_config_true_used_when_cli_false(self):
        self.assertTrue(st.merged_flag(False, {"track": True}, "track"))

    def test_false_when_neither_set(self):
        self.assertFalse(st.merged_flag(False, {}, "track"))


class MergedPathTests(unittest.TestCase):
    def test_cli_value_wins(self):
        self.assertEqual(st.merged_path("cli.json", {"rate_file": "config.json"}, "rate_file", Path("default.json")), Path("cli.json"))

    def test_config_value_used_when_no_cli_value(self):
        self.assertEqual(st.merged_path(None, {"rate_file": "config.json"}, "rate_file", Path("default.json")), Path("config.json"))

    def test_falls_back_to_default_when_neither_set(self):
        self.assertEqual(st.merged_path(None, {}, "rate_file", Path("default.json")), Path("default.json"))

    def test_falls_back_to_default_when_config_value_is_not_a_string(self):
        self.assertEqual(st.merged_path(None, {"rate_file": 12345}, "rate_file", Path("default.json")), Path("default.json"))


class MergedColorsTests(unittest.TestCase):
    def test_returns_defaults_when_no_config(self):
        self.assertEqual(st.merged_colors({}), st.DEFAULT_SEGMENT_COLORS)

    def test_valid_override_replaces_default(self):
        colors = st.merged_colors({"colors": {"model": "red"}})
        self.assertEqual(colors["model"], "red")
        self.assertEqual(colors["project"], st.DEFAULT_SEGMENT_COLORS["project"])  # untouched

    def test_hex_override_is_accepted(self):
        colors = st.merged_colors({"colors": {"cost": "#00FF00"}})
        self.assertEqual(colors["cost"], "#00FF00")

    def test_unresolvable_override_keeps_default(self):
        colors = st.merged_colors({"colors": {"duration": "not-a-color"}})
        self.assertEqual(colors["duration"], st.DEFAULT_SEGMENT_COLORS["duration"])

    def test_unknown_segment_key_is_ignored(self):
        colors = st.merged_colors({"colors": {"totally_made_up": "red"}})
        self.assertEqual(colors, st.DEFAULT_SEGMENT_COLORS)

    def test_non_dict_colors_value_is_ignored(self):
        self.assertEqual(st.merged_colors({"colors": "not-a-dict"}), st.DEFAULT_SEGMENT_COLORS)


class LoadRateTests(unittest.TestCase):
    def test_command_line_rate_takes_priority(self):
        rate, source = st.load_rate("IDR", 15800.0, Path("does-not-exist.json"))
        self.assertEqual(rate, 15800.0)
        self.assertIn("command line", source)

    def test_falls_back_to_builtin_idr_rate_when_file_missing(self):
        rate, source = st.load_rate("idr", None, Path("does-not-exist.json"))
        self.assertEqual(rate, st.FALLBACK_RATES["IDR"])
        self.assertIn("fallback", source)

    def test_reads_rate_from_file_when_no_override_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            rate_file = Path(tmp) / "exchange_rate.json"
            rate_file.write_text(json.dumps({"rates": {"EUR": 0.92}, "updated_at": "2026-01-01"}))
            rate, source = st.load_rate("eur", None, rate_file)
            self.assertEqual(rate, 0.92)
            self.assertIn("exchange_rate.json", source)

    def test_reads_legacy_usd_to_idr_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            rate_file = Path(tmp) / "exchange_rate.json"
            rate_file.write_text(json.dumps({"usd_to_idr": 15000, "updated_at": "2026-01-01"}))
            rate, _source = st.load_rate("IDR", None, rate_file)
            self.assertEqual(rate, 15000.0)

    def test_exits_with_helpful_message_when_currency_unconfigured(self):
        with tempfile.TemporaryDirectory() as tmp:
            rate_file = Path(tmp) / "exchange_rate.json"
            rate_file.write_text(json.dumps({"rates": {"IDR": 16300}, "updated_at": "2026-01-01"}))
            with self.assertRaises(SystemExit) as ctx:
                st.load_rate("EUR", None, rate_file)
            self.assertIn("EUR", str(ctx.exception))


class RateStalenessWarningTests(unittest.TestCase):
    def test_none_when_rate_file_missing(self):
        self.assertIsNone(st.rate_staleness_warning(Path("does-not-exist.json")))

    def test_none_when_rate_is_fresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            rate_file = Path(tmp) / "exchange_rate.json"
            today = datetime.date.today().isoformat()
            rate_file.write_text(json.dumps({"rates": {"IDR": 16300}, "updated_at": today}))
            self.assertIsNone(st.rate_staleness_warning(rate_file))

    def test_warns_when_rate_is_older_than_threshold(self):
        with tempfile.TemporaryDirectory() as tmp:
            rate_file = Path(tmp) / "exchange_rate.json"
            old_date = datetime.date.today() - datetime.timedelta(days=st.RATE_STALE_DAYS + 1)
            rate_file.write_text(json.dumps({"rates": {"IDR": 16300}, "updated_at": old_date.isoformat()}))
            warning = st.rate_staleness_warning(rate_file)
            self.assertIsNotNone(warning)
            self.assertIn("consider refreshing", warning)

    def test_none_when_rate_file_is_malformed(self):
        with tempfile.TemporaryDirectory() as tmp:
            rate_file = Path(tmp) / "exchange_rate.json"
            rate_file.write_text("not valid json")
            self.assertIsNone(st.rate_staleness_warning(rate_file))

    def test_none_when_updated_at_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            rate_file = Path(tmp) / "exchange_rate.json"
            rate_file.write_text(json.dumps({"rates": {"IDR": 16300}}))
            self.assertIsNone(st.rate_staleness_warning(rate_file))


class BuildStatuslineCommandTests(unittest.TestCase):
    def test_defaults_to_idr_shorthand_when_no_currency_given(self):
        command = st.build_statusline_command(Path("statusline_toolkit.py"))
        self.assertIn("--idr", command)
        self.assertNotIn("--currency", command)

    def test_uses_currency_flag_when_given(self):
        command = st.build_statusline_command(Path("statusline_toolkit.py"), "eur")
        self.assertIn("--currency EUR", command)

    def test_omits_track_flag_by_default(self):
        command = st.build_statusline_command(Path("statusline_toolkit.py"))
        self.assertNotIn("--track", command)

    def test_appends_track_flag_when_requested(self):
        command = st.build_statusline_command(Path("statusline_toolkit.py"), "eur", track=True)
        self.assertIn("--currency EUR --track", command)


class InstallStatuslineTests(unittest.TestCase):
    def _install(self, *args, **kwargs) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            st.install_statusline(*args, **kwargs)

    def test_writes_statusline_command_to_fresh_settings_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            self._install(settings_path, assume_yes=True)
            settings = json.loads(settings_path.read_text())
            self.assertIn("--idr", settings["statusLine"]["command"])

    def test_is_idempotent_when_already_configured_correctly(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            self._install(settings_path, assume_yes=True)
            first_write_time = settings_path.stat().st_mtime_ns
            self._install(settings_path, assume_yes=True)
            self.assertEqual(settings_path.stat().st_mtime_ns, first_write_time)

    def test_does_not_crash_when_existing_statusline_is_not_a_dict(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(json.dumps({"statusLine": "not-an-object"}))
            self._install(settings_path, assume_yes=True)  # must not raise
            settings = json.loads(settings_path.read_text())
            self.assertIn("--idr", settings["statusLine"]["command"])


def _payload(session_id: str = "abc123", cost: float | None = 0.5, model: str = "Claude Sonnet 5",
             project_dir: str = "/home/user/my-project") -> dict:
    payload = {"session_id": session_id, "model": {"display_name": model}, "workspace": {"current_dir": project_dir}}
    if cost is not None:
        payload["cost"] = {"total_cost_usd": cost}
    return payload


def _at(day: int, hour: int = 12) -> datetime.datetime:
    return datetime.datetime(2026, 12, day, hour, 0, 0)


class ReadHistoryEventsTests(unittest.TestCase):
    def test_returns_empty_list_when_file_missing(self):
        self.assertEqual(st.read_history_events(Path("does-not-exist.jsonl")), [])

    def test_returns_empty_list_when_file_malformed(self):
        with tempfile.TemporaryDirectory() as tmp:
            history_file = Path(tmp) / "usage_history.jsonl"
            history_file.write_text("not valid json")
            self.assertEqual(st.read_history_events(history_file), [])

    def test_returns_empty_list_when_file_is_a_json_array(self):
        with tempfile.TemporaryDirectory() as tmp:
            history_file = Path(tmp) / "usage_history.jsonl"
            history_file.write_text(json.dumps([1, 2, 3]))
            self.assertEqual(st.read_history_events(history_file), [])

    def test_skips_unreadable_lines_but_keeps_the_rest(self):
        with tempfile.TemporaryDirectory() as tmp:
            history_file = Path(tmp) / "usage_history.jsonl"
            history_file.write_text('{"session_id":"a","cost_usd":1}\ngarbage\n{"session_id":"b","cost_usd":2}\n')
            self.assertEqual([e["session_id"] for e in st.read_history_events(history_file)], ["a", "b"])

    def test_reads_legacy_single_object_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            history_file = Path(tmp) / "usage_history.json"
            history_file.write_text(json.dumps({"s1": {"date": "2026-07-07", "cost_usd": 1.5, "model": "M"}}, indent=2))
            events = st.read_history_events(history_file)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["session_id"], "s1")
            self.assertEqual(events[0]["date"], "2026-07-07")
            self.assertEqual(events[0]["cost_usd"], 1.5)


class SnapshotFromPayloadTests(unittest.TestCase):
    def test_records_cost_model_project_and_time(self):
        snapshot = st.snapshot_from_payload(_payload(), now=_at(12, 9))
        self.assertEqual(snapshot["session_id"], "abc123")
        self.assertEqual(snapshot["cost_usd"], 0.5)
        self.assertEqual(snapshot["model"], "Claude Sonnet 5")
        self.assertEqual(snapshot["project"], "my-project")
        self.assertEqual(snapshot["date"], "2026-12-12")
        self.assertEqual(snapshot["ts"], "2026-12-12T09:00:00")

    def test_none_without_session_id(self):
        self.assertIsNone(st.snapshot_from_payload({"cost": {"total_cost_usd": 0.5}}))

    def test_missing_cost_is_none_not_zero(self):
        self.assertIsNone(st.snapshot_from_payload(_payload(cost=None))["cost_usd"])


class BuildStatsReportTests(unittest.TestCase):
    def test_reports_no_sessions_when_history_empty(self):
        self.assertIn("No tracked sessions yet", st.build_stats_report({}))

    def test_groups_by_date_with_totals_and_counts(self):
        history = {
            "s1": {"date": "2026-07-05", "cost_usd": 1.2},
            "s2": {"date": "2026-07-05", "cost_usd": 0.5},
            "s3": {"date": "2026-07-06", "cost_usd": 2.0},
        }
        report = st.build_stats_report(history)
        self.assertIn("2026-07-05", report)
        self.assertIn("2026-07-06", report)
        self.assertIn("2 sessions", report)
        self.assertIn("3 sessions tracked", report)
        self.assertIn(st.format_usd(3.7), report)  # grand total

    def test_singular_session_wording(self):
        report = st.build_stats_report({"s1": {"date": "2026-07-05", "cost_usd": 1.0}})
        self.assertIn("1 session tracked", report)
        self.assertNotIn("1 sessions", report)

    def test_groups_by_project_when_requested(self):
        history = {
            "s1": {"date": "2026-07-05", "cost_usd": 1.2, "project": "proj-a"},
            "s2": {"date": "2026-07-06", "cost_usd": 2.0, "project": "proj-a"},
            "s3": {"date": "2026-07-06", "cost_usd": 0.5, "project": "proj-b"},
        }
        report = st.build_stats_report(history, group_by="project")
        self.assertIn("by project", report)
        self.assertIn("proj-a", report)
        self.assertIn("proj-b", report)
        self.assertIn(st.format_usd(3.2), report)  # proj-a subtotal

    def test_project_grouping_falls_back_to_unknown_when_missing(self):
        history = {"s1": {"date": "2026-07-05", "cost_usd": 1.0, "project": None}}
        report = st.build_stats_report(history, group_by="project")
        self.assertIn("unknown", report)

    def test_groups_by_model_when_requested(self):
        history = {
            "s1": {"date": "2026-07-05", "cost_usd": 1.2, "model": "Claude Opus 4.8"},
            "s2": {"date": "2026-07-06", "cost_usd": 2.0, "model": "Claude Opus 4.8"},
            "s3": {"date": "2026-07-06", "cost_usd": 0.5, "model": "Claude Sonnet 5"},
        }
        report = st.build_stats_report(history, group_by="model")
        self.assertIn("by model", report)
        self.assertIn("Claude Opus 4.8", report)
        self.assertIn("Claude Sonnet 5", report)
        self.assertIn(st.format_usd(3.2), report)  # Opus subtotal

    def test_model_grouping_falls_back_to_unknown_when_missing(self):
        history = {"s1": {"date": "2026-07-05", "cost_usd": 1.0, "model": None}}
        report = st.build_stats_report(history, group_by="model")
        self.assertIn("unknown", report)

    def test_rejects_invalid_group_by(self):
        with self.assertRaises(ValueError):
            st.build_stats_report({"s1": {"date": "2026-07-05", "cost_usd": 1.0}}, group_by="currency")

    def test_shows_converted_amount_when_currency_given(self):
        history = {"s1": {"date": "2026-07-05", "cost_usd": 1.0}}
        report = st.build_stats_report(history, currency="EUR", rate=0.92)
        self.assertIn(st.format_currency(0.92, "EUR"), report)

    def test_omits_converted_amount_when_no_currency(self):
        history = {"s1": {"date": "2026-07-05", "cost_usd": 1.0}}
        report = st.build_stats_report(history)
        self.assertNotIn("~", report)


class ConvertedSuffixTests(unittest.TestCase):
    def test_empty_string_when_no_currency(self):
        self.assertEqual(st.converted_suffix(1.0, None, None), "")

    def test_formats_converted_amount(self):
        self.assertEqual(st.converted_suffix(1.0, "EUR", 0.92), f" (~{st.format_currency(0.92, 'EUR')})")


class GroupCostsTests(unittest.TestCase):
    def test_sums_cost_and_counts_sessions_per_key(self):
        history = {
            "s1": {"project": "proj-a", "cost_usd": 1.2},
            "s2": {"project": "proj-a", "cost_usd": 2.0},
            "s3": {"project": "proj-b", "cost_usd": 0.5},
        }
        self.assertEqual(st.group_costs(history, "project"), {"proj-a": (3.2, 2), "proj-b": (0.5, 1)})

    def test_missing_key_falls_back_to_unknown(self):
        history = {"s1": {"cost_usd": 1.0, "project": None}}
        self.assertEqual(st.group_costs(history, "project"), {"unknown": (1.0, 1)})

    def test_empty_history_returns_empty_dict(self):
        self.assertEqual(st.group_costs({}, "project"), {})


class DashboardBarRowsTests(unittest.TestCase):
    def test_empty_groups_shows_placeholder(self):
        self.assertIn("No data yet", st._dashboard_bar_rows({}, sort_by_value=True))

    def test_sorts_by_value_descending_when_requested(self):
        html_out = st._dashboard_bar_rows({"b": (1.0, 1), "a": (5.0, 1)}, sort_by_value=True)
        self.assertLess(html_out.index(">a<"), html_out.index(">b<"))

    def test_sorts_alphabetically_when_not_by_value(self):
        html_out = st._dashboard_bar_rows({"2026-07-06": (1.0, 1), "2026-07-05": (5.0, 1)}, sort_by_value=False)
        self.assertLess(html_out.index("2026-07-05"), html_out.index("2026-07-06"))

    def test_largest_value_fills_100_percent(self):
        html_out = st._dashboard_bar_rows({"a": (2.0, 1), "b": (1.0, 1)}, sort_by_value=True)
        self.assertIn("width:100.0%", html_out)

    def test_escapes_unsafe_labels(self):
        html_out = st._dashboard_bar_rows({"<script>alert(1)</script>": (1.0, 1)}, sort_by_value=True)
        self.assertNotIn("<script>alert", html_out)
        self.assertIn("&lt;script&gt;", html_out)

    def test_shows_session_count_next_to_cost(self):
        html_out = st._dashboard_bar_rows({"proj-a": (3.2, 2)}, sort_by_value=True)
        self.assertIn("2 sessions", html_out)

    def test_singular_session_wording(self):
        html_out = st._dashboard_bar_rows({"proj-a": (1.0, 1)}, sort_by_value=True)
        self.assertIn("1 session", html_out)
        self.assertNotIn("1 sessions", html_out)

    def test_highlights_matching_row(self):
        html_out = st._dashboard_bar_rows(
            {"2026-07-06": (1.0, 1), "2026-07-07": (2.0, 1)},
            sort_by_value=False,
            highlights={"2026-07-07": ["Today"]},
        )
        self.assertIn("bar-row-highlight", html_out)
        self.assertIn('highlight-badge">Today</span>', html_out)
        # only the matching row is marked
        self.assertEqual(html_out.count("bar-row-highlight"), 1)

    def test_multiple_badges_on_the_same_row(self):
        html_out = st._dashboard_bar_rows(
            {"2026-07-07": (1.0, 1)}, sort_by_value=False, highlights={"2026-07-07": ["Today", "Priciest"]},
        )
        self.assertIn('highlight-badge">Today</span>', html_out)
        self.assertIn('highlight-badge">Priciest</span>', html_out)

    def test_no_highlight_when_highlights_is_none(self):
        html_out = st._dashboard_bar_rows({"2026-07-07": (1.0, 1)}, sort_by_value=False, highlights=None)
        self.assertNotIn("bar-row-highlight", html_out)
        self.assertNotIn("highlight-badge", html_out)

    def test_no_highlight_when_no_row_matches(self):
        html_out = st._dashboard_bar_rows(
            {"2026-07-06": (1.0, 1)}, sort_by_value=False, highlights={"2026-07-07": ["Today"]},
        )
        self.assertNotIn("bar-row-highlight", html_out)

    def test_converted_currency_shown_when_given(self):
        html_out = st._dashboard_bar_rows({"proj-a": (1.0, 1)}, sort_by_value=True, currency="EUR", rate=0.92)
        self.assertIn(st.format_currency(0.92, "EUR"), html_out)


class ExtremeDayLabelTests(unittest.TestCase):
    def test_returns_none_for_empty_input(self):
        self.assertIsNone(st._extreme_day_label({}, pick_max=True))

    def test_picks_highest_cost_day(self):
        by_date = {"2026-07-05": (1.2, 1), "2026-07-06": (4.87, 1)}
        label = st._extreme_day_label(by_date, pick_max=True)
        self.assertIn("2026-07-06", label)
        self.assertIn(st.format_usd(4.87), label)

    def test_picks_lowest_cost_day(self):
        by_date = {"2026-07-05": (1.2, 1), "2026-07-06": (4.87, 1)}
        label = st._extreme_day_label(by_date, pick_max=False)
        self.assertIn("2026-07-05", label)
        self.assertIn(st.format_usd(1.2), label)

    def test_escapes_unsafe_date_label(self):
        by_date = {"<script>": (1.0, 1)}
        label = st._extreme_day_label(by_date, pick_max=True)
        self.assertNotIn("<script>", label)
        self.assertIn("&lt;script&gt;", label)


class BuildDashboardHtmlTests(unittest.TestCase):
    def test_includes_summary_cards(self):
        history = {
            "s1": {"date": "2026-07-05", "cost_usd": 1.0, "project": "proj-a", "model": "Sonnet"},
            "s2": {"date": "2026-07-06", "cost_usd": 3.0, "project": "proj-b", "model": "Opus"},
        }
        page = st.build_dashboard_html(history)
        self.assertIn("<!doctype html>", page.lower())
        self.assertIn("2 sessions tracked", page)
        self.assertIn(st.format_usd(4.0), page)  # total
        self.assertIn(st.format_usd(2.0), page)  # average
        self.assertIn("2026-07-05 to 2026-07-06", page)
        self.assertIn("proj-a", page)
        self.assertIn("Opus", page)

    def test_handles_empty_history(self):
        page = st.build_dashboard_html({})
        self.assertIn("0 sessions tracked", page)
        self.assertIn("no sessions yet", page)
        self.assertIn("No data yet", page)

    def test_includes_generated_timestamp(self):
        fixed_time = datetime.datetime(2026, 7, 7, 14, 30)
        page = st.build_dashboard_html({}, generated_at=fixed_time)
        self.assertIn("Generated 2026-07-07 14:30", page)

    def test_defaults_generated_timestamp_to_now(self):
        page = st.build_dashboard_html({})
        self.assertIn("Generated", page)
        self.assertIn(str(datetime.date.today().year), page)

    def test_includes_priciest_and_cheapest_day_cards(self):
        history = {
            "s1": {"date": "2026-07-05", "cost_usd": 1.2},
            "s2": {"date": "2026-07-06", "cost_usd": 4.87},
        }
        page = st.build_dashboard_html(history)
        self.assertIn("Priciest day", page)
        self.assertIn("Cheapest day", page)
        self.assertIn("2026-07-06", page)  # priciest
        self.assertIn("2026-07-05", page)  # cheapest

    def test_omits_extreme_day_cards_when_history_empty(self):
        page = st.build_dashboard_html({})
        self.assertNotIn("Priciest day", page)
        self.assertNotIn("Cheapest day", page)

    def test_highlights_todays_bar_in_cost_by_day(self):
        today = datetime.date.today().isoformat()
        # today's cost is deliberately the smallest, so this test isn't conflated with "Priciest"
        history = {
            "s1": {"date": "2026-01-01", "cost_usd": 5.0},
            "s2": {"date": today, "cost_usd": 0.1},
        }
        page = st.build_dashboard_html(history)
        self.assertIn("bar-row-highlight", page)
        self.assertIn('highlight-badge">Today</span>', page)

    def test_highlights_priciest_bar_in_cost_by_day(self):
        history = {
            "s1": {"date": "2026-01-01", "cost_usd": 1.0},
            "s2": {"date": "2026-01-02", "cost_usd": 5.0},
        }
        page = st.build_dashboard_html(history)
        self.assertIn('highlight-badge">Priciest</span>', page)

    def test_converted_currency_in_cards_and_bars(self):
        history = {"s1": {"date": "2026-07-05", "cost_usd": 1.0, "project": "proj-a"}}
        page = st.build_dashboard_html(history, currency="EUR", rate=0.92)
        self.assertIn(st.format_currency(0.92, "EUR"), page)


class RecordSessionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.history_file = self.tmp_path / "nested" / "usage_history.jsonl"

    def tearDown(self):
        self._tmp.cleanup()

    def test_appends_snapshot_creating_parent_directories(self):
        self.assertTrue(st.record_session(self.history_file, _payload(cost=0.25)))
        events = st.read_history_events(self.history_file)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["cost_usd"], 0.25)

    def test_does_not_create_file_when_session_id_missing(self):
        self.assertFalse(st.record_session(self.history_file, {"cost": {"total_cost_usd": 0.25}}))
        self.assertFalse(self.history_file.exists())

    def test_skips_write_when_nothing_changed(self):
        st.record_session(self.history_file, _payload(cost=0.25))
        size = self.history_file.stat().st_size
        self.assertFalse(st.record_session(self.history_file, _payload(cost=0.25)))
        self.assertEqual(self.history_file.stat().st_size, size)

    def test_appends_when_cost_or_model_changes(self):
        st.record_session(self.history_file, _payload(cost=0.25))
        self.assertTrue(st.record_session(self.history_file, _payload(cost=0.30)))
        self.assertTrue(st.record_session(self.history_file, _payload(cost=0.30, model="Claude Opus 5")))
        self.assertEqual(len(st.read_history_events(self.history_file)), 3)

    def test_concurrent_sessions_both_survive(self):
        # The old read-modify-write format lost one of two interleaved writers; appends can't.
        st.record_session(self.history_file, _payload("s1", 1.0))
        st.record_session(self.history_file, _payload("s2", 2.0))
        st.record_session(self.history_file, _payload("s1", 1.5))
        ids = {e["session_id"] for e in st.read_history_events(self.history_file)}
        self.assertEqual(ids, {"s1", "s2"})

    def test_repairs_a_missing_trailing_newline(self):
        self.history_file.parent.mkdir(parents=True)
        self.history_file.write_bytes(b'{"session_id":"other","cost_usd":1}')
        st.record_session(self.history_file, _payload(cost=0.25))
        self.assertEqual(len(st.read_history_events(self.history_file)), 2)

    def test_converts_a_legacy_file_before_appending(self):
        self.history_file.parent.mkdir(parents=True)
        self.history_file.write_text(json.dumps({"abc123": {"date": "2026-07-07", "cost_usd": 0.25}}, indent=2))
        self.assertTrue(st.record_session(self.history_file, _payload(cost=0.5)))
        events = st.read_history_events(self.history_file)
        self.assertEqual([e["cost_usd"] for e in events], [0.25, 0.5])

    def test_legacy_conversion_still_skips_an_unchanged_snapshot(self):
        self.history_file.parent.mkdir(parents=True)
        self.history_file.write_text(json.dumps({"abc123": {
            "date": "2026-07-07", "cost_usd": 0.5, "model": "Claude Sonnet 5", "project": "my-project",
        }}))
        self.assertFalse(st.record_session(self.history_file, _payload(cost=0.5)))
        self.assertEqual(len(st.read_history_events(self.history_file)), 1)


class MigrateLegacyHistoryTests(unittest.TestCase):
    def test_copies_legacy_history_into_new_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy = Path(tmp) / "usage_history.json"
            legacy.write_text(json.dumps({"s1": {"date": "2026-07-07", "cost_usd": 1.5}}))
            target = Path(tmp) / "data" / "usage_history.jsonl"
            self.assertTrue(st.migrate_legacy_history(target, legacy))
            self.assertEqual(st.read_history_events(target)[0]["session_id"], "s1")
            self.assertTrue(legacy.exists())  # the old file is left alone

    def test_never_overwrites_existing_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy = Path(tmp) / "usage_history.json"
            legacy.write_text(json.dumps({"s1": {"date": "2026-07-07", "cost_usd": 1.5}}))
            target = Path(tmp) / "usage_history.jsonl"
            target.write_text('{"session_id":"keep","cost_usd":1}\n')
            self.assertFalse(st.migrate_legacy_history(target, legacy))
            self.assertEqual(st.read_history_events(target)[0]["session_id"], "keep")

    def test_no_op_without_legacy_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "usage_history.jsonl"
            self.assertFalse(st.migrate_legacy_history(target, Path(tmp) / "missing.json"))
            self.assertFalse(target.exists())


class HistorySlicesTests(unittest.TestCase):
    def _snap(self, sid, cost, date="2026-12-12", model="M", project="p"):
        return {"session_id": sid, "cost_usd": cost, "date": date, "model": model, "project": project}

    def test_session_past_midnight_splits_cost_across_days(self):
        snapshots = [
            self._snap("s1", 1.0, "2026-12-11"),
            self._snap("s1", 3.0, "2026-12-11"),
            self._snap("s1", 4.5, "2026-12-12"),
        ]
        by_day = st.group_costs(st.history_slices(snapshots), "date")
        self.assertEqual(by_day, {"2026-12-11": (3.0, 1), "2026-12-12": (1.5, 1)})

    def test_model_switch_splits_cost_across_models(self):
        snapshots = [self._snap("s1", 1.0, model="Opus"), self._snap("s1", 1.25, model="Sonnet")]
        self.assertEqual(st.group_costs(st.history_slices(snapshots), "model"), {"Opus": (1.0, 1), "Sonnet": (0.25, 1)})

    def test_counter_reset_counts_new_value_in_full(self):
        snapshots = [self._snap("s1", 2.0), self._snap("s1", 0.5)]
        self.assertAlmostEqual(sum(s["cost_usd"] for s in st.history_slices(snapshots)), 2.5)

    def test_stale_out_of_order_snapshot_is_not_counted_twice(self):
        # Overlapping renders appended 1.10 before 1.00: that's not a reset of the counter.
        snapshots = [self._snap("s1", 1.10), self._snap("s1", 1.00), self._snap("s1", 1.20)]
        self.assertAlmostEqual(sum(s["cost_usd"] for s in st.history_slices(snapshots)), 1.20)

    def test_missing_cost_neither_adds_nor_resets(self):
        snapshots = [self._snap("s1", 1.0), self._snap("s1", None), self._snap("s1", 1.5)]
        self.assertAlmostEqual(sum(s["cost_usd"] for s in st.history_slices(snapshots)), 1.5)

    def test_report_counts_a_two_day_session_once_in_the_total(self):
        snapshots = [self._snap("s1", 1.0, "2026-12-11"), self._snap("s1", 2.0, "2026-12-12")]
        report = st.build_stats_report(st.history_slices(snapshots))
        self.assertIn("1 session tracked", report)
        self.assertIn(st.format_usd(2.0), report)


class CompactSnapshotsTests(unittest.TestCase):
    def _snap(self, sid, cost, date="2026-12-12", model="M"):
        return {"session_id": sid, "cost_usd": cost, "date": date, "model": model, "project": "p"}

    def _totals(self, snapshots):
        return {
            key: st.group_costs(st.history_slices(snapshots), key) for key in ("date", "model", "project")
        }

    def test_drops_intermediate_snapshots_in_a_run(self):
        snapshots = [self._snap("s1", c) for c in (0.1, 0.2, 0.3, 0.4)]
        compacted = st.compact_snapshots(snapshots)
        self.assertEqual([s["cost_usd"] for s in compacted], [0.1, 0.4])

    def test_preserves_every_total(self):
        snapshots = [
            self._snap("s1", 0.5, "2026-12-11"), self._snap("s2", 1.0, "2026-12-11"),
            self._snap("s1", 0.9, "2026-12-11"), self._snap("s1", 1.2, "2026-12-12"),
            self._snap("s1", 0.3, "2026-12-12"),  # counter reset
            self._snap("s1", 0.8, "2026-12-12"), self._snap("s1", 0.7, "2026-12-12"),  # stale write
            self._snap("s1", 0.75, "2026-12-12"), self._snap("s1", 0.9, "2026-12-12"),
            self._snap("s1", 1.1, "2026-12-12", model="Opus"),
            self._snap("s2", None, "2026-12-12"), self._snap("s2", 1.4, "2026-12-12"),
            self._snap("s2", 1.9, "2026-12-12"),
        ]
        compacted = st.compact_snapshots(snapshots)
        self.assertLess(len(compacted), len(snapshots))
        before, after = self._totals(snapshots), self._totals(compacted)
        for key in before:
            self.assertEqual(before[key].keys(), after[key].keys())
            for label in before[key]:
                self.assertAlmostEqual(before[key][label][0], after[key][label][0])
                self.assertEqual(before[key][label][1], after[key][label][1])

    def test_compact_history_file_only_past_threshold(self):
        with tempfile.TemporaryDirectory() as tmp:
            history_file = Path(tmp) / "h.jsonl"
            history_file.write_bytes(st._encode_snapshots([self._snap("s1", c / 10) for c in range(1, 50)]))
            self.assertFalse(st.compact_history_file(history_file, threshold=10**9))
            self.assertTrue(st.compact_history_file(history_file, threshold=1))
            self.assertEqual(len(st.read_history_events(history_file)), 2)
            self.assertEqual(list(Path(tmp).iterdir()), [history_file])  # no temp file left behind

    def test_compaction_never_erases_a_legacy_or_unrecognized_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy = Path(tmp) / "old.json"
            legacy.write_text(json.dumps({"s1": {"date": "2026-07-07", "cost_usd": 1.5}}, indent=2))
            junk = Path(tmp) / "junk.jsonl"
            junk.write_text("not json\nat all\n")
            for path in (legacy, junk):
                before = path.read_bytes()
                self.assertFalse(st.compact_history_file(path, threshold=1))
                self.assertEqual(path.read_bytes(), before)

    def test_failed_replace_leaves_no_temp_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "h.jsonl"
            with patch("statusline_toolkit.os.replace", side_effect=PermissionError("locked")):
                with self.assertRaises(PermissionError):
                    st._replace_file(target, b"x\n")
            self.assertEqual(list(Path(tmp).iterdir()), [])


class GetTerminalWidthTests(unittest.TestCase):
    def test_uses_attached_terminal_size(self):
        with patch.dict("os.environ", {}, clear=True), \
                patch("statusline_toolkit.os.get_terminal_size", return_value=os.terminal_size((123, 24))):
            self.assertEqual(st.get_terminal_width(), 123)

    def test_columns_env_var_wins(self):
        with patch.dict("os.environ", {"COLUMNS": "77"}), \
                patch("statusline_toolkit.os.get_terminal_size", return_value=os.terminal_size((123, 24))):
            self.assertEqual(st.get_terminal_width(), 77)

    def test_ignores_invalid_columns_env_var(self):
        with patch.dict("os.environ", {"COLUMNS": "wide"}), \
                patch("statusline_toolkit.os.get_terminal_size", return_value=os.terminal_size((123, 24))):
            self.assertEqual(st.get_terminal_width(), 123)

    def test_falls_back_when_no_terminal_attached(self):
        with patch.dict("os.environ", {}, clear=True), \
                patch("statusline_toolkit.os.get_terminal_size", side_effect=OSError("not a terminal")):
            self.assertEqual(st.get_terminal_width(fallback=80), 80)


class AssembleSummaryLineTests(unittest.TestCase):
    def setUp(self):
        self.parts = {
            "model": "[Model]",
            "project": "(proj)",
            "bar": "[####------] 42%",
            "cost": "$0.1234",
            "currency": "(~Rp 2.011)",
            "lines": "+156/-23",
            "duration": "45s",
            "burn_rate": "$9.87/hr",
            "rate_limits": "5h: 24% 7d: 41%",
        }

    def test_full_line_includes_everything_in_order(self):
        line = st._assemble_summary_line(self.parts, frozenset())
        self.assertEqual(
            line,
            "[Model] (proj) [####------] 42% | $0.1234 (~Rp 2.011) | +156/-23 | 45s | $9.87/hr | 5h: 24% 7d: 41%",
        )

    def test_dropping_currency_keeps_raw_cost(self):
        line = st._assemble_summary_line(self.parts, frozenset({"currency"}))
        self.assertIn("$0.1234", line)
        self.assertNotIn("Rp", line)

    def test_dropping_project_removes_it_but_keeps_model_and_bar(self):
        line = st._assemble_summary_line(self.parts, frozenset({"project"}))
        self.assertNotIn("(proj)", line)
        self.assertIn("[Model]", line)
        self.assertIn("[####------] 42%", line)


class FitSummaryLineTests(unittest.TestCase):
    def setUp(self):
        self.parts = {
            "model": "[Model]",
            "project": "(proj)",
            "bar": "[####------] 42%",
            "cost": "$0.1234",
            "currency": "(~Rp 2.011)",
            "lines": "+156/-23",
            "duration": "45s",
            "burn_rate": "$9.87/hr",
            "rate_limits": "5h: 24% 7d: 41%",
        }
        self.full_line = st._assemble_summary_line(self.parts, frozenset())

    def test_none_max_width_returns_full_line_unmodified(self):
        self.assertEqual(st.fit_summary_line(self.parts, None), self.full_line)

    def test_returns_full_line_when_it_already_fits(self):
        self.assertEqual(st.fit_summary_line(self.parts, len(self.full_line)), self.full_line)

    def test_drops_rate_limits_first(self):
        line = st.fit_summary_line(self.parts, len(self.full_line) - 1)
        self.assertNotIn("5h:", line)
        self.assertIn("$9.87/hr", line)  # burn_rate not yet dropped

    def test_never_drops_below_core_model_bar_cost(self):
        line = st.fit_summary_line(self.parts, 1)  # impossibly narrow
        self.assertEqual(line, "[Model] [####------] 42% | $0.1234")


class DiscoverPluginsTests(unittest.TestCase):
    def test_returns_empty_list_when_directory_missing(self):
        self.assertEqual(st.discover_plugins(Path("does-not-exist-dir")), [])

    def test_loads_a_valid_plugin(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugin_file = Path(tmp) / "git_branch.py"
            plugin_file.write_text("def segment(data, use_color):\n    return '(main)'\n")
            plugins = st.discover_plugins(Path(tmp))
            self.assertEqual(len(plugins), 1)
            name, priority, segment_fn = plugins[0]
            self.assertEqual(name, "git_branch")
            self.assertEqual(priority, 0)
            self.assertEqual(segment_fn({}, True), "(main)")

    def test_reads_custom_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugin_file = Path(tmp) / "weather.py"
            plugin_file.write_text("PRIORITY = 10\ndef segment(data, use_color):\n    return '22C'\n")
            plugins = st.discover_plugins(Path(tmp))
            self.assertEqual(plugins[0][1], 10)

    def test_non_int_priority_falls_back_to_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugin_file = Path(tmp) / "bad_priority.py"
            plugin_file.write_text("PRIORITY = 'high'\ndef segment(data, use_color):\n    return 'x'\n")
            plugins = st.discover_plugins(Path(tmp))
            self.assertEqual(plugins[0][1], st.PLUGIN_DEFAULT_PRIORITY)

    def test_skips_plugin_that_raises_on_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugin_file = Path(tmp) / "broken.py"
            plugin_file.write_text("raise RuntimeError('boom')\n")
            self.assertEqual(st.discover_plugins(Path(tmp)), [])

    def test_skips_file_with_no_segment_function(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugin_file = Path(tmp) / "no_segment.py"
            plugin_file.write_text("X = 1\n")
            self.assertEqual(st.discover_plugins(Path(tmp)), [])

    def test_skips_underscore_prefixed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugin_file = Path(tmp) / "_shared.py"
            plugin_file.write_text("def segment(data, use_color):\n    return 'x'\n")
            self.assertEqual(st.discover_plugins(Path(tmp)), [])

    def test_ignores_non_python_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "readme.txt").write_text("not a plugin")
            self.assertEqual(st.discover_plugins(Path(tmp)), [])


class RunPluginSegmentsTests(unittest.TestCase):
    def test_collects_string_results_namespaced_by_plugin(self):
        plugins = [("git_branch", 0, lambda data, use_color: "(main)")]
        self.assertEqual(st.run_plugin_segments(plugins, {}, True), {"plugin:git_branch": "(main)"})

    def test_skips_plugin_that_raises_at_call_time(self):
        def boom(data, use_color):
            raise ValueError("nope")
        plugins = [("bad", 0, boom)]
        self.assertEqual(st.run_plugin_segments(plugins, {}, True), {})

    def test_skips_none_return(self):
        plugins = [("quiet", 0, lambda data, use_color: None)]
        self.assertEqual(st.run_plugin_segments(plugins, {}, True), {})

    def test_skips_empty_string_return(self):
        plugins = [("empty", 0, lambda data, use_color: "")]
        self.assertEqual(st.run_plugin_segments(plugins, {}, True), {})

    def test_skips_non_string_return(self):
        plugins = [("wrong_type", 0, lambda data, use_color: 42)]
        self.assertEqual(st.run_plugin_segments(plugins, {}, True), {})


class PluginDropOrderTests(unittest.TestCase):
    def test_sorted_by_priority_ascending(self):
        plugins = [("weather", 10, None), ("git_branch", 0, None)]
        plugin_parts = {"plugin:weather": "22C", "plugin:git_branch": "(main)"}
        self.assertEqual(st.plugin_drop_order(plugins, plugin_parts), ("plugin:git_branch", "plugin:weather"))

    def test_excludes_plugins_with_no_rendered_part(self):
        plugins = [("weather", 10, None), ("quiet", 0, None)]
        plugin_parts = {"plugin:weather": "22C"}  # "quiet" returned None and isn't here
        self.assertEqual(st.plugin_drop_order(plugins, plugin_parts), ("plugin:weather",))


class SegmentColorIntegrationTests(unittest.TestCase):
    """Confirms segment_colors actually reach model/project/cost/duration/burn_rate in the real pipeline."""

    def setUp(self):
        self.data = {
            "model": {"display_name": "Test Model"},
            "workspace": {"current_dir": "/home/user/my-project"},
            "cost": {"total_cost_usd": 1.0, "total_duration_ms": 3_600_000},
        }

    def test_default_colors_applied(self):
        with patch("statusline_toolkit.supports_truecolor", return_value=False):
            parts = st._build_summary_parts(self.data, None, None, use_color=True)
        self.assertTrue(parts["model"].startswith(f"{st.NAMED_COLORS['cyan'][1]}["))
        self.assertTrue(parts["project"].startswith(f"{st.NAMED_COLORS['blue'][1]}("))
        self.assertTrue(parts["cost"].startswith(f"{st.NAMED_COLORS['yellow'][1]}$"))
        self.assertTrue(parts["duration"].startswith(st.NAMED_COLORS["gray"][1]))
        self.assertTrue(parts["burn_rate"].startswith(st.NAMED_COLORS["magenta"][1]))

    def test_custom_colors_override_defaults(self):
        custom = {**st.DEFAULT_SEGMENT_COLORS, "model": "red"}
        with patch("statusline_toolkit.supports_truecolor", return_value=False):
            parts = st._build_summary_parts(self.data, None, None, use_color=True, segment_colors=custom)
        self.assertTrue(parts["model"].startswith(st.NAMED_COLORS["red"][1]))

    def test_no_color_leaves_segments_plain(self):
        parts = st._build_summary_parts(self.data, None, None, use_color=False)
        self.assertEqual(parts["model"], "[Test Model]")
        self.assertEqual(parts["project"], "(my-project)")


class PluginIntegrationTests(unittest.TestCase):
    """Confirms plugin segments flow through _assemble_summary_line and fit_summary_line correctly."""

    def test_plugin_segment_renders_after_core_segments(self):
        parts = {"model": "[Model]", "bar": "[####------] 42%", "cost": "$0.1234", "plugin:git_branch": "(main)"}
        line = st._assemble_summary_line(parts, frozenset())
        self.assertTrue(line.endswith("| (main)"))

    def test_plugin_segment_drops_before_any_core_segment(self):
        parts = {
            "model": "[Model]", "bar": "[####------] 42%", "cost": "$0.1234",
            "rate_limits": "5h: 24% 7d: 41%", "plugin:git_branch": "(main)",
        }
        full_line = st._assemble_summary_line(parts, frozenset())
        drop_order = ("plugin:git_branch",) + st.ADAPTIVE_DROP_ORDER
        line = st.fit_summary_line(parts, len(full_line) - 1, drop_order)
        self.assertNotIn("(main)", line)
        self.assertIn("5h:", line)  # core segment survives; plugin was sacrificed first

    def test_print_summary_includes_plugin_segment_with_generous_width(self):
        plugins = [("git_branch", 0, lambda data, use_color: "(main)")]
        data = {"model": {"display_name": "Test Model"}, "cost": {"total_cost_usd": 0.5}}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            st.print_summary(data, None, None, None, use_color=False, max_width=None, plugins=plugins)
        self.assertIn("(main)", out.getvalue())

    def test_print_summary_with_no_plugins_is_unaffected(self):
        data = {"model": {"display_name": "Test Model"}, "cost": {"total_cost_usd": 0.5}}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            st.print_summary(data, None, None, None, use_color=False, max_width=None, plugins=None)
        self.assertIn("Test Model", out.getvalue())


class LazyImportTests(unittest.TestCase):
    def test_render_does_not_import_command_only_modules(self):
        import subprocess
        import sys

        sample = Path(st.__file__).parent / "sample_statusline_data.json"
        code = (
            "import sys, contextlib, io\n"
            "sys.path[:] = [sys.argv[1]] + [p for p in sys.path if p]\n"
            "import statusline_toolkit as st\n"
            "with contextlib.redirect_stdout(io.StringIO()): st.main(sys.argv[2:])\n"
            "print(' '.join(m for m in ('html', 'webbrowser', 'shutil', 'platform', 'importlib.util', 'typing') "
            "if m in sys.modules))"
        )
        result = subprocess.run(
            [sys.executable, "-c", code, str(Path(st.__file__).parent), "--input", str(sample), "--no-plugins",
             "--config", str(Path(tempfile.gettempdir()) / "none.json")],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "")


class VersionFlagTests(unittest.TestCase):
    def test_prints_version_and_exits_zero(self):
        out = io.StringIO()
        with self.assertRaises(SystemExit) as ctx, contextlib.redirect_stdout(out):
            st.parse_args(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn(st.__version__, out.getvalue())


class MainConfigPrecedenceTests(unittest.TestCase):
    """End-to-end checks that main() layers CLI flags over the personal defaults file correctly."""

    def _run(self, argv: list[str]) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            st.main(argv)
        return out.getvalue()

    def test_config_currency_and_track_apply_without_cli_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            config_file = tmp_path / "config.json"
            history_file = tmp_path / "history.json"
            payload_file = tmp_path / "payload.json"
            config_file.write_text(json.dumps({"currency": "IDR", "track": True, "no_color": True}))
            payload_file.write_text(json.dumps({
                "session_id": "test-session",
                "model": {"display_name": "Test Model"},
                "cost": {"total_cost_usd": 0.5},
            }))

            output = self._run([
                "--input", str(payload_file),
                "--config", str(config_file),
                "--history-file", str(history_file),
            ])

            self.assertIn("Rp", output)  # currency conversion applied from config
            self.assertTrue(history_file.exists())  # track applied from config

    def test_cli_currency_overrides_config_currency(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            config_file = tmp_path / "config.json"
            rate_file = tmp_path / "rates.json"
            payload_file = tmp_path / "payload.json"
            # Config asks for EUR, but rate_file only has IDR configured — if config's
            # EUR incorrectly won over the CLI's --currency IDR, this would raise
            # SystemExit instead of returning output.
            config_file.write_text(json.dumps({"currency": "EUR"}))
            rate_file.write_text(json.dumps({"rates": {"IDR": 16300}, "updated_at": "2026-01-01"}))
            payload_file.write_text(json.dumps({
                "model": {"display_name": "Test Model"},
                "cost": {"total_cost_usd": 0.5},
            }))

            output = self._run([
                "--input", str(payload_file),
                "--config", str(config_file),
                "--rate-file", str(rate_file),
                "--currency", "IDR",
                "--no-color",
            ])
            self.assertIn("Rp", output)

    def test_no_config_file_behaves_as_if_unset(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            payload_file = tmp_path / "payload.json"
            payload_file.write_text(json.dumps({
                "model": {"display_name": "Test Model"},
                "cost": {"total_cost_usd": 0.5},
            }))
            output = self._run([
                "--input", str(payload_file),
                "--config", str(tmp_path / "does-not-exist.json"),
                "--no-color",
            ])
            self.assertNotIn("Rp", output)
            self.assertIn("Test Model", output)


class StatsGroupingCliTests(unittest.TestCase):
    def _run(self, argv: list[str]) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            st.main(argv)
        return out.getvalue()

    def _history_file(self, tmp_path: Path) -> Path:
        history_file = tmp_path / "usage_history.json"
        history_file.write_text(json.dumps({
            "s1": {"date": "2026-07-05", "cost_usd": 1.0, "project": "proj-a", "model": "Opus"},
            "s2": {"date": "2026-07-06", "cost_usd": 2.0, "project": "proj-b", "model": "Sonnet"},
        }))
        return history_file

    def test_by_model_flag_groups_by_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            history_file = self._history_file(Path(tmp))
            output = self._run(["--stats", "--by-model", "--history-file", str(history_file)])
            self.assertIn("by model", output)
            self.assertIn("Opus", output)
            self.assertIn("Sonnet", output)

    def test_by_model_takes_priority_over_by_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            history_file = self._history_file(Path(tmp))
            output = self._run(["--stats", "--by-model", "--by-project", "--history-file", str(history_file)])
            self.assertIn("by model", output)

    def test_no_grouping_flags_defaults_to_by_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            history_file = self._history_file(Path(tmp))
            output = self._run(["--stats", "--history-file", str(history_file)])
            self.assertIn("by day", output)

    def test_currency_flag_shows_converted_amounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            history_file = self._history_file(Path(tmp))
            output = self._run([
                "--stats", "--history-file", str(history_file), "--currency", "EUR", "--rate", "0.92",
            ])
            self.assertIn(st.format_currency(0.92, "EUR"), output)


class DashboardCliTests(unittest.TestCase):
    def _run(self, argv: list[str]) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            st.main(argv)
        return out.getvalue()

    def test_writes_dashboard_to_default_location_next_to_history_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            history_file = tmp_path / "usage_history.json"
            history_file.write_text(json.dumps({"s1": {"date": "2026-07-05", "cost_usd": 1.0}}))

            output = self._run(["--dashboard", "--history-file", str(history_file)])

            default_dashboard = tmp_path / "usage_dashboard.html"
            self.assertIn(str(default_dashboard), output)
            self.assertTrue(default_dashboard.exists())
            self.assertIn("<!doctype html>", default_dashboard.read_text(encoding="utf-8").lower())

    def test_dashboard_file_overrides_default_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            history_file = tmp_path / "usage_history.json"
            history_file.write_text(json.dumps({"s1": {"date": "2026-07-05", "cost_usd": 1.0}}))
            custom_path = tmp_path / "custom_dashboard.html"

            self._run(["--dashboard", "--history-file", str(history_file), "--dashboard-file", str(custom_path)])

            self.assertTrue(custom_path.exists())

    def test_open_flag_launches_browser_with_file_uri(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            history_file = tmp_path / "usage_history.json"
            history_file.write_text(json.dumps({"s1": {"date": "2026-07-05", "cost_usd": 1.0}}))
            dashboard_path = tmp_path / "dash.html"

            with patch("webbrowser.open") as mock_open:
                self._run([
                    "--dashboard",
                    "--history-file", str(history_file),
                    "--dashboard-file", str(dashboard_path),
                    "--open",
                ])
            mock_open.assert_called_once()
            (called_uri,), _ = mock_open.call_args
            self.assertTrue(called_uri.startswith("file://"))

    def test_no_open_flag_does_not_launch_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            history_file = tmp_path / "usage_history.json"
            history_file.write_text(json.dumps({"s1": {"date": "2026-07-05", "cost_usd": 1.0}}))

            with patch("webbrowser.open") as mock_open:
                self._run(["--dashboard", "--history-file", str(history_file)])
            mock_open.assert_not_called()

    def test_currency_flag_shows_converted_amounts_in_dashboard(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            history_file = tmp_path / "usage_history.json"
            history_file.write_text(json.dumps({"s1": {"date": "2026-07-05", "cost_usd": 1.0}}))
            dashboard_path = tmp_path / "dash.html"

            self._run([
                "--dashboard",
                "--history-file", str(history_file),
                "--dashboard-file", str(dashboard_path),
                "--currency", "EUR",
                "--rate", "0.92",
            ])
            content = dashboard_path.read_text(encoding="utf-8")
            self.assertIn(st.format_currency(0.92, "EUR"), content)


class CompactLabelTests(unittest.TestCase):
    def setUp(self):
        self.data = {
            **st.DEMO_PAYLOAD,
            "workspace": {"current_dir": "/home/user/a-really-long-project-name"},
        }

    def _parts(self, compact):
        return st._build_summary_parts(self.data, None, None, use_color=False, compact=compact)

    def test_compact_forms(self):
        parts = self._parts(compact=True)
        self.assertEqual(parts["model"], "[Sonnet 5]")
        self.assertEqual(parts["project"], "(a-really-lo…)")
        self.assertEqual(parts["cost"], "$0.12")
        self.assertEqual(parts["rate_limits"], "5h:24% 7d:41%")

    def test_compact_model_name_leaves_other_names_alone(self):
        self.assertEqual(st._compact_model_name("claude-opus-5"), "opus-5")
        self.assertEqual(st._compact_model_name("GPT Something"), "GPT Something")

    def test_shortens_before_dropping(self):
        full, compact = self._parts(False), self._parts(True)
        full_line = st._assemble_summary_line(full, frozenset())
        # Just enough room once the model name is shortened: nothing should be dropped.
        width = st.visible_length(full_line) - (len("Claude ") - 0)
        line = st.fit_summary_line(full, width, compact_parts=compact)
        self.assertIn("[Sonnet 5]", line)
        self.assertIn("5h: 24%", line)
        self.assertIn("a-really-long-project-name", line)

    def test_still_drops_when_shortening_is_not_enough(self):
        full, compact = self._parts(False), self._parts(True)
        line = st.fit_summary_line(full, 40, compact_parts=compact)
        self.assertNotIn("5h", line)
        self.assertIn("$0.12", line)

    def test_restores_full_form_when_a_drop_freed_enough_room(self):
        # DEMO_PAYLOAD's short project name leaves too little to shorten, so rate limits must drop.
        full = st._build_summary_parts(st.DEMO_PAYLOAD, None, None, use_color=False)
        compact = st._build_summary_parts(st.DEMO_PAYLOAD, None, None, use_color=False, compact=True)
        without_limits = st._assemble_summary_line(full, frozenset({"rate_limits"}))
        # Room for everything but the rate limits, at full length: shortening the cost
        # alone wouldn't have been enough, but once rate limits drop it should be restored.
        line = st.fit_summary_line(full, st.visible_length(without_limits), compact_parts=compact)
        self.assertEqual(line, without_limits)

    def test_render_summary_line_fits_width(self):
        line = st.render_summary_line(self.data, None, None, use_color=False, max_width=60)
        self.assertLessEqual(st.visible_length(line), 60)


class HyperlinkTests(unittest.TestCase):
    def test_visible_length_ignores_osc8(self):
        self.assertEqual(st.visible_length(st.hyperlink("(proj)", "file:///tmp/proj")), len("(proj)"))

    def test_summary_links_project_and_dashboard(self):
        with tempfile.TemporaryDirectory() as tmp:
            dashboard = Path(tmp) / "usage_dashboard.html"
            dashboard.write_text("<html></html>")
            data = {"workspace": {"current_dir": tmp}}
            links = st.summary_links(data, dashboard)
            self.assertEqual(links["project"], Path(tmp).as_uri())
            self.assertEqual(links["cost"], dashboard.absolute().as_uri())

    def test_no_dashboard_link_until_one_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            links = st.summary_links({"workspace": {"current_dir": tmp}}, Path(tmp) / "missing.html")
            self.assertNotIn("cost", links)

    def test_relative_project_dir_gets_no_link(self):
        self.assertEqual(st.summary_links({"cwd": "relative/dir"}), {})

    def test_links_wrap_rendered_segments(self):
        data = {"model": {"display_name": "M"}, "workspace": {"current_dir": "/x/proj"}, "cost": {"total_cost_usd": 1.0}}
        parts = st._build_summary_parts(data, None, None, use_color=False, links={"project": "file:///x/proj"})
        self.assertEqual(parts["project"], st.hyperlink("(proj)", "file:///x/proj"))
        self.assertEqual(parts["cost"], "$1.0000")


class BuildStatuslineLauncherTests(unittest.TestCase):
    def test_checkout_uses_cached_module_import(self):
        with patch("statusline_toolkit._is_installed_package_dir", return_value=False):
            command = st.build_statusline_command(Path(st.__file__))
        module_dir = Path(st.__file__).resolve().parent.as_posix()
        self.assertIn(f" -c \"import sys; sys.path[:] = ['{module_dir}'] + [p for p in sys.path if p];", command)
        self.assertIn("import statusline_toolkit; statusline_toolkit.main()", command)

    def test_installed_package_drops_cwd_without_adding_a_path(self):
        with patch("statusline_toolkit._is_installed_package_dir", return_value=True):
            command = st.build_statusline_command(Path(st.__file__), "EUR")
        self.assertIn(' -c "import sys; sys.path[:] = [p for p in sys.path if p]; import statusline_toolkit;', command)
        self.assertNotIn(" -m ", command)
        self.assertTrue(command.endswith("--currency EUR"))

    def test_unsafe_directory_falls_back_to_shell_quoted_script_path(self):
        import shlex

        with tempfile.TemporaryDirectory() as tmp:
            odd_dir = Path(tmp) / "it's $HOME"
            odd_dir.mkdir()
            script = odd_dir / "statusline_toolkit.py"
            script.write_text("")
            with patch("statusline_toolkit._is_installed_package_dir", return_value=False):
                command = st.build_statusline_command(script)
        self.assertNotIn(" -c ", command)
        self.assertEqual(shlex.split(command)[1], script.resolve().as_posix())

    def test_usd_means_no_currency_flag(self):
        command = st.build_statusline_command(Path(st.__file__), "usd")
        self.assertNotIn("--currency", command)
        self.assertNotIn("--idr", command)

    def test_bar_style_and_hyperlinks_flags(self):
        command = st.build_statusline_command(Path(st.__file__), "EUR", True, "dots", True)
        self.assertTrue(command.endswith("--currency EUR --track --bar-style dots --hyperlinks"))

    def test_launcher_runs_and_ignores_modules_in_the_project_directory(self):
        import subprocess
        import shlex

        command = st.build_statusline_command(Path(st.__file__), "USD")
        sample = Path(st.__file__).parent / "sample_statusline_data.json"
        with tempfile.TemporaryDirectory() as project:
            # Claude Code runs the status line from the user's project: files there must not
            # shadow the standard library or the toolkit itself.
            for name in ("json.py", "re.py", "argparse.py", "statusline_toolkit.py"):
                (Path(project) / name).write_text("raise SystemExit('shadowed by the project directory')\n")
            argv = shlex.split(command) + [
                "--input", str(sample), "--no-color", "--no-plugins", "--no-adapt",
                "--config", str(Path(project) / "none.json"),
            ]
            result = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", timeout=30, cwd=project)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Claude Sonnet 5", result.stdout)


class InstallUpgradeTests(unittest.TestCase):
    def test_replaces_an_older_toolkit_command_without_asking(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            old = '"/usr/bin/python3" "/old/place/statusline_toolkit.py" --idr'
            settings_path.write_text(json.dumps({"statusLine": {"type": "command", "command": old}}))
            with patch("builtins.input", side_effect=AssertionError("should not prompt")), \
                    contextlib.redirect_stdout(io.StringIO()):
                st.install_statusline(settings_path, assume_yes=False)
            command = json.loads(settings_path.read_text())["statusLine"]["command"]
            self.assertNotEqual(command, old)
            self.assertTrue((Path(tmp) / "settings.json.bak").exists())

    def test_asks_before_replacing_a_toolkit_command_with_hand_added_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            mine = '"/usr/bin/python3" "/x/statusline_toolkit.py" --idr --width 140'
            settings_path.write_text(json.dumps({"statusLine": {"type": "command", "command": mine}}))
            with patch("builtins.input", return_value="n") as ask, contextlib.redirect_stdout(io.StringIO()):
                st.install_statusline(settings_path, assume_yes=False)
            ask.assert_called_once()
            self.assertEqual(json.loads(settings_path.read_text())["statusLine"]["command"], mine)

    def test_recognizes_toolkit_commands_but_not_lookalike_wrappers(self):
        self.assertTrue(st.is_toolkit_command('"py" "/a/statusline_toolkit.py" --idr'))
        self.assertTrue(st.is_toolkit_command(st.build_statusline_command(Path(st.__file__))))
        self.assertTrue(st.is_toolkit_command("statusline-toolkit --idr"))
        self.assertTrue(st.is_toolkit_command('"/home/me/.local/bin/statusline-toolkit" --track'))
        self.assertFalse(st.is_toolkit_command("~/.claude/statusline-toolkit/my.sh"))
        self.assertFalse(st.is_toolkit_command(None))

    def test_still_asks_before_replacing_someone_elses_statusline(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(json.dumps({"statusLine": {"type": "command", "command": "my-script.sh"}}))
            with patch("builtins.input", return_value="n"), contextlib.redirect_stdout(io.StringIO()):
                st.install_statusline(settings_path, assume_yes=False)
            self.assertEqual(json.loads(settings_path.read_text())["statusLine"]["command"], "my-script.sh")


class RateFileLocationTests(unittest.TestCase):
    def test_user_file_wins_over_bundled(self):
        with tempfile.TemporaryDirectory() as tmp:
            user, bundled = Path(tmp) / "user.json", Path(tmp) / "bundled.json"
            bundled.write_text("{}")
            with patch.object(st, "USER_RATE_FILE", user), patch.object(st, "BUNDLED_RATE_FILE", bundled):
                self.assertEqual(st.default_rate_file(), bundled)
                user.write_text("{}")
                self.assertEqual(st.default_rate_file(), user)

    def test_points_at_user_file_when_neither_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            user, bundled = Path(tmp) / "user.json", Path(tmp) / "bundled.json"
            with patch.object(st, "USER_RATE_FILE", user), patch.object(st, "BUNDLED_RATE_FILE", bundled):
                self.assertEqual(st.default_rate_file(), user)

    def test_save_rate_never_writes_the_bundled_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            user, bundled = Path(tmp) / "data" / "user.json", Path(tmp) / "bundled.json"
            bundled.write_text(json.dumps({"rates": {"IDR": 16300}, "updated_at": "2026-01-01"}))
            with patch.object(st, "USER_RATE_FILE", user), patch.object(st, "BUNDLED_RATE_FILE", bundled):
                written = st.save_rate(bundled, "eur", 0.9)
            self.assertEqual(written, user)
            self.assertEqual(json.loads(bundled.read_text())["rates"], {"IDR": 16300})
            self.assertEqual(json.loads(user.read_text())["rates"], {"IDR": 16300, "EUR": 0.9})


class SessionReportTests(unittest.TestCase):
    def setUp(self):
        self.snapshots = [
            {"ts": "2026-12-11T23:50:00", "date": "2026-12-11", "session_id": "abc111", "cost_usd": 1.0,
             "model": "Opus", "project": "proj"},
            {"ts": "2026-12-12T00:10:00", "date": "2026-12-12", "session_id": "abc111", "cost_usd": 1.5,
             "model": "Opus", "project": "proj"},
            {"ts": "2026-12-12T08:00:00", "date": "2026-12-12", "session_id": "abc222", "cost_usd": 0.3,
             "model": "Sonnet", "project": "other"},
        ]

    def test_lists_recent_sessions_newest_first(self):
        report = st.build_session_report(self.snapshots, "")
        self.assertLess(report.index("abc222"), report.index("abc111"))

    def test_details_by_unique_prefix(self):
        report = st.build_session_report(self.snapshots, "abc1")
        self.assertIn("Session abc111", report)
        self.assertIn("First seen   2026-12-11T23:50:00", report)
        self.assertIn(st.format_usd(1.5), report)
        self.assertIn("By day:", report)
        self.assertIn(st.format_usd(0.5), report)  # the part after midnight

    def test_ambiguous_prefix_lists_candidates(self):
        report = st.build_session_report(self.snapshots, "abc")
        self.assertIn("matches 2 sessions", report)

    def test_unknown_session(self):
        self.assertIn("No tracked session matches", st.build_session_report(self.snapshots, "zzz"))

    def test_empty_history(self):
        self.assertIn("No tracked sessions yet", st.build_session_report([], ""))


class NewCliFlagTests(unittest.TestCase):
    def _run(self, argv: list[str]) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            st.main(argv)
        return out.getvalue()

    def test_preview_shows_every_style_and_width(self):
        output = self._run(["--preview", "--no-color", "--config", "missing.json"])
        for style in st.BAR_STYLES:
            self.assertIn(style, output)
        self.assertIn(" 40 cols", output)

    def test_bar_style_flag_reaches_the_summary_line(self):
        sample = Path(st.__file__).parent / "sample_statusline_data.json"
        output = self._run(["--input", str(sample), "--no-color", "--bar-style", "ascii", "--no-plugins",
                            "--config", "missing.json"])
        self.assertIn("[####------] 42%", output)

    def test_session_flag_reads_tracked_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            history_file = Path(tmp) / "h.jsonl"
            st.record_session(history_file, _payload("sess-xyz", 0.75))
            output = self._run(["--session", "sess-x", "--history-file", str(history_file), "--config", "missing.json"])
            self.assertIn("Session sess-xyz", output)
            output = self._run(["--session", "--history-file", str(history_file), "--config", "missing.json"])
            self.assertIn("sess-xyz", output)

    def test_doctor_reports_missing_settings_as_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = io.StringIO()
            with self.assertRaises(SystemExit) as ctx, contextlib.redirect_stdout(out):
                st.main([
                    "--doctor", "--settings-file", str(Path(tmp) / "settings.json"),
                    "--config", str(Path(tmp) / "config.json"),
                    "--history-file", str(Path(tmp) / "h.jsonl"),
                    "--plugins-dir", str(Path(tmp) / "plugins"),
                ])
            self.assertEqual(ctx.exception.code, 1)
            self.assertIn("[FAIL]", out.getvalue())

    def test_doctor_passes_after_setup_and_explains_plugin_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            settings = tmp_path / "settings.json"
            plugins = tmp_path / "plugins"
            plugins.mkdir()
            (plugins / "broken.py").write_text("raise RuntimeError('boom')\n")
            (plugins / "good.py").write_text("def segment(data, use_color):\n    return '(ok)'\n")
            config = tmp_path / "config.json"
            config.write_text(json.dumps({"currrency": "EUR", "colors": {"model": "nope"}}))
            with contextlib.redirect_stdout(io.StringIO()):
                st.install_statusline(settings, assume_yes=True)
            out = io.StringIO()
            with self.assertRaises(SystemExit), contextlib.redirect_stdout(out):
                st.main(["--doctor", "--settings-file", str(settings), "--config", str(config),
                         "--history-file", str(tmp_path / "h.jsonl"), "--plugins-dir", str(plugins)])
            report = out.getvalue()
            self.assertIn("runs statusline-toolkit", report)
            self.assertIn("bytecode is cached", report)
            self.assertIn("Plugin broken: failed to import: RuntimeError: boom", report)
            self.assertIn("Plugin good:", report)
            self.assertIn("currrency", report)
            self.assertIn("colors.model", report)


class SetupWizardTests(unittest.TestCase):
    def _run_wizard(self, answers: list[str] | type, tmp_path: Path) -> dict:
        settings = tmp_path / "settings.json"
        rate_file = tmp_path / "rates.json"
        with patch("builtins.input", side_effect=answers), contextlib.redirect_stdout(io.StringIO()):
            st.run_setup_wizard(settings, rate_file, use_color=False)
        return json.loads(settings.read_text()) if settings.exists() else {}

    def test_collects_choices_and_saves_a_new_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            settings = self._run_wizard(["eur", "0.9", "4", "y", "n", ""], tmp_path)
            command = settings["statusLine"]["command"]
            self.assertIn("--currency EUR --track --bar-style ascii", command)
            self.assertNotIn("--hyperlinks", command)
            self.assertEqual(json.loads((tmp_path / "rates.json").read_text())["rates"]["EUR"], 0.9)

    def test_defaults_and_reprompts_on_bad_answers(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = self._run_wizard(["EURO", "", "9", "", "maybe", "", "y", ""], Path(tmp))
            command = settings["statusLine"]["command"]
            self.assertIn("--currency IDR", command)
            self.assertIn(f"--bar-style {st.DEFAULT_BAR_STYLE}", command)
            self.assertIn("--hyperlinks", command)
            self.assertNotIn("--track", command)

    def test_declining_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self._run_wizard(["usd", "", "", "", "n"], Path(tmp)), {})

    def test_end_of_input_cancels(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit):
            self._run_wizard(EOFError, Path(tmp))

    def test_main_only_starts_wizard_in_an_interactive_terminal(self):
        with patch("statusline_toolkit.run_setup_wizard") as wizard, \
                patch("statusline_toolkit.install_statusline") as install, \
                patch("sys.stdin.isatty", return_value=True):
            st.main(["--setup", "--config", "missing.json"])
            wizard.assert_called_once()
            st.main(["--setup", "--currency", "IDR", "--config", "missing.json"])
            install.assert_called_once()


if __name__ == "__main__":
    unittest.main()
