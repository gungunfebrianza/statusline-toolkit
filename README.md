<div align="center">

# 🧰 statusline-toolkit

**A status line for [Claude Code](https://claude.com/product/claude-code) that tells you, at a glance, how full your context is, what the session costs, and how close you are to your rate limits — in your own currency.**

[![Tests](https://github.com/gungunfebrianza/statusline-toolkit/actions/workflows/test.yml/badge.svg)](https://github.com/gungunfebrianza/statusline-toolkit/actions/workflows/test.yml)
[![PyPI](https://img.shields.io/pypi/v/statusline-toolkit)](https://pypi.org/project/statusline-toolkit/)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![Dependencies](https://img.shields.io/badge/dependencies-0-brightgreen)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

<img src="docs/screenshots/hero.png" alt="Three status lines as a session fills up: green at 12% context, amber at 58%, red at 91%, each with cost in USD and rupiah, lines changed, duration, burn rate and 5-hour/7-day rate limits" width="900">

🐧 Linux · 🍎 macOS · 🪟 Windows &nbsp;·&nbsp; pure Python standard library &nbsp;·&nbsp; 100% local, no telemetry

</div>

```bash
pipx install statusline-toolkit && statusline-toolkit --setup
```

That's it. The setup asks four quick questions, shows you a preview, and wires
itself into Claude Code. Restart Claude Code and the line appears at the
bottom of your screen.

## 🤔 What is this?

[Claude Code](https://claude.com/product/claude-code) is an AI coding
assistant that runs in your terminal. It has a *status line*, a strip of
text at the bottom of the screen that shows whatever a script prints.
**statusline-toolkit is that script.** On every update Claude Code hands it
a JSON payload about the session, and it turns that into one color-coded
line:

```
[Claude Sonnet 5] (my-project) ▕████▎     ▏ 42% | $0.1234 (~Rp 2.271) | +156/-23 | 45s | $9.87/hr | 5h: 24% 7d: 41%
 └ model          └ project    └ context used    └ cost (+ your currency)  └ lines  └ time └ burn rate └ rate limits
```

Here it is running inside Claude Code:

![The toolkit's status line running at the bottom of Claude Code](Statusline_toolkit.JPG)

## ✨ Highlights

| | |
|---|---|
| 🚦 **Warns before it's too late** | Context and rate-limit percentages blend green → amber → red, so you notice a filling context window before it bites. |
| 💱 **Your currency, not just USD** | EUR, JPY, IDR or any ISO code, from rates you control. No API keys, no network calls. |
| 📊 **Know where the money went** | Opt-in tracking, then a cost report, a per-session breakdown and an HTML dashboard by day, project and model. |
| 📏 **Never wraps, never truncates** | On a narrow terminal, labels shorten first (`Sonnet 5`, `$0.12`), then the least important segments drop. |
| 🎨 **Make it yours** | Four bar styles, per-segment colors, clickable links, and plugins for anything else (git branch, weather, ...). |
| 🩺 **Self-diagnosing** | `--doctor` checks the whole setup and tells you exactly what to fix. |
| ⚡ **Fast** | About 25 ms per render: it imports only what a render needs and uses Python's bytecode cache. |
| 🪶 **Zero dependencies** | Pure Python standard library. Nothing else to install. |

## 📸 Tour

<table>
<tr>
<td width="50%" valign="top">

**Guided setup.** `--setup` asks for your currency (and its rate, if none is
configured yet), bar style, tracking and links, and shows the result before
writing anything.

<img src="docs/screenshots/setup.png" alt="The interactive --setup wizard">

</td>
<td width="50%" valign="top">

**Pick your look.** `--preview` renders your line in all four bar styles,
and shows how it shortens to fit narrower terminals.

<img src="docs/screenshots/preview.png" alt="--preview showing blocks, braille, dots and ascii bar styles and the line at 120 to 40 columns">

</td>
</tr>
<tr>
<td valign="top">

**Where did the money go?** `--stats` totals tracked sessions by day,
project or model, in USD and your currency.

<img src="docs/screenshots/stats.png" alt="--stats report of cost per day with a rupiah estimate">

</td>
<td valign="top">

**Drill into one session.** `--session` lists recent sessions; give it an ID
(or a prefix) for the details. A session that ran past midnight is split
across both days.

<img src="docs/screenshots/session.png" alt="--session listing recent sessions and the details of one that ran past midnight">

</td>
</tr>
<tr>
<td valign="top">

**See it as a dashboard.** `--dashboard --open` writes a self-contained HTML
page (no JavaScript, no CDN) that follows your system's light or dark mode.

<img src="docs/screenshots/dashboard.png" alt="HTML usage dashboard in dark mode with cost cards and bar charts by day, project and model">

</td>
<td valign="top">

**Something off? Ask the doctor.** `--doctor` checks your Python,
`settings.json`, launcher, config (typos included), rates, history and every
plugin, and explains anything that's broken.

<img src="docs/screenshots/doctor.png" alt="--doctor output with OK, INFO, WARN and FAIL checks">

</td>
</tr>
</table>

<sub>Screenshots are real output from the toolkit on sample data, rendered by
<a href="docs/make_screenshots.py">docs/make_screenshots.py</a>.</sub>

## 📚 Contents

- [🚀 Quick start](#quick-start)
- [🛠️ Usage](#usage)
- [📖 Reading the summary line](#reading-the-summary-line)
- [🌈 Customizing colors](#customizing-colors)
- [🖥️ Installing as your Claude Code status line](#installing-as-your-claude-code-status-line)
- [💱 Currency conversion](#currency-conversion)
- [📊 Cost tracking: history, stats, and a dashboard](#cost-tracking-history-stats-and-a-dashboard)
- [⚙️ Personal defaults file](#personal-defaults-file)
- [🧩 Plugin segments](#plugin-segments)
- [⚡ Performance](#performance)
- [📁 Project layout](#project-layout)
- [🧪 Tests](#tests)
- [❓ Troubleshooting](#troubleshooting)

## 🚀 Quick start

Requires Python 3.9+ (`python3` on Linux/macOS, `py` on Windows — most
computers already have this). Published on
[PyPI](https://pypi.org/project/statusline-toolkit/) — pick one option:

```bash
# Option A (recommended): pipx — installs the CLI and handles PATH for you
pipx install statusline-toolkit
statusline-toolkit --setup

# Option B: plain pip
pip install statusline-toolkit
statusline-toolkit --setup

# Option C: clone and run directly, no install step at all
git clone https://github.com/gungunfebrianza/statusline-toolkit.git
cd statusline-toolkit
python statusline_toolkit.py --input sample_statusline_data.json --idr
python statusline_toolkit.py --setup
```

That single `--setup` command is all most people need — it wires this
tool into Claude Code automatically. Restart Claude Code and you're done.

All three install options are equivalent and zero-dependency either way.
The rest of this README uses `python statusline_toolkit.py ...`; swap in
`statusline-toolkit ...` if you installed via pip/pipx.

> 💡 **`pip install` warns the script isn't on PATH?** That's a normal
> Windows/pip thing, not a bug — either use `pipx` instead (handles this
> automatically), or run it via `python -m statusline_toolkit ...`, which
> works regardless of PATH.

## 🛠️ Usage

```bash
# Live: pipe whatever JSON Claude Code sends on stdin
some_producer_of_json | python statusline_toolkit.py

# Offline: inspect a saved payload
python statusline_toolkit.py --input sample_statusline_data.json --all   # full JSON
python statusline_toolkit.py --input sample_statusline_data.json --list # just the field names
python statusline_toolkit.py --input sample_statusline_data.json --field cost.total_cost_usd

# Currency conversion (any ISO 4217 code — the 3-letter codes like EUR, JPY, IDR)
python statusline_toolkit.py --input sample_statusline_data.json --currency EUR

# No colors (for logging, or a terminal that mangles ANSI)
python statusline_toolkit.py --input sample_statusline_data.json --no-color
```

### Flag reference

| Flag | Description |
|---|---|
| `-i, --input PATH` | Read the JSON payload from a file instead of stdin. |
| `-a, --all` | Print the entire payload as formatted JSON. |
| `-l, --list` | List every available field path, without values. |
| `-f, --field DOT.PATH` | Print just this field; repeatable. |
| `--currency CODE` | Show cost converted to `CODE` (e.g. `EUR`, `JPY`, `IDR`). |
| `--idr` | Shorthand for `--currency IDR` (backward compatible). |
| `--rate RATE` | Override the conversion rate for this run only. |
| `--rate-file PATH` | Use a different exchange-rate file. |
| `--no-color` | Disable ANSI colors (also honors `NO_COLOR`). |
| `--width N` | Override the detected terminal width for adaptive layout. |
| `--no-adapt` | Never shorten or drop segments to fit the width — always the full line. |
| `--bar-style NAME` | Progress bar look: `blocks` (default), `braille`, `dots`, or `ascii`. |
| `--hyperlinks` | Make the project name and cost clickable [links](#clickable-links). |
| `--preview` | Show the line in every bar style and at several widths, then exit. |
| `--doctor` | Check the whole installation and explain what to fix, then exit. |
| `--setup` | Install as your Claude Code `statusLine`, then exit. Asks a few questions when run in a terminal on its own. |
| `-y, --yes` | With `--setup`, skip the questions and the overwrite confirmation. |
| `--settings-file PATH` | With `--setup`, target a different `settings.json`. |
| `--track` | Record this session's cost to history, for `--stats`/`--dashboard`. |
| `--stats` | Print a cost report from tracked history, then exit. |
| `--by-project` / `--by-model` | With `--stats`, group by project/model instead of day. |
| `--session [ID]` | List recent tracked sessions, or show one session's details (ID or a unique prefix). |
| `--history-file PATH` | Use a different history file. |
| `--dashboard` | Render an HTML usage dashboard from tracked history, then exit. |
| `--dashboard-file PATH` | Where to write the dashboard (default: next to the history file). |
| `--open` | With `--dashboard`, open it in your browser. |
| `--config PATH` | Use a different [personal defaults file](#personal-defaults-file). |
| `--plugins-dir PATH` / `--no-plugins` | Custom [plugin](#plugin-segments) directory / skip loading plugins. |
| `--version` | Print the version and exit. |

Run `--help` any time for the same reference from the source.

## 📖 Reading the summary line

```
[Claude Sonnet 5] (my-project) ▕████▎     ▏ 42% | $0.1234 (~Rp 2.271) | +156/-23 | 45s | $9.87/hr | 5h: 24% 7d: 41%
```

| Segment | Meaning | Default color |
|---|---|---|
| `[Claude Sonnet 5]` | 🤖 Model name. | 🔵 cyan |
| `(my-project)` | 📂 Current project folder — helps tell sessions apart. | 🔵 blue |
| `▕████▎     ▏ 42%` | 🎯 Context window used, color-coded green→amber→red. The default `blocks` bar fills in 1/8-cell steps; see [bar styles](#bar-styles). | gradient |
| `$0.1234 (~Rp 2.271)` | 💵 USD cost, plus a converted estimate if `--currency`/`--idr` is passed. | 🟡 yellow |
| `+156/-23` | ➕➖ Lines added/removed, colored git-style (green/red). | 🟢/🔴 fixed |
| `45s` | ⏱️ Session duration. | ⚪ gray |
| `$9.87/hr` | 🔥 **Burn rate** — cost extrapolated to an hourly pace (a derived number, not a raw field). | 🟣 magenta |
| `5h: 24% 7d: 41%` | 📈 5-hour / 7-day rate-limit usage. | gradient |

Any segment just disappears if the payload doesn't have that data — nothing errors.

**Colors** blend smoothly from green (low) to amber to red (high) on the
usage bars, and every other segment above gets its own solid color, on
terminals with 24-bit color support — falling back to plain basic-ANSI
colors otherwise. `--no-color` or `NO_COLOR=1` turns all of it off. Want
different colors? See [🌈 Customizing colors](#customizing-colors).

**Adaptive width:** if the full line wouldn't fit your terminal, segments
are first *shortened* — `Claude Sonnet 5` becomes `Sonnet 5`, long project
names are cut to 12 characters with `…`, `5h: 24%` becomes `5h:24%`, and the
cost is rounded to cents. Only if that isn't enough do the least
essential segments drop — rate limits, then burn rate, duration,
lines, project, currency — until it fits, or down to just
`[model] [bar] % | $cost` if space is very tight. Use `--width N` to set
the width explicitly (handy since Claude Code runs this headless, so
there's often nothing real to detect) or `--no-adapt` to always print the
full line.

### Bar styles

```
blocks   ▕████▎     ▏ 42%   (default: 1/8-cell steps, so 80 levels in 10 cells)
braille  ⣿⣿⣿⣿⣀⣀⣀⣀⣀⣀ 42%   (half-cell steps)
dots     ●●●●○○○○○○ 42%   (half-cell steps, ◐)
ascii    [####------] 42%   (the original look, safe on any terminal)
```

Pick one with `--bar-style NAME` or `"bar_style": "NAME"` in your
[personal defaults file](#personal-defaults-file). `--preview` shows your
own line in all four, plus how it shortens at narrower widths:

```bash
python statusline_toolkit.py --preview
python statusline_toolkit.py --preview --input my_payload.json --currency EUR
```

### Clickable links

With `--hyperlinks` (or `"hyperlinks": true`), the project name opens the
project folder and the cost opens your [usage dashboard](#cost-tracking-history-stats-and-a-dashboard)
once you've generated one. It uses OSC 8 terminal hyperlinks, so it's off
by default: terminals without OSC 8 support just show the plain text.

## 🌈 Customizing colors

Five segments — **model**, **project**, **cost**, **burn rate**, and
**duration** — each have their own solid color, and you can change any of
them without touching any code. Add a `colors` object to your
[personal defaults file](#personal-defaults-file) (`~/.claude/statusline-toolkit.json`):

```json
{
  "colors": {
    "model": "orange",
    "project": "purple",
    "cost": "#00FF7F",
    "burn_rate": "red",
    "duration": "white"
  }
}
```

Every key is optional — only set the ones you want to change; anything you
leave out keeps its default. You can use either:

- **A color name**: `black`, `red`, `green`, `yellow`, `blue`, `magenta`,
  `cyan`, `white`, `gray`/`grey`, `orange`, or `purple`.
- **A hex code**: e.g. `"#FF8800"`, for exact color matching on terminals
  with 24-bit color support (falls back to plain white otherwise).

If a value is misspelled or invalid, that one segment quietly keeps its
default color instead of breaking — nothing ever errors because of a typo
in your color config. `--no-color`/`NO_COLOR` disables custom colors the
same way it disables everything else.

## 🖥️ Installing as your Claude Code status line

```bash
python statusline_toolkit.py --setup                       # interactive: asks a few questions
python statusline_toolkit.py --setup -y                    # no questions, default: IDR
python statusline_toolkit.py --setup --currency EUR         # a different currency
python statusline_toolkit.py --setup --currency EUR --track # also track cost history
```

Run on its own in a terminal, `--setup` walks you through currency (and
asks for its exchange rate if none is configured yet), bar style, cost
tracking and clickable links, shows what your line will look like, and
only then writes anything. Passing any of those options, or `-y`, skips
the questions.

It detects your OS and writes a `statusLine` entry into
`~/.claude/settings.json`, backing up any existing config first. It's
idempotent (safe to re-run), updates an older statusline-toolkit entry in
place, and asks before overwriting anyone else's `statusLine` (skip with
`-y`). Restart Claude Code afterward to see it take effect.

The installed command imports the toolkit as a module through a short
`python -c` one-liner instead of running the `.py` file. Python caches the
compiled bytecode of imported modules but never of a script it runs
directly, so this skips recompiling the whole file on every render. The
one-liner also takes your project folder (where Claude Code runs the status
line) off Python's import path, so a file like `json.py` in a project can't
replace the code the toolkit runs. If you set up an
older version, re-run `--setup` to switch; `--doctor` tells you whether you
need to.

## 💱 Currency conversion

Rates are manually maintained values you control — no network calls, no
API keys. Your own rates live in
`~/.claude/statusline-toolkit/exchange_rate.json`, outside the install
directory, so upgrading or reinstalling never loses them. Until that file
exists, the `exchange_rate.json` shipped next to the script is used. The
`--setup` questions create it for you when you pick a currency that has no
rate yet. The format:

```json
{
  "rates": { "IDR": 16300, "EUR": 0.92 },
  "updated_at": "2026-07-06"
}
```

Add a currency to `rates` and pass `--currency CODE`, or use
`--currency CODE --rate <value>` for a one-off conversion without
touching the file. If a currency isn't configured, the script tells you
exactly what to add rather than guessing. If `updated_at` is over 30 days
old, you'll get a one-line reminder to refresh it.

(Older single-currency files — `{"usd_to_idr": 16300, ...}` — still work unchanged.)

## 📊 Cost tracking: history, stats, and a dashboard

`--track` records each session's cost to
`~/.claude/statusline-toolkit/usage_history.jsonl`. Then:

```bash
python statusline_toolkit.py --input sample_statusline_data.json --track
python statusline_toolkit.py --stats                 # grouped by day
python statusline_toolkit.py --stats --by-project     # or by project / --by-model
python statusline_toolkit.py --dashboard --open       # visual HTML report
python statusline_toolkit.py --session               # most recent sessions
python statusline_toolkit.py --session 3f2a           # one session, by ID or unique prefix

# Both also accept the same currency conversion as the summary line
python statusline_toolkit.py --stats --currency EUR
python statusline_toolkit.py --dashboard --currency EUR --open
```

`--stats` prints a per-group cost/session breakdown with a grand total.
`--dashboard` renders the same data as a self-contained HTML file — summary
cards plus cost-by-day/project/model bar charts, no JS framework, no CDN,
light/dark aware — and only opens a browser if you pass `--open`.

A couple of details that make the dashboard easier to scan at a glance:

- Two extra summary cards, **Priciest day** and **Cheapest day**, so you
  can spot your worst/best day without reading the whole chart.
- The "Cost by day" chart visually highlights **today's** row and the
  **priciest** row with a small badge (both, if it's the same day), so you
  don't have to hunt for either one.
- `--currency`/`--idr` (or your [personal defaults](#personal-defaults-file)'
  saved currency) adds a converted estimate next to every dollar amount, in
  both `--stats` and `--dashboard` — not just the live summary line.

`--session ID` shows one session in detail: first and last seen, total
cost, the models and projects it used, and its cost by day and by model
when there is more than one.

How the history works:

- **It's an append-only log**, one JSON line per change. Renders where
  nothing changed (the common case) don't write to disk at all, and
  several Claude Code sessions running at once can't overwrite each
  other's updates.
- **Costs land on the right day.** Each line records the session's running
  total at that moment, so a session that runs past midnight has its cost
  split between the two days, and switching model mid-session splits it
  between the models.
- **It stays small.** Once the log passes 1 MiB, `--stats`, `--dashboard`
  and `--session` compact it, dropping in-between snapshots without
  changing any total.
- **Older history is migrated.** Earlier versions kept a
  `usage_history.json` next to the script (inside `site-packages` for a
  pip install, where an upgrade would delete it). It's copied into the
  new location automatically the first time it's needed, and the old file
  is left untouched. A custom `--history-file` in the old format is
  converted in place on the next `--track` render.

Everything here is opt-in and local: nothing is tracked or rendered unless
you ask, and the history is plain JSON lines you can inspect or delete
anytime.

## ⚙️ Personal defaults file

Tired of retyping the same flags? Put them in
`~/.claude/statusline-toolkit.json`:

```json
{
  "currency": "EUR",
  "track": true,
  "width": 100
}
```

Every key is optional and mirrors a CLI flag (`no_color`, `by_project`,
`by_model`, `no_adapt`, `rate_file`, `history_file`, `plugins_dir`,
`no_plugins`, `bar_style`, `hyperlinks` are all supported too). `--doctor`
points out unknown keys, which are usually typos. **CLI flags always override the
file.** Use `--config PATH` for a different file (e.g. separate
personal/work profiles).

There's one config-only setting with no matching flag: `colors`, for
[customizing the summary line's colors](#customizing-colors) — see that
section for the full list of options.

## 🧩 Plugin segments

Add your own segment (git branch, whatever) without touching the script:
drop a `.py` file into `~/.claude/statusline-plugins/` defining one function.

```python
# ~/.claude/statusline-plugins/git_branch.py
import subprocess

def segment(data: dict, use_color: bool) -> str | None:
    cwd = data.get("workspace", {}).get("current_dir") or data.get("cwd")
    try:
        branch = subprocess.run(
            ["git", "branch", "--show-current"], cwd=cwd, capture_output=True, text=True, timeout=1,
        ).stdout.strip()
    except Exception:
        return None
    return f"({branch})" if branch else None
```

The filename becomes the segment's name; return `None`/`""` to hide it for
a render. An optional `PRIORITY: int` (default `0`) controls drop order
among plugins — but plugin segments always drop before any built-in one.
**A broken plugin (syntax error, exception, bad return type) is silently
skipped, never crashes the statusline.** Disable loading with
`--no-plugins`, or point elsewhere with `--plugins-dir`.

> ⚠️ **Security note:** a plugin is a regular Python file that runs with
> full permissions on every render — there's no sandboxing. Only put
> plugins in this folder that you wrote yourself or fully trust, the same
> way you'd treat any script before running it. Never copy a plugin from
> an untrusted source without reading it first.

## ⚡ Performance

Claude Code starts a new process for every status line update, so startup
time is the whole cost of a render. Three things keep it low:

- **Bytecode cache.** `--setup` installs a launcher that *imports* the toolkit
  instead of running the `.py` file, so Python reuses its compiled bytecode
  rather than recompiling about 2,000 lines on every render.
- **Lazy imports.** Modules that only some commands need (`html`,
  `webbrowser`, `shutil`, `platform`, ...) are imported only by those
  commands. A test fails if a plain render imports any of them again.
- **No needless writes.** With `--track`, a render where the session's cost
  hasn't changed doesn't touch the disk.

Import plus render, measured in-process (median of 20 runs on one Windows
machine; absolute numbers vary by machine):

| Version | Time |
|---|---|
| 1.0.0 (runs the script file) | ~92 ms |
| History log, before lazy imports | ~84 ms |
| Now | **~25 ms** |

## 📁 Project layout

| File | Purpose |
|---|---|
| `statusline_toolkit.py` | The CLI, including the `--setup` installer. |
| `exchange_rate.json` | Bundled USD→currency rates, used until you have your own. |
| `sample_statusline_data.json` | Example payload for trying the tool offline. |
| `docs/screenshots/`, `docs/make_screenshots.py` | README screenshots, and the script that renders them from real toolkit output (needs Chrome). |
| `test_statusline_toolkit.py` | Unit tests. |
| `CHANGELOG.md` | What changed, release by release. |
| `LICENSE` | MIT license. |
| `pyproject.toml` | Packaging metadata, for `pip`/`pipx install`. |
| `.github/workflows/test.yml` | CI: runs the test suite on Linux/macOS/Windows for every push and PR. |

Everything in `~/.claude/statusline-toolkit/` (`usage_history.jsonl`,
`usage_dashboard.html`, `exchange_rate.json`), `settings.json.bak`, and
`~/.claude/statusline-toolkit.json` are all generated on demand — not
part of a fresh checkout, safe to delete anytime.

## 🧪 Tests

```bash
python -m unittest test_statusline_toolkit.py -v
```

Standard library `unittest` only — no test runner to install.

## ❓ Troubleshooting

**Start with `--doctor`.** It checks your Python, the `statusLine` entry in
`settings.json` (and that the interpreter and script it points at still
exist), your personal defaults file (unknown keys, invalid colors), your
exchange rates, your usage history, and every plugin. Plugins that are
skipped silently while rendering are explained here, with the error and
how long each one takes:

```bash
python statusline_toolkit.py --doctor
```

<details>
<summary><strong>"No input JSON received" / "Input is not valid JSON"</strong></summary>

Pass `--input sample_statusline_data.json` (or your own file), or pipe
valid JSON into stdin.
</details>

<details>
<summary><strong>Colors look garbled, or the gradient looks banded instead of smooth</strong></summary>

Your terminal doesn't support ANSI/truecolor — use `--no-color`, or run in
a modern terminal (Windows Terminal, a current PowerShell, most
Linux/macOS terminal apps).
</details>

<details>
<summary><strong>Windows: "python is not recognized..."</strong></summary>

Use the `py` launcher instead (`py statusline_toolkit.py ...`), or
reinstall Python with "Add python.exe to PATH" checked.
</details>

<details>
<summary><strong>"statusline-toolkit.exe is installed in ... which is not on PATH"</strong></summary>

A normal `pip install` warning on Windows when installing outside a
virtualenv — not a bug. Either reinstall with `pipx install
statusline-toolkit` (handles PATH for you), or just run
`python -m statusline_toolkit ...` instead of the bare `statusline-toolkit`
command; it works regardless of PATH.
</details>

<details>
<summary><strong>`--setup` didn't seem to take effect</strong></summary>

Restart Claude Code — `statusLine` config is only read at session start.
Then run `--doctor`, which checks the `statusLine` block in
`~/.claude/settings.json` for you.
</details>
