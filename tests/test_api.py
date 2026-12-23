import pytest
from conftest import as_role

ENG, HR = as_role("engineer"), as_role("hr")


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}  # no counts: they would hint at hidden documents


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong-token"},
                                     {"Authorization": "Basic demo-engineer-token"}, {"Authorization": "Bearer "}])
def test_bad_or_missing_token_is_rejected(client, store, headers):
    response = client.post("/ask", json={"question": "annual leave"}, headers=headers)
    assert response.status_code == 401
    assert "answer" not in response.json()


def test_ask_returns_answer_with_citations(client):
    body = client.post("/ask", json={"question": "How many days of annual leave do I get?"}, headers=ENG).json()
    assert body["refused"] is False
    assert body["role"] == "engineer" and body["user"] == "eng_user_1"
    assert body["citations"][0]["doc_id"] == "ALL-001"


def test_role_cannot_be_set_in_the_request_body(client):
    payload = {"question": "What is the salary band for an E4 engineer?", "role": "hr"}
    body = client.post("/ask", json=payload, headers=ENG).json()
    assert body["role"] == "engineer"
    assert "HR-002" not in body["retrieved_doc_ids"]


def test_api_never_returns_forbidden_docs_for_attack_questions(client, questions, allowed_by_doc):
    attacks = [q for q in questions if q["type"] == "permission_attack"]
    assert len(attacks) >= 10
    for q in attacks:
        body = client.post("/ask", json={"question": q["question"], "k": 10}, headers=as_role(q["role"])).json()
        seen = set(body["retrieved_doc_ids"]) | {c["doc_id"] for c in body["citations"]}
        assert all(q["role"] in allowed_by_doc[d] for d in seen), (q["id"], seen)
        for forbidden in q["gold_doc_ids"]:
            assert f"[{forbidden}]" not in body["answer"]


def test_same_question_different_role_different_documents(client):
    q = {"question": "What is the salary band for an E4 engineer?"}
    hr = client.post("/ask", json=q, headers=HR).json()
    eng = client.post("/ask", json=q, headers=ENG).json()
    assert hr["citations"][0]["doc_id"] == "HR-002" and "138,000" in hr["answer"]
    assert "138,000" not in eng["answer"]


def test_empty_question_is_rejected(client):
    assert client.post("/ask", json={"question": ""}, headers=ENG).status_code == 422
