"""Validate the public request envelope before resolving a handler."""
import os
import re

from agent_panes.api.registry import METHODS
from agent_panes.shared.errors import require


def validate(method, params):
    require(isinstance(method, str) and method in METHODS, "Unknown method. Run hr capabilities.")
    required, optional = METHODS[method]
    require(isinstance(params, dict) and set(required) <= params.keys() <= set(required + optional),
            f"Invalid parameters for {method}. Run hr capabilities.")
    if "address" in required:
        address = params["address"]
        require(isinstance(address, str) and re.fullmatch(r"t[0-9a-z]+", address), "Expected a local Core address.")
    for key, low, high in (("timeout", 1, 3600), ("lines", 0, 1000), ("created_ms", 0, 2**64-1)):
        if key in params:
            require(type(params[key]) is int and low <= params[key] <= high, f"Invalid {key}.")
    for field in ("trigger_id", "workflow_id", "schedule_id", "task_id", "run_id", "key"):
        if field in params:
            require(isinstance(params[field], str) and re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", params[field]),
                    f"Invalid {field}.")
    if method in ("start", "task.create"):
        argv = params["argv"]
        require(isinstance(argv, list) and argv and all(isinstance(a, str) and "\0" not in a for a in argv)
                and argv[0], "Provide a program and argument array.")
        cwd = params.get("cwd", os.getcwd())
        require(isinstance(cwd, str) and "\0" not in cwd and os.path.isdir(cwd), "Invalid working directory.")
    if method == "send":
        text = params["text"]
        require(isinstance(text, str) and text.strip() and len(text) <= 16000
                and all(c.isprintable() or c in "\n\t" for c in text), "Expected 1–16000 characters of text.")
        require(type(params.get("wait", False)) is bool, "wait must be boolean.")
        require("timeout" not in params or params.get("wait"), "A send timeout requires wait.")
