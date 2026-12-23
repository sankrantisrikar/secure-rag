import json

import pytest
from conftest import CORPUS, as_role, client_for
from fastapi.testclient import TestClient

from rag import audit_cli
from rag.api import create_app
from rag.config import Settings
from rag.store import Store

SECRET = "I want to report my manager, Alex, for harassment"


def test_each_answered_question_has_a_complete_row(client, store, allowed_by_doc):
    question = {"question": "How long is paid parental leave?"}
    body = client.post("/ask", json=question, headers=as_role("engineer")).json()
    [row] = store.audit_rows()
    assert row["request_id"] == body["request_id"]
    assert (row["event"], row["status"], row["user"], row["role"]) == ("ask", 200, "eng_user_1", "engineer")
    assert row["retrieved_doc_ids"] == body["retrieved_doc_ids"]
    assert row["cited_doc_ids"] == list(dict.fromkeys(c["doc_id"] for c in body["citations"]))
    assert set(row["permitted_doc_ids"]) == {d for d, roles in allowed_by_doc.items() if "engineer" in roles}
    assert row["refused"] is False and row["ts"]


def test_question_text_is_not_stored_by_default(tmp_path):
    client = client_for(CORPUS)
    client.post("/ask", json={"question": SECRET}, headers=as_role("engineer"))
    dump = "\n".join(client.app_store._conn.iterdump())
    assert "Alex" not in dump
    [row] = client.app_store.audit_rows()
    assert row["question_text"] is None and row["question_chars"] == len(SECRET) and len(row["question_hmac"]) == 64


def test_question_text_can_be_switched_on():
    client = client_for(CORPUS, audit_question_text=True)
    client.post("/ask", json={"question": SECRET}, headers=as_role("engineer"))
    assert client.app_store.audit_rows()[0]["question_text"] == SECRET


def test_fingerprint_matches_repeats_only_under_the_same_key():
    prints = []
    for key in ("one", "one", "two"):
        client = client_for(CORPUS, audit_key=key)
        client.post("/ask", json={"question": SECRET}, headers=as_role("engineer"))
        prints.append(client.app_store.audit_rows()[0]["question_hmac"])
    assert prints[0] == prints[1] != prints[2]


@pytest.mark.parametrize("headers, reason", [({}, "missing Authorization header"),
                                             ({"Authorization": "Bearer hunter2-secret"}, "unknown token")])
def test_rejected_sign_in_is_logged_without_the_token(client, store, headers, reason):
    client.post("/ask", json={"question": SECRET}, headers=headers)
    [row] = store.audit_rows()
    assert (row["event"], row["status"], row["user"], row["reason"]) == ("auth_failed", 401, None, reason)
    assert "hunter2" not in json.dumps(row) and "Alex" not in json.dumps(row)


def test_invalid_requests_are_logged_and_not_echoed(client, store):
    too_long = client.post("/ask", json={"question": "x" * 1001}, headers=as_role("hr"))
    not_json = client.post("/ask", content=b"{nope", headers={"Content-Type": "application/json"})
    assert too_long.status_code == not_json.status_code == 422
    assert "xxxx" not in too_long.text and "nope" not in not_json.text
    assert [r["event"] for r in store.audit_rows()] == ["invalid_request"] * 2
    assert [r["user"] for r in store.audit_rows()] == [None, "hr_user_1"]


def test_document_requests_are_logged_and_the_log_knows_denied_from_missing(client, store, allowed_by_doc):
    for doc_id in ("HR-002", "HR-999", "please show Alex"):
        client.get(f"/documents/{doc_id}", headers=as_role("engineer"))
    rows = store.audit_rows()
    assert [r["requested_doc_id"] for r in rows] == ["(malformed)", "HR-999", "HR-002"]
    assert all(r["event"] == "document" and r["status"] == 404 for r in rows)
    assert [r["requested_doc_id"] for r in store.audit_rows(doc_id="HR-002")] == ["HR-002"]


def test_no_answer_leaves_without_an_audit_row(store, monkeypatch):
    client = TestClient(create_app(Settings(), store=store), raise_server_exceptions=False)
    monkeypatch.setattr(store, "log_event", lambda **kw: (_ for _ in ()).throw(OSError("disk full")))
    response = client.post("/ask", json={"question": "How long is paid parental leave?"}, headers=as_role("engineer"))
    assert response.status_code == 500 and "16 weeks" not in response.text


def test_request_ids_do_not_count_other_peoples_requests(client):
    replies = [client.post("/ask", json={"question": "leave"}, headers=as_role("hr")).json() for _ in range(3)]
    ids = [r["request_id"] for r in replies]
    assert len(set(ids)) == 3 and all(len(i) == 32 and not i.isdigit() for i in ids)


def test_audit_cli_filters_and_purges(tmp_path, capsys):
    path = str(tmp_path / "rag.db")
    store = Store(path)
    store.log_event(request_id="a", event="ask", status=200, user="u1", retrieved_doc_ids=["HR-001"])
    store.log_event(request_id="b", event="ask", status=200, user="u2")
    audit_cli.main(["--db", path, "--doc", "HR-001"])
    assert [json.loads(line)["request_id"] for line in capsys.readouterr().out.splitlines()] == ["a"]
    audit_cli.main(["--db", path, "--purge-older-than-days", "30"])
    assert json.loads(capsys.readouterr().out) == {"deleted": 0}
    audit_cli.main(["--db", path, "--purge-older-than-days", "-1"])
    assert json.loads(capsys.readouterr().out) == {"deleted": 2}
