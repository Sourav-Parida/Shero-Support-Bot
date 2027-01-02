"""Unit Tests for Authentication Tokens, SQLAlchemy Models, IDs & Conversation Helpers.

Section Description:
    Tests isolated functions and model constraints without HTTP requests:
    - auth/tokens.py (JWT creation, verification, tampering, expiry, hashing)
    - models/order.py (Money TypeDecorator and CheckConstraints)
    - config/ids.py (ID prefix generators)
    - services/conversation_service.py (create_title, _validate_customer)
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from shero_backend.auth.tokens import InvalidToken, create_token, token_hash, verify_token
from shero_backend.config.ids import (
    new_conversation_id,
    new_message_id,
    new_session_id,
    new_ticket_id,
    new_user_id,
)
from shero_backend.models.order import Money, Order
from shero_backend.models.user import User
from shero_backend.repositories.database import init_db, make_engine
from shero_backend.services.conversation_service import _validate_customer, create_title


def test_unit_create_and_verify_jwt_token(monkeypatch):
    """Unit: create_token and verify_token happy path.

    What we are testing:
        HS256 JWT generation and claim validation in auth/tokens.py.
    Input:
        user(id="usr_1", name="u1", email="u1@e.com", role="customer"),
        session_id="ses_1", token_type="access".
    Expected Result:
        verify_token returns claims with sub="usr_1", role="customer", sid="ses_1".
    """
    monkeypatch.setenv("JWT_SECRET_KEY", "unit_test_secret_key_at_least_32_chars")
    user = SimpleNamespace(id="usr_1", name="u1", email="u1@e.com", role="customer")
    token = create_token(user, "ses_1", "access")
    claims = verify_token(token, "access")
    assert claims["sub"] == "usr_1"
    assert claims["role"] == "customer"
    assert claims["sid"] == "ses_1"
    assert claims["token_type"] == "access"


def test_unit_verify_token_rejects_tampered_expired_and_wrong_type(monkeypatch):
    """Unit: verify_token security rejections.

    What we are testing:
        Signature tampering, expired tokens, and token_type mismatch.
    Input:
        (a) Token with modified last char; (b) Token issued 10 hours ago; (c) Access token verified as "refresh".
    Expected Result:
        InvalidToken raised in all three cases.
    """
    monkeypatch.setenv("JWT_SECRET_KEY", "unit_test_secret_key_at_least_32_chars")
    user = SimpleNamespace(id="usr_1", name="u1", email="u1@e.com", role="customer")

    valid = create_token(user, "ses_1", "access")
    tampered = valid[:-1] + ("A" if valid[-1] != "A" else "B")
    with pytest.raises(InvalidToken):
        verify_token(tampered, "access")

    with pytest.raises(InvalidToken):
        verify_token(valid, "refresh")

    old_now = datetime.now(UTC) - timedelta(hours=10)
    expired = create_token(user, "ses_1", "access", now=old_now)
    with pytest.raises(InvalidToken):
        verify_token(expired, "access")


def test_unit_token_hash_is_deterministic_sha256():
    """Unit: token_hash produces 64-char hex SHA-256 digest.

    What we are testing:
        auth/tokens.py token_hash().
    Input:
        "sample_refresh_token"
    Expected Result:
        Deterministic 64-character lowercase hex string.
    """
    h1 = token_hash("sample_refresh_token")
    h2 = token_hash("sample_refresh_token")
    assert h1 == h2
    assert len(h1) == 64


def test_unit_money_decorator_and_order_check_constraints(tmp_path):
    """Unit: Money TypeDecorator & Order table CheckConstraints.

    What we are testing:
        Money bind/result conversion and SQLite CheckConstraint (quantity > 0).
    Input:
        (a) Decimal("19.95") -> "19.95" -> Decimal("19.95");
        (b) Order with quantity=0.
    Expected Result:
        (a) Round-trips Decimal cleanly; (b) IntegrityError raised on commit.
    """
    money = Money()
    assert money.process_bind_param(Decimal("19.95"), None) == "19.95"
    assert money.process_result_value("19.95", None) == Decimal("19.95")
    assert money.process_bind_param(None, None) is None

    engine = make_engine(tmp_path / "unit_order.db")
    init_db(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(User(id="usr_1", name="u1", email="u1@e.com", password_hash="h", role="customer"))
        db.flush()
        db.add(Order(
            order_id="ORD-BAD", customer_id="usr_1", order_date="2026-01-01",
            product_sku="S1", product_name="Item", quantity=0,
            unit_price=Decimal("10.00"), order_total=Decimal("0.00"), order_status="new",
        ))
        with pytest.raises(IntegrityError):
            db.commit()
    engine.dispose()


def test_unit_id_prefixes():
    """Unit: ID generator prefixes in config/ids.py.

    What we are testing:
        new_user_id, new_session_id, new_conversation_id, new_message_id, new_ticket_id.
    Input:
        No arguments.
    Expected Result:
        Strings starting with usr_, ses_, cnv_, msg_, tkt_ respectively.
    """
    assert new_user_id().startswith("usr_")
    assert new_session_id().startswith("ses_")
    assert new_conversation_id().startswith("cnv_")
    assert new_message_id().startswith("msg_")
    assert new_ticket_id().startswith("tkt_")


def test_unit_create_title_and_validate_customer(tmp_path):
    """Unit: create_title formatting and _validate_customer role/active checks.

    What we are testing:
        services/conversation_service.py create_title() and _validate_customer().
    Input:
        (a) "   ", "  Hello   world  ", "a" * 60;
        (b) Inactive user and reviewer user passed to _validate_customer.
    Expected Result:
        (a) "New conversation", "Hello world", 50-char truncated string ending with "…";
        (b) PermissionError raised for inactive or non-customer users.
    """
    assert create_title("   ") == "New conversation"
    assert create_title("  Hello   world  ") == "Hello world"
    long_title = create_title("a" * 60, limit=50)
    assert len(long_title) == 50
    assert long_title.endswith("…")

    engine = make_engine(tmp_path / "unit_cust.db")
    init_db(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add_all([
            User(id="u_act", name="a", email="a@e.com", password_hash="h", role="customer", is_active=True),
            User(id="u_inact", name="b", email="b@e.com", password_hash="h", role="customer", is_active=False),
            User(id="u_rev", name="c", email="c@e.com", password_hash="h", role="reviewer", is_active=True),
        ])
        db.commit()

        assert _validate_customer(db, "u_act").id == "u_act"
        with pytest.raises(PermissionError):
            _validate_customer(db, "u_inact")
        with pytest.raises(PermissionError):
            _validate_customer(db, "u_rev")
    engine.dispose()
