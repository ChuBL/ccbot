"""Tests for message_queue — how often a topic's status message is edited."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from ccbot.handlers import message_queue as mq
from ccbot.handlers.message_queue import MessageTask

USER = 1
THREAD = 7
WINDOW = "@1"
SKEY = (USER, THREAD)


@pytest.fixture
def queue():
    """A queue with no worker behind it, and a status message already shown."""
    q: asyncio.Queue[MessageTask] = asyncio.Queue()
    mq._message_queues[USER] = q
    mq._status_msg_info[SKEY] = (100, WINDOW, "Working… (1s · esc to interrupt)")
    yield q
    mq._message_queues.pop(USER, None)
    mq._status_msg_info.pop(SKEY, None)
    mq._status_queued_at.pop(SKEY, None)


async def _update(text: str | None, window_id: str = WINDOW) -> None:
    await mq.enqueue_status_update(AsyncMock(), USER, window_id, text, THREAD)


@pytest.fixture
def clock():
    """time.monotonic as seen by message_queue, moved by hand."""
    now = [1000.0]
    with patch.object(mq.time, "monotonic", side_effect=lambda: now[0]):
        yield now


class TestStatusEditInterval:
    async def test_edits_within_the_interval_are_skipped(self, queue, clock):
        await _update("Working… (2s · esc to interrupt)")
        clock[0] += 1
        await _update("Working… (3s · esc to interrupt)")
        assert queue.qsize() == 1

    async def test_the_next_edit_after_the_interval_goes_through(self, queue, clock):
        await _update("Working… (2s · esc to interrupt)")
        clock[0] += mq.config.status_edit_interval
        await _update("Working… (12s · esc to interrupt)")
        assert [t.text for t in [queue.get_nowait(), queue.get_nowait()]] == [
            "Working… (2s · esc to interrupt)",
            "Working… (12s · esc to interrupt)",
        ]

    async def test_clearing_is_never_held_back(self, queue, clock):
        await _update("Working… (2s · esc to interrupt)")
        await _update(None)
        assert [t.task_type for t in [queue.get_nowait(), queue.get_nowait()]] == [
            "status_update",
            "status_clear",
        ]

    async def test_another_window_is_never_held_back(self, queue, clock):
        await _update("Working… (2s · esc to interrupt)")
        await _update("Working… (1s · esc to interrupt)", window_id="@2")
        assert queue.qsize() == 2


async def test_an_edit_sends_no_typing_indicator():
    bot = AsyncMock()
    mq._status_msg_info[SKEY] = (100, WINDOW, "old")
    try:
        with patch.object(mq.session_manager, "resolve_chat_id", return_value=-5):
            await mq._process_status_update_task(
                bot,
                USER,
                MessageTask(
                    task_type="status_update",
                    text="Working… (2s · esc to interrupt)",
                    window_id=WINDOW,
                    thread_id=THREAD,
                ),
            )
        bot.edit_message_text.assert_awaited_once()
        bot.send_chat_action.assert_not_called()
    finally:
        mq._status_msg_info.pop(SKEY, None)
