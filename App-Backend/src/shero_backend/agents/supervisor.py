"""LLM routing for the SHERO support graph."""

import json

from shero_backend.agents.llm import extract_text, get_llm
from shero_backend.agents.prompts import OUT_OF_SCOPE_REPLY, SYSTEM
from shero_backend.agents.tool_definitions import TOOLS
from shero_backend.config.genai import ModelUnavailable
from shero_backend.config.intent_labels import INTENTS

TOOL_NAMES = {tool.name for tool in TOOLS}
DIRECT = {
    "route": "reply",
    "tool_call": None,
    "reply": "Could you clarify what you need?",
    "intent": "unknown",
}


def _valid_intent(value: object) -> str:
    """Return a known intent label or fall back to unknown."""
    return value if isinstance(value, str) and value in INTENTS else "unknown"


def _parse_response(text):
    """Parse a plain or fenced JSON object."""
    candidate = text.strip()
    lines = candidate.splitlines()
    if (
        len(lines) >= 3
        and lines[0].strip().lower() in {"```", "```json"}
        and lines[-1].strip() == "```"
    ):
        candidate = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(candidate)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _has_successful_faq(results):
    return any(
        item.get("name") == "search_faq" and item.get("result", {}).get("found")
        for item in results
    )


def _invoke_model(state, results):
    messages = [{"role": "system", "content": SYSTEM}]
    if results:
        messages.append({
            "role": "user",
            "content": (
                "Tool results so far: " + json.dumps(results, default=str)
                + " Finish using these results. If information is missing, ask for clarification."
            ),
        })
    model = get_llm()
    if not results:
        model = model.bind_tools(TOOLS)
    return model.invoke([*messages, *state["messages"][-6:]])


def _handle_reply(ai_msg, results):
    if results and not _has_successful_faq(results):
        return {"route": "reply"}

    text = extract_text(ai_msg)
    parsed = _parse_response(text)
    parsed_reply = parsed.get("reply") if parsed is not None else None

    if results:
        answer = parsed_reply.strip() if isinstance(parsed_reply, str) else text.strip()
        if not answer:
            raise ModelUnavailable("The model returned an empty response")
        return {"route": "reply", "reply": answer}

    if not isinstance(parsed_reply, str):
        return {**DIRECT, "reply": text or DIRECT["reply"]}

    intent = _valid_intent(parsed.get("intent"))
    reply = OUT_OF_SCOPE_REPLY if intent == "unsupported" else parsed_reply.strip() or DIRECT["reply"]
    return {**DIRECT, "intent": intent, "reply": reply}


def _prepare_tools(state, calls):
    attempts = dict(state.get("tool_attempts", {}))
    batch, intents = [], set()
    ticket = None

    for call in calls:
        name, arguments = call.get("name"), call.get("args")
        if (
            not isinstance(name, str)
            or name not in TOOL_NAMES
            or not isinstance(arguments, dict)
            or any(not (isinstance(value, (str, int, bool)) or value is None) for value in arguments.values())
        ):
            continue

        intent = _valid_intent(arguments.get("intent"))
        if intent == "unsupported":
            return {**DIRECT, "intent": intent, "reply": OUT_OF_SCOPE_REPLY}

        intents.add(intent)
        item = {
            "name": name,
            "arguments": {key: value for key, value in arguments.items() if key != "intent"},
        }
        if name == "create_ticket":
            ticket = ticket or item
        elif attempts.get(name, 0) < 3 and item not in batch:
            batch.append(item)
            attempts[name] = attempts.get(name, 0) + 1

    intent = next(iter(intents)) if len(intents) == 1 else "unknown"
    if batch:
        return {
            "route": "tools",
            "tool_calls": batch,
            "tool_attempts": attempts,
            "reply": "",
            "intent": intent,
        }
    if ticket:
        return {"route": "create_ticket", "tool_call": ticket, "reply": "", "intent": intent}
    return dict(DIRECT)


def supervisor_node(state):
    """Invoke the model, then prepare tools or route to a reply."""
    results = state.get("tool_results", [])
    try:
        ai_msg = _invoke_model(state, results)
    except ModelUnavailable:
        raise
    except Exception:
        if _has_successful_faq(results):
            raise ModelUnavailable("Unable to generate a response from tool results") from None
        if results:
            return {"route": "reply"}
        return {
            **DIRECT,
            "llm_unavailable": True,
            "reply": "I'm having trouble right now. Please try again or ask for human support.",
        }

    calls = [] if results else (ai_msg.tool_calls or [])
    if calls:
        return _prepare_tools(state, calls)
    return _handle_reply(ai_msg, results)
