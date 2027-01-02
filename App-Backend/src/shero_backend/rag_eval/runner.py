"""Run an evaluation and persist a uniquely named dashboard report."""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from shero_backend.config.settings import DATA_DIR, FAQ_CSV_PATH
from .dashboard_report import summarize
from .evaluate import evaluate, load_cases, load_faqs

REPORTS_DIR = DATA_DIR / "evaluation_reports"
PREREQUISITE_EXIT = 3


class EvaluationPrerequisiteError(ValueError):
    """An evaluation cannot start. The message is safe to show in the dashboard."""


def build_expanded_index(index):
    """Build the temporary FAQ index and identify provider failures safely."""
    import httpx
    from google.genai.errors import APIError
    from shero_backend.rag.ingestion.faq_pipeline import ingest_faq

    try:
        ingest_faq(FAQ_CSV_PATH.read_text(encoding="utf-8-sig"), index_dir=index)
    except APIError as exc:
        raise EvaluationPrerequisiteError(
            f"Expanded FAQ evaluation could not build its Gemini embedding index (HTTP {exc.code})."
        ) from exc
    except httpx.RequestError as exc:
        raise EvaluationPrerequisiteError(
            "Expanded FAQ evaluation could not reach Gemini to build its embedding index."
        ) from exc


def save_dashboard_report(report, kind):
    report["evaluation_type"] = kind
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    path = REPORTS_DIR / f"dashboard_report_{timestamp}.json"
    with path.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
        file.write("\n")
    return path


def run_evaluation(kind="offline"):
    if kind == "offline":
        result = evaluate(load_cases(), load_faqs())
        rows = [{"retrieval": {"keyword": {"metrics": row["metrics"], "seconds": 0}},
                 "sources": [], "errors": []} for row in result["rows"]]
        report = summarize(rows, "evaluation_golden_dataset/cases.json")
        report["metric_notes"]["scope"] = "Standalone TF-IDF baseline, not the production keyword retriever or generated answers."
        report["retrieval"]["keyword"]["mean_seconds"] = None
    elif kind in {"live", "expanded"}:
        missing = [key for key in ("GOOGLE_API_KEY", "GROQ_API_KEY") if not os.getenv(key, "").strip()]
        if missing:
            raise EvaluationPrerequisiteError(f"Set {', '.join(missing)} in .env before running {kind} evaluation.")
        from .live_evaluation import run
        if kind == "expanded":
            from .expanded_evaluation import load_expanded_cases
            cases = load_expanded_cases()
            with TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
                index = Path(temporary) / "chroma"
                build_expanded_index(index)
                rows = run(cases=cases, index_dir=index)
            source = "evaluation_golden_dataset/faq_expansion.json"
        else:
            rows = run()
            source = "evaluation_golden_dataset/cases.json"
        report = summarize(rows, source)
    else:
        raise ValueError("Unknown evaluation type")
    return save_dashboard_report(report, kind)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", choices=("offline", "live", "expanded"), default="offline")
    args = parser.parse_args()
    try:
        print(run_evaluation(args.kind).name, flush=True)
    except EvaluationPrerequisiteError as exc:
        print(exc, file=sys.stderr)
        sys.exit(PREREQUISITE_EXIT)
