"""Opt-in, editable Slack progress messages for Kanban roots."""

from functools import partial

from gateway.kanban_watchers_common import _to_thread_process_service


_STATUS_TEXT = {
    "running": "In progress",
    "done": "Completed",
    "blocked": "Needs attention",
    "archived": "Closed",
    "cancelled": "Cancelled",
    "review": "Awaiting review",
}


def _status_label(task):
    # A decomposed root waits for its dependencies in todo.
    if task.status == "todo" and getattr(task, "assignee", None) == "default":
        return "In progress"
    return _STATUS_TEXT.get(task.status, "Queued")


def progress_update_needed(task, sub):
    metadata = sub.get("delivery_metadata") or {}
    return bool(
        task and sub.get("thread_id")
        and metadata.get("kanban_progress_root") == sub["task_id"]
        and (
            not metadata.get("kanban_progress_ts")
            or metadata.get("kanban_progress_status") != _status_label(task)
        )
    )


async def update_progress_card(notification):
    """Update only the original card, even when children inherit the subscription."""
    task, sub = notification.task, notification.sub
    if not progress_update_needed(task, sub):
        return
    metadata = dict(sub.get("delivery_metadata") or {})
    metadata["thread_id"] = sub["thread_id"]
    message_id = metadata.get("kanban_progress_ts")
    status = _status_label(task)
    text = f"**Task progress**\n{status}"
    if message_id:
        result = await notification.adapter.edit_message(
            sub["chat_id"], message_id, text, metadata=metadata,
        )
    else:
        result = await notification.adapter.send(
            sub["chat_id"], text, reply_to=sub["thread_id"], metadata=metadata,
        )
        message_id = result.message_id
    if not result.success or not message_id:
        return
    await _to_thread_process_service(partial(
        notification.runner._kanban_sub_op,
        notification.board_slug, "add_notify_sub", sub,
        delivery_metadata={
            "kanban_progress_ts": message_id,
            "kanban_progress_status": status,
        },
    ))
