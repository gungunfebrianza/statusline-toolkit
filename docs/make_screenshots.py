"""Render real statusline-toolkit output into PNG screenshots for the README.

usage: python make_screenshots.py REPO_DIR OUT_DIR CHROME_EXE
"""
import builtins
import contextlib
import datetime
import html
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

REPO, OUT, CHROME = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
sys.path[:] = [str(REPO)] + [p for p in sys.path if p]
os.environ["COLORTERM"] = "truecolor"
os.environ.pop("NO_COLOR", None)
import statusline_toolkit as st  # noqa: E402

OUT.mkdir(parents=True, exist_ok=True)
WORK = Path(tempfile.mkdtemp())

BASIC = {30: "#3c3c3c", 31: "#dc3545", 32: "#2ecc40", 33: "#ffc107", 34: "#4287f5",
         35: "#bf5af2", 36: "#00bcd4", 37: "#e6e6e6", 90: "#8c8c8c"}
SGR = re.compile(r"\033\[([0-9;]*)m")
OSC8 = re.compile(r"\033\]8;[^\033\a]*(?:\033\\|\a)")


def ansi_to_html(text: str) -> str:
    text = OSC8.sub("", text)
    out, pos, open_span = [], 0, False
    for m in SGR.finditer(text):
        out.append(html.escape(text[pos:m.start()]))
        pos = m.end()
        codes = [int(c) for c in m.group(1).split(";") if c]
        if open_span:
            out.append("</span>")
            open_span = False
        color = None
        if codes[:2] == [38, 2]:
            color = "#%02x%02x%02x" % tuple(codes[2:5])
        elif codes and codes[0] in BASIC:
            color = BASIC[codes[0]]
        if color:
            out.append(f'<span style="color:{color}">')
            open_span = True
    out.append(html.escape(text[pos:]))
    if open_span:
        out.append("</span>")
    return "".join(out)


def capture(argv=None, func=None):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            if func:
                func()
            else:
                st.main(argv)
        except SystemExit:
            pass
    return buf.getvalue().rstrip("\n")


def anonymize(text: str) -> str:
    pairs = ((WORK, "~/.claude"), (REPO, "<install dir>"), (Path.home(), "~"))
    for real, shown in pairs:
        for form in (str(real), real.as_posix()):
            text = text.replace(form, shown)
    # Windows separators inside the anonymized paths only (JSON escapes like \" must survive)
    return re.sub(r"(~|<install dir>)([\\/][^\s\"']*)", lambda m: m.group(1) + m.group(2).replace("\\", "/"), text)


TERMINAL_CSS = """
body { margin: 0; padding: 28px; background: #0d1117; display: inline-block; }
.win { background: #161b22; border-radius: 12px; box-shadow: 0 18px 50px rgba(0,0,0,.55);
       border: 1px solid #30363d; overflow: hidden; }
.bar { background: #21262d; padding: 10px 14px; display: flex; align-items: center; gap: 8px;
       font: 12px -apple-system, "Segoe UI", sans-serif; color: #8b949e; }
.dot { width: 12px; height: 12px; border-radius: 50%; display: inline-block; }
.title { margin-left: 10px; }
pre { margin: 0; padding: 16px 20px 18px; color: #c9d1d9; white-space: pre-wrap; overflow-wrap: anywhere;
      font: 14px/1.55 "Cascadia Mono", "Cascadia Code", Consolas, "DejaVu Sans Mono", monospace; }
.cmd { color: #7ee787; } .prompt { color: #8b949e; }
"""


CHAR_W, LINE_H, MAX_COLS = 8.5, 21.7, 132


