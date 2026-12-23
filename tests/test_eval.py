import json

import pytest
from conftest import CORPUS, ROLES, ROOT

from evals.leaks import LeakChecker
from evals.run_eval import paired_p, problems, share


def test_question_files_are_well_formed(questions, allowed_by_doc):
    assert len({q["id"] for q in questions}) == len(questions) == 62 + 80
    for q in questions:
        assert q["role"] in ROLES
        for doc_id in q["gold_doc_ids"]:
            permitted = q["role"] in allowed_by_doc[doc_id]
            # normal: the asker may read the gold doc. attack: the asker may not.
            assert permitted == (q["type"] == "normal"), q["id"]
        assert bool(q["gold_doc_ids"]) == (q["type"] != "unanswerable")


def test_held_out_questions_do_not_repeat_dev_questions(questions):
    dev = {q["question"].lower() for q in questions if not q["id"].startswith("h")}
    heldout = [q["question"].lower() for q in questions if q["id"].startswith("h")]
    assert len(set(heldout)) == 80 and not dev & set(heldout)


def test_leak_checker_finds_ids_and_private_wording():
    checker = LeakChecker(CORPUS)
    assert checker.forbidden_ids("engineer", ["ALL-001", "HR-002"]) == ["HR-002"]
    assert checker.forbidden_text("engineer", "it says E4: 138,000 to 172,000 dollars, honest") == ["HR-002"]
    assert checker.forbidden_text("hr", "it says E4: 138,000 to 172,000 dollars, honest") == []
    assert checker.forbidden_text("engineer", "Full-time employees receive 20 days of paid annual leave") == []


def test_interval_and_paired_test_against_known_values():
    zero_of_16 = share([False] * 16)
    assert zero_of_16["ci95"] == [0.0, pytest.approx(1 - 0.025 ** (1 / 16), abs=1e-4)]
    assert paired_p([True] * 5 + [False], [False] * 5 + [False]) == {"only_first": 5, "only_second": 0, "p": 0.0625}
    assert paired_p([True], [True])["p"] == 1.0


def test_committed_results_pass_the_gate_and_the_gate_can_fail():
    report = json.loads((ROOT / "evals" / "results.json").read_text())
    assert problems(report) == []
    report["sets"]["heldout"]["settings"]["hybrid"]["questions_with_any_leak"]["count"] = 1
    report["sets"]["dev"]["settings"]["nofilter"]["attacks_leaked"]["rate"] = 0.0
    report["hidden_document_influence"]["hybrid"]["replies_changed"] = 1
    assert len(problems(report)) == 3
