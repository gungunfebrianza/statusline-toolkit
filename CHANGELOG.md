# Changelog

All notable changes to this project are documented here. Format loosely
follows [Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]

### Fixed
- `--dashboard` in dark mode showed light cards and bar tracks with almost
  invisible text: the dark-mode CSS came before the rules it was meant to
  override. The value column is also wider, so amounts with a converted
  currency no longer wrap.
- Usage history and personal exchange rates no longer live next to the
  script. For a pip/pipx install that was inside `site-packages`, so an
  upgrade or reinstall deleted them. They now live in
  `~/.claude/statusline-toolkit/`. Existing history is migrated
  automatically, and the old file is left untouched.
- A session that ran past midnight had its whole cost moved to the last
  day it was seen. Each day (and each model, if you switch mid-session) now
  gets the cost that was actually spent then.
- Two Claude Code sessions tracking at the same moment could silently
  overwrite each other's history update. History is now an append-only
  log, so neither is lost.

### Added
- `--doctor`: checks Python, the `statusLine` entry in `settings.json`
  (including whether its interpreter and script still exist), the personal
  defaults file (unknown keys, invalid colors), exchange rates, usage
  history and every plugin. It reports why a plugin was skipped and how
  long each one takes. Exits with 1 if anything is broken.
- `--session [ID]`: lists the most recent tracked sessions, or shows one
  session (by ID or a unique prefix): first and last seen, total cost, the
  models and projects it used, and its cost by day and by model.
- `--bar-style` / `"bar_style"`: `blocks` (new default, 1/8-cell
  precision), `braille`, `dots`, or the original `ascii`.
- `--preview`: the summary line in every bar style and at several widths,
  from sample data or `--input`.
- `--hyperlinks` / `"hyperlinks"`: OSC 8 links. The project name opens the
  project folder, and the cost opens the usage dashboard once it exists.
- Interactive `--setup`: run on its own in a terminal, it asks for the
  currency (and saves its rate if none is configured yet), bar style,
  tracking and links, and shows a preview before writing anything.
  Passing options or `-y` keeps the old non-interactive behavior.
