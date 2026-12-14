"""Small terminal driver for the native Agents popup."""
import asyncio
import codecs
import os
import re
import signal
import sys
import termios
import tty

from agent_panes.shared.formatting import text_width


RESET = "\033[0m"
SGR = re.compile(r"\033\[[0-9;:]{0,80}m")
CSI = re.compile(r"\033\[[0-9;<?]*[@-~]")
MOUSE = re.compile(r"\033\[<(\d+);(\d+);(\d+)([mM])")


def clipped(text, columns, color):
    """Keep printable cells and SGR only. Pane output must never move our cursor."""
    result = []
    pos = used = 0
    while pos < len(text) and used < columns:
        ch = text[pos]
        if ch == "\033":
            match = SGR.match(text, pos)
            if match:
                if color:
                    result.append(match[0])
                pos = match.end()
                continue
        pos += 1
        if not ch.isprintable():
            continue
        used += text_width(ch)
        if used <= columns:
            result.append(ch)
    return "".join(result)


class Screen:
    def __init__(self):
        self.events = asyncio.Queue()
        self.pending = ""
        self.escape = None
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.cells = {}

    def __enter__(self):
        self.loop = asyncio.get_running_loop()
        self.settings = termios.tcgetattr(0)
        tty.setraw(0)
        self.loop.add_reader(0, self.read)
        self.loop.add_signal_handler(signal.SIGWINCH, self.events.put_nowait, "resize")
        self.write("\033[?1049h\033[?25l\033[?1000h\033[?1006h")
        return self

    def __exit__(self, *exc):
        self.loop.remove_reader(0)
        self.loop.remove_signal_handler(signal.SIGWINCH)
        if self.escape:
            self.escape.cancel()
        termios.tcsetattr(0, termios.TCSANOW, self.settings)
        self.write(RESET + "\033[?1006l\033[?1000l\033[?25h\033[?1049l")

    @staticmethod
    def write(data):
        if data:
            sys.stdout.write(data)
            sys.stdout.flush()

    def read(self):
        data = os.read(0, 4096)
        if not data:
            self.events.put_nowait("\x03")
            self.loop.remove_reader(0)
            return
        if self.escape:
            self.escape.cancel()
        self.pending += self.decoder.decode(data)
        while self.pending:
            if self.pending.startswith("\033"):
                match = CSI.match(self.pending)
                if self.pending == "\033" or (self.pending.startswith("\033[") and not match):
                    self.escape = self.loop.call_later(.06, self.finish_escape)
                    return
                key = match[0] if match else self.pending[:2]
            else:
                key = self.pending[0]
            self.pending = self.pending[len(key):]
            self.events.put_nowait(key)

    def finish_escape(self):
        if self.pending == "\033":
            self.events.put_nowait("\033")
        self.pending = ""

    def paint(self, regions, reset=False):
        """Diff each column independently, including shortened or cleared rows."""
        out = []
        if reset:
            self.cells.clear()
            out.append("\033[2J")
        for x, y, width, lines in regions:
            for index, line in enumerate(lines):
                key = (x, y + index)
                if self.cells.get(key) != line:
                    self.cells[key] = line
                    out.append(f"\033[{key[1]+1};{x+1}H{RESET}\033[{width}X{line}{RESET}")
        self.write("".join(out))
