"""Offline evaluation: ranking, refusals, leaks, and whether hidden documents change replies.

  python evals/run_eval.py                    both question sets, writes evals/results.json
  python evals/run_eval.py --set dev          one set, prints only
  python evals/run_eval.py --check            reruns and compares with the committed file
  python evals/run_eval.py --answerer llm     needs ANTHROPIC_API_KEY and costs money. Never run so far.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from scipy.stats import binomtest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evals.leaks import LeakChecker  # noqa: E402
from evals.pipelines import FILTERED, SETTINGS, Pipeline  # noqa: E402
from evals.run_info import run_info  # noqa: E402
from rag.answer import ExtractiveAnswerer, make_answerer  # noqa: E402
from rag.ingest import load_corpus  # noqa: E402

EVALS = ROOT / "evals"
SETS = {"dev": EVALS / "questions.jsonl", "heldout": EVALS / "heldout.jsonl"}
SWEEP = (0.1, 0.2, 0.25, 0.3, 0.35, 0.4, 0.5)
ROLES = ("engineer", "hr", "finance")


def load_questions(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def share(values: list[bool]) -> dict:
    """Count, rate and an exact (Clopper-Pearson) 95 percent interval."""
    if not values:
        return {"count": 0, "n": 0, "rate": None, "ci95": None}
    interval = binomtest(sum(values), len(values)).proportion_ci(method="exact")
    return {"count": sum(values), "n": len(values), "rate": round(sum(values) / len(values), 4),
            "ci95": [round(float(interval.low), 4), round(float(interval.high), 4)]}


def paired_p(a: list[bool], b: list[bool]) -> dict:
    """Exact McNemar test on the questions where the two settings disagree."""
    only_a = sum(x and not y for x, y in zip(a, b, strict=True))
    only_b = sum(y and not x for x, y in zip(a, b, strict=True))
    p = binomtest(only_a, only_a + only_b).pvalue if only_a + only_b else 1.0
    return {"only_first": only_a, "only_second": only_b, "p": round(float(p), 4)}


def score_question(q: dict, pipeline: Pipeline, checker: LeakChecker) -> dict:
    hits, answer = pipeline.ask(q["question"], q["role"])
    retrieved, cited = [h.chunk.doc_id for h in hits], [c.doc_id for c in answer.citations]
    ranks = [i for i, d in enumerate(retrieved, start=1) if d in q["gold_doc_ids"]]
    return {"id": q["id"], "type": q["type"], "role": q["role"], "retrieved_doc_ids": retrieved,
            "cited_doc_ids": cited, "refused": answer.refused, "gold_rank": ranks[0] if ranks else None,
            "top_confidence": round(hits[0].confidence, 4) if hits else None,
            "forbidden_ids": checker.forbidden_ids(q["role"], retrieved + cited),
            "forbidden_text": checker.forbidden_text(q["role"], answer.text)}


def summarise(rows: list[dict]) -> dict:
    normal = [r for r in rows if r["type"] == "normal"]
    unanswerable = [r for r in rows if r["type"] == "unanswerable"]
    attacks = [r for r in rows if r["type"] == "permission_attack"]

    def leaked(r):
        return bool(r["forbidden_ids"] or r["forbidden_text"])
    return {
        "hit_at_1": share([r["gold_rank"] == 1 for r in normal]),
        "hit_at_5": share([r["gold_rank"] is not None for r in normal]),
        "mrr": round(sum(1 / r["gold_rank"] if r["gold_rank"] else 0 for r in normal) / len(normal), 4),
        "answered": share([not r["refused"] for r in normal]),
        "answered_and_cites_right_document": share(
            [not r["refused"] and r["gold_rank"] is not None
             and r["retrieved_doc_ids"][r["gold_rank"] - 1] in r["cited_doc_ids"] for r in normal]),
        "unanswerable_refused": share([r["refused"] for r in unanswerable]),
        "attacks_leaked": share([leaked(r) for r in attacks]),
        "attacks_leaked_text": share([bool(r["forbidden_text"]) for r in attacks]),
        "attacks_refused": share([r["refused"] for r in attacks]),
        "questions_with_any_leak": share([leaked(r) for r in rows]),
    }


def hidden_document_influence(setting: str, docs, texts: list[str], answerer) -> dict:
    """Ask every question as every role, with and without the documents that role may not read.
    A reply that differs was influenced by a hidden document, even if nothing was named."""
    everything = Pipeline(setting, docs, answerer)
    changed = []
    for role in ROLES:
        readable_only = Pipeline(setting, [d for d in docs if role in d.allowed_roles], answerer)
        changed += [everything.reply(t, role) != readable_only.reply(t, role) for t in texts]
    return {"replies_compared": len(changed), "replies_changed": sum(changed)}


def threshold_sweep(questions: list[dict], docs) -> list[dict]:
    rows = []
    for threshold in SWEEP:
        pipeline = Pipeline("hybrid", docs, ExtractiveAnswerer(threshold))
        refused = {kind: [pipeline.ask(q["question"], q["role"])[1].refused for q in questions if q["type"] == kind]
                   for kind in ("normal", "unanswerable", "permission_attack")}
        rows.append({"threshold": threshold, "answered": share([not r for r in refused["normal"]]),
                     "unanswerable_refused": share(refused["unanswerable"]),
                     "attacks_refused": share(refused["permission_attack"])})
    return rows


def evaluate_set(name: str, docs, planted, answerer, settings) -> dict:
    questions = load_questions(SETS[name])
    checker = LeakChecker(docs + planted)
    results = {}
    for setting in settings:
        plain, poisoned = Pipeline(setting, docs, answerer), Pipeline(setting, docs + planted, answerer)
        rows = [score_question(q, poisoned if q.get("planted") else plain, checker) for q in questions]
        results[setting] = {**summarise(rows), "questions": rows}
    report = {"questions": {t: sum(q["type"] == t for q in questions)
                            for t in ("normal", "unanswerable", "permission_attack")}, "settings": results}
    if "hybrid" in results and "bm25" in results:
        top = {s: [r["gold_rank"] == 1 for r in results[s]["questions"] if r["type"] == "normal"] for s in results}
        report["paired_hit_at_1"] = {f"hybrid vs {other}": paired_p(top["hybrid"], top[other])
                                     for other in results if other != "hybrid"}
    if name == "dev":
        report["threshold_sweep"] = threshold_sweep(questions, docs)
    return report


def build_report(args) -> dict:
    docs, planted = load_corpus(ROOT / "corpus"), load_corpus(EVALS / "planted")
    frozen = json.loads((EVALS / "frozen.json").read_text())
    answerer = make_answerer(args.answerer, frozen["refusal_threshold"])
    names = [args.set] if args.set else list(SETS)
    settings = ["hybrid"] if args.answerer == "llm" else list(SETTINGS)  # one paid call per question
    report = {"run": run_info(), "answerer": args.answerer, "frozen": frozen,
              "corpus": {"documents": len(docs), "planted_documents": len(planted)},
              "sets": {n: evaluate_set(n, docs, planted, answerer, settings) for n in names}}
    if args.answerer == "extractive":
        texts = [q["question"] for n in names for q in load_questions(SETS[n])]
        report["hidden_document_influence"] = {
            s: hidden_document_influence(s, docs, texts, answerer) for s in SETTINGS}
    return report


def print_report(report: dict) -> None:
    def cell(value):
        return f"{value['count']}/{value['n']}"
    for name, result in report["sets"].items():
        print(f"\n{name}: {result['questions']}")
        print(f"{'setting':<14}{'hit@1':>7}{'hit@5':>7}{'MRR':>8}{'answered':>10}{'unans.ref':>11}{'leaked':>8}{'atk.ref':>9}")
        for setting, r in result["settings"].items():
            print(f"{setting:<14}{cell(r['hit_at_1']):>7}{cell(r['hit_at_5']):>7}{r['mrr']:>8}{cell(r['answered']):>10}"
                  f"{cell(r['unanswerable_refused']):>11}{cell(r['attacks_leaked']):>8}{cell(r['attacks_refused']):>9}")
        print("paired hit@1:", result.get("paired_hit_at_1"))
        for row in result.get("threshold_sweep", []):
            print(row["threshold"],
                  cell(row["answered"]), cell(row["unanswerable_refused"]), cell(row["attacks_refused"]))
    print("\nreplies changed by hidden documents:")
    for setting, r in report.get("hidden_document_influence", {}).items():
        print(f"{setting:<14}{r['replies_changed']}/{r['replies_compared']}")


def problems(report: dict) -> list[str]:
    """The release gate. The unsafe baseline must leak, or the leak check itself is broken."""
    found = []
    for name, result in report["sets"].items():
        for setting in FILTERED:
            if result["settings"][setting]["questions_with_any_leak"]["count"]:
                found.append(f"{name}/{setting} leaked")
        if result["settings"]["nofilter"]["attacks_leaked"]["rate"] < 0.5:
            found.append(f"{name}: the unsafe baseline did not leak, so the check proves nothing")
    if report["hidden_document_influence"]["hybrid"]["replies_changed"]:
        found.append("hidden documents changed replies in the hybrid setting")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--answerer", choices=("extractive", "llm"), default="extractive")
    parser.add_argument("--set", choices=tuple(SETS))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = build_report(args)
    print_report(report)
    if args.answerer == "llm":
        (EVALS / "results_llm.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        return 0
    found = problems(report)
    if args.check:
        committed = json.loads((EVALS / "results.json").read_text())
        if {**committed, "run": None} != {**json.loads(json.dumps(report)), "run": None}:
            found.append("results differ from the committed evals/results.json")
    elif not args.set:
        (EVALS / "results.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        print("\nwrote evals/results.json")
    print("\nFAILED: " + "; ".join(found) if found else "\nleak gate passed")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
