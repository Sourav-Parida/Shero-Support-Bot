"""End-to-End Workflow Black-Box Test Cases (TC-WFL-001 to TC-WFL-003).

Section Description:
    Tests multi-step user journeys: auth session rotation, multi-turn chat
    with history retrieval, and in-chat ticket escalation & confirmation.
"""

from types import SimpleNamespace

from conftest import auth_header, login


def test_tc_wfl_001_registration_session_rotation_logout(test_env):
    """TC-WFL-001: Register -> Login -> Refresh Rotation -> Reuse Rejected -> Logout.

    What we are testing:
        Full authentication lifecycle and refresh token rotation security.
    Input:
        New user wf_user / wf@example.com / WfPass123!
    Expected Result:
        Register -> 201; Login -> 200; Refresh -> 200 (new tokens);
        Reuse old refresh token -> 401; Logout -> 200.
    """
    client, _ = test_env
    reg = client.post("/auth/register", json={
        "user_name": "wf_user", "user_email": "wf@example.com", "password": "WfPass123!",
    })
    assert reg.status_code == 201

    tok1 = login(client, "/auth/login", "wf_user", "WfPass123!")
    rot = client.post("/auth/refresh", json={"refresh_token": tok1["refresh_token"]})
    assert rot.status_code == 200
    tok2 = rot.json()

    reused = client.post("/auth/refresh", json={"refresh_token": tok1["refresh_token"]})
    assert reused.status_code == 401

    out = client.post("/auth/logout", headers=auth_header(tok2["access_token"]))
    assert out.status_code == 200


def test_tc_wfl_002_multi_turn_chat_and_history(test_env, monkeypatch):
    """TC-WFL-002: Start conversation, send follow-up, list conversations, read history.

    What we are testing:
        POST /chat, GET /conversations,
        and GET /conversations/{id}/messages.
    Input:
        Turn 1: "What is your return policy?", Turn 2: "How many days do I have?"
    Expected Result:
        Both turns return HTTP 200; GET /conversations lists the conversation;
        GET /conversations/{id}/messages returns 4 messages in chronological order.
    """
    client, _ = test_env
    tok = login(client, "/auth/login", "user1", "user1")["access_token"]

    class StubLLM:
        def bind_tools(self, _tools):
            return self

        def invoke(self, _msgs):
            return SimpleNamespace(content="30-day return policy.", tool_calls=[])

    monkeypatch.setattr("shero_backend.agents.supervisor.get_llm", lambda: StubLLM())

    t1 = client.post("/chat", json={"message": "What is your return policy?", "stream": False}, headers=auth_header(tok))
    assert t1.status_code == 200
    conv_id = t1.json()["conversation_id"]

    t2 = client.post(
        "/chat",
        json={"conversation_id": conv_id, "message": "How many days do I have?", "stream": False},
        headers=auth_header(tok),
    )
    assert t2.status_code == 200

    convs = client.get("/conversations", headers=auth_header(tok))
    assert convs.status_code == 200
    assert any(c["id"] == conv_id for c in convs.json())

    hist = client.get(f"/conversations/{conv_id}/messages", headers=auth_header(tok))
    assert hist.status_code == 200
    msgs = hist.json()
    assert len(msgs) == 4
    assert [m["sender"] for m in msgs] == ["customer", "assistant", "customer", "assistant"]


def test_tc_wfl_003_chatbot_ticket_escalation_and_confirmation(test_env, monkeypatch):
    """TC-WFL-003: Chatbot drafts ticket -> user confirms 'yes' -> chat closes -> ticket created.

    What we are testing:
        LangGraph pending_ticket confirmation state transition and post-close chat lock.
    Input:
        Turn 1: tool call create_ticket; Turn 2: "yes"; Turn 3: "Hello?"
    Expected Result:
        Turn 1 asks "Reply yes to submit or no to cancel.";
        Turn 2 creates ticket and replies "Ticket tkt_... was forwarded for human review. This chat has ended.";
        GET /tickets lists the new ticket;
        Turn 3 returns "This chat has ended.".
    """
    client, _ = test_env
    tok = login(client, "/auth/login", "user1", "user1")["access_token"]

    class EscalatingLLM:
        def bind_tools(self, _tools):
            return self

        def invoke(self, _msgs):
            return SimpleNamespace(
                content="",
                tool_calls=[{
                    "name": "create_ticket",
                    "args": {
                        "category": "Product issue",
                        "summary": "The customer received a cracked item and requests a replacement.",
                        "contact_channel": "email",
                    },
                }],
            )

    monkeypatch.setattr("shero_backend.agents.supervisor.get_llm", lambda: EscalatingLLM())

    turn1 = client.post("/chat", json={"message": "Open a ticket for damaged item via email", "stream": False}, headers=auth_header(tok))
    assert turn1.status_code == 200
    assert "reply yes to submit or no to cancel" in turn1.json()["answer"].lower()
    conv_id = turn1.json()["conversation_id"]

    turn2 = client.post(
        "/chat",
        json={"conversation_id": conv_id, "message": "yes", "stream": False},
        headers=auth_header(tok),
    )
    assert turn2.status_code == 200
    assert "forwarded for human review" in turn2.json()["answer"].lower()

    tickets = client.get("/tickets", headers=auth_header(tok))
    assert tickets.status_code == 200
    assert len(tickets.json()) == 1

    turn3 = client.post(
        "/chat",
        json={"conversation_id": conv_id, "message": "Hello?", "stream": False},
        headers=auth_header(tok),
    )
    assert turn3.status_code == 200
    assert turn3.json()["answer"] == "This chat has ended."
