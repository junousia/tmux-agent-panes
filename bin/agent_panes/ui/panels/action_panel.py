"""Reusable keyboard and mouse controls for native action panels."""
from agent_panes.ui.components.text import fit, sgr
from agent_panes.ui.components.screen import MOUSE


class Panel:
    def visible_options(self):
        self.start = max(0, self.index - self.rows + 1)
        return enumerate(self.options[self.start:self.start + self.rows], self.start)

    def detail_page(self, lines):
        self.count = len(lines)
        self.index = min(self.index, max(0, self.count - self.rows))
        return lines[self.index:self.index + self.rows]

    def choices(self, width, color, highlight):
        body = []
        for i, (_, label) in self.visible_options():
            style = highlight if i == self.index else ("31" if label.startswith("failed ") else "")
            body.append(sgr(fit(("▌ " if i == self.index else "  ") + label, width), style, color))
        return body

    def paint(self, screen, width, height, color, accent, reset, head, sub, body, hint, footer):
        content = [sgr(fit(head, width), "1;" + accent, color), sgr(fit(sub, width), "2", color)]
        content.extend((body + [""] * self.rows)[:self.rows])
        content.extend([fit(self.notice or hint, width), sgr(fit(footer, width), accent, color)])
        screen.paint([(0, 0, width, content[:height])], reset)

    def activate(self, key, *, pan=True):
        count = len(self.options) if not self.lines else self.count
        mouse = MOUSE.fullmatch(key)
        if mouse:
            button, _, y = map(int, mouse.groups()[:3])
            if mouse[4] == "m":
                return
            if button in (64, 65):
                key = "\033[A" if button == 64 else "\033[B"
            elif not self.lines and button == 0 and 0 <= y - 3 < self.rows and self.start + y - 3 < count:
                self.index = self.start + y - 3
                return
        if key in ("\033[A", "\033[B", "\033[5~", "\033[6~"):
            step = self.rows if key.endswith("~") else 1
            delta = step if key.endswith(("B", "6~")) else -step
            self.index = max(0, min(count - (self.rows if self.lines else 1), self.index + delta))
        elif self.lines and pan and key in ("\033[C", "\033[D"):
            limit = max(map(len, self.lines), default=0)
            self.offset = max(0, min(limit - 1, self.offset + (16 if key.endswith("C") else -16)))
        return not self.lines and key == "\r" and bool(count)
