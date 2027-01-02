from datetime import date, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from shero_backend.analytics.monitor_service import dashboard_analytics
from shero_backend.api.routes.admin import current_admin, router
from shero_backend.api.routes.auth import get_db
from shero_backend.models.conversation import Conversation, Message
from shero_backend.models.ticket import Ticket
from shero_backend.models.user import User
from shero_backend.repositories.database import init_db, make_engine


def test_analytics_count_cohort_and_current_ticket_status(tmp_path):
    engine = make_engine(tmp_path / "analytics.db")
    init_db(engine)
    try:
        with Session(engine) as db:
            assert dashboard_analytics(db)["ticket_resolution"]["rate"] is None
            db.add(User(id="u", name="user", email="u@example.com", password_hash="x", role="customer", is_active=True))
            db.flush()
            db.add(Conversation(id="c", customer_id="u", created_at=datetime(2026, 1, 1)))
            db.flush()
            for index, (intent, created) in enumerate([
                ("faq", datetime(2026, 1, 1)), (None, datetime(2026, 1, 2, 23, 59, 59)),
                ("faq", datetime(2026, 1, 3)),
            ]):
                db.add(Message(id=f"m{index}", conversation_id="c", sender="customer", content="question", intent=intent, created_at=created))
            for index, (status, created) in enumerate([
                ("resolved", datetime(2026, 1, 1)), ("rejected", datetime(2026, 1, 2)),
                ("assigned", datetime(2026, 1, 2, 23, 59, 59)), ("queued", datetime(2026, 1, 3)),
            ]):
                db.add(Ticket(id=f"t{index}", customer_id="u", conversation_id="c", summary="summary", category="Support or other issue", description="test description", status=status, created_at=created))
            db.flush()
            data = dashboard_analytics(db, date(2026, 1, 1), date(2026, 1, 2))
            assert data["intent_distribution"] == {"total_messages": 2, "counts": {"faq": 1, "unknown": 1}, "percentages": {"faq": 50.0, "unknown": 50.0}}
            assert data["ticket_resolution"] == {"resolved": 1, "eligible": 3, "rate": 1 / 3}
            assert data["escalation_count"] == 3
            assert data["unresolved_requests"] == {"total": 1, "by_status": {"assigned": 1}}
            db.get(Ticket, "t0").status = "assigned"
            db.flush()
            changed = dashboard_analytics(db, date(2026, 1, 1), date(2026, 1, 2))
            assert changed["unresolved_requests"]["total"] == 2
            assert changed["ticket_resolution"]["resolved"] == 0
    finally:
        engine.dispose()


def test_monitor_requires_admin_and_validates_dates(tmp_path):
    engine = make_engine(tmp_path / "monitor.db")
    init_db(engine)
    app = FastAPI()
    app.include_router(router)
    def db_session():
        with Session(engine) as db:
            yield db
    app.dependency_overrides[get_db] = db_session
    try:
        client = TestClient(app)
        assert client.get("/admin/monitor").status_code in (401, 403)
        app.dependency_overrides[current_admin] = lambda: object()
        result = client.get("/admin/monitor", params={"start_date": "2026-01-01", "end_date": "2026-01-31"})
        assert result.status_code == 200
        assert result.json()["period"]["timezone"] == "UTC"
        assert result.json()["unresolved_requests"]["total"] == 0
        assert client.get("/admin/monitor", params={"start_date": "2026-02-01", "end_date": "2026-01-01"}).status_code == 422
    finally:
        engine.dispose()


def test_legacy_monitor_aggregates_latest_customer_intent(tmp_path):
    from shero_backend.api.routes.admin import admin_monitor
    engine = make_engine(tmp_path / "legacy.db")
    init_db(engine)
    try:
        with Session(engine) as db:
            db.add(User(id="u", name="user", email="u@example.com", password_hash="x", role="customer", is_active=True))
            db.flush()
            db.add(Conversation(id="c", customer_id="u"))
            db.flush()
            for index, (sender, intent, outcome) in enumerate([
                ("customer", "faq", None), ("assistant", None, "pending"),
                ("customer", None, None), ("assistant", None, "fallback"),
            ]):
                db.add(Message(id=f"m{index}", conversation_id="c", sender=sender, content="text", intent=intent, outcome=outcome, created_at=datetime(2026, 1, 1)))
                db.flush()
            assert admin_monitor(object(), db)["unresolved_message_intents"] == {"faq": 1, "unknown": 1}
    finally:
        engine.dispose()
