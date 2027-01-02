from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from decimal import Decimal

import pytest
from sqlalchemy.orm import sessionmaker

from shero_backend.models.base import Base
from shero_backend.models.conversation import Conversation, Message
from shero_backend.models.order import Order
from shero_backend.models.ticket import Ticket, TicketAudit
from shero_backend.models.user import User
from shero_backend.repositories.database import make_engine
from shero_backend.tools.create_ticket import create_ticket
from shero_backend.services.customer_ticket_service import create_ticket as create_ticket_service


@pytest.fixture
def sessions(tmp_path):
    engine = make_engine(tmp_path / "tickets.db")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory.begin() as db:
        db.add_all([User(id=uid, name=uid, email=f"{uid}@example.com", password_hash="x", role="customer", is_active=True)
                    for uid in ("one", "two")])
        db.flush()
        db.add_all([Conversation(id="con-one", customer_id="one", title="One"),
                    Conversation(id="con-two", customer_id="two", title="Two")])
        db.add(Order(order_id="ORD-1", customer_id="one", order_date="2026-01-01", product_sku="SKU",
                     product_name="Mug", quantity=1, unit_price=Decimal("10"), order_total=Decimal("10"),
                     order_status="shipped"))
        db.flush()
        db.add(Message(id="msg-one", conversation_id="con-one", sender="customer", content="Help me"))
    yield factory
    engine.dispose()


DRAFT = {"category": "Delivery issue", "summary": "My package was delayed and I need help checking the delivery status", "contact_channel": "email", "order_id": "ord-1"}


def test_create_ticket_uses_customer_scoped_repository(sessions):
    args = {"customer_id": "one", "conversation_id": "con-one", "ticket_id": "ticket-1", "session_factory": sessions}
    result = create_ticket(DRAFT, **args)
    assert result == {"ticket_id": "ticket-1", "status": "queued"}
    assert create_ticket(DRAFT, **args) == result
    with sessions() as db:
        ticket = db.get(Ticket, "ticket-1")
        assert ticket.summary == DRAFT["summary"]
        assert ticket.category == "Delivery issue"
        assert ticket.description == "My package was delayed and I need help"
    with pytest.raises(LookupError):
        create_ticket(DRAFT, customer_id="two", conversation_id="con-one", session_factory=sessions)
    with pytest.raises(LookupError):
        create_ticket(DRAFT, customer_id="two", conversation_id="con-two", session_factory=sessions)
    with pytest.raises(ValueError):
        create_ticket({**DRAFT, "order_id": ""}, customer_id="two", conversation_id="con-two", ticket_id="ticket-1", session_factory=sessions)


def test_supplied_session_is_not_committed(sessions):
    with sessions() as db:
        result = create_ticket({**DRAFT, "order_id": ""}, customer_id="two", conversation_id="con-two", db=db)
        assert db.get(Ticket, result["ticket_id"]) is not None
        db.rollback()
    with sessions() as db:
        assert db.get(Ticket, result["ticket_id"]) is None


def test_assignment_distribution_retry_and_audit(sessions):
    with sessions.begin() as db:
        db.add_all([
            User(id="r1", name="r1", email="r1@example.com", password_hash="x", role="reviewer", is_active=True),
            User(id="r2", name="r2", email="r2@example.com", password_hash="x", role="reviewer", is_active=True),
            User(id="r0", name="r0", email="r0@example.com", password_hash="x", role="reviewer", is_active=False),
        ])
    def create(identifier):
        return create_ticket(DRAFT, customer_id="one", conversation_id="con-one",
                             ticket_id=identifier, session_factory=sessions)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(create, ("ticket-a", "ticket-b")))
    create("ticket-a")
    with sessions() as db:
        first = db.get(Ticket, "ticket-a")
        second = db.get(Ticket, "ticket-b")
        assert {first.assigned_reviewer_id, second.assigned_reviewer_id} == {"r1", "r2"}
        assert first.status == second.status == "assigned"
        audit = list(db.scalars(select(TicketAudit).where(TicketAudit.ticket_id == "ticket-a")))
        assert sorted(entry.action for entry in audit) == ["assigned", "created"]


def test_no_reviewer_records_unassigned_outcome_and_rollback(sessions):
    with sessions() as db:
        result = create_ticket(DRAFT, customer_id="one", conversation_id="con-one", db=db)
        record = db.get(Ticket, result["ticket_id"])
        assert record.assigned_reviewer_id is None
        assert record.status == "queued"
        assert {row.action for row in db.scalars(select(TicketAudit))} == {"created", "assignment_unavailable"}
        db.rollback()
    with sessions() as db:
        assert db.get(Ticket, result["ticket_id"]) is None
        assert list(db.scalars(select(TicketAudit))) == []


def test_direct_ticket_generates_summary_category_and_short_description(sessions):
    """A direct POST ticket gets all three fields without an agent draft."""
    with sessions.begin() as db:
        db.add(Message(id="msg-two", conversation_id="con-one", sender="customer",
                       content="My damaged mug arrived today and I need a replacement"))
    with sessions.begin() as db:
        ticket = create_ticket_service(db, customer_id="one", conversation_id="con-one")
        assert ticket.category == "Product issue"
        assert "damaged mug" in ticket.summary
        assert 6 <= len(ticket.description.split()) <= 8
        assert ticket.description in ticket.summary
