import copy
import json
import threading
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.config import Environment
from app.main import create_app


def enable(system, **updates):
    system.vault.values["ai-image-google-oauth"] = "private-google-test-token"
    system.engine.configure(system.engine.settings().model_copy(update={"auto_scan_enabled": True, **updates}))


def test_default_disabled_does_not_read_sheet_or_accept_articles(system):
    def unexpected():
        raise AssertionError("Must not read Google while disabled")
    system.workspace.sheet = unexpected
    assert system.engine.scan()["status"] == "disabled"
    assert not system.store.list("jobs")


def test_enabled_without_budget_blocks_before_google_or_paid_api(system):
    enable(system, monthly_budget_micros=0)
    assert system.engine.scan()["status"] == "blocked"
    assert not system.store.list("jobs")
    assert system.ai.plan_calls == 0


def test_missing_secret_is_visible_and_does_not_expose_values(system):
    enable(system)
    del system.vault.values["ai-image-openai"]
    result = system.engine.scan()
    assert result["status"] == "blocked"
    assert "ai-image-openai" in result["message"]
    assert "private-google-test-token" not in json.dumps(system.store.get("automation/scanner"))
    assert not system.store.list("jobs")


def test_only_approved_content_without_approved_images_is_received(system):
    enable(system)
    system.workspace.rows[0]["content_checked"] = False
    system.workspace.rows[1]["image_checked"] = True
    result = system.engine.scan()
    assert {item["row"] for item in result["received"]} == {278, 283}
    assert system.ai.plan_calls == 0
    assert not system.workspace.marks


def test_periodic_and_forced_scans_do_not_create_duplicate_jobs(system):
    enable(system)
    first = system.engine.scan()
    assert len(first["received"]) == 4
    assert system.engine.scan()["status"] == "waiting"
    assert system.engine.scan(force=True)["received"] == []
    assert len(system.store.list("jobs")) == 4


def test_default_scope_is_only_four_pilot_rows_and_all_can_include_new_rows(system):
    enable(system)
    row = copy.deepcopy(system.workspace.rows[-1])
    row.update(row=284, doc_id="doc284", folder_id="folder284")
    system.workspace.rows.append(row)
    system.workspace.docs["doc284"] = {"title": "Bài mới", "text": "Nội dung mới", "source_hash": "new-hash"}
    system.engine.scan()
    assert len(system.store.list("jobs")) == 4
    enable(system, auto_scan_scope="all")
    assert [item["row"] for item in system.engine.scan(force=True)["received"]] == [284]


def test_bad_doc_does_not_block_other_articles_and_cursor_moves_forward(system):
    enable(system, auto_scan_batch_size=1)
    del system.workspace.docs["doc176"]
    first = system.engine.scan()
    assert first["status"] == "needs_attention"
    assert first["errors"][0]["row"] == 176
    second = system.engine.scan(force=True)
    assert second["received"][0]["row"] == 181


def test_duplicate_docs_are_skipped_without_breaking_valid_articles(system):
    enable(system)
    system.workspace.rows[1]["doc_id"] = "doc176"
    result = system.engine.scan()
    assert {item["row"] for item in result["received"]} == {278, 283}
    assert any("nhiều lần" in error["message"] for error in result["errors"])


def test_cloud_scheduler_tick_discovers_articles_then_dispatches_tasks(system):
    class Queue:
        def __init__(self):
            self.tasks = []

        def submit(self, task):
            self.tasks.append(task["id"])
    enable(system)
    queue = Queue()
    system.engine.queue = queue
    assert len(system.engine.tick()["received"]) == 4
    assert len(queue.tasks) == 4
    assert all(job["tasks"][0]["status"] == "submitted" for job in system.store.list("jobs"))


def test_local_runner_processes_queue_without_manual_button_but_never_approves(system):
    enable(system, auto_scan_batch_size=1)
    system.engine.run_local_once()
    assert system.ai.plan_calls == 1
    for _ in range(2):
        system.engine.run_local_once()
    assert system.ai.image_calls == 2
    assert system.store.list("jobs")[0]["status"] == "awaiting_review"
    assert not system.workspace.marks


def test_two_scanners_cannot_acquire_same_scan_lease(system):
    enable(system)
    entered, release = threading.Event(), threading.Event()
    original = system.workspace.sheet

    def blocking_sheet():
        entered.set()
        assert release.wait(5)
        return original()
    system.workspace.sheet = blocking_sheet
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(system.engine.scan, True)
        assert entered.wait(2)
        try:
            assert system.engine.scan(force=True)["status"] == "waiting"
        finally:
            release.set()
        assert len(first.result()["received"]) == 4


def test_scan_endpoint_requires_csrf_and_reports_disabled_state(system):
    with TestClient(create_app(Environment(), system.engine)) as client:
        assert client.post("/api/automation/scan", json={}).status_code == 403
        response = client.post("/api/automation/scan", headers={"X-App-Request": "1"}, json={})
        assert response.json()["status"] == "disabled"
        assert client.get("/api/state").json()["automation"]["status"] == "idle"
