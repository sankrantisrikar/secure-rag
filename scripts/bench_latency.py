"""What building one index per permitted set costs. Writes evals/latency.json. Takes about a minute.

The larger libraries are the 34 documents copied with a made-up word added, so they are simulated.
Times are for retrieval and the extractive answer inside one process, without HTTP.
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from evals.run_info import run_info  # noqa: E402
from rag.answer import ExtractiveAnswerer  # noqa: E402
from rag.auth import User  # noqa: E402
from rag.ingest import ingest_documents, load_corpus  # noqa: E402
from rag.retrieval import Retriever  # noqa: E402
from rag.service import Assistant  # noqa: E402
from rag.store import Store  # noqa: E402

COPIES = (1, 10, 50)
COLD_RUNS, WARM_RUNS = 7, 200


def milliseconds(action) -> float:
    start = time.perf_counter()
    action()
    return (time.perf_counter() - start) * 1000


def measure(copies: int, questions: list[str]) -> dict:
    originals = load_corpus(ROOT / "corpus")
    docs = originals + [replace(d, doc_id=f"{d.doc_id}-{n}", body=f"{d.body} Site code zq{n}x.")
                        for n in range(1, copies) for d in originals]
    store = Store(":memory:")
    chunks = ingest_documents(store, docs)["chunks"]
    user = User("bench", "engineer")

    def assistant():
        return Assistant(store, Retriever(store), ExtractiveAnswerer(0.3))
    cold = [milliseconds(lambda: assistant().ask(user, questions[0])) for _ in range(COLD_RUNS)]
    warm_assistant = assistant()
    warm_assistant.ask(user, questions[0])
    warm = [milliseconds(lambda q=questions[i % len(questions)]: warm_assistant.ask(user, q)) for i in range(WARM_RUNS)]
    return {"chunks_in_library": chunks, "chunks_permitted": len(store.chunks_for_role("engineer")),
            "simulated": copies > 1,
            "first_request_ms": {"n": COLD_RUNS, "median": round(statistics.median(cold), 1),
                                 "min": round(min(cold), 1), "max": round(max(cold), 1)},
            "later_request_ms": {"n": WARM_RUNS, "median": round(statistics.median(warm), 2),
                                 "p95": round(statistics.quantiles(warm, n=20)[-1], 2)}}


def main() -> None:
    lines = (ROOT / "evals" / "questions.jsonl").read_text().splitlines()
    questions = [json.loads(line)["question"] for line in lines]
    measure(1, questions)  # warm-up: imports and first-call costs
    report = {"run": run_info(), "libraries": [measure(c, questions) for c in COPIES]}
    (ROOT / "evals" / "latency.json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
