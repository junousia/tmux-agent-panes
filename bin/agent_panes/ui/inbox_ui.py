"""Attention inbox and history in a tmux popup."""
import asyncio
import os
from pathlib import Path
import subprocess as sp
import time

from agent_panes import LAUNCHER
from agent_panes.integrations.tmux.control import tmux
from agent_panes.shared.formatting import clean, picker_color, styled
from agent_panes.shared.ipc import attention as request_attention
from agent_panes.shared.ipc import bridge_request
from agent_panes.ui.picker import picker_palette
from agent_panes.shared.process import output


KIND_COLORS = {
    "ci": "1;33", "review": "1;36", "approval": "32",
    "permission": "1;33", "question": "1;36", "input": "1;33",
    "completion": "32", "error": "1;31", "exit": "2",
}
ACTIONS = {"ctrl-a": "ack", "ctrl-x": "dismiss", "ctrl-s": "snooze"}


def age_label(time_ms, now_ms):
    seconds = max(0, (now_ms - time_ms) // 1000)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


def inbox_rows(items, now_ms, color=True):
    rows = []
    for item in items:
        kind = clean(item["kind"])
        label = kind.ljust(10)
        if color and kind in KIND_COLORS:
            label = f"\x1b[{KIND_COLORS[kind]}m{label}\x1b[0m"
        agent = styled(item["name"] or item["address"], "1", color)
        checkout = clean(Path(item["cwd"]).name) or item["cwd"] or "/"
        availability = "checkout" if not item["address"] else "live" if item["live"] else "exited"
        details = f"{checkout} · {age_label(item['time_ms'], now_ms)} · {availability}"
        if item["state"] != "pending":
            details += f" · {item['state']}"
        until = item.get("snoozed_until", 0)
        if until * 1000 > now_ms:
            details += " · muted until " + time.strftime("%H:%M", time.localtime(until))
        detail = styled(details, "2", color)
        message = clean(item["message"])
        rows.append(f"{item['id']}\t{label}  {agent}  {detail}" + (f"  {message}" if message else ""))
    return "\n".join(rows) + ("\n" if rows else "")


def open_inbox(client, pid, source):
    tmux("display-popup", "-c", client, "-EE", "-w", "85%", "-h", "70%",
         "-b", "rounded", "-T", " Attention ",
         LAUNCHER, "pick-inbox", client, pid, source)


def choose_item(payload, history, query, notice, color, palette):
    now = int(time.time() * 1000)
    rows = inbox_rows(payload["items"], now, color)
    label = "History" if history else "Inbox"
    dnd = payload.get("dnd_until", 0)
    if dnd == -1 or dnd * 1000 > now:
        label += " · Do not disturb"
    if not rows:
        label += " · No history yet" if history else " · You're all caught up"
    header = (label + "\nEnter open · Ctrl-A ack · Ctrl-X dismiss · Ctrl-S snooze or wake\n"
              + "Ctrl-H " + ("inbox" if history else "history") + " · Ctrl-R refresh · Esc close")
    if notice:
        header += "\n" + clean(notice)
    env = {**os.environ, "SHELL": "/bin/sh", "FZF_DEFAULT_OPTS": "", "FZF_DEFAULT_OPTS_FILE": ""}
    result = sp.run(["fzf", "--ansi", f"--color={palette}", "--delimiter=\t", "--with-nth=2",
                     "--no-sort", "--layout=reverse", "--no-border", "--pointer=▌",
                     "--prompt=Search › ", "--header=" + header, "--print-query",
                     "--query=" + query, "--expect=ctrl-a,ctrl-x,ctrl-s,ctrl-h,ctrl-r"],
                    input=rows, stdout=sp.PIPE, text=True, env=env)
    if result.returncode == 130:
        return "", "", None
    if result.returncode != 1:
        result.check_returncode()
    query, _, rest = result.stdout.partition("\n")
    key, _, row = rest.partition("\n")
    if not key and not row:
        return "", "", None
    item_id = row.split("\t", 1)[0]
    return query, key, item_id


def pick_inbox(client, pid, source):
    try:
        native = (output("tmux", "show-option", "-gqv", "@agent-panes-ui") != "fzf"
                  and (bridge_request("capabilities") or {}).get("inbox_stream") == 1)
    except (OSError, ValueError):
        native = False
    if native:
        from agent_panes.ui.dashboard.inbox_dashboard import run
        live = output("tmux", "show-option", "-gqv", "@agent-panes-picker-live") != "off"
        return asyncio.run(run(client, pid, source, live))
    color = picker_color()
    palette = picker_palette(client) if color else "bw"
    history = False
    query = notice = ""
    while True:
        try:
            payload = request_attention("history" if history else "inbox")
        except (OSError, ValueError, sp.CalledProcessError) as error:
            payload = {"items": []}
            notice = str(error)
        query, key, item_id = choose_item(payload, history, query, notice, color, palette)
        if item_id is None:
            return
        if key == "ctrl-h":
            history = not history
            query = notice = ""
            continue
        if key == "ctrl-r":
            notice = ""
            continue
        item = next((item for item in payload["items"] if item["id"] == item_id), None)
        if not item:
            continue
        notice = perform(key, item, client, pid, source)
        if notice is None:
            return


def perform(key, item, client, pid, source):
    item_id = item["id"]
    try:
        if key == "ctrl-s":
            seconds = 0 if item.get("snoozed_until", 0) > time.time() else 600
            request_attention("snooze", id=item_id, seconds=seconds)
            notice = "Snoozed for 10 minutes" if seconds else "Snooze cleared"
        elif key in ACTIONS:
            request_attention(ACTIONS[key], id=item_id)
            notice = "Acknowledged" if key == "ctrl-a" else "Dismissed"
        elif item["live"]:
            if bridge_request("focus", client=client, pid=pid, source=source,
                              address=item["address"], item_id=item_id):
                return
            notice = "The Agent Panes bridge is unavailable. Press Ctrl-R to retry."
        else:
            notice = "This agent has exited." if item["address"] else "No agent linked to this checkout."
    except (OSError, ValueError, sp.CalledProcessError) as error:
        notice = str(error)

    return notice
