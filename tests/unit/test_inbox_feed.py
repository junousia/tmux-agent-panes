"""Private inbox subscriptions coalesce changes and release idle clients."""
import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin"))
from agent_panes.bridge.subscriptions import InboxFeed, INBOX_STREAM


class InboxStreamTest(unittest.IsolatedAsyncioTestCase):
    async def test_coalesces_writes_and_releases_idle_listener(self):
        feed = InboxFeed(Mock(stopping=asyncio.Event()))
        reader = asyncio.StreamReader()
        frames = asyncio.Queue()
        writer = Mock(write=frames.put_nowait, drain=AsyncMock())
        with patch("agent_panes.bridge.subscriptions.MIN_INTERVAL", 0.01):
            task = asyncio.create_task(feed.serve(reader, writer, INBOX_STREAM))
            await asyncio.wait_for(frames.get(), 1)
            for _ in range(100):
                feed.invalidate()
            await asyncio.wait_for(frames.get(), 1)
            await asyncio.sleep(.04)
            self.assertTrue(frames.empty())
            reader.feed_eof()
            await asyncio.wait_for(task, 1)
            self.assertEqual(feed.subscribers, 0)
            self.assertFalse(feed.listeners)
            self.assertEqual(feed.frames, 2)
