import time

import pytest

from app.engine import Conflict, active_versions
from app.store import save
from conftest import generate_all, run_next


def test_duplicate_manual_retry_creates_only_one_task(system):
    engine = system.engine
    job = engine.sync([176])[0]
    job["tasks"][0]["status"] = "failed"
    save(system.store, "jobs/" + job["id"], job)
    engine.retry(job["id"], job["tasks"][0]["id"])
    with pytest.raises(Conflict):
        engine.retry(job["id"], job["tasks"][0]["id"])
    assert len(engine.job(job["id"])["tasks"]) == 2


def test_reopen_clears_check_before_regeneration(system):
    engine = system.engine
    ident = generate_all(system)
    for version in active_versions(engine.job(ident)):
        engine.approve(ident, version["id"], version["checks"]["sha256"], "reviewer")
    run_next(engine, ident, "finalize")
    assert system.workspace.marks[-1]["checked"] is True
    engine.reopen(ident)
    assert system.workspace.marks[-1]["checked"] is False
    assert not any(v["approved"] for v in active_versions(engine.job(ident)))


def test_stale_submitted_task_recovered_only_after_confirmation(system):
    engine = system.engine
    job = engine.sync([176])[0]
    job["tasks"][0].update(status="submitted", lease_until=time.time()-1)
    save(system.store, "jobs/" + job["id"], job)
    with pytest.raises(Conflict):
        engine.recover(job["id"], job["tasks"][0]["id"])
    engine.recover(job["id"], job["tasks"][0]["id"], True)
    assert len(engine.job(job["id"])["tasks"]) == 2
    with pytest.raises(Conflict):
        engine.recover(job["id"], job["tasks"][0]["id"], True)


def test_archive_changed_source_keeps_images_and_allows_new_revision(system):
    engine = system.engine
    ident = generate_all(system)
    old_files = set(system.workspace.uploaded)
    with pytest.raises(Conflict):
        engine.archive(ident)
    system.workspace.docs["doc176"]["source_hash"] = "a-new-source-hash"
    engine.archive(ident)
    next_job = engine.sync([176])[0]
    assert next_job["id"] != ident
    assert engine.job(ident)["status"] == "archived"
    assert old_files == set(system.workspace.uploaded)
