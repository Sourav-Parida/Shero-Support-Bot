import unittest
import json
from types import SimpleNamespace

import httpx
import pytest

from shero_backend.rag_eval.evaluate import TfidfBaseline, evaluate, load_cases, load_faqs, metrics


def test_expanded_builds_temporary_index_and_saves_report(tmp_path, monkeypatch):
    from shero_backend.rag.ingestion import faq_pipeline
    from shero_backend.rag_eval import live_evaluation, runner

    monkeypatch.setenv("GOOGLE_API_KEY", "test-google-key")
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")
    monkeypatch.setattr(runner, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(faq_pipeline, "generate_embeddings", lambda chunks: [[1.0, 0.0] for _ in chunks])

    def run(*, cases, index_dir):
        assert index_dir != live_evaluation.CHROMA_DIR
        assert faq_pipeline.faq_index_count(index_dir) >= len(cases)
        return [{"retrieval": {}, "scores": {"correctness": 1}} for _ in cases]

    monkeypatch.setattr(live_evaluation, "run", run)
    report = json.loads(runner.run_evaluation("expanded").read_text(encoding="utf-8"))
    assert report["sample_count"] > 0
    assert report["answer_quality"]["judged_count"] == report["sample_count"]


def test_expanded_embedding_failure_reports_safe_provider_status(tmp_path, monkeypatch):
    from google.genai.errors import ClientError
    from shero_backend.rag.ingestion import faq_pipeline
    from shero_backend.rag_eval import runner
    from fastapi import HTTPException
    from shero_backend.api.routes import evaluations

    def fail(*args, **kwargs):
        raise ClientError(429, {"error": {"message": "private provider response"}})

    monkeypatch.setattr(faq_pipeline, "ingest_faq", fail)
    with pytest.raises(runner.EvaluationPrerequisiteError, match=r"Gemini embedding index \(HTTP 429\)") as failure:
        runner.build_expanded_index(tmp_path)
    assert "private" not in str(failure.value)
    result = SimpleNamespace(returncode=runner.PREREQUISITE_EXIT, stderr=f"{failure.value}\n")
    monkeypatch.setattr(evaluations.subprocess, "run", lambda *args, **kwargs: result)
    request = evaluations.EvaluationRequest(kind="expanded")
    with pytest.raises(HTTPException, match=r"Gemini embedding index \(HTTP 429\)") as error:
        evaluations.run_evaluation(request, auth=object())
    assert error.value.status_code == 500


def test_groq_judge_uses_configured_model_and_parses_scores(monkeypatch):
    """Verify the request and response contract without calling Groq."""
    from shero_backend.rag_eval.live_evaluation import judge_answer

    monkeypatch.setenv("GROQ_EVAL_MODEL", "test-judge")
    scores = {"correctness": 1, "faithfulness": 0, "relevance": 1}

    def respond(request):
        assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
        payload = json.loads(request.content)
        assert payload["model"] == "test-judge"
        assert payload["response_format"] == {"type": "json_object"}
        assert "Approved answer" in payload["messages"][0]["content"]
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(scores)}}]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert judge_answer(client, "Question", "Generated answer", ["Approved answer"], []) == scores


class RetrievalEvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.documents = load_faqs()
        cls.cases = load_cases()

    def test_labels_exist(self):
        ids = {doc["faq_id"] for doc in self.documents}
        self.assertTrue(self.cases)
        self.assertEqual(len({c["query"] for c in self.cases}), len(self.cases))
        for case in self.cases:
            with self.subTest(query=case["query"]):
                self.assertTrue(case["relevant"])
                self.assertTrue(set(case["relevant"]) <= ids)

    def test_metric_math(self):
        score = metrics(["a", "b", "c"], {"b", "c"}, 3)
        self.assertEqual(score["recall"], 1)
        self.assertAlmostEqual(score["precision"], 2 / 3)
        self.assertEqual(score["mrr"], 0.5)
        self.assertLess(score["ndcg"], 1)
        self.assertEqual(metrics(["b", "c"], {"b", "c"}, 2)["ndcg"], 1)
        self.assertEqual(metrics([], {"b"}, 3)["recall"], 0)
        with self.assertRaises(ValueError):
            metrics([], set(), 1)

    def test_empty_and_unknown_queries(self):
        retriever = TfidfBaseline(self.documents)
        self.assertEqual(retriever.search(""), [])
        self.assertEqual(retriever.search("zzzzunseenword"), [])
        self.assertEqual(retriever.search("delivery", 0), [])

    def test_exact_question_ranks_first(self):
        retriever = TfidfBaseline(self.documents)
        self.assertEqual(retriever.search("How long does standard delivery take?", 1),
                         ["FAQ-001"])

    def test_recall_regression(self):
        result = evaluate(self.cases, self.documents)
        self.assertGreaterEqual(result["averages"][3]["recall"], 0.70)
