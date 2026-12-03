import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from gateway.kanban_slack_progress import update_progress_card


class SlackProgressCardTest(unittest.IsolatedAsyncioTestCase):
    async def test_parent_edits_same_card_and_children_never_post(self):
        sub = {
            "task_id": "root",
            "chat_id": "channel",
            "thread_id": "thread",
            "delivery_metadata": {"kanban_progress_root": "root"},
        }
        adapter = SimpleNamespace(
            send=AsyncMock(return_value=SimpleNamespace(success=True, message_id="card")),
            edit_message=AsyncMock(return_value=SimpleNamespace(success=True)),
        )

        def write_subscription(_board, op, subscription, *, delivery_metadata):
            self.assertEqual(op, "add_notify_sub")
            subscription["delivery_metadata"].update(delivery_metadata)

        note = SimpleNamespace(
            task=SimpleNamespace(status="triage", assignee="default"),
            sub=sub, adapter=adapter, board_slug="default",
            runner=SimpleNamespace(_kanban_sub_op=Mock(side_effect=write_subscription)),
        )
        await update_progress_card(note)
        adapter.send.assert_awaited_once()

        # Reconstruct the notification as a later tick/restart would.
        note = SimpleNamespace(**vars(note))
        note.sub = {**sub, "delivery_metadata": dict(sub["delivery_metadata"])}
        note.task.status = "todo"
        await update_progress_card(note)
        note.task.status = "done"
        await update_progress_card(note)
        await update_progress_card(note)
        self.assertEqual([call.args[1] for call in adapter.edit_message.await_args_list], ["card", "card"])
        self.assertIn("Completed", adapter.edit_message.await_args.args[2])

        note.sub = {**note.sub, "task_id": "child"}
        await update_progress_card(note)
        adapter.send.assert_awaited_once()
        self.assertEqual(adapter.edit_message.await_count, 2)
