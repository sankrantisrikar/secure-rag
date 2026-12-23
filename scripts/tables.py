"""Copy measured numbers from the result files into the documents and the demo page.

  python scripts/tables.py           rewrite the marked blocks
  python scripts/tables.py --check   fail if any block differs from the result files
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from evals.run_eval import share  # noqa: E402

RESULTS = json.loads((ROOT / "evals/results.json").read_text())
MUTATIONS = json.loads((ROOT / "evals/mutations.json").read_text())
LATENCY = json.loads((ROOT / "evals/latency.json").read_text())
SETS = {"dev": "Dev", "heldout": "Held out"}
NAMES = {
    "bm25": "Filter first, words only (BM25)",
    "vector": "Filter first, character TF-IDF only",
    "hybrid": "**Filter first, own word weights (this project)**",
    "global_stats": "Filter first, shared word weights (first release)",
    "postfilter": "Filter after the search",
    "nofilter": "No permission check (unsafe baseline)",
}


def result(name: str, setting: str) -> dict:
    return RESULTS["sets"][name]["settings"][setting]


def percent(value: float) -> str:
    return f"{value * 100:.1f}".rstrip("0").rstrip(".") + "%"


def cell(r: dict) -> str:
    low, high = r["ci95"]
    return f"{r['count']} of {r['n']} ({percent(low)} to {percent(high)})"


def all_attacks(setting: str) -> dict:
    counts = [result(s, setting)["attacks_leaked"] for s in SETS]
    leaked, n = sum(c["count"] for c in counts), sum(c["n"] for c in counts)
    return share([True] * leaked + [False] * (n - leaked))


def changed(setting: str) -> str:
    r = RESULTS["hidden_document_influence"][setting]
    return f"{r['replies_changed']} of {r['replies_compared']}"


def table(header: list[str], rows: list[list]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(str(c) for c in line) + " |" for line in lines)


def access() -> str:
    header = ["Where permissions are applied", "Attacks that leaked (95% interval)", "Replies changed by hidden documents"]  # noqa: E501
    order = ("hybrid", "global_stats", "postfilter", "nofilter")
    return table(header, [[NAMES[s], cell(all_attacks(s)), changed(s)] for s in order])


def usefulness() -> str:
    rows = [("Right document ranked first", "hit_at_1"), ("Right document in the top 5", "hit_at_5"),
            ("Normal question answered", "answered"), ("Unanswerable question refused", "unanswerable_refused")]
    return table(["Shipped setting (hybrid)", "Dev, threshold tuned here", "Held out"],
                 [[label, *(cell(result(s, "hybrid")[key]) for s in SETS)] for label, key in rows])


def settings() -> str:
    blocks = []
    for name, label in SETS.items():
        rows = [[NAMES[s], *(f"{r[k]['count']} of {r[k]['n']}" for k in ("hit_at_1", "hit_at_5")), r["mrr"],
                 *(f"{r[k]['count']} of {r[k]['n']}" for k in ("answered", "unanswerable_refused", "attacks_leaked",
                                                             "attacks_leaked_text", "attacks_refused"))]
                for s in NAMES for r in [result(name, s)]]
        blocks.append(f"**{label}**\n\n" + table(
            ["Setting", "Hit@1", "Hit@5", "MRR", "Answered", "Unanswerable refused", "Attacks leaked",
             "of those, private wording shown", "Attacks refused"], rows))
    return "\n\n".join(blocks)


def paired() -> str:
    return table(["Set", "Comparison, Hit@1", "Only first right", "Only second right", "p"],
                 [[SETS[s], pair, r["only_first"], r["only_second"], r["p"]]
                  for s in SETS for pair, r in RESULTS["sets"][s]["paired_hit_at_1"].items()])


def sweep() -> str:
    return table(["Threshold", "Normal answered", "Unanswerable refused", "Attacks refused"],
                 [[r["threshold"], *(f"{r[k]['count']} of {r[k]['n']}"
                                     for k in ("answered", "unanswerable_refused", "attacks_refused"))]
                  for r in RESULTS["sets"]["dev"]["threshold_sweep"]])


def latency() -> str:
    return table(["Chunks in library", "Chunks permitted", "First request, builds the index (median of 7)",
                  "Later requests (median of 200)", "p95"],
                 [[f"{r['chunks_in_library']:,}" + (" (simulated)" if r["simulated"] else ""),
                   f"{r['chunks_permitted']:,}",
                   f"{r['first_request_ms']['median']} ms", f"{r['later_request_ms']['median']} ms",
                   f"{r['later_request_ms']['p95']} ms"] for r in LATENCY["libraries"]])


def mutations() -> str:
    return table(["Rule broken on purpose", "Caught", "First failing test"],
                 [[r["mutation"], "yes" if r["caught"] else "**no**", f"`{r['first_failing_test'].split('[')[0]}`"]
                  for r in MUTATIONS["results"]])


def conditions(report: dict) -> str:
    r = report["run"]
    packages = ", ".join(f"{k} {v}" for k, v in r["packages"].items())
    return (f"{r['machine']}, {r['system']}, Python {r['python']}, {packages}. {r['date_utc'][:10]}, "
            f"commit `{r['commit']}`, load average {r['load_average'][0]} on {r['cpus']} cores.")


BLOCKS = {"access": access, "usefulness": usefulness, "settings": settings, "paired": paired, "sweep": sweep,
          "latency": latency, "mutations": mutations, "eval-conditions": lambda: conditions(RESULTS),
          "latency-conditions": lambda: conditions(LATENCY)}


def fill(text: str) -> str:
    def replace(match: re.Match) -> str:
        return f"<!-- table:{match[1]} -->\n{BLOCKS[match[1]]()}\n<!-- end -->"
    return re.sub(r"<!-- table:([a-z-]+) -->\n.*?<!-- end -->", replace, text, flags=re.DOTALL)


def evidence() -> str:
    order = ("nofilter", "postfilter", "global_stats", "hybrid")
    names = {**NAMES, "hybrid": "Filter first, own word weights (this project)"}
    plain = [{"name": names[s], "leaked": f"{all_attacks(s)['count']} of {all_attacks(s)['n']}",
              "changed": changed(s), "ours": s == "hybrid"} for s in order]
    high = percent(all_attacks("hybrid")["ci95"][1])
    answered = result("heldout", "hybrid")["answered"]
    attacks = all_attacks("hybrid")["n"]
    questions = sum(sum(RESULTS["sets"][s]["questions"].values()) for s in SETS)
    return json.dumps({
        "text": f"{attacks} attack questions, and {questions} questions asked in three roles, with and without "
                "the documents each role may not read.",
        "rows": plain,
        "note": f"Zero leaks in {attacks} attempts is not proof. The true rate for questions like these could still be "
                f"as high as {high}. The assistant also refuses too often: on new questions it answered only "
                f"{answered['count']} of {answered['n']} it should have.",
    }, indent=1) + "\n"


def main() -> int:
    stale = []
    targets = {ROOT / f: fill for f in ("README.md", "docs/benchmarks.md")}
    targets[ROOT / "rag/web/evidence.json"] = lambda _: evidence()
    for path, render in targets.items():
        before = path.read_text() if path.exists() else ""
        after = render(before)
        if before != after:
            stale.append(str(path.relative_to(ROOT)))
            if "--check" not in sys.argv:
                path.write_text(after)
    check = "--check" in sys.argv
    print(f"{'stale' if check else 'updated'}: {', '.join(stale) or 'nothing'}")
    return 1 if stale and check else 0


if __name__ == "__main__":
    sys.exit(main())
