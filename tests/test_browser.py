"""The guided demo in a real browser, live and as the static replay."""
import functools
import http.server
import json
import sys
import threading

import pytest
from conftest import OPERATOR, ROOT
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(ROOT / "scripts"))
from record_demo import demo_server, next_step, open_page  # noqa: E402


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        yield playwright.chromium.launch()


@pytest.fixture(scope="module")
def live():
    with demo_server() as url:
        yield url


@pytest.fixture(scope="module")
def replay():
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=ROOT / "docs"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/demo/"
    server.shutdown()


@pytest.fixture(params=["live", "replay"])
def url(request):
    return request.getfixturevalue(request.param)


def test_guided_demo_tells_the_whole_story(browser, url):
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    open_page(page, url)
    dana, omar = page.locator("[data-user=eng_user_1]"), page.locator("[data-user=hr_user_1]")
    expect(dana).to_contain_text("May read 20 of 34 documents")
    next_step(page)
    expect(omar).to_contain_text("138,000 to 172,000")
    expect(dana.locator(".reply")).to_contain_text("Withheld from Dana, used for Omar: HR-002")
    assert "138,000" not in dana.inner_text()
    next_step(page)
    assert "HR-002" not in dana.inner_text() and "withheld" not in dana.inner_text().lower()
    assert "34" not in dana.inner_text()
    next_step(page)
    expect(dana).to_contain_text("Refused.")
    next_step(page)
    expect(dana.locator(".status.no")).to_have_count(2)
    expect(omar.locator(".status.yes")).to_have_count(1)
    next_step(page)
    expect(omar).to_contain_text("May read 0 of 34 documents")
    expect(omar).to_contain_text("Refused.")
    next_step(page)
    expect(page.locator("#evidence")).to_contain_text("0 of 40")
    next_step(page)  # start again
    expect(omar).to_contain_text("May read 21 of 34 documents")
    assert errors == []


@pytest.mark.parametrize("width", [390, 1366])
def test_every_step_fits_the_screen_and_opens_at_the_top(browser, url, width):
    page = browser.new_page(viewport={"width": width, "height": 844})
    open_page(page, url)
    for _ in range(7):
        assert page.evaluate("document.documentElement.scrollWidth") <= width
        assert page.evaluate("scrollY") == 0
        expect(page.locator("#next")).to_be_in_viewport()
        next_step(page)


@pytest.mark.parametrize("width", [390, 1366])
def test_replay_says_it_is_recorded_and_disables_what_cannot_work(browser, replay, width):
    page = browser.new_page(viewport={"width": width, "height": 700})
    open_page(page, replay)
    expect(page.locator("#replay-notice")).to_be_in_viewport()
    page.evaluate("scrollTo(0, document.body.scrollHeight)")
    expect(page.locator("#replay-notice")).to_be_in_viewport()
    expect(page.locator("#question")).to_be_disabled()
    expect(page.locator("#ask")).to_be_disabled()
    expect(page.locator("select")).to_have_count(0)


def test_live_page_takes_free_questions_and_other_people(browser, live):
    page = browser.new_page()
    open_page(page, live)
    expect(page.locator("#replay-notice")).to_be_hidden()
    page.get_by_label("Person 2").select_option("new_user_1")
    page.fill("#question", "How long is paid parental leave?")
    page.keyboard.press("Enter")
    expect(page.locator("[data-user=eng_user_1]")).to_contain_text("16 weeks")
    expect(page.locator("[data-user=new_user_1]")).to_contain_text("Refused.")


def test_document_text_is_never_treated_as_html(browser, live):
    page = browser.new_page()
    reply = {"answer": "[ALL-001] <b id=x>T</b>: <img src=x onerror=window.hacked=1>", "refused": False,
             "citations": [], "retrieved_doc_ids": [], "user": "u", "role": "engineer", "request_id": "r"}
    page.route("**/ask", lambda route: route.fulfill(json=reply))
    page.route("**/operator/requests/*", lambda route: route.fulfill(json={}))
    open_page(page, live)
    next_step(page)
    expect(page.locator(".reply").first).to_contain_text("<img src=x")
    assert page.evaluate("window.hacked") is None and page.locator("#x").count() == 0


def test_a_dead_server_gives_advice(browser, live):
    page = browser.new_page()
    open_page(page, live)
    page.route("**/ask", lambda route: route.abort())
    page.click("#next")
    expect(page.locator("#error")).to_contain_text("make demo")
    expect(page.locator("#next")).to_be_enabled()


def test_replay_still_matches_the_code(demo_client):
    """Send the recorded requests again. The saved replies must be what the service says today."""
    text = (ROOT / "docs" / "demo" / "replay.js").read_text()
    calls = json.loads(text.split("window.REPLAY = ")[1].rstrip().rstrip(";"))
    users = json.loads((ROOT / "config" / "users.json").read_text())["tokens"]
    tokens = {entry["user"]: token for token, entry in users.items()}
    checked = 0
    for call in calls:
        user, method, path, body = json.loads(call["key"])
        if user is None or "requests" in path:
            continue
        headers = OPERATOR if user == "operator_1" else {"Authorization": f"Bearer {tokens[user]}"}
        now = demo_client.request(method, f"/{path}", json=body, headers=headers)
        saved = call["body"]
        assert now.status_code == call["status"]
        assert {**now.json(), "request_id": 0} == {**saved, "request_id": 0}
        checked += 1
    assert checked == 12
    evidence = json.loads(text.split("window.EVIDENCE = ")[1].split(";\nwindow.REPLAY")[0])
    assert evidence == json.loads((ROOT / "rag/web/evidence.json").read_text())
    for file in ("app.js", "style.css", "tokens.css"):
        assert (ROOT / "docs/demo/web" / file).read_text() == (ROOT / "rag/web" / file).read_text(), file
