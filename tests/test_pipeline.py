import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.config import Settings
from app.engine import Conflict, active_versions, file_name
from app.providers import Ambiguous, SafeRetry
from app.store import save
from conftest import generate_all, png, run_next


def test_independent_images_approval_then_sheet(system):
    ident = generate_all(system)
    engine = system.engine
    assert system.ai.image_calls == 2
    assert not system.workspace.marks
    for version in active_versions(engine.job(ident)):
        assert version["checks"]["width"] == 1200
        assert version["checks"]["height"] == 675
        assert version["checks"]["encoder_quality"] == 95
        assert version["drive"]["name"].endswith(".webp")
        engine.approve(ident, version["id"], version["checks"]["sha256"], "reviewer@example.com")
    assert not system.workspace.marks
    run_next(engine, ident, "finalize")
    assert engine.job(ident)["status"] == "completed"
    assert system.workspace.marks[0]["count"] == 2
    assert all(file["folder"] == "folder176" for file in system.workspace.uploaded.values())


def test_sync_and_task_redelivery_do_not_duplicate(system):
    engine = system.engine
    first = engine.sync([176])[0]
    assert engine.sync([176])[0]["id"] == first["id"]
    task = first["tasks"][0]
    engine.run(first["id"], task["id"])
    engine.run(first["id"], task["id"])
    assert system.ai.plan_calls == 1
    assert len(engine.job(first["id"])["slots"]) == 2


def test_regeneration_retains_previous_image_and_rejects_stale_approval(system):
    ident = generate_all(system)
    engine = system.engine
    old = active_versions(engine.job(ident))[0]
    engine.regenerate(ident, old["id"])
    with pytest.raises(Conflict):
        engine.approve(ident, old["id"], old["checks"]["sha256"], "reviewer")
    run_next(engine, ident, "image")
    job = engine.job(ident)
    assert len(job["slots"][0]["versions"]) == 2
    assert system.artifacts.read(old["artifact"])
    assert old["drive_id"] in system.workspace.uploaded
    assert len(system.workspace.uploaded) == 3


def test_corrupt_drive_prevents_approval(system):
    ident = generate_all(system)
    version = active_versions(system.engine.job(ident))[0]
    system.workspace.uploaded[version["drive_id"]]["data"] = b"corrupt"
    with pytest.raises(ValueError, match="Checksum"):
        system.engine.approve(ident, version["id"], version["checks"]["sha256"], "reviewer")
    assert not system.workspace.marks


def test_changed_document_prevents_check_image(system):
    ident = generate_all(system)
    engine = system.engine
    for version in active_versions(engine.job(ident)):
        engine.approve(ident, version["id"], version["checks"]["sha256"], "reviewer")
    system.workspace.docs["doc176"]["source_hash"] = "changed"
    run_next(engine, ident, "finalize")
    assert not system.workspace.marks
    assert engine.job(ident)["status"] == "needs_attention"


def test_ambiguous_generation_never_auto_retries_and_keeps_reservation(system):
    engine = system.engine
    ident = engine.sync([176])[0]["id"]
    run_next(engine, ident, "plan")
    system.ai.error = Ambiguous("timeout")
    run_next(engine, ident, "image")
    task = next(t for t in engine.job(ident)["tasks"] if t["kind"] == "image")
    assert task["status"] == "needs_reconcile"
    engine.run(ident, task["id"])
    assert system.ai.image_calls == 1
    with pytest.raises(Conflict):
        engine.retry(ident, task["id"])
    with pytest.raises(Conflict):
        engine.regenerate(ident, task["version_id"])
    assert sum(c["reserved_micros"] for c in engine.job(ident)["charges"].values()) == 110_000


def test_429_retry_releases_and_reserves_once(system):
    engine = system.engine
    ident = engine.sync([176])[0]["id"]
    run_next(engine, ident, "plan")
    system.ai.error = SafeRetry("429")
    with pytest.raises(SafeRetry):
        run_next(engine, ident, "image")
    assert sum(c["reserved_micros"] for c in engine.job(ident)["charges"].values()) == 10_000
    system.ai.error = None
    run_next(engine, ident, "image")
    assert sum(c["reserved_micros"] for c in engine.job(ident)["charges"].values()) == 110_000


