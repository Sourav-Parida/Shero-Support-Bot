"""Admin endpoint for direct FAQ ingestion."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException

from shero_backend.api.routes.admin import current_admin
from shero_backend.api.routes.auth import AuthContext
from shero_backend.config.settings import FAQ_CSV_PATH
from shero_backend.rag.ingestion.faq_pipeline import ingest_faq

router = APIRouter(prefix="/admin/faq-index", tags=["FAQ index"])


def _replace_faq_index(csv_content: str, invalid_csv_message: str) -> dict:
    if not csv_content.strip() or len(csv_content.encode("utf-8")) > 2_000_000:
        raise HTTPException(422, invalid_csv_message)
    try:
        return ingest_faq(csv_content)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("")
def ingest_faq_csv(
    csv_content: Annotated[str, Body(media_type="text/csv")],
    auth: Annotated[AuthContext, Depends(current_admin)],
) -> dict:
    """Validate, embed, and immediately replace the shared FAQ index."""
    return _replace_faq_index(csv_content, "Provide a nonempty CSV under 2 MB")


@router.post("/reingest")
def reingest_faq_csv(auth: Annotated[AuthContext, Depends(current_admin)]) -> dict:
    """Rebuild the shared FAQ index from the backend's configured faq.csv."""
    try:
        csv_content = Path(FAQ_CSV_PATH).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise HTTPException(500, "Configured FAQ CSV could not be read") from exc
    return _replace_faq_index(csv_content, "Configured FAQ CSV must be nonempty and under 2 MB")
