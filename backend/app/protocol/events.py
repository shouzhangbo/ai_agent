LOCAL_TO_CLOUD = {
    "tool-call": "tool_call_start",
    "tool-result": "tool_call_end",
    "message.delta": "task_chunk",
    "done": "agent_done",
    "error": "error",
    "approval.request": "need_user_input",
}


def map_local_event(name: str) -> str:
    return LOCAL_TO_CLOUD.get(name, "task_update")
