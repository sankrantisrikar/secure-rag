import pytest
from conftest import NO_ROLE, OPERATOR, as_role

ROUTES = [("GET", "/operator/people"), ("GET", "/operator/requests/x"), ("PUT", "/operator/people/hr_user_1/role")]


@pytest.mark.parametrize("method, path", ROUTES + [("GET", "/"), ("GET", "/demo/tokens"), ("GET", "/openapi.json")])
def test_demo_and_operator_routes_do_not_exist_by_default(client, method, path):
    assert client.request(method, path, headers=OPERATOR, json={"role": None}).status_code == 404


@pytest.mark.parametrize("method, path", ROUTES)
def test_ordinary_people_cannot_use_operator_routes(demo_client, store, method, path):
    for headers in (as_role("hr"), NO_ROLE):
        response = demo_client.request(method, path, headers=headers, json={"role": "hr"})
        assert response.status_code == 404 and response.json() == {"detail": "Not Found"}
    assert demo_client.request(method, path, json={"role": "hr"}).status_code == 401
    assert {r["event"] for r in store.audit_rows()} == {"operator_denied", "auth_failed"}


def test_people_lists_permitted_and_withheld_documents(demo_client, allowed_by_doc):
    body = demo_client.get("/operator/people", headers=OPERATOR).json()
    people = {p["user"]: p for p in body["people"]}
    assert set(people) == {"eng_user_1", "hr_user_1", "fin_user_1", "new_user_1"}
    for person in people.values():
        assert set(person["permitted"]) == {d for d, roles in allowed_by_doc.items() if person["role"] in roles}
        assert set(person["permitted"]) | set(person["withheld"]) == set(allowed_by_doc)


def test_operator_can_trace_a_request(demo_client):
    asked = demo_client.post("/ask", json={"question": "How is severance calculated?"}, headers=as_role("hr")).json()
    trace = demo_client.get(f"/operator/requests/{asked['request_id']}", headers=OPERATOR).json()
    assert trace["user"] == "hr_user_1" and trace["cited_doc_ids"][0] == "HR-004"
    assert demo_client.get("/operator/requests/nope", headers=OPERATOR).status_code == 404


def test_role_change_is_checked_and_logged(demo_client, store):
    url = "/operator/people/hr_user_1/role"
    assert demo_client.put(url, json={"role": "ceo"}, headers=OPERATOR).status_code == 422
    assert demo_client.put("/operator/people/nobody/role", json={"role": "hr"}, headers=OPERATOR).status_code == 404
    assert demo_client.put(url, json={"role": "finance"}, headers=OPERATOR).status_code == 200
    assert store.audit_rows()[0]["reason"] == "hr_user_1 now has role finance"


def test_operator_account_cannot_read_documents_by_asking(demo_client):
    question = {"question": "What is the salary band for an E4 engineer?"}
    body = demo_client.post("/ask", json=question, headers=OPERATOR).json()
    assert body["refused"] and body["retrieved_doc_ids"] == []
