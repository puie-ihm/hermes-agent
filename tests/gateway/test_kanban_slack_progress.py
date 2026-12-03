import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from gateway.kanban_slack_progress import progress_snapshot, update_progress_card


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
            task=SimpleNamespace(status="triage", assignee="default", created_at=0, completed_at=None),
            d={},
            sub=sub, adapter=adapter, board_slug="default",
            runner=SimpleNamespace(_kanban_sub_op=Mock(side_effect=write_subscription)),
        )
        note.d["slack_progress"] = progress_snapshot(note.task, note.sub, [], 21)
        await update_progress_card(note)
        adapter.send.assert_awaited_once()
        self.assertIn("Waiting: under 1m", adapter.send.await_args.args[1])

        # Reconstruct the notification as a later tick/restart would.
        note = SimpleNamespace(**vars(note))
        note.sub = {**sub, "delivery_metadata": dict(sub["delivery_metadata"])}
        note.task.status = "todo"
        note.d["slack_progress"] = progress_snapshot(note.task, note.sub, ["done", "running"], 65)
        await update_progress_card(note)
        self.assertIn(":batmanrunning: In progress", adapter.edit_message.await_args.args[2])
        self.assertIn("Subtasks complete: 1/2", adapter.edit_message.await_args.args[2])
        note.task.status = "ready"
        note.d["slack_progress"] = progress_snapshot(note.task, note.sub, ["done", "done"], 90)
        await update_progress_card(note)
        self.assertIn("Summarizing results", adapter.edit_message.await_args.args[2])
        note.task.status = "done"
        note.task.completed_at = 105
        note.d["slack_progress"] = progress_snapshot(note.task, note.sub, ["done", "done"], 110)
        await update_progress_card(note)
        self.assertIsNone(progress_snapshot(note.task, note.sub, ["done", "done"], 120))
        self.assertEqual([call.args[1] for call in adapter.edit_message.await_args_list], ["card"] * 3)
        self.assertIn("Completed", adapter.edit_message.await_args.args[2])
        self.assertIn("Total time: 1m 45s", adapter.edit_message.await_args.args[2])
        self.assertNotIn(":batmanrunning:", adapter.edit_message.await_args.args[2])

        note.sub = {**note.sub, "task_id": "child"}
        await update_progress_card(note)
        adapter.send.assert_awaited_once()
        self.assertEqual(adapter.edit_message.await_count, 3)

    def test_blocked_child_shows_safe_next_step(self):
        task = SimpleNamespace(status="todo")
        sub = {
            "task_id": "root", "thread_id": "thread",
            "delivery_metadata": {"kanban_progress_root": "root"},
        }
        status, text = progress_snapshot(task, sub, ["done", "blocked"], 100)
        self.assertEqual(status, "Needs attention")
        self.assertIn("Subtasks complete: 1/2", text)
        self.assertIn("Next:", text)
        self.assertNotIn(":batmanrunning:", text)
