"""Break the access rules on purpose, one change at a time, and check that a test notices.

A clean control run comes first. Without it, a broken setup would look like a caught mutation.
Writes evals/mutations.json. Takes about a minute.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from evals.run_info import run_info  # noqa: E402

MUTATIONS = [
    ("the role filter always matches", "rag/store.py", '"WHERE r.role = ? ORDER BY c.chunk_id"',
     '"WHERE r.role = ? OR 1=1 GROUP BY c.chunk_id ORDER BY c.chunk_id"'),
    ("open-by-id skips the role", "rag/store.py", "WHERE r.role = ? AND c.doc_id = ? ",
     "WHERE (r.role = ? OR 1=1) AND c.doc_id = ? GROUP BY c.chunk_id "),
    ("word weights come from the whole library", "rag/retrieval.py", "return PermittedIndex(chunks)",
     "index = PermittedIndex(chunks); "
     "index.fit_vectors([c.search_text for c in self.store.all_chunks_unfiltered()]); return index"),
    ("the index cache ignores the permitted set", "rag/retrieval.py",
     "key = tuple((c.chunk_id, c.search_text) for c in chunks)", "key = ()"),
    ("the index cache ignores edits", "rag/retrieval.py", "(c.chunk_id, c.search_text) for c", "c.chunk_id for c"),
    ("roles are fixed at sign-in", "rag/auth.py", "self._users[user] = replace(self._users[user], role=role)", "pass"),
    ("forbidden documents say so", "rag/api.py", 'raise HTTPException(404, "Document not found")',
     'raise HTTPException(403 if any(c.doc_id == doc_id for c in store.all_chunks_unfiltered()) else 404, "No")'),
    ("health reports the library size", "rag/api.py", '"unavailable" if store.is_empty() else "ok"}',
     '"ok", "chunks": len(store.all_chunks_unfiltered())}'),
    ("anyone may use the operator view", "rag/operator_view.py", "if not user.operator:", "if False:"),
    ("the operator view is always on", "rag/api.py", "if settings.demo:\n        app", "if True:\n        app"),
    ("the audit log keeps every question", "rag/service.py",
     "question if self.audit_question_text else None", "question"),
    ("rejected sign-ins are not logged", "rag/api.py", 'assistant.log("auth_failed", 401, reason=str(exc))', "pass"),
    ("a model may cite documents it was not sent", "rag/answer.py",
     "        return Answer(text, False, citations)",
     "        citations = [Citation(i, i, i) for i in cited_ids]\n        return Answer(text, False, citations)"),
]


def tests_pass(folder: Path) -> tuple[bool, str]:
    run = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider",
                          "--ignore=tests/test_browser.py"], cwd=folder, capture_output=True, text=True)
    failed = [line.split(" ")[1] for line in run.stdout.splitlines() if line.startswith("FAILED")]
    if run.returncode not in (0, 1):
        raise SystemExit(f"pytest could not run:\n{run.stdout}{run.stderr}")
    return run.returncode == 0, failed[0].split("::")[-1] if failed else ""


def main() -> int:
    results = []
    with tempfile.TemporaryDirectory() as temp:
        copy = Path(temp) / "repo"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".venv", ".git", "*.db", "media", "__pycache__"))
        if not tests_pass(copy)[0]:
            raise SystemExit("control run failed: the tests must pass before anything is broken")
        print("control run passed")
        for name, file, old, new in MUTATIONS:
            path = copy / file
            original = path.read_text()
            if original.count(old) != 1:
                raise SystemExit(f"{name}: expected one match in {file}, found {original.count(old)}")
            path.write_text(original.replace(old, new))
            passed, first_failure = tests_pass(copy)
            path.write_text(original)
            results.append({"mutation": name, "file": file, "caught": not passed, "first_failing_test": first_failure})
            print("caught  " if not passed else "SURVIVED", name, "->", first_failure)
    caught = sum(r["caught"] for r in results)
    (ROOT / "evals" / "mutations.json").write_text(json.dumps(
        {"run": run_info(), "control_passed": True, "caught": caught, "total": len(results), "results": results},
        indent=1) + "\n")
    print(f"{caught} of {len(results)} caught")
    return 0 if caught == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
