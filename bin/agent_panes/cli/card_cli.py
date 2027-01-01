"""Operator-only public agent metadata exchange."""
import json
import os

from agent_panes.agents import cards, directory
from agent_panes.shared.errors import Failure, require


def register(methods):
    for action in ("import", "export"):
        sub = methods.add_parser(action, help=f"{action.capitalize()} local card metadata (operator only)")
        sub.add_argument("name")


def run(method, params, stdin):
    require(not os.environ.get("HC_TERMINAL_ID"), "Use an operator shell outside Core.")
    name = params["name"]
    try:
        definitions = directory.definitions()
        if method == "import":
            require(name not in definitions, "Alias already configured.")
            return cards.store(name, json.loads(stdin()))
        require(name in definitions, "Unknown agent alias.")
        print(json.dumps(definitions[name], indent=2))
    except ValueError as exc:
        raise Failure("invalid_request", str(exc)) from exc
