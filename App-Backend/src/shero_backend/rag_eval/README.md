# RAG evaluation

The dashboard runner is `runner.py`. From the repository root, run:

```bash
uv run python -m shero_backend.rag_eval.runner --kind offline
uv run python -m shero_backend.rag_eval.runner --kind live
uv run python -m shero_backend.rag_eval.runner --kind expanded
```

The offline baseline uses local TF-IDF and the labeled cases. Live evaluates production retrievers and Gemini answers using the configured FAQ index. Expanded builds a temporary index and uses the expansion cases. Live and expanded use Groq to score generated answers and require both Gemini access and `GROQ_API_KEY`. Set `GROQ_EVAL_MODEL` to override the judge model. Reports are saved under `App-Backend/data/evaluation_reports` as timestamped JSON. The offline baseline is not a measurement of production hybrid retrieval or answer quality.

Admin endpoints: `POST /admin/evaluations/run` with JSON `{"kind":"offline"}` (also `live` or `expanded`), `GET /admin/evaluations/reports`, and `GET /admin/evaluations/reports/latest`. All require admin authentication. The run request waits for completion.
