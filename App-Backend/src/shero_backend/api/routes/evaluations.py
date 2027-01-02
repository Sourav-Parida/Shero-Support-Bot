"""Admin-only evaluation and saved-report endpoints."""

import json
import subprocess
import sys
import threading
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from shero_backend.api.routes.admin import current_admin
from shero_backend.api.routes.auth import AuthContext
from shero_backend.rag_eval.runner import PREREQUISITE_EXIT, REPORTS_DIR
from shero_backend.schemas.evaluations import EvaluationRequest

router = APIRouter(prefix="/admin/evaluations", tags=["admin evaluations"])


_run_lock = threading.Lock()


def _list_reports(reports_dir: Path) -> list[dict]:
    """Read valid saved reports newest first."""
    if not reports_dir.is_dir():
        return []
    reports = []
    for path in sorted(reports_dir.glob("dashboard_report_*.json"), reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            reports.append({"filename": path.name, "report": data})
    return reports


@router.post("/run")
def run_evaluation(request: EvaluationRequest, auth: Annotated[AuthContext, Depends(current_admin)]):
    if not _run_lock.acquire(blocking=False):
        raise HTTPException(409, "An evaluation is already running")

    try:
        try:
            completed = subprocess.run(
                [sys.executable, "-m", "shero_backend.rag_eval.runner", "--kind", request.kind],
                capture_output=True, text=True, timeout=3600, check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(504, "Evaluation timed out") from exc

        if completed.returncode == PREREQUISITE_EXIT:
            details = completed.stderr.strip().splitlines()
            raise HTTPException(500, details[-1] if details else "An evaluation prerequisite is unavailable")
        if completed.returncode != 0:
            raise HTTPException(500, "Evaluation failed; check the evaluation prerequisites")

        lines = completed.stdout.strip().splitlines()
        if not lines:
            raise HTTPException(500, "Evaluation completed without a report filename")
        for report in _list_reports(REPORTS_DIR):
            if report["filename"] == lines[-1]:
                return report
        raise HTTPException(500, "Evaluation completed without a readable report")
    finally:
        _run_lock.release()


@router.get("/reports")
def list_reports(auth: Annotated[AuthContext, Depends(current_admin)]):
    return _list_reports(REPORTS_DIR)
