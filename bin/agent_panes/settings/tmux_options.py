"""Reapply only saved overrides. Never source user-supplied shell fragments."""
import json
import re
import shlex
import subprocess

from agent_panes import LAUNCHER
from agent_panes.agents.profiles import config_path
from agent_panes.settings import files
from agent_panes.shared.formatting import sgr_color

KEYS = {"agents-key": ("Agents", "A"), "attention-key": ("Needs input", "M-a"),
        "inbox-key": ("Inbox", "M-i"), "back-key": ("Go back", "M-b"), "monitor-key": ("Monitor", "W")}
ALERTS = {"toasts": "All notifications", "toast-input": "Needs input", "toast-turn": "Turn finished",
          "toast-exit": "Normal exit", "toast-error": "Errors", "toast-forge": "Reviews and CI"}
STYLE = {"monitor-waiting-color": ("Waiting color", "yellow"), "monitor-working-color": ("Working color", "cyan")}
CHOICES = {**{k: ("on", "off") for k in ALERTS}, "toast-style": ("auto", "status"),
           "group": ("status", "workspace", "repository", "none"), "preview-live": ("off", "on")}
PREFIX = "@agent-panes-"
ARGS = "#{q:client_name} #{client_pid} #{q:pane_id}"


def tmux(*args):
    result = subprocess.run(["tmux", *args], capture_output=True, text=True, timeout=5)
    if result.returncode:
        raise ValueError(result.stderr.strip() or "Cannot reach tmux.")
    return result.stdout.strip()


def validate(key, value):
    if not isinstance(value, str):
        raise ValueError("Expected text.")
    if key in KEYS:
        if not re.fullmatch(r"off|(?:M-)?(?:[a-zA-Z0-9]|F(?:[1-9]|1[0-2])|C-[a-z]|Space|Tab|Up|Down|Left|Right)", value):
            raise ValueError("Use a letter, digit, F1–F12, C-g, M-g, arrow, Space, Tab or off.")
    elif key in STYLE:
        if not sgr_color(value, ""):
            raise ValueError("Use a color name, #rrggbb or colour0–colour255.")
    elif key not in CHOICES or value not in CHOICES[key]:
        raise ValueError(f"Unknown option or value for {key}.")


def path():
    return config_path().with_name("tmux.json")


def saved(raw):
    options = {} if raw is None else json.loads(raw)
    if not isinstance(options, dict):
        raise ValueError("Expected an object in tmux.json.")
    for key, value in options.items():
        validate(key, value)
    return options


def load(ignore_saved=False):
    raw = None if ignore_saved else files.read(path())
    keys = [*KEYS, *CHOICES, *STYLE]
    fields = "|".join("#{" + PREFIX + k + "}" for k in keys)
    current = tmux("display-message", "-p", fields).split("|")
    if len(current) != len(keys):
        raise ValueError("Unexpected tmux options.")
    defaults = {k: v[1] for k, v in {**KEYS, **STYLE}.items()}
    defaults.update({k: v[0] for k, v in CHOICES.items()})
    return raw, {**defaults, **{k: v for k, v in zip(keys, current) if v}, **saved(raw)}


def command(key, launcher):
    action = "open-inbox" if key == "inbox-key" else key[:-4]
    return f"{shlex.quote(launcher)} {action} {ARGS}"


def ownership(launcher):
    owners = {}
    actions = {command(k, launcher): k for k in KEYS}
    for line in tmux("list-keys", "-T", "prefix").splitlines():
        try:
            parts = shlex.split(line)
            pos = parts.index("prefix") + 1
        except ValueError:
            continue
        if len(parts) > pos:
            owners[parts[pos]] = (actions.get(parts[-1]) if parts[pos+1:-1] == ["run-shell", "-b"] else None)
    return owners


def apply(values, changes, launcher, startup=False):
    keys = [k for k in KEYS if startup or k in changes]
    commands = []
    if keys:
        owners = ownership(launcher)
        for k in keys:
            value = values[k]
            if value == "off":
                continue
            if value in (values[other] for other in KEYS if other != k):
                if not startup:
                    raise ValueError(f"{value} is already assigned to another Agent Panes action.")
            if value in owners and owners[value] != k:
                if not startup:
                    raise ValueError(f"Prefix + {value} is already in use. Choose another shortcut.")
                # A user's binding may have changed since they saved preferences.
                # Preserve it even on a later plugin reload.
                tmux("display-message", "-l", f"Agent Panes skipped occupied prefix key {value}. Open hr setup.")
                continue
            if value == ";" or "\0" in value:
                raise ValueError("Invalid tmux shortcut.")
            commands.append(["bind-key", "-T", "prefix", "--", value, "run-shell", "-b", command(k, launcher)])
        for old, owner in owners.items():
            if owner in keys and values[owner] != old:
                commands.insert(0, ["unbind-key", "-T", "prefix", "--", old])
    for key, value in changes.items():
        if key not in KEYS:
            commands.append(["set-option", "-g", PREFIX + key, value])
    if commands:
        tmux(*[x for cmd in commands for x in [*cmd, ";"]][:-1])


def save(raw, original, changes):
    for k, v in changes.items():
        validate(k, v)
    with files.editing(path(), raw):
        launcher = tmux("show-options", "-gqv", PREFIX + "launcher")
        if not launcher:
            raise ValueError("Load tmux-agent-panes in this tmux server first.")
        _, current = load()
        if current != original:
            raise ValueError("Options changed. Reopen this page.")
        merged = {**saved(raw), **changes}
        apply({**current, **changes}, changes, launcher)
        try:
            files.replace(path(), (json.dumps(merged, indent=2) + "\n").encode())
        except OSError:
            apply(original, {k: original[k] for k in changes}, launcher)
            raise


def install():
    try:
        raw, values = load()
    except (OSError, ValueError) as error:
        tmux("display-message", "-l", f"Agent settings · {error}")
        raw, values = load(ignore_saved=True)
    apply(values, saved(raw), LAUNCHER, startup=True)
