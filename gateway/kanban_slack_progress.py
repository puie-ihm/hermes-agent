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


_SETTLED = {"done", "blocked", "archived", "cancelled", "review"}


def owns_progress_card(sub):
    metadata = sub.get("delivery_metadata") or {}
    return bool(sub.get("thread_id") and metadata.get("kanban_progress_root") == sub["task_id"])


def _status_label(task, children):
    if task.status in _SETTLED:
        return _STATUS_TEXT[task.status]
    if children:
        if all(status == "done" for status in children):
            return "Summarizing results"
        if "blocked" in children:
            return "Needs attention"
        return "In progress"
    return _STATUS_TEXT.get(task.status, "Queued")


def progress_snapshot(task, sub, children, now):
    """Return a rounded, Slack-safe view. No worker text or internal identifiers."""
    if not task or not owns_progress_card(sub):
        return None
    metadata = sub.get("delivery_metadata") or {}
    status = _status_label(task, children)
    if (
        task.status in _SETTLED
        and metadata.get("kanban_progress_ts")
        and metadata.get("kanban_progress_status") == status
        and not metadata.get("kanban_progress_text")
    ):
        return None  # Leave historical cards created by the earlier renderer alone.
    icon = ":batmanrunning: " if status in {"In progress", "Summarizing results"} else ""
    lines = ["**Task progress**", icon + status]
    if children:
        lines.append(f"Subtasks complete: {children.count('done')}/{len(children)}")
    created = getattr(task, "created_at", None)
    started = getattr(task, "started_at", None)
    ended = getattr(task, "completed_at", None)
    if created is not None and (ended is not None or task.status not in _SETTLED):
        elapsed = max(0, int((ended if ended is not None else now) - created))
        if ended is not None:
            minutes, seconds = divmod(elapsed, 60)
            lines.append(f"Total time: {minutes}m {seconds:02d}s" if minutes else f"Total time: {seconds}s")
        elif started is not None or children:
            lines.append(f"Elapsed: {elapsed // 60}m" if elapsed >= 60 else "Elapsed: under 1m")
        else:
            lines.append(f"Waiting: {elapsed // 60}m" if elapsed >= 60 else "Waiting: under 1m")
    if status == "Needs attention":
        lines.append("Next: check this thread for what is needed to continue.")
    elif status == "Awaiting review":
        lines.append("Next: review is needed before work can finish.")
    text = "\n".join(lines)
    if metadata.get("kanban_progress_ts") and metadata.get("kanban_progress_text") == text:
        return None
    return status, text


async def update_progress_card(notification):
    """Update only the original card, even when children inherit the subscription."""
    sub = notification.sub
    snapshot = notification.d.get("slack_progress")
    if snapshot is None or not owns_progress_card(sub):
        return
    metadata = dict(sub.get("delivery_metadata") or {})
    metadata["thread_id"] = sub["thread_id"]
    message_id = metadata.get("kanban_progress_ts")
    status, text = snapshot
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
            "kanban_progress_text": text,
        },
    ))
