"""Load the project's synthetic CSV data and initialize the FAQ Chroma index."""
import csv
import argparse
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from contextlib import nullcontext

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from argon2 import PasswordHasher
from sqlalchemy.orm import Session
from shero_backend.config.ids import valid_id

from shero_backend.config.settings import (
    DATABASE_PATH, USERS_CSV_PATH, ORDERS_CSV_PATH, CONVERSATIONS_CSV_PATH,
    MESSAGES_CSV_PATH, TICKETS_CSV_PATH, USER_SESSIONS_CSV_PATH, FAQ_CSV_PATH, CHROMA_DIR,
)

from shero_backend.models.conversation import Conversation, Message
from shero_backend.models.order import Order
from shero_backend.models.ticket import Ticket
from shero_backend.models.user import User, UserSession
from shero_backend.repositories.database import init_db, make_engine
from shero_backend.rag.ingestion.faq_pipeline import ingest_faq
from shero_backend.services.conversation_summary import summarize_conversation
from shero_backend.services.customer_ticket_service import normalize_summary, ticket_category, ticket_description


def import_table(model, path, db_path, id_field="id", prepare=None, dates=(), session=None):
    """Insert new CSV rows; existing IDs are left unchanged."""
    with Path(path).open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError(f"Invalid headers in {path}")
        rows = list(reader)
    ids = [row.get(id_field) for row in rows]
    if not rows or not all(ids) or len(ids) != len(set(ids)):
        raise ValueError(f"Missing or duplicate {id_field} in {path}")

    engine = make_engine(db_path) if session is None else None
    try:
        if engine is not None:
            init_db(engine)
        with Session(engine) if engine is not None else nullcontext(session) as db:
          with db.begin() if engine is not None else nullcontext():
            count = 0
            for row in rows:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError(f"Invalid row in {path}")
                if db.get(model, row[id_field]) is not None:
                    continue
                row = {key: value if value != "" else None for key, value in row.items()}
                for field in dates:
                    if row.get(field):
                        row[field] = datetime.fromisoformat(row[field])
                        if row[field].tzinfo is not None:
                            raise ValueError("Use UTC timestamps without a timezone")
                if prepare:
                    prepare(row, db)
                db.add(model(**row))
                db.flush()
                count += 1
            return count
    finally:
        if engine is not None:
            engine.dispose()


def import_users(input_path=USERS_CSV_PATH, db_path=DATABASE_PATH, session=None):
    """Import demo users with salted Argon2 password hashes."""
    hasher = PasswordHasher()
    def prepare(row, db):
        """Validate and normalize one CSV user before insertion."""
        row["id"] = row["id"].strip()
        row["email"] = row["email"].strip().lower()
        row["role"] = row["role"].strip().lower()
        active = (row["is_active"] or "").strip().lower()
        if not valid_id(row["id"], "usr") or row["role"] not in {"user", "customer", "reviewer"} or active not in {"true", "false"}:
            raise ValueError("Invalid user ID, role, or active status")
        if not row.get("password") or not row.get("name") or not row["email"]:
            raise ValueError("Missing user name, email, or password")
        row["password_hash"] = hasher.hash(row.pop("password"))
        row["is_active"] = active == "true"
    return import_table(User, input_path, db_path, prepare=prepare, session=session)


def import_orders(input_path=ORDERS_CSV_PATH, db_path=DATABASE_PATH, session=None):
    def prepare(row, db):
        if row.get("customer_id") and not valid_id(row["customer_id"], "usr"):
            raise ValueError("Invalid customer ID")
        if row.get("last_event") and len(row["last_event"]) > 255:
            raise ValueError("Order last event exceeds 255 characters")
        for field in ("order_date", "dispatched_date", "estimated_delivery_date", "delivered_date"):
            if row.get(field): date.fromisoformat(row[field])
        row["quantity"] = int(row["quantity"])
        row["unit_price"] = Decimal(row["unit_price"])
        row["order_total"] = Decimal(row["order_total"])
        if (not row["unit_price"].is_finite() or not row["order_total"].is_finite() or
                row["quantity"] <= 0 or row["unit_price"] < 0 or
                row["order_total"] != row["quantity"] * row["unit_price"] or
                any(value >= Decimal("10000000000") or value.normalize().as_tuple().exponent < -2
                    for value in (row["unit_price"], row["order_total"]))):
            raise ValueError("Invalid order quantity, price, or total")
    return import_table(Order, input_path, db_path, id_field="order_id", prepare=prepare, session=session)


def import_conversations(input_path=CONVERSATIONS_CSV_PATH, db_path=DATABASE_PATH, session=None):
    return import_table(Conversation, input_path, db_path, dates=("created_at",), session=session)


def import_messages(input_path=MESSAGES_CSV_PATH, db_path=DATABASE_PATH, session=None):
    return import_table(Message, input_path, db_path, dates=("created_at",), session=session)


def import_tickets(input_path=TICKETS_CSV_PATH, db_path=DATABASE_PATH, session=None):
    def prepare(row, db):
        conversation = db.get(Conversation, row["conversation_id"])
        if not conversation or conversation.customer_id != row["customer_id"]:
            raise ValueError("Ticket conversation does not belong to customer")
        if row.get("order_id"):
            order = db.get(Order, row["order_id"])
            if not order or order.customer_id != row["customer_id"]:
                raise ValueError("Ticket order does not belong to customer")
        if row.get("assigned_reviewer_id"):
            reviewer = db.get(User, row["assigned_reviewer_id"])
            if not reviewer or reviewer.role not in {"reviewer", "admin"}:
                raise ValueError("Ticket assignee must be a reviewer or admin")
        row["summary"] = normalize_summary(summarize_conversation(db, conversation.id, row["customer_id"]))
        row["category"] = ticket_category(row["summary"])
        row["description"] = ticket_description(row["summary"])
    return import_table(Ticket, input_path, db_path, prepare=prepare, dates=("reply_published_at",), session=session)


def import_user_sessions(input_path=USER_SESSIONS_CSV_PATH, db_path=DATABASE_PATH, session=None):
    """Import the demo session rows; live sessions are created by login."""
    return import_table(UserSession, input_path, db_path, dates=("created_at", "expires_at", "revoked_at"), session=session)

def ingest_all(db_path=DATABASE_PATH, chroma_dir=CHROMA_DIR, *, index_faq=True):
    """Load missing synthetic rows and index FAQs only when Chroma is empty."""
    engine = make_engine(db_path)
    try:
        init_db(engine)
        with Session(engine) as db, db.begin():
            tables = {name: function(db_path=db_path, session=db) for name, function in (
                ("Users", import_users), ("Orders", import_orders),
                ("Conversations", import_conversations), ("Messages", import_messages),
                ("Tickets", import_tickets), ("User sessions", import_user_sessions),
            )}
        if index_faq:
            with Path(FAQ_CSV_PATH).open(encoding="utf-8-sig") as faq_file:
                faq_result = ingest_faq(
                    faq_file.read(), skip_if_indexed=True, index_dir=chroma_dir
                )
        else:
            faq_result = {"skipped": True, "reason": "FAQ indexing disabled; keyword search can use the CSV"}
        return {**tables, "FAQ index": faq_result}
    finally:
        engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingest synthetic data and optionally build the FAQ index.")
    parser.add_argument("--skip-faq-index", action="store_true", help="Skip remote embeddings for offline setup")
    args = parser.parse_args()
    for name, count in ingest_all(index_faq=not args.skip_faq_index).items():
        print(f"{name}: {count}")