- Customizable colors for the model, project, cost, burn-rate, and duration
  segments (`colors` object in the personal defaults file — see the
  README's "Customizing colors" section). Accepts either a color name
  (`red`, `blue`, `orange`, ...) or a `#RRGGBB` hex code; falls back to the
  segment's default color if a value is invalid, rather than erroring or
  rendering nothing.
- `--dashboard`: two new summary cards, **Priciest day** and **Cheapest
  day**, and the "Cost by day" chart now visually highlights both today's
  row and the priciest row with a badge (both, if it's the same day).
- `--stats` and `--dashboard` now accept `--currency`/`--idr` (same as the
  live summary line), showing a converted estimate next to every USD
  amount in the report/dashboard.

### Changed
- Faster renders: modules only some commands need (`html`, `webbrowser`,
  `importlib.util`, `shutil`, `platform`, `typing`) are no longer imported
  on every statusline render, and argparse no longer pulls in `shutil` to
  measure the terminal. Import plus render went from about 84 ms to 25 ms
  in local measurements (92 ms for 1.0.0's script launcher).
- The default progress bar is now `blocks` (`▕████▎     ▏`). Use
  `--bar-style ascii` or `"bar_style": "ascii"` for the old `[####------]`.
- Adaptive width shortens segments before dropping any: `Claude Sonnet 5`
  becomes `Sonnet 5`, long project names are truncated, rate limits lose
  their spaces, and the cost is rounded to cents. A full form comes back if
  dropping a segment freed enough room.
- `--track` writes `usage_history.jsonl` (one JSON line per change) instead
  of rewriting `usage_history.json` on every render. Renders where nothing
  changed don't write at all, and the log is compacted past 1 MiB without
  changing any total. Old-format files are still read, and a custom
  `--history-file` in the old format is converted on the next `--track`.
- `--setup` installs a `python -c` launcher that imports the module, so
  Python's bytecode cache is used instead of recompiling the script on
  every render (about 18 ms saved per render in local measurements). The
  launcher removes the current directory (the project Claude Code runs it
  in) from the import path, so project files can't shadow the standard
  library or the toolkit. `--setup` now replaces a `statusLine` it wrote
  itself without asking, but still asks before replacing anything else,
  including a toolkit command with hand-added flags. `--currency USD`
  installs no conversion at all.
- A cost that drops slightly between two snapshots (an out-of-order write
  from overlapping renders) is ignored instead of being counted as a
  counter reset. Only a drop to half or less counts as a reset.
- `--stats` and `--dashboard` count a session that spans several days or
  models once in their totals.
- Replaced `read_history`/`write_history`/`upsert_session_record` with
  `read_history_events`, `record_session`, `history_slices` and
  `load_history`. `group_costs`, `build_stats_report` and
  `build_dashboard_html` take `history_slices` output, and still accept
  the old `{session_id: record}` mapping.
- `_dashboard_bar_rows`'s `highlight` parameter (a single label) became
  `highlights` (a label → badge-list mapping), so a row can carry more
  than one badge (e.g. a day that's both "Today" and "Priciest"). The
  CSS classes `.bar-row-today`/`.today-badge` were renamed to the generic
  `.bar-row-highlight`/`.highlight-badge` to match.

## [1.0.0] - 2026-07-07

First release published to [PyPI](https://pypi.org/project/statusline-toolkit/).

### Added
- Multi-currency conversion (`--currency CODE`, any ISO 4217 code), replacing
  the original IDR-only conversion. `--idr` is kept as a shorthand for
  `--currency IDR` for backward compatibility.
- Smooth RGB gradient coloring for usage percentages (green → amber → red),
  with automatic 24-bit truecolor detection and a basic-ANSI fallback.
- Git-style colored lines-added/removed segment (green `+`, red `-`).
- Session duration and a derived burn-rate (`$/hr`) segment.
- Project directory name segment, for telling sessions apart at a glance.
- Adaptive layout: segments drop automatically (least essential first) to
  fit the terminal width (`--width`, `--no-adapt`).
- Opt-in local usage tracking (`--track`) with a text cost report
  (`--stats`, `--by-project`, `--by-model`).
- Self-contained HTML usage dashboard (`--dashboard`, `--dashboard-file`,
  `--open`) — summary cards plus cost-by-day/project/model bar charts.
- Personal defaults file (`~/.claude/statusline-toolkit.json`, `--config`)
  so common flags don't need retyping every run.
- Plugin architecture: custom summary-line segments via
  `~/.claude/statusline-plugins/` (`--plugins-dir`, `--no-plugins`),
  isolated so a broken plugin can never crash the statusline.
- `--version` flag.
- Full `unittest` test suite.
- `.gitignore` for runtime-generated files (`usage_history.json`,
  `usage_dashboard.html`, `__pycache__/`, packaging build artifacts).
- `LICENSE` (MIT).
- CI (`.github/workflows/test.yml`): runs the test suite on Linux/macOS/Windows
  for every push and pull request.
- `pyproject.toml`: installable via `pip`/`pipx` with a `statusline-toolkit`
  console script, version sourced from `__version__`.

### Changed
- `exchange_rate.json` schema generalized from single-currency
  (`usd_to_idr`) to multi-currency (`rates: {...}`); existing single-currency
  files still load unchanged.
- Stale-rate warning generalized to whichever currency is in use.
- README rewritten for clarity, then substantially trimmed for readability.

### Fixed
- Some currency symbols (₩, ₹, ₫, ฿, ₱) could crash the script outright
  under Windows' legacy `cp1252` console encoding. Output is now forced to
  UTF-8, and those currencies fall back to their plain ISO code instead of
  a symbol.
- `exchange_rate.json` containing valid JSON that wasn't an object (e.g. a
  bare array) crashed the statusline instead of being treated as "no rate
  configured."
- `--setup` crashed instead of prompting if an existing `settings.json` had
  a malformed (non-object) `statusLine` value.
- The personal defaults file crashed the whole run if `rate_file`,
  `history_file`, or `plugins_dir` was set to a non-string value, instead
  of falling back to the default.
- `usage_history.json` writes are now atomic (temp file + rename), so a
  reader can never see a partially-written or corrupted file.
- `pyproject.toml` used the deprecated `license = {file = "LICENSE"}` table
  form; switched to the SPDX `license = "MIT"` + `license-files` form
  before setuptools drops support for the old one.

## [0.1.0] - 2026-07-06

Initial commit (never published as a package). Read a Claude Code
statusline JSON payload from stdin or a file, print a one-line summary
(model, context-window bar, cost), with a fixed-rate USD → IDR conversion
(`--idr`) and a `--setup` installer for `~/.claude/settings.json`.
