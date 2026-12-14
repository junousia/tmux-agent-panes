"""Validated user-facing names for local Core terminals."""
import re
import unicodedata

from agent_panes.shared.formatting import clean


MAX_NAME_LENGTH = 48
ANSI_ESCAPE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)|[@-_])")


class Names:
    """Store address-to-display-name aliases independently of Core metadata."""

    def __init__(self, aliases=None):
        self.aliases = {}
        for address, name in (aliases or {}).items():
            self.set(address, name)

    def set(self, address, name):
        address = self._address(address)
        if name is None:
            self.aliases.pop(address, None)
            return None
        if not isinstance(name, str):
            raise ValueError("Agent name must be text")
        # Remove terminal control and formatting characters before normalizing
        # whitespace so user input can never manipulate a tmux UI.
        name = ANSI_ESCAPE.sub("", name)
        printable = "".join(char for char in name
                            if char.isprintable() and unicodedata.category(char) not in ("Cc", "Cf", "Cs"))
        value = clean(printable)
        if not value:
            raise ValueError("Agent name must contain a visible character")
        if len(value) > MAX_NAME_LENGTH:
            raise ValueError(f"Agent name must be at most {MAX_NAME_LENGTH} characters")
        self.aliases[address] = value
        return value

    def apply(self, terminal):
        alias = self.aliases.get(self._address(terminal["address"]))
        if alias is None:
            terminal.pop("display_name", None)
        else:
            terminal["display_name"] = alias
        return terminal

    @staticmethod
    def _address(address):
        if not isinstance(address, str) or not address or "/" in address:
            raise ValueError("Agent address must be a non-empty local Core address")
        if any(not char.isprintable() or unicodedata.category(char) in ("Cc", "Cf", "Cs")
               for char in address):
            raise ValueError("Agent address contains a control character")
        return address
