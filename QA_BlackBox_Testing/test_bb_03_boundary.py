"""Boundary Value Analysis (BVA) Black-Box Test Cases (TC-BND-001 to TC-BND-003).

Section Description:
    Tests exact minimum, maximum, just-outside-limit, and whitespace boundaries
    for chat messages, user registration, and admin FAQ CSV uploads.
"""

from conftest import auth_header, login


def test_tc_bnd_001_chat_message_length_boundaries(test_env, monkeypatch):
    """TC-BND-001: Chat message length boundaries (0, whitespace, 1, 4000, 4001).

    What we are testing:
        POST /chat message validation boundaries (min_length=1, max_length=4000).
    Input:
        "", "   ", "a" (1 char), "x"*4000, "x"*4001
    Expected Result:
        "", "   ", and "x"*4001 -> HTTP 422;
        "a" and "x"*4000 -> HTTP 200.
    """
    client, _ = test_env
    tok = login(client, "/auth/login", "user1", "user1")["access_token"]

    class StubLLM:
        def bind_tools(self, _tools):
            return self

        def invoke(self, _msgs):
            raise RuntimeError("offline")

    monkeypatch.setattr("shero_backend.agents.supervisor.get_llm", lambda: StubLLM())

    assert client.post("/chat", json={"message": ""}, headers=auth_header(tok)).status_code == 422
    assert client.post("/chat", json={"message": "   "}, headers=auth_header(tok)).status_code == 422
    assert client.post("/chat", json={"message": "x" * 4001}, headers=auth_header(tok)).status_code == 422

    assert client.post("/chat", json={"message": "a"}, headers=auth_header(tok)).status_code == 200
    assert client.post("/chat", json={"message": "x" * 4000}, headers=auth_header(tok)).status_code == 200


def test_tc_bnd_002_registration_password_and_username_boundaries(test_env):
    """TC-BND-002: Registration password (7 vs 8) and username (100 vs 101) boundaries.

    What we are testing:
        POST /auth/register field length constraints.
    Input:
        password="1234567" (7 chars), password="12345678" (8 chars), user_name="u"*101
    Expected Result:
        7-char password -> HTTP 422; 101-char username -> HTTP 422; 8-char password -> HTTP 201.
    """
    client, _ = test_env
    short_pw = client.post("/auth/register", json={
        "user_name": "bnd_u1", "user_email": "bnd1@example.com", "password": "1234567",
    })
    assert short_pw.status_code == 422

    long_name = client.post("/auth/register", json={
        "user_name": "u" * 101, "user_email": "bnd2@example.com", "password": "Password1!",
    })
    assert long_name.status_code == 422

    valid_pw = client.post("/auth/register", json={
        "user_name": "bnd_u3", "user_email": "bnd3@example.com", "password": "12345678",
    })
    assert valid_pw.status_code == 201


def test_tc_bnd_003_faq_csv_size_and_empty_boundaries(test_env):
    """TC-BND-003: Admin FAQ CSV upload empty and >2 MB boundaries.

    What we are testing:
        POST /admin/faq-index size and non-empty validation.
    Input:
        (a) "   " (whitespace-only CSV); (b) "a" * 2_000_001 (>2 MB CSV)
    Expected Result:
        HTTP 422 on both with detail="Provide a nonempty CSV under 2 MB".
    """
    client, _ = test_env
    adm_tok = login(client, "/admin/login", "qa_admin", "QaAdminPass123!")["access_token"]
    headers = {**auth_header(adm_tok), "Content-Type": "text/csv"}

    empty_resp = client.post("/admin/faq-index", content="   ", headers=headers)
    assert empty_resp.status_code == 422
    assert empty_resp.json()["detail"] == "Provide a nonempty CSV under 2 MB"

    large_resp = client.post("/admin/faq-index", content="a" * 2_000_001, headers=headers)
    assert large_resp.status_code == 422
    assert large_resp.json()["detail"] == "Provide a nonempty CSV under 2 MB"
