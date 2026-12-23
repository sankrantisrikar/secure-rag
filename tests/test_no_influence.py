"""The central rule: what you may not read must not change what you see."""
import random
from dataclasses import replace

import pytest
from conftest import CORPUS, ROLES, as_role, client_for

from evals.pipelines import Pipeline
from rag.answer import ExtractiveAnswerer
from rag.ingest import Document


def reply(client, question, role):
    body = client.post("/ask", json={"question": question}, headers=as_role(role)).json()
    body.pop("request_id")  # random on purpose
    return body


@pytest.mark.parametrize("role", ROLES)
def test_replies_are_identical_when_hidden_documents_are_deleted(role, questions):
    full = client_for(CORPUS)
    readable_only = client_for([d for d in CORPUS if role in d.allowed_roles])
    for q in questions:
        assert reply(full, q["question"], role) == reply(readable_only, q["question"], role), q["id"]


@pytest.mark.parametrize("role", ROLES)
def test_replies_are_identical_when_hidden_documents_are_rewritten(role, questions):
    """Fill every hidden document with the words of the questions. That would move any shared statistic."""
    bait = " ".join(q["question"] for q in questions)
    rewritten = [d if role in d.allowed_roles else replace(d, body=bait) for d in CORPUS]
    before, after = client_for(CORPUS), client_for(rewritten)
    for q in questions:
        assert reply(before, q["question"], role) == reply(after, q["question"], role), q["id"]


def test_random_libraries_with_random_permissions():
    rng = random.Random(7)
    words = "claim refund audit bonus notice leave travel vendor badge rota pager ledger".split()
    for _ in range(40):
        docs = [Document(f"ALL-{i:03}", rng.choice(words), "all-staff", rng.sample(ROLES, rng.randint(1, 3)),
                         " ".join(rng.choices(words, k=rng.randint(5, 40)))) for i in range(12)]
        for role in ROLES:
            visible = [d for d in docs if role in d.allowed_roles]
            if not visible:
                continue
            pipelines = [Pipeline("hybrid", some, ExtractiveAnswerer(0.3)) for some in (docs, visible)]
            for _ in range(5):
                question = " ".join(rng.sample(words, 3))
                assert pipelines[0].reply(question, role) == pipelines[1].reply(question, role)


def test_the_check_can_fail(questions):
    """The two weaker designs never name a hidden document here, yet it changes their replies."""
    visible = [d for d in CORPUS if "engineer" in d.allowed_roles]
    for setting in ("global_stats", "postfilter"):
        full, small = (Pipeline(setting, docs, ExtractiveAnswerer(0.3)) for docs in (CORPUS, visible))
        assert any(full.reply(q["question"], "engineer") != small.reply(q["question"], "engineer") for q in questions)