def test_expired_lease_without_receipt_does_not_repeat_paid_call(system):
    engine = system.engine
    job = engine.sync([176])[0]
    job["tasks"][0].update(status="running", external_pending="openai", lease_until=time.time() - 1)
    save(system.store, "jobs/" + job["id"], job)
    engine.run(job["id"], job["tasks"][0]["id"])
    assert system.ai.plan_calls == 0
    assert engine.job(job["id"])["tasks"][0]["status"] == "needs_reconcile"


def test_raw_image_receipt_recovers_without_regeneration(system):
    engine = system.engine
    job = engine.sync([176])[0]
    run_next(engine, job["id"], "plan")
    job = engine.job(job["id"])
    task = next(t for t in job["tasks"] if t["kind"] == "image")
    task.update(status="running", external_pending="openai", lease_until=0)
    system.artifacts.write(f"{job['id']}/{task['version_id']}/source.png", png(), "image/png")
    save(system.store, "jobs/" + job["id"], job)
    engine.run(job["id"], task["id"])
    assert system.ai.image_calls == 0
    assert active_versions(engine.job(job["id"]))[0]["status"] == "awaiting_review"


def test_concurrent_monthly_budget_cap(system):
    engine = system.engine
    settings = engine.settings().model_copy(update={"monthly_budget_micros": 25_000})
    engine.configure(settings)
    jobs = engine.sync([176, 181, 278, 283])
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda j: engine.run(j["id"], j["tasks"][0]["id"]), jobs))
    assert system.ai.plan_calls == 2
    budget = system.store.list("budgets")[0]
    assert budget["reserved_micros"] == 20_000


def test_lowered_budget_applies_to_existing_jobs(system):
    engine = system.engine
    ident = engine.sync([176])[0]["id"]
    engine.configure(engine.settings().model_copy(update={"monthly_budget_micros": 0}))
    run_next(engine, ident, "plan")
    assert system.ai.plan_calls == 0
    assert engine.job(ident)["status"] == "needs_attention"


def test_job_plan_can_choose_variable_image_count(system):
    for row, count in [(176, 1), (181, 3), (278, 4), (283, 2)]:
        system.ai.count = count
        ident = generate_all(system, row)
        assert len(active_versions(system.engine.job(ident))) == count


def test_outbox_persists_when_queue_submission_fails(system):
    class Queue:
        fail = True
        calls = []

        def submit(self, task):
            if self.fail:
                raise OSError("Queue temporarily unavailable")
            self.calls.append(task["id"])

    queue = Queue()
    system.engine.queue = queue
    with pytest.raises(OSError):
        system.engine.sync([176])
    job = system.store.list("jobs")[0]
    assert job["tasks"][0]["status"] == "pending"
    queue.fail = False
    system.engine.dispatch()
    assert queue.calls == [job["tasks"][0]["id"]]


def test_drive_files_are_named_by_slug(system):
    ident = generate_all(system)
    job = system.engine.job(ident)
    for version in active_versions(job):
        assert version["file_name"] == version["brief"]["slug"] + ".webp"
        assert version["drive"]["name"] == version["file_name"]


def test_file_name_numbers_new_versions_and_skips_taken_names():
    job = {"slots": [{"active": "b", "versions": [
        {"id": "a", "brief": {"slug": "anh-bia"}, "file_name": "anh-bia.webp"},
        {"id": "b", "brief": {"slug": "anh-bia"}}]}]}
    assert file_name(job, "b") == "anh-bia-2.webp"
    assert file_name(job, "b", {"Anh-Bia-2.webp"}) == "anh-bia-3.webp"
    assert file_name(job, "a", {"anh-bia.webp"}) == "anh-bia-2.webp"


def test_legacy_canva_settings_are_ignored():
    settings = Settings.model_validate({**Settings().model_dump(), "canva_enabled": True,
                                        "canva_secret": "ai-image-canva"})
    assert "canva_enabled" not in settings.model_dump()


def test_no_secret_values_in_state(system):
    generate_all(system)
    for job in system.store.list("jobs"):
        assert "unit-test-key-not-a-real-key" not in json.dumps(job)
