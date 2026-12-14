"""fzf rows, preview, and live updates for agent terminals."""
import asyncio
import os
from pathlib import Path
import re
import subprocess as sp
import tempfile
import time

from agent_panes import LAUNCHER
from agent_panes.integrations.workspaces.checkouts import in_checkout
from agent_panes.shared.process import output
from agent_panes.integrations.herdr.core import agent_name, blocked
from agent_panes.shared.formatting import clean, picker_color, short_path, styled
from agent_panes.shared.ipc import request, socket_path
from agent_panes.ui.live_picker import run_live
from agent_panes.bridge.subscriptions import PICKER_API
from agent_panes.ui.preview_cache import configure_preview, preview_key


STATE_COLORS = {"blocked": "1;33", "working": "36", "done": "32", "error": "1;31"}
LIVE_REFRESH_INTERVAL = 0.5


def queue_row(t, now_ms, color=False):
    status = t.get("status") or {}
    state = clean(status.get("state") or "live")
    label = state.ljust(8)
    if color and state in STATE_COLORS:
        label = f"\x1b[{STATE_COLORS[state]}m{label}\x1b[0m"
    checkout = Path(t["cwd"]).name or "/"
    parts = [checkout]
    if blocked(t) and t.get("status_ms") is not None:
        seconds = max(0, (now_ms - t["status_ms"]) // 1000)
        age = f"{seconds}s" if seconds < 60 else f"{seconds // 60}m"
        parts.append(f"waiting {age}")
    parts.extend([status.get("kind"), status.get("msg"), status.get("title") or t.get("title"),
                  short_path(t["cwd"])])
    details = " · ".join(part for part in parts if part)
    return f"{t['address']}\t{label}  {clean(agent_name(t))}  {styled(details, '2', color)}"


def picker_rows(terms, attention, color, *, keys=False):
    now_ms = int(time.time() * 1000)
    waiting = sorted((t for t in terms if blocked(t)), key=lambda t: t.get("status_ms") or now_ms)
    ordered = waiting if attention else waiting + [t for t in terms if not blocked(t)]
    return "".join(queue_row(t, now_ms, color) + ("\t" + preview_key(t) if keys else "") + "\n"
                   for t in ordered)


def follow_picker(attention):
    path = Path(os.environ["AGENT_PANES_ROWS"])
    previous = path.read_text()
    cwd = os.environ.get("AGENT_PANES_CHECKOUT")
    color = picker_color()
    revision = None
    address = socket_path()
    while address:
        # A burst of Core events needs one current snapshot. This also paces
        # reloads across successive fzf load handlers, which run as new jobs.
        time.sleep(LIVE_REFRESH_INTERVAL)
        try:
            snapshot = request(address, "wait", revision=revision)
        except (OSError, ValueError):
            time.sleep(1)
            address = socket_path()
            revision = None
            continue
        revision = snapshot["revision"]
        terms = [t for t in snapshot["terminals"] if in_checkout(t, cwd)]
        rows = picker_rows(terms, attention, color)
        if rows != previous:
            pending = path.with_suffix(".new")
            pending.write_text(rows)
            pending.replace(path)
            print('reload-sync(cat "$AGENT_PANES_ROWS")')
            return


def supports_live_picker():
    # 0.73 fixes reload actions dropped by bg-transform in earlier versions.
    version = re.match(r"(\d+)\.(\d+)", output("fzf", "--version"))
    return bool(version and tuple(map(int, version.groups())) >= (0, 73))


def picker_palette(client):
    features = output("tmux", "display-message", "-p", "-c", client,
                      "#{client_termfeatures}|#{client_termname}")
    tier = "rgb" if "RGB" in features else "256" if "256" in features else "ansi"
    names = ("accent", "muted", "surface")
    fields = "|".join(f"#{{@axolotl-pal-{tier}-{name}}}" for name in names)
    accent, muted, surface = output("tmux", "display-message", "-p", "-c", client, fields).split("|")
    ansi = ("black", "red", "green", "yellow", "blue", "magenta", "cyan", "white")
    def fzf_color(value, fallback):
        if value in ansi:
            return str(ansi.index(value))
        if value.startswith("bright") and value[6:] in ansi:
            return str(8 + ansi.index(value[6:]))
        if re.fullmatch(r"#[a-fA-F0-9]{6}", value):
            return value
        index = re.fullmatch(r"colou?r([0-9]{1,3})", value)
        return index[1] if index else fallback

    accent = fzf_color(accent, "3")
    muted = fzf_color(muted, "8")
    surface = fzf_color(surface, "-1")
    return (f"bg+:{surface},fg+:-1,hl:{accent},hl+:{accent},pointer:{accent},prompt:{accent},"
            f"header:{muted},info:{muted},border:{muted}")


def choose(terms, attention, track, client, cwd):
    color = picker_color()
    palette = picker_palette(client) if color else "bw"
    endpoint = socket_path()
    connected = bool(endpoint)
    cmd = ["fzf", "--ansi", f"--color={palette}", "--delimiter=\t", "--with-nth=2",
           "--no-sort", "--layout=reverse", "--no-border", "--pointer=▌", "--prompt=Search › ",
           "--header=" + ((clean(short_path(cwd)) + " · ") if cwd else "")
           + "Enter open · " + ("Ctrl-S split · " if connected else "") + "Ctrl-/ preview",
           "--bind=ctrl-/:toggle-preview",
           "--preview-window=right,45%,border-left,nowrap,<44(down,45%,border-top,nowrap)"]
    if connected:
        cmd.append("--expect=ctrl-s")
    env = {**os.environ, "SHELL": "/bin/sh", "FZF_DEFAULT_OPTS": "", "FZF_DEFAULT_OPTS_FILE": "",
           "AGENT_PANES_BIN": LAUNCHER, "AGENT_PANES_CHECKOUT": cwd or "", "AGENT_PANES_CLIENT": client}
    with tempfile.TemporaryDirectory(prefix="agent-panes-") as directory:
        live = track and connected
        try:
            streaming = live and request(endpoint, "capabilities").get("picker_api") == PICKER_API
        except (OSError, ValueError):
            streaming = False
        rows = picker_rows(terms, attention, color, keys=streaming)
        if streaming:
            configure_preview(cmd, env, directory)

            def render(terminals):
                scoped = [t for t in terminals if in_checkout(t, cwd)]
                return picker_rows(scoped, attention, color, keys=True)

            result = asyncio.run(run_live(cmd, env, rows, directory, endpoint, render))
        elif live:
            path = Path(directory) / "rows"
            path.write_text(rows)
            env["AGENT_PANES_ROWS"] = str(path)
            scope = "attention" if attention else "agents"
            cmd.extend(["--track", "--id-nth=1", "--bind",
                        f'load:bg-transform:"$AGENT_PANES_BIN" follow-picker {scope}'])
        if not streaming:
            cmd.extend(["--bind=ctrl-r:refresh-preview",
                        '--preview="$AGENT_PANES_BIN" preview-agent {1} "$AGENT_PANES_CLIENT"'])
            result = sp.run(cmd, input=rows, stdout=sp.PIPE, text=True, env=env)
    if result.returncode in (1, 130):
        return None
    result.check_returncode()
    key, _, row = result.stdout.partition("\n") if connected else ("", "", result.stdout)
    return row.split("\t", 1)[0], key == "ctrl-s"
