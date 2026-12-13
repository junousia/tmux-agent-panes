"""Publish a stable picker title independently for each busy terminal."""
import asyncio


TITLE_QUIET_SECONDS = 0.75


class PickerTitles:
    def __init__(self, notify):
        self.notify = notify
        self.visible = {}
        self.pending = {}
        self.deadlines = {}

    def reset(self, terminals=()):
        for task in self.pending.values():
            task.cancel()
        self.pending.clear()
        self.deadlines.clear()
        self.visible = {t["address"]: t.get("title") for t in terminals}

    def replace(self, address, terminal):
        self.cancel(address)
        if terminal is None:
            self.visible.pop(address, None)
        else:
            self.visible[address] = terminal.get("title")

    def cancel(self, address):
        self.deadlines.pop(address, None)
        task = self.pending.pop(address, None)
        if task:
            task.cancel()

    def update(self, address, terminal):
        if self.visible.get(address) == terminal.get("title"):
            self.cancel(address)
            return
        self.deadlines[address] = asyncio.get_running_loop().time() + TITLE_QUIET_SECONDS
        if address not in self.pending:
            self.pending[address] = asyncio.create_task(self.settle(address, terminal))

    async def settle(self, address, terminal):
        loop = asyncio.get_running_loop()
        while self.deadlines[address] > loop.time():
            await asyncio.sleep(self.deadlines[address] - loop.time())
        self.deadlines.pop(address)
        self.pending.pop(address)
        self.visible[address] = terminal.get("title")
        await self.notify()
