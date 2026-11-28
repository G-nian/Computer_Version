"""Map explicit chat consent and approved drafts to the existing memory store."""

import re

from conversation import service
from conversation.memory import digest, preference_slot


_REMEMBER = re.compile(r"^(?:请|帮我)?记住[，,:：\s]*(.+)$")
_EXCLUDE = re.compile(r"[，,；;]\s*(?:别|不要|不用|不要再)(?:记|存|写)")
_OTHER_ACTION = re.compile(r"记住|忘[记掉]|删[掉除]|(?:别|不要|不用)(?:记|存|写)")


def explicit_item(text):
    match = _REMEMBER.fullmatch(text)
    if match is None:
        return None
    value = _EXCLUDE.split(match[1], maxsplit=1)[0].strip()
    if not value or len(value) > 300 or re.search(r"[，,；;。.!！？?\n]", value.rstrip("。.!！？?")):
        return None
    if _OTHER_ACTION.search(value):
        return None
    if preference_slot("preference", value, None) is not None:
        return "preference", value
    if value.startswith(("下次", "下回")):
        return "follow_up", value
    return None


def memory_event(ctx, text, draft):
    explicit = explicit_item(text)
    if explicit is None and draft is None:
        return None
    user, sid, turn = (ctx["user_id"], ctx["session_id"], ctx["turn_id"])
    common = {"session_id": sid, "source_turn_id": turn}
    if explicit is not None:
        kind, value = explicit
        service.record_source(ctx, text, save_authorized=True, authorized_text=value)
        record = service.apply_memory(user, dict(
            common, op="save", request_id=digest(sid, turn, "save"), kind=kind, value=value,
        ))
        return "memory.saved", {"memory_id": record["memory_id"], "kind": record["kind"]}
    service.record_source(ctx, text)
    proposal = service.apply_memory(user, dict(
        common, op="propose", request_id=digest(sid, turn, "propose"), **draft,
    ))
    return "memory.propose", dict(
        draft_id=proposal["draft_id"], source_turn_id=turn, **draft,
    )
