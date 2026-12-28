import asyncio
import unittest
from unittest.mock import AsyncMock, patch
from cptr.utils import chat_task

class ControlReadinessShutdownTests(unittest.IsolatedAsyncioTestCase):
    async def test_owned_watcher_is_cancelled_and_joined_before_pool_shutdown(self):
        started=asyncio.Event()
        async def pending_read(_):
            started.set()
            await asyncio.Event().wait()
        store=type("FixtureStore",(),{"get_message":AsyncMock(side_effect=pending_read)})()
        with patch("cptr.services.control_store.ControlTaskStore",return_value=store), patch.object(chat_task,"is_running",return_value=True), patch.dict(chat_task._control_readiness_watchers,{},clear=True):
            chat_task.schedule_control_interrupt_after_setup("fixture-message",control_message_id="fixture-control")
            watcher=chat_task._control_readiness_watchers["fixture-message"]
            await asyncio.wait_for(started.wait(),timeout=1)
            await chat_task.shutdown_control_readiness_watchers()
            self.assertTrue(watcher.cancelled())
            self.assertEqual(chat_task._control_readiness_watchers,{})
            store.get_message.assert_awaited_once_with("fixture-control")