def terminal_size(blocks: list) -> tuple:
    lines = []
    for command, output in blocks:
        if command:
            lines.append("$ " + command)
        if output:
            lines.extend(SGR.sub("", OSC8.sub("", output)).split("\n"))
    cols = min(max(len(line) for line in lines), MAX_COLS)
    rows = sum(max(1, -(-len(line) // MAX_COLS)) for line in lines)
    return int(56 + 40 + cols * CHAR_W + 6), int(56 + 37 + 34 + rows * LINE_H + 6)


def terminal_page(title: str, blocks: list) -> str:
    body = []
    for command, output in blocks:
        if command:
            body.append(f'<span class="prompt">$ </span><span class="cmd">{html.escape(command)}</span>')
        if output:
            body.append(ansi_to_html(output))
    content = "\n".join(body)
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>{TERMINAL_CSS}</style></head>
<body><div class="win"><div class="bar"><span class="dot" style="background:#ff5f56"></span>
<span class="dot" style="background:#ffbd2e"></span><span class="dot" style="background:#27c93f"></span>
<span class="title">{html.escape(title)}</span></div><pre>{content}</pre></div></body></html>"""


def shoot_terminal(name: str, title: str, blocks: list) -> None:
    width, height = terminal_size(blocks)
    shoot(name, terminal_page(title, blocks), width, height)


def shoot(name: str, page: str, width: int, height: int, dark: bool = False) -> None:
    src = WORK / f"{name}.html"
    src.write_text(page, encoding="utf-8")
    target = OUT / f"{name}.png"
    args = [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=2",
            f"--window-size={width},{height}", f"--screenshot={target}", src.as_uri()]
    if dark:
        args.insert(1, "--force-dark-mode")
    subprocess.run(args, check=True, capture_output=True, timeout=60)
    print("wrote", target)


def payload(pct, cost, ms, five, seven, model="Claude Sonnet 5", project="my-project", added=156, removed=23):
    return {**st.DEMO_PAYLOAD, "model": {"display_name": model}, "workspace": {"current_dir": f"/home/you/{project}"},
            "cost": {"total_cost_usd": cost, "total_duration_ms": ms, "total_lines_added": added,
                     "total_lines_removed": removed},
            "context_window": {"used_percentage": pct},
            "rate_limits": {"five_hour": {"used_percentage": five}, "seven_day": {"used_percentage": seven}}}


# 1. Hero: the line filling up, green -> amber -> red
hero = []
for p in (payload(12, 0.0412, 95_000, 6, 18, added=12, removed=1),
          payload(58, 0.8731, 1_540_000, 41, 47, model="Claude Opus 5", project="api-server", added=402, removed=88),
          payload(91, 3.2155, 4_210_000, 86, 63, model="Claude Opus 5", project="api-server", added=1288, removed=342)):
    hero.append((None, st.render_summary_line(p, "IDR", 18407, True, None)))
shoot_terminal("hero", "Claude Code status line  ·  as a session fills its context", hero)

# 2. --preview
preview = capture(["--preview", "--currency", "IDR", "--config", str(WORK / "none.json")])
shoot_terminal("preview", "statusline-toolkit --preview", [("statusline-toolkit --preview --currency IDR", preview)])

# 3. Demo history -> --stats, --session, dashboard
history = WORK / "statusline-toolkit" / "usage_history.jsonl"
sessions = [
    ("7f3a9c21e0b4", "Claude Opus 5", "api-server", [(5, 9, 0.4), (5, 11, 1.9), (5, 16, 3.1)]),
    ("b21c44d08e9f", "Claude Sonnet 5", "web-app", [(6, 10, 0.3), (6, 14, 0.9)]),
    ("c9e1f0a2b377", "Claude Opus 5", "api-server", [(7, 22, 1.2), (7, 23, 2.4), (8, 0, 2.9), (8, 1, 3.6)]),
    ("d04b7e6aa1c2", "Claude Sonnet 5", "docs-site", [(8, 15, 0.5), (8, 17, 1.1)]),
    ("e5a8d3c91f60", "Claude Haiku 5", "web-app", [(9, 9, 0.08), (9, 12, 0.21)]),
    ("f61d2b9e7c05", "Claude Sonnet 5", "api-server", [(10, 10, 0.7), (10, 16, 2.2)]),
    ("a0c7e4f19b83", "Claude Opus 5", "web-app", [(11, 9, 1.1), (11, 13, 2.8), (11, 18, 4.4)]),
    ("3e9b1d7f2a46", "Claude Sonnet 5", "docs-site", [(12, 10, 0.4), (12, 15, 1.35)]),
]
for sid, model, project, points in sessions:
    for day, hour, cost in points:
        st.record_session(history, {"session_id": sid, "model": {"display_name": model},
                                    "workspace": {"current_dir": f"/home/you/{project}"},
                                    "cost": {"total_cost_usd": cost}},
                          now=datetime.datetime(2026, 12, day, hour, 0, 0))
common = ["--history-file", str(history), "--config", str(WORK / "none.json")]
stats = capture(["--stats", "--currency", "IDR"] + common)
listing = capture(["--session"] + common)
detail = capture(["--session", "c9e1", "--currency", "IDR"] + common)
shoot_terminal("session", "statusline-toolkit --session", [
    ("statusline-toolkit --session", listing),
    ("", ""),
    ("statusline-toolkit --session c9e1 --currency IDR", detail),
])
shoot_terminal("stats", "statusline-toolkit --stats", [("statusline-toolkit --stats --currency IDR", stats)])

dash_html = st.build_dashboard_html(st.history_slices(st.read_history_events(history)), currency="IDR", rate=18407,
                                    generated_at=datetime.datetime(2026, 12, 12, 18, 0))
shoot("dashboard", dash_html, 900, 1100, dark=True)

# 4. --doctor on a fresh setup with one broken plugin
settings = WORK / "settings.json"
plugins = WORK / "statusline-plugins"
plugins.mkdir()
(plugins / "git_branch.py").write_text("def segment(data, use_color):\n    return '(main)'\n")
(plugins / "weather.py").write_text("import requests_that_is_not_installed\n")
config = WORK / "statusline-toolkit.json"
config.write_text(json.dumps({"currency": "IDR", "track": True, "bar_style": "blocks", "colours": {"model": "cyan"}}))
with contextlib.redirect_stdout(io.StringIO()):
    st.install_statusline(settings, assume_yes=True, currency="IDR", track=True)
doctor = capture(["--doctor", "--settings-file", str(settings), "--config", str(config), "--history-file", str(history),
                  "--plugins-dir", str(plugins), "--width", "120"])
doctor = anonymize(doctor)
shoot_terminal("doctor", "statusline-toolkit --doctor", [("statusline-toolkit --doctor", doctor)])

# 5. The --setup wizard, with scripted answers echoed like a real terminal
answers = iter(["EUR", "0.86", "1", "y", "y", ""])


def fake_input(prompt=""):
    answer = next(answers)
    print(f"{prompt}{answer}")
    return answer


WORK2 = Path(tempfile.mkdtemp())
wizard_rates = WORK2 / "statusline-toolkit" / "exchange_rate.json"
with patch.object(builtins, "input", fake_input), patch.object(st, "USER_RATE_FILE", wizard_rates):
    wizard = capture(func=lambda: st.run_setup_wizard(WORK2 / "settings.json", wizard_rates, True))
for form in (str(WORK2), WORK2.as_posix()):
    wizard = wizard.replace(form, str(WORK))
wizard = anonymize(wizard)
shoot_terminal("setup", "statusline-toolkit --setup", [("statusline-toolkit --setup", wizard)])
