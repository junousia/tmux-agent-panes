"""Operator-only file exchange and foreground A2A server."""
import asyncio
import json
import os

from agent_panes.agents import cards, directory
from agent_panes.shared.errors import Failure, require


def register(methods):
    for action in ("import", "export", "serve"):
        sub = methods.add_parser(action, help=f"{action.capitalize()} an A2A card (operator only)")
        sub.add_argument("name")
        if action != "import":
            sub.add_argument("--port", type=int, default=8765)


def run(method, params, stdin, execute):
    require(not os.environ.get("HC_TERMINAL_ID"), "Use an operator shell outside Core.")
    name = params["name"]
    try:
        definitions = directory.definitions()
        if method == "import":
            require(name not in definitions, "Alias already configured.")
            return cards.store(name, json.loads(stdin()))
        require(name in definitions, "Unknown agent alias.")
        port = params["port"]
        document = cards.export(definitions[name], port)
    except ValueError as exc:
        raise Failure("invalid_request", str(exc)) from exc
    if method == "export":
        print(json.dumps(document, indent=2))
        return
    token = os.environ.pop("HR_A2A_TOKEN", "")
    require(len(token) >= 32 and token.isascii() and token.isprintable() and " " not in token,
            "Set HR_A2A_TOKEN to a random secret of at least 32 ASCII characters.")
    try:
        from agent_panes.agents.gateway import serve
    except ImportError as exc:
        raise Failure("unavailable", "Install a2a-sdk[http-server] 1.4.1 and uvicorn for this Python.") from exc
    entry = asyncio.run(execute("agent.card", {"name": name}))
    require(entry.get("address") and entry["role"] != "observer", "Choose a live non-observer mailbox.")
    serve(entry, document, token, execute, port)
