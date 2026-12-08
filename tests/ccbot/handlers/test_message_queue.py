"""Tests for message_queue — thinking held back and merged into one message."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from ccbot.handlers import message_queue as mq
from ccbot.handlers.message_queue import MessageTask
from ccbot.transcript_parser import TranscriptParser

USER = 1
WINDOW = "@1"


@pytest.fixture
def queue():
    """A queue with no worker behind it, so the tests can look at what is in it."""
    q: asyncio.Queue[MessageTask] = asyncio.Queue()
    mq._message_queues[USER] = q
    mq._queue_locks[USER] = asyncio.Lock()
    yield q
    for timer in mq._held_thinking_timers.values():
        timer.cancel()
    mq._held_thinking_timers.clear()
    mq._held_thinking.clear()
    mq._message_queues.pop(USER, None)
    mq._queue_locks.pop(USER, None)


async def _enqueue(content_type: str, text: str, window_id: str = WINDOW) -> None:
    await mq.enqueue_content_message(
        AsyncMock(),
        USER,
        window_id,
        [text],
        content_type=content_type,
        text=text,
        thread_id=7,
    )


def _drain(q: asyncio.Queue[MessageTask]) -> list[MessageTask]:
    items = []
    while not q.empty():
        items.append(q.get_nowait())
    return items


class TestHeldThinking:
    async def test_empty_thinking_is_dropped(self, queue):
        await _enqueue("thinking", TranscriptParser.THINKING_PLACEHOLDER)
        await _enqueue("text", "answer")
        assert [t.parts for t in _drain(queue)] == [["answer"]]

    async def test_thinking_waits_for_the_next_message(self, queue):
        await _enqueue("thinking", "first thought")
        await _enqueue("thinking", "second thought")
        assert queue.empty()

        await _enqueue("text", "answer")
        assert [t.parts[0] for t in _drain(queue)] == [
            "first thought",
            "second thought",
            "answer",
        ]
        assert not mq._held_thinking_timers

    async def test_other_windows_do_not_release_it(self, queue):
        await _enqueue("thinking", "thought")
        await _enqueue("text", "elsewhere", window_id="@2")
        assert [t.parts[0] for t in _drain(queue)] == ["elsewhere"]

    async def test_thinking_goes_out_alone_after_the_hold(self, queue, monkeypatch):
        monkeypatch.setattr(mq, "THINKING_HOLD_SECONDS", 0.01)
        await _enqueue("thinking", "thought")
        await asyncio.sleep(0.05)
        assert [t.parts[0] for t in _drain(queue)] == ["thought"]


class TestMerge:
    async def test_whole_messages_join_into_one(self, queue):
        first = MessageTask(task_type="content", window_id=WINDOW, parts=["a"])
        for text in ("b", "c"):
            queue.put_nowait(
                MessageTask(task_type="content", window_id=WINDOW, parts=[text])
            )
        merged, count = await mq._merge_content_tasks(
            queue, first, mq._queue_locks[USER]
        )
        assert count == 2
        assert merged.parts == ["a\n\nb\n\nc"]

    async def test_parts_of_a_split_message_stay_apart(self, queue):
        first = MessageTask(task_type="content", window_id=WINDOW, parts=["a"])
        queue.put_nowait(
            MessageTask(
                task_type="content", window_id=WINDOW, parts=["b [1/2]", "c [2/2]"]
            )
        )
        queue.put_nowait(
            MessageTask(task_type="content", window_id=WINDOW, parts=["d"])
        )
        merged, count = await mq._merge_content_tasks(
            queue, first, mq._queue_locks[USER]
        )
        assert count == 2
        assert merged.parts == ["a", "b [1/2]", "c [2/2]", "d"]

    async def test_tool_use_is_not_merged(self, queue):
        first = MessageTask(task_type="content", window_id=WINDOW, parts=["a"])
        queue.put_nowait(
            MessageTask(
                task_type="content",
                window_id=WINDOW,
                parts=["tool"],
                content_type="tool_use",
            )
        )
        merged, count = await mq._merge_content_tasks(
            queue, first, mq._queue_locks[USER]
        )
        assert count == 0
        assert merged.parts == ["a"]
        assert queue.qsize() == 1
