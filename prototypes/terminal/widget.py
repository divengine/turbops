# SPDX-License-Identifier: GPL-3.0-or-later
"""A throwaway terminal widget. It knows a channel and an emulator, never SSH.

A channel has: async read() -> bytes (empty at the end), write(bytes), resize(cols, rows), async close().
"""
import asyncio

from rich.text import Text
from textual.widget import Widget

SLICE = 16384  # fed at once, so that keys are answered in between


class TerminalView(Widget, can_focus=True):
    def __init__(self, channel, emulator):
        super().__init__()
        self.channel, self.emulator, self.received, self.pumping, self.sent = channel, emulator, 0, None, 0

    def on_mount(self):
        self.pumping = asyncio.create_task(self.pump())

    async def pump(self):
        while data := await self.channel.read():
            for i in range(0, len(data), SLICE):
                self.emulator.feed(data[i:i + SLICE])
                replies = self.emulator.replies[self.sent:]
                self.sent += len(replies)
                for r in replies:
                    self.channel.write(r)
                self.refresh()
                await asyncio.sleep(0)
            self.received += len(data)

    def render(self):
        return Text(self.emulator.text(), no_wrap=True)

    def on_resize(self, event):
        if event.size.width and event.size.height:
            self.emulator.resize(event.size.width, event.size.height)
            self.channel.resize(event.size.width, event.size.height)

    def on_key(self, event):
        if event.key.startswith("ctrl+") and len(event.key) == 6:
            self.channel.write(bytes([ord(event.key[-1]) & 31]))
        elif event.key == "enter":
            self.channel.write(b"\r")
        elif event.character:
            self.channel.write(event.character.encode())
        event.stop()
        event.prevent_default()

    def on_paste(self, event):
        # Marked as a paste; an end mark inside the text cannot break out, and nothing presses Enter.
        self.channel.write(b"\x1b[200~" + event.text.replace("\x1b", "").encode() + b"\x1b[201~")

    async def on_unmount(self):
        if self.pumping:
            self.pumping.cancel()
            await asyncio.gather(self.pumping, return_exceptions=True)
        await self.channel.close()
