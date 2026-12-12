#!/usr/bin/env python3
"""
statusline-toolkit
===================

A small CLI for inspecting the JSON payload Claude Code sends to a
`statusLine` command (see https://code.claude.com/docs/en/statusline),
with an optional (non-realtime) USD -> any-currency cost conversion.

Usage examples
--------------
    # Read live data piped from Claude Code (or any JSON) on stdin
    claude_statusline_payload | python statusline_toolkit.py

    # Inspect a saved/sample payload instead of stdin
    python statusline_toolkit.py --input sample_statusline_data.json --all

    # Discover which fields are present, without printing values
    python statusline_toolkit.py --input sample_statusline_data.json --list

    # Print only specific fields
    python statusline_toolkit.py --input sample_statusline_data.json \\
        --field model.display_name --field cost.total_cost_usd

    # Add a converted-currency estimate next to the USD cost
    python statusline_toolkit.py --input sample_statusline_data.json --currency EUR
    python statusline_toolkit.py --input sample_statusline_data.json --currency JPY

    # --idr is a backward-compatible shorthand for --currency IDR
    python statusline_toolkit.py --input sample_statusline_data.json --idr

    # Override the exchange rate for one run
    python statusline_toolkit.py --input sample_statusline_data.json --currency EUR --rate 0.92

    # One-time setup: wire this script up as your Claude Code statusLine
    # (works on Windows, macOS, and Linux)
    python statusline_toolkit.py --setup
    python statusline_toolkit.py --setup --currency EUR

    # Record this session's cost into a local history file, and later report on it
    python statusline_toolkit.py --input sample_statusline_data.json --track
    python statusline_toolkit.py --stats
    python statusline_toolkit.py --session            # recent sessions; --session ID for one

    # See every bar style and width before choosing, or check that everything is wired up
    python statusline_toolkit.py --preview
    python statusline_toolkit.py --doctor
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

# Claude Code starts a fresh Python process for every statusline render, so import time is most of
# a render's cost. Modules only some commands need (html, webbrowser, importlib.util, shutil,
# platform, shlex, site) are imported inside the functions that use them, and typing only for type
# checkers (they treat a TYPE_CHECKING variable as True; annotations are strings at runtime).
TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any, Iterable

__version__ = "1.0.0"

# Everything this tool writes lives here, outside the install directory: a pip/pipx install puts
# the script in site-packages, which an upgrade or reinstall wipes along with anything beside it.
DATA_DIR = Path.home() / ".claude" / "statusline-toolkit"
USER_RATE_FILE = DATA_DIR / "exchange_rate.json"
# The rate file shipped next to the script: a read-only fallback when USER_RATE_FILE doesn't exist.
BUNDLED_RATE_FILE = Path(__file__).parent / "exchange_rate.json"
DEFAULT_HISTORY_FILE = DATA_DIR / "usage_history.jsonl"
# Where --track kept history before it moved to DATA_DIR. Migrated into DEFAULT_HISTORY_FILE on first use.
LEGACY_HISTORY_FILE = Path(__file__).parent / "usage_history.json"
DEFAULT_CONFIG_FILE = Path.home() / ".claude" / "statusline-toolkit.json"
DEFAULT_PLUGINS_DIR = Path.home() / ".claude" / "statusline-plugins"
RATE_STALE_DAYS = 30  # warn if exchange_rate.json's updated_at is older than this
PLUGIN_DEFAULT_PRIORITY = 0  # lower drops sooner under width pressure; see discover_plugins
HISTORY_TAIL_BYTES = 64 * 1024  # how far back record_session looks for this session's previous snapshot
HISTORY_COMPACT_BYTES = 1024 * 1024  # --stats/--dashboard/--session compact the history log past this size

# Keys recognized in the personal defaults file (DEFAULT_CONFIG_FILE). Anything
# else in that file is ignored rather than rejected, so it stays forward-compatible.
CONFIG_KEYS = (
    "currency", "no_color", "track", "by_project", "by_model", "no_adapt", "width",
    "rate_file", "history_file", "plugins_dir", "no_plugins", "colors", "bar_style", "hyperlinks",
)

# Progress-bar styles: (left cap, right cap, full cell, partial cells from least to most filled,
# empty cell). Partial cells give sub-cell precision: "blocks" resolves 1/8 of a cell, so a
# 10-cell bar shows 80 distinct levels instead of the 10 that "ascii" can.
BAR_STYLES: dict[str, tuple[str, str, str, str, str]] = {
    "blocks": ("▕", "▏", "█", "▏▎▍▌▋▊▉", " "),
    "braille": ("", "", "⣿", "⡇", "⣀"),
    "dots": ("", "", "●", "◐", "○"),
    "ascii": ("[", "]", "#", "", "-"),
}
DEFAULT_BAR_STYLE = "blocks"

# A payload to render when there's no real one: --preview, the --setup wizard, and --doctor's plugin check.
DEMO_PAYLOAD: dict[str, Any] = {
    "session_id": "demo",
    "model": {"id": "claude-sonnet-5", "display_name": "Claude Sonnet 5"},
    "workspace": {"current_dir": "/home/you/my-project", "project_dir": "/home/you/my-project"},
    "cost": {
        "total_cost_usd": 0.1234, "total_duration_ms": 45000, "total_api_duration_ms": 2300,
        "total_lines_added": 156, "total_lines_removed": 23,
    },
    "context_window": {"used_percentage": 42, "context_window_size": 200000},
    "rate_limits": {"five_hour": {"used_percentage": 23.5}, "seven_day": {"used_percentage": 41.2}},
}

# Segments with a fixed (non-gradient) customizable color. Override any of these via the
# "colors" object in your personal defaults file, e.g. {"colors": {"model": "#00AFFF"}}.
DEFAULT_SEGMENT_COLORS = {
    "model": "cyan",
    "project": "blue",
    "cost": "yellow",
    "burn_rate": "magenta",
    "duration": "gray",
}

# Only IDR ships with a bundled fallback (this toolkit's original currency);
# every other currency must come from exchange_rate.json or --rate.
FALLBACK_RATES = {"IDR": 16300.0}

# Currencies conventionally shown with no decimal places (e.g. amounts too
# large for cents to matter). ISO 4217 minor-unit exceptions, plus IDR.
ZERO_DECIMAL_CURRENCIES = {
    "BIF", "CLP", "DJF", "GNF", "IDR", "ISK", "JPY", "KMF", "KRW",
    "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF",
}

# A few common symbols for nicer output; unlisted currencies fall back to
# printing their ISO 4217 code instead (e.g. "SEK 1,234.00"). Deliberately
# limited to symbols that survive Windows' legacy cp1252 console encoding
# (₩, ₹, ₫, ฿, ₱ etc. don't, and would crash `print()` there) — see
# format_currency's fallback and the stdout reconfiguration in main().
CURRENCY_SYMBOLS = {
    "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "CNY": "¥", "IDR": "Rp",
}

# Thresholds (inclusive lower bound) for coloring a usage percentage. Used as
# a fallback on terminals that don't understand 24-bit truecolor.
ANSI_RESET = "\033[0m"
ANSI_GREEN = "\033[32m"
ANSI_YELLOW = "\033[33m"
ANSI_RED = "\033[31m"

# RGB stops the gradient is interpolated between: green at 0%, amber at 50%,
# red at 100%. Percentages between stops blend smoothly rather than jumping.
GRADIENT_STOPS: tuple[tuple[float, tuple[int, int, int]], ...] = (
    (0, (46, 204, 64)),
    (50, (255, 193, 7)),
    (100, (220, 53, 69)),
)


def color_for_percentage(percentage: float) -> str:
    """Green under 50%, yellow 50-79%, red 80%+ — the basic-ANSI fallback signal."""
    if percentage >= 80:
        return ANSI_RED
    if percentage >= 50:
        return ANSI_YELLOW
    return ANSI_GREEN


def gradient_rgb(percentage: float) -> tuple[int, int, int]:
    """Interpolate GRADIENT_STOPS at `percentage`, blending smoothly between the two nearest stops."""
    percentage = max(0.0, min(100.0, percentage))
    for (lo_pct, lo_rgb), (hi_pct, hi_rgb) in zip(GRADIENT_STOPS, GRADIENT_STOPS[1:]):
        if lo_pct <= percentage <= hi_pct:
            t = (percentage - lo_pct) / (hi_pct - lo_pct)
            return tuple(round(lo + (hi - lo) * t) for lo, hi in zip(lo_rgb, hi_rgb))
    return GRADIENT_STOPS[-1][1]


def supports_truecolor() -> bool:
    """
    Best-effort detection of 24-bit ANSI color support.

    Explicit signals (COLORTERM, Windows Terminal's WT_SESSION) are trusted first.
    Otherwise, assume yes on Linux/macOS (nearly universal today) and no on plain
    Windows consoles, which historically only reliably support the basic 16 colors.
    """
    if os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit"):
        return True
    if os.environ.get("WT_SESSION"):
        return True
    return not _is_windows()


def _is_windows() -> bool:
    return sys.platform == "win32"


def colorize(text: str, percentage: float, use_color: bool) -> str:
    if not use_color:
        return text
    if supports_truecolor():
        r, g, b = gradient_rgb(percentage)
        color = f"\033[38;2;{r};{g};{b}m"
    else:
        color = color_for_percentage(percentage)
    return f"{color}{text}{ANSI_RESET}"


def colorize_fixed(text: str, rgb: tuple[int, int, int], basic_ansi: str, use_color: bool) -> str:
    """Like colorize, but for a fixed semantic color (e.g. git-style +/-) rather than a percentage gradient."""
    if not use_color:
        return text
    if supports_truecolor():
        r, g, b = rgb
        color = f"\033[38;2;{r};{g};{b}m"
    else:
        color = basic_ansi
    return f"{color}{text}{ANSI_RESET}"


# User-customizable segment colors: a name from this table, or a "#RRGGBB" hex string (only
# usable with truecolor; falls back to plain white on basic-ANSI terminals). Names cover the
# basic 8-color ANSI palette plus a couple of friendly extras (orange/purple) that fall back
# to their nearest basic-ANSI equivalent.
NAMED_COLORS: dict[str, tuple[tuple[int, int, int], str]] = {
    "black": ((60, 60, 60), "\033[30m"),
    "red": ((220, 53, 69), "\033[31m"),
    "green": ((46, 204, 64), "\033[32m"),
    "yellow": ((255, 193, 7), "\033[33m"),
    "blue": ((66, 135, 245), "\033[34m"),
    "magenta": ((191, 90, 242), "\033[35m"),
    "cyan": ((0, 188, 212), "\033[36m"),
    "white": ((230, 230, 230), "\033[37m"),
    "gray": ((140, 140, 140), "\033[90m"),
    "grey": ((140, 140, 140), "\033[90m"),
    "orange": ((255, 140, 0), "\033[33m"),
    "purple": ((160, 90, 210), "\033[35m"),
}

HEX_COLOR_RE = re.compile(r"^#([0-9a-fA-F]{6})$")


def resolve_color(value: str) -> tuple[tuple[int, int, int], str] | None:
    """
    Resolve a color name (see NAMED_COLORS) or a "#RRGGBB" hex string to (rgb, basic_ansi_fallback).
    Returns None if `value` is neither — callers should treat that as "leave it uncolored."
    """
    named = NAMED_COLORS.get(value.strip().lower())
    if named is not None:
        return named
    match = HEX_COLOR_RE.match(value.strip())
    if match:
        hex_digits = match.group(1)
        rgb = (int(hex_digits[0:2], 16), int(hex_digits[2:4], 16), int(hex_digits[4:6], 16))
        return rgb, "\033[37m"  # arbitrary hex has no natural basic-ANSI equivalent; fall back to white
    return None


def colorize_named(text: str, color_value: str, use_color: bool) -> str:
    """Colorize `text` with a user-configured color name/hex (see resolve_color); invalid values render plain."""
    if not use_color:
        return text
    resolved = resolve_color(color_value)
    if resolved is None:
        return text
    rgb, basic_ansi = resolved
    if supports_truecolor():
        r, g, b = rgb
        color = f"\033[38;2;{r};{g};{b}m"
    else:
        color = basic_ansi
    return f"{color}{text}{ANSI_RESET}"


ANSI_ESCAPE_RE = re.compile(r"\033\[[0-9;]*m")
# OSC 8 hyperlink open/close sequences, terminated by ST (ESC \) or BEL.
OSC8_ESCAPE_RE = re.compile(r"\033\]8;[^\033\a]*(?:\033\\|\a)")


def visible_length(text: str) -> int:
    """Length of `text` as it would appear on screen, ignoring ANSI color and OSC 8 hyperlink escapes."""
    return len(ANSI_ESCAPE_RE.sub("", OSC8_ESCAPE_RE.sub("", text)))


def hyperlink(text: str, url: str) -> str:
    """Wrap `text` in an OSC 8 hyperlink to `url`; terminals without OSC 8 support show just the text."""
    return f"\033]8;;{url}\033\\{text}\033]8;;\033\\"


def path_uri(path: str) -> str | None:
    """file:// URI for an absolute local path, or None if `path` isn't absolute on this OS."""
    candidate = Path(path)
    if not candidate.is_absolute():
        return None
    try:
        return candidate.as_uri()
    except ValueError:
        return None


def get_terminal_width(fallback: int = 80) -> int:
    """
    Detect the terminal width in columns: a positive COLUMNS env var wins, then the terminal
    attached to stdout (what shutil.get_terminal_size does, without importing shutil).

    Falls back to `fallback` when there's no attached terminal to query — which is the
    common case when Claude Code runs this as a statusLine subprocess, so --width lets
    that be overridden explicitly if Claude Code's actual render width is known.
    """
    try:
        columns = int(os.environ.get("COLUMNS", "0"))
    except ValueError:
        columns = 0
    if columns > 0:
        return columns
    try:
        columns = os.get_terminal_size(sys.__stdout__.fileno()).columns
    except (AttributeError, ValueError, OSError):
        return fallback
    return columns if columns > 0 else fallback


def read_input(path: str | None) -> dict[str, Any]:
    """Load the statusline JSON payload from a file, or from stdin if no path is given."""
    text = Path(path).read_text(encoding="utf-8") if path else sys.stdin.read()
    if not text.strip():
        raise SystemExit("No input JSON received (empty file or empty stdin).")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Input is not valid JSON: {exc}") from exc


def flatten(data: Any, prefix: str = "") -> dict[str, Any]:
    """Flatten a nested dict into {'a.b.c': value} pairs. Lists are kept as leaf values."""
    flat: dict[str, Any] = {}
    if isinstance(data, dict):
        for key, value in data.items():
            path = f"{prefix}.{key}" if prefix else key
            flat.update(flatten(value, path))
    else:
        flat[prefix] = data
    return flat


def get_field(data: dict[str, Any], dot_path: str) -> Any:
    """Look up a dot-path like 'cost.total_cost_usd' in a nested dict. Returns None if absent."""
    node: Any = data
    for part in dot_path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def project_dir_name(path: str) -> str:
    """Last path segment, e.g. 'my-project' from '/home/user/my-project' or 'C:\\work\\my-project'."""
    cleaned = path.rstrip("/\\")
    if not cleaned:
        return path
    return cleaned.replace("\\", "/").rsplit("/", 1)[-1]


def default_rate_file() -> Path:
    """
    The rate file to use when none is configured: your own USER_RATE_FILE if it exists, else the
    bundled one if it exists, else USER_RATE_FILE anyway (so error messages say where to create it).
    """
    if USER_RATE_FILE.exists():
        return USER_RATE_FILE
    if BUNDLED_RATE_FILE.exists():
        return BUNDLED_RATE_FILE
    return USER_RATE_FILE


def save_rate(rate_file: Path, currency: str, rate: float) -> Path:
    """
    Store `rate` for `currency`, keeping every other rate already in `rate_file`, and return the
    file written. The bundled file is never written to: its rates are copied into USER_RATE_FILE
    instead, which then takes precedence (see default_rate_file).
    """
    config = read_rate_config(rate_file) or {}
    target = USER_RATE_FILE if rate_file.resolve() == BUNDLED_RATE_FILE.resolve() else rate_file
    config["rates"] = {**config.get("rates", {}), currency.upper(): rate}
    config["updated_at"] = datetime.date.today().isoformat()
    config.pop("usd_to_idr", None)  # legacy key, superseded by "rates"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target


def read_rate_config(rate_file: Path) -> dict[str, Any] | None:
    """Load exchange_rate.json, transparently upgrading the legacy {"usd_to_idr": ...} schema."""
    if not rate_file.exists():
        return None
    try:
        config = json.loads(rate_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    if not isinstance(config, dict):
        return None

    rates = config.get("rates")
    if rates is None and "usd_to_idr" in config:
        rates = {"IDR": config["usd_to_idr"]}  # legacy single-currency schema
    config["rates"] = {str(code).upper(): value for code, value in (rates or {}).items()}
    return config


def load_rate(currency: str, rate_arg: float | None, rate_file: Path) -> tuple[float, str]:
    """
    Resolve the USD->`currency` rate to use, in priority order:
    1. --rate given on the command line
    2. the "rates" entry for `currency` in exchange_rate.json (or its legacy usd_to_idr key)
    3. a built-in fallback (IDR only)

    Returns (rate, source_description). Exits with a helpful message if no rate can be found.
    """
    currency = currency.upper()

    if rate_arg is not None:
        return rate_arg, "command line (--rate)"

    config = read_rate_config(rate_file)
    if config is not None:
        try:
            rate = float(config["rates"][currency])
            updated_at = config.get("updated_at", "unknown date")
            return rate, f"{rate_file.name} (manually set on {updated_at})"
        except (KeyError, TypeError, ValueError):
            pass

    if currency in FALLBACK_RATES:
        return FALLBACK_RATES[currency], "built-in fallback (no exchange_rate.json found)"

    raise SystemExit(
        f"No exchange rate found for {currency}. Add \"{currency}\": <rate> to the "
        f'"rates" object in {rate_file}, or pass --rate <value> for a one-off conversion.'
    )


def rate_staleness_warning(rate_file: Path) -> str | None:
    """Return a one-line warning if exchange_rate.json's updated_at is more than RATE_STALE_DAYS old."""
    config = read_rate_config(rate_file)
    if config is None:
        return None
    try:
        updated_at = datetime.date.fromisoformat(config["updated_at"])
    except (KeyError, TypeError, ValueError):
        return None

    age_days = (datetime.date.today() - updated_at).days
    if age_days > RATE_STALE_DAYS:
        return (
            f"({rate_file.name} is {age_days} days old, last updated {updated_at.isoformat()} "
            "- consider refreshing its rates)"
        )
    return None


def plural_suffix(count: int) -> str:
    return "" if count == 1 else "s"


def format_usd(amount: float) -> str:
    return f"${amount:,.4f}"


def format_idr(amount: float) -> str:
    # Indonesian convention: '.' as the thousands separator, no decimals for whole rupiah.
    return f"Rp {amount:,.0f}".replace(",", ".")


def format_currency(amount: float, currency_code: str) -> str:
    """Format `amount` in `currency_code`, using Indonesian-style grouping only for IDR."""
    currency_code = currency_code.upper()
    if currency_code == "IDR":
        return format_idr(amount)

    decimals = 0 if currency_code in ZERO_DECIMAL_CURRENCIES else 2
    formatted = f"{amount:,.{decimals}f}"
    symbol = CURRENCY_SYMBOLS.get(currency_code)
    return f"{symbol}{formatted}" if symbol else f"{currency_code} {formatted}"


def converted_suffix(amount_usd: float, currency: str | None, rate: float | None) -> str:
    """' (~CONVERTED)' if a currency/rate is given, else '' — shared by --stats and --dashboard."""
    if not currency:
        return ""
    return f" (~{format_currency(amount_usd * rate, currency)})"


def format_rate(rate: float, currency_code: str) -> str:
    """Format a USD->currency rate for display, e.g. '16,300' or '0.9200'."""
    decimals = 0 if rate >= 100 else 4
    return f"{rate:,.{decimals}f} {currency_code.upper()}/USD"


def format_duration(total_ms: float) -> str:
    """Format milliseconds as a compact human-readable duration, e.g. 12m34s or 1h02m."""
    total_seconds = int(total_ms // 1000)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours}h{minutes:02d}m"
    if minutes:
        return f"{minutes}m{seconds:02d}s"
    return f"{seconds}s"


def format_burn_rate(cost_usd: float, duration_ms: float) -> str:
    """Extrapolate cost/duration to a $/hr rate, e.g. '$9.87/hr' — how fast this session is spending."""
    hours = duration_ms / 3_600_000
    return f"${cost_usd / hours:,.2f}/hr"


# --- Usage history ------------------------------------------------------------------------------
#
# --track appends one JSON line per change to an append-only log (JSONL). Each line is a snapshot
# of one session: {"ts", "date", "session_id", "cost_usd", "model", "project"}, where cost_usd is
# Claude Code's running session total. Reports turn consecutive snapshots of a session into cost
# deltas and attribute each delta to the snapshot's own date/model/project, so a session that runs
# past midnight (or switches model) splits its cost correctly. Appending instead of
# read-modify-rewrite means concurrent Claude Code sessions can't overwrite each other's updates.

_SNAPSHOT_FIELDS = ("cost_usd", "model", "project")
_RUN_FIELDS = ("date", "model", "project")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def snapshot_from_payload(payload: dict[str, Any], now: datetime.datetime | None = None) -> dict[str, Any] | None:
    """The history snapshot for this payload, or None if it has no session_id to key on."""
    session_id = get_field(payload, "session_id")
    if not isinstance(session_id, str) or not session_id:
        return None
    now = now or datetime.datetime.now()
    cost = get_field(payload, "cost.total_cost_usd")
    project_dir = get_field(payload, "workspace.current_dir") or get_field(payload, "cwd")
    return {
        "ts": now.isoformat(timespec="seconds"),
        "date": now.date().isoformat(),
        "session_id": session_id,
        # None, not 0, when the payload has no cost yet: a 0 would look like a counter reset.
        "cost_usd": float(cost) if _is_number(cost) else None,
        "model": get_field(payload, "model.display_name"),
        "project": project_dir_name(project_dir) if isinstance(project_dir, str) and project_dir else None,
    }


def _parse_snapshot(line: bytes | str) -> dict[str, Any] | None:
    try:
        obj = json.loads(line)
    except ValueError:  # includes JSONDecodeError and UnicodeDecodeError
        return None
    return obj if isinstance(obj, dict) and isinstance(obj.get("session_id"), str) else None


def _legacy_snapshots(raw: bytes) -> list[dict[str, Any]] | None:
    """
    Snapshots from a pre-JSONL history file (one JSON object of {session_id: record}), or None if
    `raw` isn't one. Each legacy record becomes a single snapshot dated at its recorded day.
    """
    try:
        obj = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(obj, dict) or "session_id" in obj:
        return None
    snapshots = []
    for session_id, record in obj.items():
        if not isinstance(record, dict):
            continue
        date = record.get("date") if isinstance(record.get("date"), str) else None
        snapshots.append({
            "ts": f"{date}T00:00:00" if date else None,
            "date": date,
            "session_id": str(session_id),
            "cost_usd": float(record["cost_usd"]) if _is_number(record.get("cost_usd")) else None,
            "model": record.get("model"),
            "project": record.get("project"),
        })
    return snapshots


def _encode_snapshots(snapshots: Iterable[dict[str, Any]]) -> bytes:
    return "".join(json.dumps(s, separators=(",", ":")) + "\n" for s in snapshots).encode("utf-8")


def _replace_file(path: Path, content: bytes) -> None:
    """Write atomically (temp file + os.replace) so a reader never sees a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp_file.write_bytes(content)
        os.replace(tmp_file, path)
    except OSError:
        # e.g. Windows refusing to replace a file another render has open: don't leave the copy behind
        try:
            tmp_file.unlink()
        except OSError:
            pass
        raise


def read_history_events(history_file: Path) -> list[dict[str, Any]]:
    """
    Every snapshot in the history log, oldest first. Unparsable lines are skipped, and a legacy
    single-object history file is read transparently. A missing file just means no history yet.
    """
    try:
        raw = history_file.read_bytes()
    except OSError:
        return []
    legacy = _legacy_snapshots(raw)
    if legacy is not None:
        return legacy
    return [snapshot for line in raw.splitlines() if (snapshot := _parse_snapshot(line)) is not None]


def _scan_tail(history_file: Path, session_id: str) -> tuple[dict[str, Any] | None, bool, bool]:
    """
    Read only the end of the log. Returns (latest snapshot of `session_id` found there,
    whether the file ends mid-line, whether the tail holds any snapshot at all).
    """
    try:
        with history_file.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            if size == 0:
                return None, False, True
            handle.seek(max(0, size - HISTORY_TAIL_BYTES))
            tail = handle.read()
    except OSError:
        return None, False, True

    found_any = False
    for line in reversed(tail.splitlines()):
        snapshot = _parse_snapshot(line)
        if snapshot is None:
            continue
        found_any = True
        if snapshot["session_id"] == session_id:
            return snapshot, not tail.endswith(b"\n"), True
    return None, not tail.endswith(b"\n"), found_any


def _append_snapshot(history_file: Path, snapshot: dict[str, Any], needs_newline: bool) -> None:
    """Append one line with a single O_APPEND write, so concurrent writers add lines rather than clobber the file."""
    history_file.parent.mkdir(parents=True, exist_ok=True)
    data = (b"\n" if needs_newline else b"") + _encode_snapshots([snapshot])
    fd = os.open(history_file, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o644)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def record_session(history_file: Path, payload: dict[str, Any], now: datetime.datetime | None = None) -> bool:
    """
    Append this render's snapshot to the history log. Skipped (no disk write) when the payload has
    no session_id, or when the session's cost, model and project haven't changed since its last
    snapshot, which is the case for most statusline renders. Returns True if a line was written.
    """
    snapshot = snapshot_from_payload(payload, now)
    if snapshot is None:
        return False

    previous, needs_newline, is_log = _scan_tail(history_file, snapshot["session_id"])
    if not is_log:
        # No snapshot lines near the end: probably a legacy single-object file. Convert it once,
        # since appending a JSON line to it would corrupt it.
        legacy = _legacy_snapshots(history_file.read_bytes())
        if legacy is not None:
            _replace_file(history_file, _encode_snapshots(legacy))
            needs_newline = False
            matches = [s for s in legacy if s["session_id"] == snapshot["session_id"]]
            previous = matches[-1] if matches else None

    if previous is not None and all(previous.get(key) == snapshot[key] for key in _SNAPSHOT_FIELDS):
        return False
    _append_snapshot(history_file, snapshot, needs_newline)
    return True


def migrate_legacy_history(history_file: Path, legacy_file: Path = LEGACY_HISTORY_FILE) -> bool:
    """
    One-time move of history kept next to the script (pre-DATA_DIR) into `history_file`. The old
    file is left in place, untouched. Returns True if anything was migrated.
    """
    if history_file.exists() or not legacy_file.is_file():
        return False
    try:
        snapshots = _legacy_snapshots(legacy_file.read_bytes())
    except OSError:
        return False
    if not snapshots:
        return False
    _replace_file(history_file, _encode_snapshots(snapshots))
    return True


def compact_snapshots(snapshots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Drop snapshots that reports don't need, keeping every report total identical. A snapshot can go
    when it raised its session's running total, and the session's next snapshot is in the same
    (date, model, project) run and didn't go down: the next one's delta then covers both and leaves
    the running total where it was. A session's first and last snapshots are always kept (for
    --session's "first seen"), as is any snapshot that was a reset, a stale write or had no cost.
    """
    by_session: dict[str, list[int]] = {}
    for index, snapshot in enumerate(snapshots):
        by_session.setdefault(snapshot["session_id"], []).append(index)

    keep: set[int] = set()
    for indexes in by_session.values():
        keep.add(indexes[0])
        keep.add(indexes[-1])
        running_total: float | None = None
        for current, following in zip(indexes, indexes[1:]):
            a, b = snapshots[current], snapshots[following]
            cost_a, cost_b = a.get("cost_usd"), b.get("cost_usd")
            droppable = (
                all(a.get(field) == b.get(field) for field in _RUN_FIELDS)
                and _is_number(cost_a) and _is_number(cost_b) and cost_b >= cost_a
                and (running_total is None or cost_a >= running_total)
            )
            if not droppable:
                keep.add(current)
            if _is_number(cost_a):
                _delta, running_total = _cost_step(running_total, cost_a)
    return [snapshots[index] for index in sorted(keep)]


def compact_history_file(history_file: Path, threshold: int = HISTORY_COMPACT_BYTES) -> bool:
    """
    Rewrite the history log without redundant snapshots once it grows past `threshold` bytes.
    Lines appended by a render while this runs are carried over verbatim. Returns True if rewritten;
    an OS error (e.g. Windows refusing to replace a file another process has open) just skips it.
    """
    try:
        if not history_file.is_file() or history_file.stat().st_size < threshold:
            return False
        raw = history_file.read_bytes()
        if _legacy_snapshots(raw) is not None:
            return False  # old single-object format: it has no snapshot lines, so this would erase it
        complete = raw[: raw.rfind(b"\n") + 1]  # only whole lines; a partial one is still being written
        snapshots = [s for line in complete.splitlines() if (s := _parse_snapshot(line)) is not None]
        if not snapshots:
            return False  # nothing recognizable: never replace a file's content with nothing
        compacted = _encode_snapshots(compact_snapshots(snapshots))
        with history_file.open("rb") as handle:
            handle.seek(len(complete))
            appended_meanwhile = handle.read()
        _replace_file(history_file, compacted + appended_meanwhile)
    except OSError:
        return False
    return True


def load_history(history_file: Path) -> list[dict[str, Any]]:
    """Snapshots for a report: compacts the log first if it has grown large."""
    compact_history_file(history_file)
    return read_history_events(history_file)


def _cost_step(previous: float | None, cost: float) -> tuple[float, float]:
    """
    (delta to attribute, running total to compare the next snapshot with) for a session whose
    running total was `previous` and is now reported as `cost`.

    A rise counts the difference. A fall to half or less means the counter restarted (e.g. a
    resumed session), so the new value counts in full. A smaller fall is a stale snapshot written
    out of order by an overlapping render: it adds nothing and the higher total stands.
    """
    if previous is None:
        return cost, cost
    if cost >= previous:
        return cost - previous, cost
    if cost <= previous / 2:
        return cost, cost
    return 0.0, previous


def history_slices(snapshots: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Turn snapshots into cost per (session, date, model, project): each snapshot contributes the
    increase in its session's running cost since the previous snapshot (see _cost_step for how a
    falling cost is handled). A snapshot with no cost still marks the session as active on that
    day/model/project.
    """
    last_cost: dict[str, float] = {}
    totals: dict[tuple[Any, ...], float] = {}
    for snapshot in snapshots:
        session_id = snapshot.get("session_id")
        if not isinstance(session_id, str):
            continue
        cost = snapshot.get("cost_usd")
        delta = 0.0
        if _is_number(cost):
            delta, last_cost[session_id] = _cost_step(last_cost.get(session_id), cost)
        key = (session_id, snapshot.get("date"), snapshot.get("model"), snapshot.get("project"))
        totals[key] = totals.get(key, 0.0) + delta
    return [
        {"session_id": session_id, "date": date, "model": model, "project": project, "cost_usd": cost}
        for (session_id, date, model, project), cost in totals.items()
    ]


def _as_slices(history: Any) -> list[dict[str, Any]]:
    """Accept history_slices output, or the legacy {session_id: record} mapping, as a list of slices."""
    if isinstance(history, dict):
        return [{"session_id": sid, **record} for sid, record in history.items() if isinstance(record, dict)]
    return list(history)


def count_sessions(history: Any) -> int:
    """Distinct sessions in `history` (a session can span several days/models/projects)."""
    slices = _as_slices(history)
    return len({s.get("session_id") or f"#{index}" for index, s in enumerate(slices)})


GROUP_BY_LABELS = {"date": "day", "project": "project", "model": "model"}


def group_costs(history: Any, key: str) -> dict[str, tuple[float, int]]:
    """
    Sum cost_usd and count distinct sessions per `key` field ('date', 'project', or 'model');
    missing values bucket as 'unknown'. `history` is history_slices output (or the legacy
    {session_id: record} mapping). Shared by build_stats_report and build_dashboard_html.

    Returns {label: (total_cost, session_count)}.
    """
    costs: dict[str, float] = {}
    sessions: dict[str, set[str]] = {}
    for index, record in enumerate(_as_slices(history)):
        group = record.get(key) or "unknown"
        costs[group] = costs.get(group, 0.0) + (record.get("cost_usd") or 0.0)
        sessions.setdefault(group, set()).add(record.get("session_id") or f"#{index}")
    return {group: (costs[group], len(sessions[group])) for group in costs}


def build_stats_report(
    history: Any, group_by: str = "date", currency: str | None = None, rate: float | None = None
) -> str:
    """
    Render a cost/session-count breakdown plus a grand total, from --track's recorded sessions.

    `history` is history_slices output (or the legacy {session_id: record} mapping).
    `group_by` is "date" (the default — a per-day breakdown), "project", or "model" — whichever
    field of the tracked session record to attribute cost to (same values shown in the summary line).
    Pass `currency`/`rate` (e.g. from --currency/--idr) to also show a converted estimate.
    """
    if group_by not in GROUP_BY_LABELS:
        raise ValueError(f"group_by must be one of {list(GROUP_BY_LABELS)}, got {group_by!r}")
    history = _as_slices(history)
    if not history:
        return "No tracked sessions yet. Run with --track to start recording."

    groups = group_costs(history, group_by)
    key_width = max(len(key) for key in groups)
    lines = []
    grand_total = 0.0
    # A session can appear in several groups (e.g. it ran past midnight), so count it once here.
    grand_sessions = count_sessions(history)
    for key in sorted(groups):
        subtotal, count = groups[key]
        grand_total += subtotal
        converted = converted_suffix(subtotal, currency, rate)
        lines.append(f"  {key.ljust(key_width)}    {format_usd(subtotal)}{converted}   ({count} session{plural_suffix(count)})")

    avg = grand_total / grand_sessions if grand_sessions else 0.0
    grand_converted = converted_suffix(grand_total, currency, rate)
    header = f"Usage history by {GROUP_BY_LABELS[group_by]} ({grand_sessions} session{plural_suffix(grand_sessions)} tracked)"
    footer = (
        f"  {'-' * (key_width + 30)}\n"
        f"  {'Total'.ljust(key_width)}    {format_usd(grand_total)}{grand_converted}   "
        f"({grand_sessions} session{plural_suffix(grand_sessions)}, avg {format_usd(avg)}/session)"
    )
    return "\n".join([header, *lines, footer])


RECENT_SESSIONS_SHOWN = 10


def _snapshot_time(snapshot: dict[str, Any]) -> str:
    return snapshot.get("ts") or snapshot.get("date") or "unknown"


def _distinct(values: Iterable[Any]) -> list[str]:
    """Non-empty values in first-seen order, without repeats."""
    return list(dict.fromkeys(str(v) for v in values if v))


def build_session_report(
    snapshots: list[dict[str, Any]], query: str, currency: str | None = None, rate: float | None = None
) -> str:
    """
    With an empty `query`: the most recently active sessions. Otherwise the details of the session
    whose id is `query` or starts with it: first/last seen, total cost, and cost by day and model.
    """
    by_session: dict[str, list[dict[str, Any]]] = {}
    for snapshot in snapshots:
        by_session.setdefault(snapshot["session_id"], []).append(snapshot)
    if not by_session:
        return "No tracked sessions yet. Run with --track to start recording."

    totals = {sid: sum(s["cost_usd"] for s in history_slices(items)) for sid, items in by_session.items()}

    if not query:
        recent = sorted(by_session, key=lambda sid: _snapshot_time(by_session[sid][-1]), reverse=True)
        shown = recent[:RECENT_SESSIONS_SHOWN]
        lines = [f"Most recent sessions ({len(shown)} of {len(recent)}). Pass --session ID (or a unique prefix) for details:"]
        for sid in shown:
            last = by_session[sid][-1]
            model = last.get("model") or "unknown model"
            project = f" ({last['project']})" if last.get("project") else ""
            cost = format_usd(totals[sid]) + converted_suffix(totals[sid], currency, rate)
            lines.append(f"  {sid[:12]:<12}  {_snapshot_time(last):<19}  {cost}  {model}{project}")
        return "\n".join(lines)

    matches = [query] if query in by_session else [sid for sid in by_session if sid.startswith(query)]
    if not matches:
        return f"No tracked session matches {query!r}. Run --session with no ID to list recent ones."
    if len(matches) > 1:
        listed = "\n".join(f"  {sid}" for sid in matches[:RECENT_SESSIONS_SHOWN])
        return f"{query!r} matches {len(matches)} sessions; use a longer prefix:\n{listed}"

    sid = matches[0]
    items = by_session[sid]
    slices = history_slices(items)
    lines = [
        f"Session {sid}",
        f"  First seen   {_snapshot_time(items[0])}",
        f"  Last seen    {_snapshot_time(items[-1])}",
        f"  Snapshots    {len(items)}",
        f"  Total cost   {format_usd(totals[sid])}{converted_suffix(totals[sid], currency, rate)}",
        f"  Models       {', '.join(_distinct(s.get('model') for s in items)) or 'unknown'}",
        f"  Projects     {', '.join(_distinct(s.get('project') for s in items)) or 'unknown'}",
    ]
    for key, title in (("date", "By day"), ("model", "By model")):
        groups = group_costs(slices, key)
        if len(groups) > 1:
            lines.append(f"  {title}:")
            width = max(len(label) for label in groups)
            for label in sorted(groups):
                cost = groups[label][0]
                lines.append(f"    {label.ljust(width)}  {format_usd(cost)}{converted_suffix(cost, currency, rate)}")
    return "\n".join(lines)


DASHBOARD_CSS = """
:root { color-scheme: light dark; }
body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    margin: 2rem auto; max-width: 800px; padding: 0 1rem;
    background: #ffffff; color: #1a1a1a;
}
h1 { font-size: 1.5rem; margin-bottom: 0.25rem; }
.subtitle { opacity: 0.7; margin-top: 0; margin-bottom: 2rem; }
.cards { display: flex; gap: 1rem; flex-wrap: wrap; margin-bottom: 2.5rem; }
.card {
    background: #f2f2f5; border-radius: 10px; padding: 0.9rem 1.4rem; min-width: 140px;
}
.card .label { font-size: 0.8rem; opacity: 0.7; }
.card .value { font-size: 1.6rem; font-weight: 600; }
.card .sub { font-size: 0.75rem; opacity: 0.6; margin-top: 0.2rem; }
section { margin-bottom: 2.5rem; }
h2 { font-size: 1.05rem; margin-bottom: 0.75rem; }
.bar-row {
    display: flex; align-items: center; gap: 0.75rem; margin: 0.4rem 0;
    border-radius: 6px; padding: 0.15rem 0.3rem;
}
.bar-row-highlight { background: rgba(99, 99, 241, 0.12); }
@media (prefers-color-scheme: dark) {
    .bar-row-highlight { background: rgba(129, 140, 248, 0.2); }
}
.bar-label {
    width: 140px; flex-shrink: 0; font-size: 0.85rem; text-align: right;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.bar-track { flex: 1; background: #ececef; border-radius: 4px; height: 18px; overflow: hidden; }
.bar-fill { background: #6366f1; height: 100%; border-radius: 4px; }
.bar-value { width: 250px; flex-shrink: 0; font-size: 0.85rem; opacity: 0.85; }
.highlight-badge {
    font-size: 0.7rem; font-weight: 600; background: #6366f1; color: #fff;
    padding: 0.05rem 0.4rem; border-radius: 3px; margin-left: 0.5rem;
}
.empty { opacity: 0.6; font-style: italic; }
.generated { opacity: 0.5; font-size: 0.8rem; margin-top: 2rem; }
/* Last, so these override the light-mode rules above (same specificity, later wins). */
@media (prefers-color-scheme: dark) {
    body { background: #111318; color: #e8e8e8; }
    .card { background: #1c1f26; }
    .bar-track { background: #2a2e37; }
}
""".strip()


def _dashboard_bar_rows(
    groups: dict[str, tuple[float, int]],
    sort_by_value: bool,
    highlights: dict[str, list[str]] | None = None,
    currency: str | None = None,
    rate: float | None = None,
) -> str:
    """
    Render one HTML bar-chart row per (label, (cost, count)) — the session count sits next to
    the dollar amount so a tall bar's meaning is clear (one expensive session vs. many cheap ones).
    sort_by_value=False sorts alphabetically (for dates); True sorts by cost, highest first.

    `highlights` maps a label to the badge text(s) to show on that row (e.g. {"2026-07-07":
    ["Today", "Priciest"]} if the same day is both) — a label with no entry gets no badge.
    `currency`/`rate`, if given, add a converted estimate next to each dollar amount.
    """
    import html

    if not groups:
        return '<p class="empty">No data yet.</p>'

    highlights = highlights or {}
    max_cost = max(cost for cost, _ in groups.values()) or 1.0
    items = sorted(groups.items(), key=lambda kv: kv[1][0], reverse=True) if sort_by_value else sorted(groups.items())

    rows = []
    for label, (cost, count) in items:
        pct = (cost / max_cost) * 100
        safe_label = html.escape(str(label))
        badges = highlights.get(label, [])
        row_class = "bar-row bar-row-highlight" if badges else "bar-row"
        badge_html = "".join(f'<span class="highlight-badge">{html.escape(b)}</span>' for b in badges)
        converted = html.escape(converted_suffix(cost, currency, rate))
        rows.append(
            f'<div class="{row_class}">'
            f'<div class="bar-label" title="{safe_label}">{safe_label}</div>'
            f'<div class="bar-track"><div class="bar-fill" style="width:{pct:.1f}%"></div></div>'
            f'<div class="bar-value">{html.escape(format_usd(cost))}{converted} &middot; '
            f'{count} session{plural_suffix(count)}{badge_html}</div>'
            "</div>"
        )
    return "\n".join(rows)


def _extreme_day_label(
    by_date: dict[str, tuple[float, int]], pick_max: bool, currency: str | None = None, rate: float | None = None
) -> str | None:
    """'DATE ($X.XXXX)' for the highest- or lowest-cost day in by_date, or None if there's no data."""
    import html

    if not by_date:
        return None
    selector = max if pick_max else min
    date, (cost, _count) = selector(by_date.items(), key=lambda kv: kv[1][0])
    converted = html.escape(converted_suffix(cost, currency, rate))
    return f"{html.escape(date)} ({html.escape(format_usd(cost))}{converted})"


def build_dashboard_html(
    history: Any,
    generated_at: datetime.datetime | None = None,
    currency: str | None = None,
    rate: float | None = None,
) -> str:
    """
    Render a self-contained HTML usage dashboard (summary cards + per-day/project/model bar charts).

    `history` is history_slices output (or the legacy {session_id: record} mapping).
    `generated_at` defaults to now; it's a parameter mainly so tests can pin a fixed timestamp.
    `currency`/`rate` (e.g. from --currency/--idr) add a converted estimate next to every amount.
    """
    import html

    history = _as_slices(history)
    generated_at = generated_at or datetime.datetime.now()
    session_count = count_sessions(history)
    total_cost = sum(record.get("cost_usd") or 0.0 for record in history)
    avg_cost = total_cost / session_count if session_count else 0.0
    dates = sorted(record["date"] for record in history if record.get("date"))
    date_range = f"{dates[0]} to {dates[-1]}" if dates else "no sessions yet"
    total_converted = html.escape(converted_suffix(total_cost, currency, rate))
    avg_converted = html.escape(converted_suffix(avg_cost, currency, rate))

    by_date = group_costs(history, "date")
    today = datetime.date.today().isoformat()
    priciest_day = _extreme_day_label(by_date, pick_max=True, currency=currency, rate=rate)
    cheapest_day = _extreme_day_label(by_date, pick_max=False, currency=currency, rate=rate)
    extreme_day_cards = ""
    if priciest_day is not None and cheapest_day is not None:
        extreme_day_cards = f"""
  <div class="card"><div class="label">Priciest day</div><div class="value">{priciest_day}</div></div>
  <div class="card"><div class="label">Cheapest day</div><div class="value">{cheapest_day}</div></div>"""

    highlights: dict[str, list[str]] = {}
    if today in by_date:
        highlights.setdefault(today, []).append("Today")
    if by_date:
        priciest_date = max(by_date.items(), key=lambda kv: kv[1][0])[0]
        highlights.setdefault(priciest_date, []).append("Priciest")

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>statusline-toolkit usage dashboard</title>
<style>
{DASHBOARD_CSS}
</style>
</head>
<body>
<h1>Usage dashboard</h1>
<p class="subtitle">{session_count} session{plural_suffix(session_count)} tracked &middot; {html.escape(date_range)}</p>
<div class="cards">
  <div class="card"><div class="label">Total spent</div><div class="value">{html.escape(format_usd(total_cost))}{total_converted}</div></div>
  <div class="card"><div class="label">Sessions</div><div class="value">{session_count}</div></div>
  <div class="card"><div class="label">Avg / session</div><div class="value">{html.escape(format_usd(avg_cost))}{avg_converted}</div></div>{extreme_day_cards}
</div>
<section>
  <h2>Cost by day</h2>
  {_dashboard_bar_rows(by_date, sort_by_value=False, highlights=highlights, currency=currency, rate=rate)}
</section>
<section>
  <h2>Cost by project</h2>
  {_dashboard_bar_rows(group_costs(history, "project"), sort_by_value=True, currency=currency, rate=rate)}
</section>
<section>
  <h2>Cost by model</h2>
  {_dashboard_bar_rows(group_costs(history, "model"), sort_by_value=True, currency=currency, rate=rate)}
</section>
<p class="generated">Generated {html.escape(generated_at.strftime("%Y-%m-%d %H:%M"))}</p>
</body>
</html>
"""


def build_bar(percentage: float, width: int = 10, use_color: bool = True, style: str = DEFAULT_BAR_STYLE) -> str:
    """
    A `width`-cell progress bar in one of BAR_STYLES (unknown names fall back to the default).
    Styles with partial cells fill the last cell fractionally, e.g. "blocks" in 1/8 steps.
    """
    left, right, full, partials, empty = BAR_STYLES.get(style, BAR_STYLES[DEFAULT_BAR_STYLE])
    percentage = max(0, min(100, percentage))
    steps = len(partials) + 1
    filled, remainder = divmod(round(percentage * width * steps / 100), steps)
    cells = full * filled + (partials[remainder - 1] if remainder else "")
    bar = left + cells + empty * (width - len(cells)) + right
    return colorize(bar, percentage, use_color)


def detect_os_label() -> str:
    """Human-readable OS name, used only for the setup confirmation message."""
    import platform

    return {"Windows": "Windows", "Darwin": "macOS", "Linux": "Linux"}.get(platform.system(), platform.system())


def default_settings_path() -> Path:
    """~/.claude/settings.json, resolved per-OS via Path.home()."""
    return Path.home() / ".claude" / "settings.json"


def read_defaults_config(config_file: Path) -> dict[str, Any]:
    """
    Load personal CLI defaults from `config_file` (see DEFAULT_CONFIG_FILE).

    Missing/malformed files, or files that aren't a JSON object, just mean no personal
    defaults — every setting here is optional and CLI flags always take priority.
    """
    if not config_file.exists():
        return {}
    try:
        config = json.loads(config_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return {key: config[key] for key in CONFIG_KEYS if key in config} if isinstance(config, dict) else {}


def merged_flag(cli_value: bool, config: dict[str, Any], key: str) -> bool:
    """CLI flag OR'd with its personal-defaults value — there's no --no-X to force one back off."""
    return cli_value or bool(config.get(key))


def merged_path(cli_value: str | None, config: dict[str, Any], key: str, default: Path) -> Path:
    """CLI value if given, else the personal-defaults value (if it's a string), else `default`."""
    if cli_value:
        return Path(cli_value)
    config_value = config.get(key)
    return Path(config_value) if isinstance(config_value, str) else Path(default)


def merged_colors(config: dict[str, Any]) -> dict[str, str]:
    """
    DEFAULT_SEGMENT_COLORS, with any valid overrides from the personal defaults file's "colors"
    object layered on top. An override is ignored (keeping the default) if its key isn't a
    known segment or its value isn't a resolvable color name/hex — a typo should never mean
    "render this segment with no color at all."
    """
    colors = dict(DEFAULT_SEGMENT_COLORS)
    overrides = config.get("colors")
    if isinstance(overrides, dict):
        for key, value in overrides.items():
            if key in colors and isinstance(value, str) and resolve_color(value) is not None:
                colors[key] = value
    return colors


def _is_installed_package_dir(directory: Path) -> bool:
    """True if `directory` is a site-packages directory of this interpreter (i.e. a pip/pipx install)."""
    import site
    import sysconfig

    candidates = {sysconfig.get_paths().get("purelib"), sysconfig.get_paths().get("platlib")}
    try:
        candidates.update(site.getsitepackages())
    except AttributeError:  # some virtualenv builds lack it
        pass
    try:
        candidates.add(site.getusersitepackages())
    except AttributeError:
        pass
    try:
        resolved = directory.resolve()
        return any(Path(c).resolve() == resolved for c in candidates if c)
    except OSError:
        return False


# Characters that would need escaping inside the double-quoted `python -c "..."` launcher.
_UNSAFE_LAUNCHER_CHARS = frozenset("'\"$`\\!")


def build_statusline_command(
    script_path: Path,
    currency: str | None = None,
    track: bool = False,
    bar_style: str | None = None,
    hyperlinks: bool = False,
) -> str:
    """
    Build the settings.json "command" string that runs this script as a statusLine.

    Uses sys.executable (the interpreter currently running this script) rather than
    a bare "python"/"python3", so it works regardless of which one is on PATH. Forward
    slashes are used for paths because Claude Code on Windows runs statusLine
    commands through Git Bash by default, which treats unescaped backslashes in paths
    as escape characters; forward slashes work correctly on Windows, macOS, and Linux.

    The script is launched as an imported module rather than as `python script.py`: Python
    never caches the bytecode of a script it runs directly, so that would recompile this whole
    file on every statusline render. It's a `-c` one-liner rather than `-m`, because both `-m`
    and `-c` put the current directory (the user's project, when Claude Code runs this) first on
    sys.path, where a project file like json.py would shadow the standard library. The one-liner
    removes that entry; a checkout also puts its own directory first, as running the script did.
    Only a checkout path containing quote or shell characters falls back to running the file
    directly, shell-quoted.

    `currency` None keeps the historical "--idr" default; "USD" means no conversion at all.
    """
    import shlex

    script = script_path.resolve()
    module = script.stem
    module_dir = script.parent.as_posix()
    drop_cwd = "[p for p in sys.path if p]"

    if module.isidentifier() and _is_installed_package_dir(script.parent):
        launcher = f"-c \"import sys; sys.path[:] = {drop_cwd}; import {module}; {module}.main()\""
    elif module.isidentifier() and not (_UNSAFE_LAUNCHER_CHARS & set(module_dir)) and "\n" not in module_dir:
        launcher = (
            f"-c \"import sys; sys.path[:] = ['{module_dir}'] + {drop_cwd}; import {module}; {module}.main()\""
        )
    else:
        launcher = shlex.quote(script.as_posix())

    flags = []
    if currency is None:
        flags.append("--idr")
    elif currency.upper() != "USD":
        flags.append(f"--currency {currency.upper()}")
    if track:
        flags.append("--track")
    if bar_style:
        flags.append(f"--bar-style {bar_style}")
    if hyperlinks:
        flags.append("--hyperlinks")
    python_path = Path(sys.executable).as_posix()
    if _UNSAFE_LAUNCHER_CHARS & set(python_path):
        python_command = shlex.quote(python_path)
    else:
        python_command = f'"{python_path}"'
    return " ".join([python_command, launcher, *flags])


# How each launcher form, old and new, names the toolkit: the script file, the module, or the
# console script pip installs. A wrapper of your own (e.g. ~/.claude/statusline-toolkit/x.sh) isn't.
_TOOLKIT_COMMAND_RE = re.compile(
    r"statusline_toolkit\.py\b|import statusline_toolkit\b|-m\s+statusline_toolkit\b"
    r"|(?:^|[\s/\\\"'])statusline-toolkit(?:\.exe)?(?:[\s\"']|$)"
)
# Flags --setup writes itself. A toolkit command with any other flag was edited by hand.
_SETUP_FLAGS = frozenset({"--idr", "--currency", "--track", "--bar-style", "--hyperlinks"})


def is_toolkit_command(command: Any) -> bool:
    """True if a statusLine command string runs this toolkit (any launcher form, old or new)."""
    return isinstance(command, str) and _TOOLKIT_COMMAND_RE.search(command) is not None


def _is_setup_generated(command: Any) -> bool:
    """True if `command` runs this toolkit with only flags --setup writes, so replacing it loses nothing."""
    import shlex

    if not is_toolkit_command(command):
        return False
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    return all(token in _SETUP_FLAGS for token in tokens if token.startswith("--"))


def install_statusline(
    settings_path: Path,
    assume_yes: bool,
    currency: str | None = None,
    track: bool = False,
    bar_style: str | None = None,
    hyperlinks: bool = False,
) -> None:
    """
    One-time setup: write this script into settings.json's statusLine config. An existing
    statusLine that --setup itself wrote is updated without asking (e.g. to move it to the
    faster launcher); anything else, including a toolkit command with hand-added flags, needs
    confirmation, or `assume_yes`.
    """
    os_label = detect_os_label()
    command = build_statusline_command(Path(__file__), currency, track, bar_style, hyperlinks)

    settings_path.parent.mkdir(parents=True, exist_ok=True)

    if settings_path.exists():
        try:
            settings = json.loads(settings_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SystemExit(
                f"{settings_path} exists but is not valid JSON ({exc}). "
                "Fix or remove it by hand before running --setup."
            ) from exc
    else:
        settings = {}

    existing = settings.get("statusLine")
    existing_command = existing.get("command") if isinstance(existing, dict) else None
    if existing is not None and existing_command == command:
        print(f"Detected OS: {os_label}")
        print(f"{settings_path} already points statusLine at statusline-toolkit. Nothing to do.")
        return

    if existing is not None and not assume_yes and not _is_setup_generated(existing_command):
        print(f"{settings_path} already has a statusLine configured:")
        print(json.dumps(existing, indent=2))
        answer = input("Overwrite it with statusline-toolkit? [y/N] ").strip().lower()
        if answer != "y":
            print("Setup cancelled. No changes made.")
            return

    if settings_path.exists():
        import shutil

        backup_path = settings_path.parent / (settings_path.name + ".bak")
        shutil.copy2(settings_path, backup_path)
        print(f"Backed up existing settings to {backup_path}")

    settings["statusLine"] = {"type": "command", "command": command}
    settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")

    print(f"Detected OS: {os_label}")
    print(f"Updated {settings_path} with:")
    print(json.dumps({"statusLine": settings["statusLine"]}, indent=2))
    print("Restart Claude Code (or start a new session) to see it take effect.")


def print_all(data: dict[str, Any]) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def print_list(data: dict[str, Any]) -> None:
    for path in sorted(flatten(data)):
        print(path)


def print_fields(
    data: dict[str, Any], fields: list[str], currency: str | None, rate: float | None, rate_source: str | None
) -> None:
    for path in fields:
        value = get_field(data, path)
        print(f"{path}: {value!r}")
        if currency and path == "cost.total_cost_usd" and isinstance(value, (int, float)):
            print(f"  -> {format_currency(value * rate, currency)}  (rate: {format_rate(rate, currency)}, source: {rate_source})")


# Optional segments, dropped in this order (first = least essential) when the
# assembled line would otherwise overflow the terminal width. The model name,
# context-usage bar/%, and raw USD cost are the core and are never dropped.
# Plugin segments are always considered even less essential than any of these
# (see plugin_drop_order) — they drop before any built-in segment does.
ADAPTIVE_DROP_ORDER: tuple[str, ...] = ("rate_limits", "burn_rate", "duration", "lines", "project", "currency")

# Keys _assemble_summary_line renders explicitly, in order. Any other key present in
# `parts` (i.e. a plugin segment) renders after these, in whatever order it appears.
_CORE_SEGMENT_KEYS = frozenset({"model", "project", "bar", "cost", "currency", "lines", "duration", "burn_rate", "rate_limits"})


def discover_plugins(plugins_dir: Path, errors: list[tuple[str, str]] | None = None) -> list[tuple[str, int, Any]]:
    """
    Load every top-level *.py file in `plugins_dir` as a statusline plugin.

    Each plugin must define `segment(data: dict, use_color: bool) -> str | None` and may set
    a module-level `PRIORITY: int` (default 0 — see plugin_drop_order for what it controls).
    Files starting with "_" are skipped (e.g. a "_shared.py" helper other plugins import).

    A plugin that fails to import, or doesn't define a callable `segment`, is silently
    skipped: a broken plugin file must never crash the statusline. Returns a list of
    (name, priority, segment_fn), where `name` is the filename without ".py". Pass an `errors`
    list to collect (name, reason) for each skipped plugin, as --doctor does.
    """
    if not plugins_dir.is_dir():
        return []
    import importlib.util

    def skip(name: str, reason: str) -> None:
        if errors is not None:
            errors.append((name, reason))

    plugins: list[tuple[str, int, Any]] = []
    for path in sorted(plugins_dir.glob("*.py")):
        if path.stem.startswith("_"):
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"statusline_plugin_{path.stem}", path)
            if spec is None or spec.loader is None:
                skip(path.stem, "could not be loaded as a Python module")
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except Exception as exc:
            skip(path.stem, f"failed to import: {type(exc).__name__}: {exc}")
            continue

        segment_fn = getattr(module, "segment", None)
        if not callable(segment_fn):
            skip(path.stem, "defines no callable segment(data, use_color)")
            continue
        priority = getattr(module, "PRIORITY", PLUGIN_DEFAULT_PRIORITY)
        if not isinstance(priority, int):
            priority = PLUGIN_DEFAULT_PRIORITY
        plugins.append((path.stem, priority, segment_fn))
    return plugins


def run_plugin_segments(plugins: list[tuple[str, int, Any]], data: dict[str, Any], use_color: bool) -> dict[str, str]:
    """
    Call each plugin's segment(data, use_color) and collect the non-empty string results,
    keyed "plugin:<name>" (namespaced so a plugin can never collide with a built-in segment).

    A plugin that raises, or returns anything other than a non-empty string, is silently
    skipped for this render — same "never crash the statusline" rule as discover_plugins.
    """
    parts: dict[str, str] = {}
    for name, _priority, segment_fn in plugins:
        try:
            result = segment_fn(data, use_color)
        except Exception:
            continue
        if isinstance(result, str) and result:
            parts[f"plugin:{name}"] = result
    return parts


def plugin_drop_order(plugins: list[tuple[str, int, Any]], plugin_parts: dict[str, str]) -> tuple[str, ...]:
    """Plugin segment keys ("plugin:<name>"), lowest declared PRIORITY first — dropped before any built-in segment."""
    ordered = sorted(plugins, key=lambda p: p[1])
    return tuple(f"plugin:{name}" for name, _priority, _fn in ordered if f"plugin:{name}" in plugin_parts)


# Segments that have a shorter form, shortened in this order before any segment is dropped (see
# fit_summary_line): a shortened label loses less than a missing one.
COMPACT_ORDER: tuple[str, ...] = ("model", "project", "rate_limits", "cost")
PROJECT_COMPACT_LENGTH = 12


def _compact_model_name(model: str) -> str:
    """'Claude Sonnet 5' -> 'Sonnet 5'; names without the prefix stay as they are."""
    return re.sub(r"^claude[\s-]+", "", model, flags=re.IGNORECASE) or model


def _compact_project_name(name: str) -> str:
    """Truncate to PROJECT_COMPACT_LENGTH characters, marking the cut with an ellipsis."""
    if len(name) <= PROJECT_COMPACT_LENGTH:
        return name
    return name[: PROJECT_COMPACT_LENGTH - 1] + "…"


def summary_links(data: dict[str, Any], dashboard_file: Path | None = None) -> dict[str, str]:
    """
    OSC 8 link targets for --hyperlinks: the project segment opens the project folder, and the
    cost segment opens the usage dashboard if one has been generated.
    """
    links: dict[str, str] = {}
    project_dir = get_field(data, "workspace.current_dir") or get_field(data, "cwd")
    if isinstance(project_dir, str) and project_dir:
        uri = path_uri(project_dir)
        if uri:
            links["project"] = uri
    if dashboard_file is not None and dashboard_file.is_file():
        uri = path_uri(str(dashboard_file.absolute()))
        if uri:
            links["cost"] = uri
    return links


def _build_summary_parts(
    data: dict[str, Any],
    currency: str | None,
    rate: float | None,
    use_color: bool,
    segment_colors: dict[str, str] = DEFAULT_SEGMENT_COLORS,
    bar_style: str = DEFAULT_BAR_STYLE,
    compact: bool = False,
    links: dict[str, str] | None = None,
) -> dict[str, str]:
    """
    Build each summary-line segment (already colored/formatted), keyed by name for _assemble_summary_line.
    `compact=True` renders the shorter forms of the COMPACT_ORDER segments; `links` maps a segment
    key to a URL to wrap it in (see summary_links).
    """
    model = get_field(data, "model.display_name") or "unknown model"
    if compact and isinstance(model, str):
        model = _compact_model_name(model)
    used_pct = get_field(data, "context_window.used_percentage")
    cost = get_field(data, "cost.total_cost_usd")
    project_dir = get_field(data, "workspace.current_dir") or get_field(data, "cwd")
    five_hour = get_field(data, "rate_limits.five_hour.used_percentage")
    seven_day = get_field(data, "rate_limits.seven_day.used_percentage")
    lines_added = get_field(data, "cost.total_lines_added")
    lines_removed = get_field(data, "cost.total_lines_removed")
    duration_ms = get_field(data, "cost.total_duration_ms")

    parts: dict[str, str] = {"model": colorize_named(f"[{model}]", segment_colors["model"], use_color)}

    if isinstance(project_dir, str) and project_dir:
        project_name = project_dir_name(project_dir)
        if compact:
            project_name = _compact_project_name(project_name)
        parts["project"] = colorize_named(f"({project_name})", segment_colors["project"], use_color)

    if isinstance(used_pct, (int, float)):
        bar = build_bar(used_pct, use_color=use_color, style=bar_style)
        parts["bar"] = f"{bar} {colorize(f'{used_pct:.0f}%', used_pct, use_color)}"

    if isinstance(cost, (int, float)):
        cost_text = f"${cost:,.2f}" if compact else format_usd(cost)
        parts["cost"] = colorize_named(cost_text, segment_colors["cost"], use_color)
        if currency:
            converted_text = f"(~{format_currency(cost * rate, currency)})"
            parts["currency"] = colorize_named(converted_text, segment_colors["cost"], use_color)

    if isinstance(lines_added, (int, float)) or isinstance(lines_removed, (int, float)):
        added = int(lines_added) if isinstance(lines_added, (int, float)) else 0
        removed = int(lines_removed) if isinstance(lines_removed, (int, float)) else 0
        added_text = colorize_fixed(f"+{added}", GRADIENT_STOPS[0][1], ANSI_GREEN, use_color)
        removed_text = colorize_fixed(f"-{removed}", GRADIENT_STOPS[-1][1], ANSI_RED, use_color)
        parts["lines"] = f"{added_text}/{removed_text}"

    if isinstance(duration_ms, (int, float)):
        parts["duration"] = colorize_named(format_duration(duration_ms), segment_colors["duration"], use_color)
        if isinstance(cost, (int, float)) and duration_ms > 0:
            burn_text = format_burn_rate(cost, duration_ms)
            parts["burn_rate"] = colorize_named(burn_text, segment_colors["burn_rate"], use_color)

    limit_parts = []
    label_gap = "" if compact else " "
    if isinstance(five_hour, (int, float)):
        limit_parts.append(f"5h:{label_gap}{colorize(f'{five_hour:.0f}%', five_hour, use_color)}")
    if isinstance(seven_day, (int, float)):
        limit_parts.append(f"7d:{label_gap}{colorize(f'{seven_day:.0f}%', seven_day, use_color)}")
    if limit_parts:
        parts["rate_limits"] = " ".join(limit_parts)

    for key, url in (links or {}).items():
        if key in parts:
            parts[key] = hyperlink(parts[key], url)

    return parts


def _assemble_summary_line(parts: dict[str, str], dropped: frozenset[str]) -> str:
    segments = [parts["model"]]
    if "project" not in dropped and "project" in parts:
        segments.append(parts["project"])
    if "bar" in parts:
        segments.append(parts["bar"])
    line = " ".join(segments)

    if "cost" in parts:
        cost_segment = parts["cost"]
        if "currency" not in dropped and "currency" in parts:
            cost_segment += f" {parts['currency']}"
        line += f" | {cost_segment}"

    for key in ("lines", "duration", "burn_rate", "rate_limits"):
        if key not in dropped and key in parts:
            line += f" | {parts[key]}"

    # Anything else (plugin segments) renders last, in whatever order it appears in `parts`.
    for key, value in parts.items():
        if key not in _CORE_SEGMENT_KEYS and key not in dropped:
            line += f" | {value}"

    return line


def fit_summary_line(
    parts: dict[str, str],
    max_width: int | None,
    drop_order: tuple[str, ...] = ADAPTIVE_DROP_ORDER,
    compact_parts: dict[str, str] | None = None,
    compact_order: tuple[str, ...] = COMPACT_ORDER,
) -> str:
    """
    Assemble the full summary line, then make it fit within max_width: first swap in the shorter
    forms from `compact_parts` (per `compact_order`), then drop segments (per `drop_order`).
    max_width=None disables fitting entirely (always the full line). Callers with plugin segments
    should pass plugin_drop_order(...) + ADAPTIVE_DROP_ORDER so plugins drop first.
    """
    current = dict(parts)
    dropped: set[str] = set()
    line = _assemble_summary_line(current, frozenset(dropped))
    if max_width is None:
        return line

    shortened: list[str] = []
    for key in compact_order:
        if visible_length(line) <= max_width:
            return line
        shorter = (compact_parts or {}).get(key)
        if key in current and shorter is not None and shorter != current[key]:
            current[key] = shorter
            shortened.append(key)
            line = _assemble_summary_line(current, frozenset(dropped))

    for key in drop_order:
        if visible_length(line) <= max_width:
            break
        if key in current:
            dropped.add(key)
            line = _assemble_summary_line(current, frozenset(dropped))

    # Dropping may have freed more room than shortening needed: restore full forms that fit again,
    # most important (last shortened) first.
    for key in reversed(shortened):
        restored = _assemble_summary_line({**current, key: parts[key]}, frozenset(dropped))
        if visible_length(restored) <= max_width:
            current[key] = parts[key]
            line = restored
    return line


def print_summary(
    data: dict[str, Any],
    currency: str | None,
    rate: float | None,
    rate_source: str | None,
    use_color: bool = True,
    max_width: int | None = None,
    plugins: list[tuple[str, int, Any]] | None = None,
    segment_colors: dict[str, str] = DEFAULT_SEGMENT_COLORS,
    bar_style: str = DEFAULT_BAR_STYLE,
    links: dict[str, str] | None = None,
) -> None:
    print(render_summary_line(data, currency, rate, use_color, max_width, plugins, segment_colors, bar_style, links))

    cost = get_field(data, "cost.total_cost_usd")
    if currency and not isinstance(cost, (int, float)):
        print(f"(no cost.total_cost_usd in this payload yet, so no {currency.upper()} estimate to show)")


def render_summary_line(
    data: dict[str, Any],
    currency: str | None,
    rate: float | None,
    use_color: bool = True,
    max_width: int | None = None,
    plugins: list[tuple[str, int, Any]] | None = None,
    segment_colors: dict[str, str] = DEFAULT_SEGMENT_COLORS,
    bar_style: str = DEFAULT_BAR_STYLE,
    links: dict[str, str] | None = None,
) -> str:
    """The fitted summary line for `data`, with plugin segments, as print_summary prints it."""
    parts = _build_summary_parts(data, currency, rate, use_color, segment_colors, bar_style, links=links)
    drop_order = ADAPTIVE_DROP_ORDER
    compact_parts = None
    if max_width is not None:
        compact_parts = _build_summary_parts(
            data, currency, rate, use_color, segment_colors, bar_style, compact=True, links=links
        )

    if plugins:
        plugin_parts = run_plugin_segments(plugins, data, use_color)
        if plugin_parts:
            parts.update(plugin_parts)
            drop_order = plugin_drop_order(plugins, plugin_parts) + ADAPTIVE_DROP_ORDER

    return fit_summary_line(parts, max_width, drop_order, compact_parts)


def build_preview(
    data: dict[str, Any],
    currency: str | None,
    rate: float | None,
    use_color: bool,
    segment_colors: dict[str, str] = DEFAULT_SEGMENT_COLORS,
    bar_style: str = DEFAULT_BAR_STYLE,
    widths: tuple[int, ...] = (120, 90, 70, 55, 40),
) -> str:
    """--preview: the summary line in every bar style, then fitted to a range of widths."""
    lines = ['Bar styles (--bar-style NAME, or "bar_style" in your defaults file; * = current):']
    for name in BAR_STYLES:
        parts = _build_summary_parts(data, currency, rate, use_color, segment_colors, name)
        marker = "*" if name == bar_style else " "
        lines.append(f" {marker} {name:<8} {_assemble_summary_line(parts, frozenset())}")

    lines.append("")
    lines.append(f"Fitted to narrower widths (--width N) with the {bar_style!r} style:")
    for width in widths:
        line = render_summary_line(data, currency, rate, use_color, width, None, segment_colors, bar_style)
        lines.append(f"  {width:>3} cols  {line}")
    return "\n".join(lines)


def _ask(prompt: str, default: str = "") -> str:
    """input() with a default for an empty answer; Ctrl+D/Ctrl+C cancels setup cleanly."""
    try:
        answer = input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        raise SystemExit("Setup cancelled. No changes made.")
    return answer or default


def _ask_yes_no(prompt: str, default: bool) -> bool:
    while True:
        answer = _ask(prompt).lower()
        if not answer:
            return default
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        print("  Please answer y or n.")


def run_setup_wizard(settings_path: Path, rate_file: Path, use_color: bool) -> None:
    """
    Interactive --setup: ask for currency (and its rate, if none is configured yet), bar style,
    tracking and hyperlinks, show the resulting status line, then install it.
    """
    print("statusline-toolkit setup. Press Enter to accept the [default].\n")

    while True:
        currency = _ask("1. Currency for the cost estimate (3-letter code like EUR, JPY, IDR; USD = none) [IDR]: ", "IDR")
        currency = currency.upper()
        if re.fullmatch(r"[A-Z]{3}", currency):
            break
        print("  Please enter a 3-letter currency code.")

    rate = None
    if currency != "USD":
        try:
            rate, _source = load_rate(currency, None, rate_file)
        except SystemExit:
            while True:
                answer = _ask(f"   No {currency} rate is configured yet. How many {currency} is 1 USD? ")
                try:
                    rate = float(answer)
                except ValueError:
                    rate = 0.0
                if rate > 0:
                    break
                print("  Please enter a positive number.")
            saved_to = save_rate(rate_file, currency, rate)
            print(f"   Saved to {saved_to}")

    print("\n2. Progress bar style:")
    names = list(BAR_STYLES)
    for number, name in enumerate(names, 1):
        print(f"   {number}. {name:<8} {build_bar(42, use_color=use_color, style=name)} 42%")
    default_number = names.index(DEFAULT_BAR_STYLE) + 1
    while True:
        answer = _ask(f"   Pick 1-{len(names)} [{default_number}]: ", str(default_number))
        if answer.isdigit() and 1 <= int(answer) <= len(names):
            bar_style = names[int(answer) - 1]
            break
        if answer in BAR_STYLES:
            bar_style = answer
            break
        print(f"  Please enter a number from 1 to {len(names)}.")

    track = _ask_yes_no("\n3. Track session costs locally, for --stats and --dashboard? [y/N]: ", False)
    hyperlinks = _ask_yes_no(
        "4. Make the project name and cost clickable (opens the folder / dashboard)?\n"
        "   Needs a terminal that supports OSC 8 links. [y/N]: ",
        False,
    )

    conversion = None if currency == "USD" else currency
    print("\nYour status line will look like this (sample data):")
    print("  " + render_summary_line(DEMO_PAYLOAD, conversion, rate, use_color, None, None, bar_style=bar_style))
    if not _ask_yes_no(f"\nWrite this to {settings_path}? [Y/n]: ", True):
        print("Setup cancelled. No changes made.")
        return
    print()
    install_statusline(
        settings_path, assume_yes=False, currency=currency, track=track, bar_style=bar_style, hyperlinks=hyperlinks,
    )


def _doctor_python_check() -> tuple[str, str]:
    version = sys.version_info
    level = "ok" if version >= (3, 9) else "fail"
    return level, f"Python {version.major}.{version.minor}.{version.micro} ({sys.executable})"


def _doctor_settings_checks(settings_path: Path) -> list[tuple[str, str]]:
    import shlex

    if not settings_path.exists():
        return [("fail", f"{settings_path} not found. Run --setup.")]
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [("fail", f"{settings_path} can't be read as JSON ({exc}).")]

    status_line = settings.get("statusLine") if isinstance(settings, dict) else None
    command = status_line.get("command") if isinstance(status_line, dict) else None
    if not isinstance(command, str):
        return [("fail", f"No statusLine command in {settings_path}. Run --setup.")]
    if not is_toolkit_command(command):
        return [("warn", f"statusLine runs something else: {command}")]

    checks = [("ok", f"statusLine in {settings_path} runs statusline-toolkit")]
    try:
        tokens = shlex.split(command)
    except ValueError:
        return checks + [("warn", "Couldn't parse the statusLine command to check its paths.")]
    if tokens and ("/" in tokens[0] or "\\" in tokens[0]):
        if Path(tokens[0]).exists():
            checks.append(("ok", f"Interpreter exists: {tokens[0]}"))
        else:
            checks.append(("fail", f"Interpreter not found: {tokens[0]}. Re-run --setup."))
    if "-m" in tokens or "-c" in tokens:
        checks.append(("ok", "Launcher imports the module, so its bytecode is cached between renders"))
    else:
        script = next((t for t in tokens if t.endswith(".py")), None)
        if script and not Path(script).exists():
            checks.append(("fail", f"Script not found: {script}. Re-run --setup."))
        checks.append(("warn", "Launcher runs the .py file directly, recompiling it on every render. "
                               "Re-run --setup to switch to the faster launcher."))
    return checks


def _doctor_config_checks(config_file: Path) -> list[tuple[str, str]]:
    if not config_file.exists():
        return [("info", f"No personal defaults file at {config_file} (optional)")]
    try:
        raw = json.loads(config_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [("fail", f"{config_file} isn't valid JSON ({exc}), so all its settings are ignored.")]
    if not isinstance(raw, dict):
        return [("fail", f"{config_file} must hold a JSON object, so all its settings are ignored.")]

    checks = [("ok", f"Personal defaults: {config_file}")]
    unknown = sorted(set(raw) - set(CONFIG_KEYS))
    if unknown:
        checks.append(("warn", f"Ignored unknown keys (typos?): {', '.join(unknown)}"))
    colors = raw.get("colors")
    if isinstance(colors, dict):
        for key, value in colors.items():
            if key not in DEFAULT_SEGMENT_COLORS:
                checks.append(("warn", f"colors.{key}: not a colorable segment ({', '.join(DEFAULT_SEGMENT_COLORS)})"))
            elif not isinstance(value, str) or resolve_color(value) is None:
                checks.append(("warn", f"colors.{key}: {value!r} isn't a color name or #RRGGBB, so the default is used"))
    if "bar_style" in raw and raw["bar_style"] not in BAR_STYLES:
        checks.append(("warn", f"bar_style {raw['bar_style']!r} isn't one of {', '.join(BAR_STYLES)}"))
    return checks


def _doctor_rate_checks(rate_file: Path, currency: str | None) -> list[tuple[str, str]]:
    checks = []
    if rate_file.exists():
        if read_rate_config(rate_file) is None:
            checks.append(("fail", f"Rate file {rate_file} isn't a valid JSON object."))
        else:
            checks.append(("ok", f"Rate file: {rate_file}"))
        if rate_file.resolve() == BUNDLED_RATE_FILE.resolve():
            checks.append(("info", f"Using the bundled rates. Your own rates belong in {USER_RATE_FILE}, "
                                   "which survives upgrades."))
    else:
        checks.append(("info", f"No rate file at {rate_file} (only needed for currencies other than IDR)"))

    if currency:
        try:
            rate, source = load_rate(currency, None, rate_file)
            checks.append(("ok", f"{currency.upper()} rate {format_rate(rate, currency)} from {source}"))
        except SystemExit as exc:
            checks.append(("fail", str(exc)))
        warning = rate_staleness_warning(rate_file)
        if warning:
            checks.append(("warn", warning.strip("()")))
    return checks


def _doctor_history_checks(history_file: Path) -> list[tuple[str, str]]:
    checks = []
    try:
        raw = history_file.read_bytes() if history_file.is_file() else None
    except OSError as exc:
        checks.append(("fail", f"History {history_file} can't be read: {exc}"))
        raw = None
    if raw is not None:
        legacy = _legacy_snapshots(raw)
        if legacy is not None:
            checks.append(("info", f"History {history_file} uses the old single-object format; "
                                   "it's converted on the next --track render"))
        else:
            lines = [line for line in raw.splitlines() if line.strip()]
            snapshots = [s for line in lines if (s := _parse_snapshot(line)) is not None]
            sessions = len({s["session_id"] for s in snapshots})
            checks.append(("ok", f"History {history_file}: {len(raw) / 1024:,.0f} KiB, "
                                 f"{len(snapshots)} snapshots, {sessions} sessions"))
            if len(lines) > len(snapshots):
                checks.append(("warn", f"{len(lines) - len(snapshots)} unreadable history line(s) are skipped"))
    elif not checks:
        checks.append(("info", f"No history at {history_file} yet (enable --track to start one)"))

    if history_file == DEFAULT_HISTORY_FILE and LEGACY_HISTORY_FILE.is_file():
        if history_file.exists():
            checks.append(("info", f"Old history {LEGACY_HISTORY_FILE} was migrated and can be deleted"))
        else:
            checks.append(("warn", f"Old history {LEGACY_HISTORY_FILE} not migrated yet "
                                   "(happens on the next --track, --stats, --dashboard or --session)"))
    return checks


def _doctor_plugin_checks(plugins_dir: Path) -> list[tuple[str, str]]:
    import time

    if not plugins_dir.is_dir():
        return [("info", f"No plugins directory at {plugins_dir} (optional)")]
    errors: list[tuple[str, str]] = []
    plugins = discover_plugins(plugins_dir, errors)
    checks = [("fail", f"Plugin {name}: {reason}") for name, reason in errors]
    for name, _priority, segment_fn in plugins:
        started = time.perf_counter()
        try:
            result = segment_fn(DEMO_PAYLOAD, False)
        except Exception as exc:
            checks.append(("fail", f"Plugin {name}: raised {type(exc).__name__}: {exc}"))
            continue
        elapsed_ms = (time.perf_counter() - started) * 1000
        if result is not None and not isinstance(result, str):
            checks.append(("warn", f"Plugin {name}: returned {type(result).__name__}, not str or None, so it's hidden"))
        elif elapsed_ms > 100:
            checks.append(("warn", f"Plugin {name}: took {elapsed_ms:.0f} ms, which delays every render"))
        else:
            checks.append(("ok", f"Plugin {name}: {elapsed_ms:.0f} ms, sample output {result!r}"))
    if not plugins and not errors:
        checks.append(("info", f"No plugins in {plugins_dir}"))
    return checks


DOCTOR_TAGS = {"ok": "[ OK ]", "info": "[INFO]", "warn": "[WARN]", "fail": "[FAIL]"}


def run_doctor(
    settings_path: Path,
    config_file: Path,
    rate_file: Path,
    history_file: Path,
    plugins_dir: Path,
    currency: str | None,
    width: Any,
    no_plugins: bool = False,
) -> int:
    """--doctor: check the installation end to end and print what to fix. Returns 1 if anything failed."""
    color_env = "NO_COLOR is set, so colors are off" if os.environ.get("NO_COLOR") else (
        f"24-bit color: {'yes' if supports_truecolor() else 'no (basic 16 colors)'}"
    )
    width_check = (
        ("ok", f"Width fixed at {width} columns")
        if isinstance(width, int) else
        ("info", "No width set. Claude Code runs the status line without a terminal, so it assumes "
                 "80 columns; set \"width\" in your defaults file to match your window.")
    )
    sections = [
        ("Environment", [_doctor_python_check(), ("info", color_env), width_check]),
        ("Claude Code settings", _doctor_settings_checks(settings_path)),
        ("Personal defaults", _doctor_config_checks(config_file)),
        ("Exchange rates", _doctor_rate_checks(rate_file, currency)),
        ("Usage history", _doctor_history_checks(history_file)),
        ("Plugins", [("info", "Plugins are disabled")] if no_plugins else _doctor_plugin_checks(plugins_dir)),
    ]

    failures = warnings = 0
    for title, checks in sections:
        print(title)
        for level, message in checks:
            print(f"  {DOCTOR_TAGS[level]} {message}")
            failures += level == "fail"
            warnings += level == "warn"
        print()
    print(f"{failures} problem{plural_suffix(failures)}, {warnings} warning{plural_suffix(warnings)}.")
    return 1 if failures else 0


def _help_formatter(prog: str) -> argparse.HelpFormatter:
    # argparse builds a formatter even when no help is printed, and without an explicit width
    # it imports shutil (and with it bz2/lzma/zstd) just to measure the terminal.
    return argparse.HelpFormatter(prog, width=max(get_terminal_width() - 2, 40))


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Inspect Claude Code statusline JSON data, with an optional USD->any-currency cost estimate.",
        formatter_class=_help_formatter,
    )
    parser.add_argument(
        "--version", action="version", version=f"statusline-toolkit {__version__}",
    )
    parser.add_argument(
        "-i", "--input",
        help="Path to a JSON file with statusline data. Defaults to reading from stdin.",
    )
    parser.add_argument(
        "-a", "--all", action="store_true",
        help="Print the entire payload as formatted JSON.",
    )
    parser.add_argument(
        "-l", "--list", action="store_true",
        help="List every available field path, without values.",
    )
    parser.add_argument(
        "-f", "--field", action="append", default=[], metavar="DOT.PATH",
        help="Print only this field (repeatable), e.g. -f cost.total_cost_usd",
    )
    parser.add_argument(
        "--currency", metavar="CODE", default=None,
        help="Also show cost.total_cost_usd converted to this ISO 4217 currency code "
             "(e.g. EUR, GBP, JPY, IDR), using a fixed (non-realtime) rate.",
    )
    parser.add_argument(
        "--idr", action="store_true",
        help="Shorthand for --currency IDR (kept for backward compatibility).",
    )
    parser.add_argument(
        "--no-color", action="store_true",
        help="Disable ANSI color coding of usage percentages (also respected via the NO_COLOR env var).",
    )
    parser.add_argument(
        "--width", type=int, default=None,
        help="Override the detected terminal width (columns) used to adaptively fit the summary line. "
             "Useful since Claude Code may run this as a subprocess with no attached terminal to detect.",
    )
    parser.add_argument(
        "--no-adapt", action="store_true",
        help="Always print the full summary line; don't drop segments to fit the terminal width.",
    )
    parser.add_argument(
        "--rate", type=float, default=None,
        help="USD to --currency rate to use for this run, overriding exchange_rate.json.",
    )
    parser.add_argument(
        "--rate-file", default=None,
        help=f"Path to the exchange rate config file (default: {USER_RATE_FILE}, falling back to the "
             f"bundled {BUNDLED_RATE_FILE.name}; or your personal defaults file's \"rate_file\" if set).",
    )
    parser.add_argument(
        "--bar-style", choices=list(BAR_STYLES), default=None,
        help=f"Progress bar look (default: {DEFAULT_BAR_STYLE}). See them all with --preview.",
    )
    parser.add_argument(
        "--hyperlinks", action="store_true",
        help="Make the project name open its folder, and the cost open the usage dashboard, as "
             "clickable OSC 8 links (needs a terminal that supports them).",
    )
    parser.add_argument(
        "--preview", action="store_true",
        help="Show the summary line in every bar style and at several widths, then exit. Uses "
             "--input if given, else built-in sample data.",
    )
    parser.add_argument(
        "--doctor", action="store_true",
        help="Check the installation (settings.json, launcher, config, rates, history, plugins) "
             "and explain anything that needs fixing, then exit.",
    )
    parser.add_argument(
        "--setup", action="store_true",
        help="One-time setup: detect your OS and wire this script into ~/.claude/settings.json "
             "as your statusLine command, then exit. In a terminal with no other options it asks "
             "a few questions first; combine with --currency/--track/--bar-style (or -y) to skip them.",
    )
    parser.add_argument(
        "-y", "--yes", action="store_true",
        help="With --setup, overwrite an existing statusLine config without asking for confirmation.",
    )
    parser.add_argument(
        "--settings-file", default=None,
        help="With --setup, path to settings.json to update (default: ~/.claude/settings.json).",
    )
    parser.add_argument(
        "--track", action="store_true",
        help="Record this run's session cost into a local history file, for later --stats reporting. "
             "Combined with --setup, also adds --track to the installed statusLine command.",
    )
    parser.add_argument(
        "--stats", action="store_true",
        help="Print an aggregated cost report from history recorded via --track, then exit. "
             "Grouped by day by default; add --by-project or --by-model to group differently.",
    )
    parser.add_argument(
        "--by-project", action="store_true",
        help="With --stats, group the report by project instead of by day.",
    )
    parser.add_argument(
        "--by-model", action="store_true",
        help="With --stats, group the report by model instead of by day (takes priority over --by-project).",
    )
    parser.add_argument(
        "--session", nargs="?", const="", default=None, metavar="ID",
        help="Show one tracked session's details (ID or a unique prefix), or with no ID list the "
             "most recent sessions, then exit.",
    )
    parser.add_argument(
        "--history-file", default=None,
        help=f"Path to the usage history file used by --track/--stats (default: {DEFAULT_HISTORY_FILE}, "
             "or your personal defaults file's \"history_file\" if set).",
    )
    parser.add_argument(
        "--dashboard", action="store_true",
        help="Render an HTML usage dashboard (cost by day/project/model) from tracked history, then exit.",
    )
    parser.add_argument(
        "--dashboard-file", default=None,
        help="Path to write the dashboard HTML to (default: usage_dashboard.html next to the history file).",
    )
    parser.add_argument(
        "--open", action="store_true",
        help="With --dashboard, open the generated HTML file in your default browser.",
    )
    parser.add_argument(
        "--config", default=None,
        help=f"Path to your personal CLI defaults file (default: {DEFAULT_CONFIG_FILE}). "
             "See the README for the settings it supports.",
    )
    parser.add_argument(
        "--plugins-dir", default=None,
        help=f"Directory of custom segment plugins to load (default: {DEFAULT_PLUGINS_DIR}). "
             "See the README for the plugin contract.",
    )
    parser.add_argument(
        "--no-plugins", action="store_true",
        help="Don't load any plugins for this run.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    # Some currency symbols (and the note above) aren't representable in legacy
    # console encodings like Windows' cp1252; force UTF-8 so printing never
    # crashes the statusline, regardless of which currency or OS is in play.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

    args = parse_args(argv if argv is not None else sys.argv[1:])

    # CLI flags always win; unset ones fall back to the personal defaults file, then
    # to built-in defaults. See merged_flag/merged_path for the precedence rules.
    config_file = Path(args.config) if args.config else DEFAULT_CONFIG_FILE
    config = read_defaults_config(config_file)
    currency = args.currency or ("IDR" if args.idr else None) or config.get("currency")
    track_enabled = merged_flag(args.track, config, "track")
    by_project = merged_flag(args.by_project, config, "by_project")
    by_model = merged_flag(args.by_model, config, "by_model")
    no_color = merged_flag(args.no_color, config, "no_color")
    no_adapt = merged_flag(args.no_adapt, config, "no_adapt")
    no_plugins = merged_flag(args.no_plugins, config, "no_plugins")
    hyperlinks = merged_flag(args.hyperlinks, config, "hyperlinks")
    bar_style = args.bar_style or config.get("bar_style")
    if bar_style not in BAR_STYLES:
        bar_style = DEFAULT_BAR_STYLE
    width = args.width if args.width is not None else config.get("width")
    rate_file = merged_path(args.rate_file, config, "rate_file", default_rate_file())
    history_file = merged_path(args.history_file, config, "history_file", DEFAULT_HISTORY_FILE)
    plugins_dir = merged_path(args.plugins_dir, config, "plugins_dir", DEFAULT_PLUGINS_DIR)
    dashboard_path = Path(args.dashboard_file) if args.dashboard_file else history_file.parent / "usage_dashboard.html"
    settings_path = Path(args.settings_file) if args.settings_file else default_settings_path()
    segment_colors = merged_colors(config)
    use_color = not no_color and not os.environ.get("NO_COLOR")

    if args.doctor:
        code = run_doctor(settings_path, config_file, rate_file, history_file, plugins_dir, currency, width, no_plugins)
        if code:
            raise SystemExit(code)
        return

    explicit_setup_choices = args.currency or args.idr or args.track or args.bar_style or args.hyperlinks
    interactive = sys.stdin is not None and sys.stdin.isatty()
    if args.setup and not args.yes and not explicit_setup_choices and interactive:
        run_setup_wizard(settings_path, rate_file, use_color)
        return

    rate, rate_source = load_rate(currency, args.rate, rate_file) if currency else (None, None)

    if args.setup:
        install_statusline(settings_path, args.yes, currency, track_enabled, args.bar_style, args.hyperlinks)
        return

    if history_file == DEFAULT_HISTORY_FILE and (track_enabled or args.stats or args.dashboard or args.session is not None):
        try:
            migrate_legacy_history(history_file)
        except OSError:
            pass  # e.g. an unwritable data dir: never cost the user their status line; --doctor reports it

    if args.stats:
        group_by = "model" if by_model else ("project" if by_project else "date")
        print(build_stats_report(history_slices(load_history(history_file)), group_by, currency, rate))
        return

    if args.session is not None:
        print(build_session_report(load_history(history_file), args.session.strip(), currency, rate))
        return

    if args.dashboard:
        dashboard_html = build_dashboard_html(history_slices(load_history(history_file)), currency=currency, rate=rate)
        dashboard_path.parent.mkdir(parents=True, exist_ok=True)
        dashboard_path.write_text(dashboard_html, encoding="utf-8")
        print(f"Wrote {dashboard_path}")
        if args.open:
            import webbrowser

            webbrowser.open(dashboard_path.resolve().as_uri())
        return

    if args.preview:
        data = read_input(args.input) if args.input else DEMO_PAYLOAD
        print(build_preview(data, currency, rate, use_color, segment_colors, bar_style))
        return

    data = read_input(args.input)
    max_width = None if no_adapt else (width if width is not None else get_terminal_width())

    if track_enabled:
        try:
            record_session(history_file, data)
        except OSError:
            pass  # a full disk or locked file must not cost the user their status line

    if args.all:
        print_all(data)
    elif args.list:
        print_list(data)
    elif args.field:
        print_fields(data, args.field, currency, rate, rate_source)
    else:
        plugins = [] if no_plugins else discover_plugins(plugins_dir)
        links = summary_links(data, dashboard_path) if hyperlinks else None
        print_summary(
            data, currency, rate, rate_source, use_color, max_width, plugins, segment_colors, bar_style, links
        )

    if currency and args.rate is None:
        warning = rate_staleness_warning(rate_file)
        if warning:
            print(warning)


if __name__ == "__main__":
    main()
