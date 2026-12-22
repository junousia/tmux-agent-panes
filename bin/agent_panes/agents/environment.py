"""Resolve named shell exports only in the invoking launch client."""
import os
import re
from urllib.parse import urlsplit


def validate(names):
    if not isinstance(names, list):
        raise ValueError("Expected env to be an array of variable names.")
    for name in names:
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ValueError("Pass an exported variable name, not NAME=value.")
        if name.startswith("HC_") or name in {
            "TMUX", "TMUX_PANE", "PWD", "HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME",
        }:
            raise ValueError(f"{name} belongs to the terminal or mailbox identity.")
        if re.search(r"(?:^|_)(?:API_KEY|TOKEN|PASSWORD|SECRET|PRIVATE_KEY|SECRET_ACCESS_KEY)$", name, re.I):
            raise ValueError(f"Core saves overrides on disk. Configure {name} through the agent's credential provider.")


def resolve(forward, profile, extra):
    """Global exports are optional. Explicit profile and CLI names are required."""
    required = [*(profile or {}).get("env", []), *extra]
    validate(required)
    overrides = {}
    for name in dict.fromkeys([*forward, *required]):
        if name not in os.environ:
            if name in required:
                raise ValueError(f"Export {name} in the launching shell before running hr.")
            continue
        value = os.environ[name]
        if re.match(r"^[a-z][a-z0-9+.-]*://", value.lstrip(), re.I):
            try:
                url = urlsplit(value)
                unsafe = url.username is not None or url.query or url.fragment
            except ValueError:
                unsafe = True
            if unsafe:
                raise ValueError(f"Core saves overrides on disk. Use a URL without credentials, "
                                 f"query or fragment for {name}.")
        overrides[name] = value
    return overrides
