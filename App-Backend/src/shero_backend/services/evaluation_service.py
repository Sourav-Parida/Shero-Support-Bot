"""Run evaluations and read saved dashboard reports."""

import json
import logging
import subprocess
import sys
import threading
from pathlib import Path

from shero_backend.rag_eval.runner import PREREQUISITE_EXIT

logger = logging.getLogger(__name__)
_run_lock = threading.Lock()


def list_reports(reports_dir: Path) -> list[dict]:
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


def run_evaluation(kind: str, reports_dir: Path, run=subprocess.run) -> dict:
    """Run one evaluation and return its saved report."""
    if not _run_lock.acquire(blocking=False):
        raise RuntimeError("An evaluation is already running")
    try:
        try:
            completed = run([sys.executable, "-m", "shero_backend.rag_eval.runner", "--kind", kind],
                            capture_output=True, text=True, timeout=3600, check=False)
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError("Evaluation timed out") from exc
        if completed.returncode == PREREQUISITE_EXIT:
            raise ValueError(completed.stderr.strip().splitlines()[-1] if completed.stderr.strip()
                             else "An evaluation prerequisite is unavailable")
        if completed.returncode != 0:
            logger.error("Evaluation failed (%s): %s", kind, completed.stderr[-4000:])
            raise ValueError("Evaluation failed; check the backend logs and prerequisites")
        lines = completed.stdout.strip().splitlines()
        if not lines:
            raise ValueError("Evaluation completed without a report filename")
        match = next((item for item in list_reports(reports_dir) if item["filename"] == lines[-1]), None)
        if match is None:
            raise ValueError("Evaluation completed without a readable report")
        return match
    finally:
        _run_lock.release()
