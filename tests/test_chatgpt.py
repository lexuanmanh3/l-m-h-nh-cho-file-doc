import json
import os

import pytest
from fastapi.testclient import TestClient

from app import chatgpt
from app.config import Environment
from app.engine import Conflict, active_versions
from app.main import create_app, services
from app.media import digest
from app.providers import ImagePlan
from app.secrets import LocalVault, windows_crypt
from conftest import png, run_next


def prepare(system):
    settings = system.engine.settings().model_copy(update={"generation_mode": "chatgpt",
        "monthly_budget_micros": 0, "image_reserve_micros": 0, "planner_reserve_micros": 0})
    system.engine.configure(settings)
    job = system.engine.sync([176])[0]
    images, _ = system.ai.plan(job["document"])
    system.ai.plan_calls = 0
    plan = ImagePlan(images=images)
    chatgpt.accept_plan(system.engine, job["id"], plan)
    return job["id"], plan


def test_chatgpt_pipeline_has_no_paid_calls_and_requires_all_approvals(system):
    ident, plan = prepare(system)
    engine = system.engine
    assert not engine.job(ident)["tasks"]
    chatgpt.accept_plan(engine, ident, plan)
    for index, version in enumerate(active_versions(engine.job(ident))):
        raw = png("teal" if index == 0 else "orange")
        chatgpt.import_image(engine, ident, version["id"], raw, True)
        # Retrying the import response cannot enqueue a second upload.
        chatgpt.import_image(engine, ident, version["id"], raw, True)
        assert not system.workspace.marks
        run_next(engine, ident, "image")
        current = active_versions(engine.job(ident))[index]
        assert current["checks"]["encoder_quality"] == 95
        engine.approve(ident, current["id"], current["checks"]["sha256"], "human")
        assert not system.workspace.marks
    assert len(engine.job(ident)["tasks"]) == 3
    run_next(engine, ident, "finalize")
    assert system.workspace.marks[0]["count"] == 2
    assert system.ai.plan_calls == system.ai.image_calls == 0
    assert not engine.store.list("budgets")


def test_import_does_not_overwrite_or_reuse_the_same_image(system):
    ident, _ = prepare(system)
    first, second = active_versions(system.engine.job(ident))
    raw = png()
    with pytest.raises(ValueError, match="xác nhận"):
        chatgpt.import_image(system.engine, ident, first["id"], raw, False)
    chatgpt.import_image(system.engine, ident, first["id"], raw, True)
    with pytest.raises(Conflict, match="ảnh khác"):
        chatgpt.import_image(system.engine, ident, second["id"], raw, True)
    with pytest.raises(Conflict, match="đã có ảnh"):
        chatgpt.import_image(system.engine, ident, first["id"], png("orange"), True)
    system.engine.regenerate(ident, first["id"])
    assert active_versions(system.engine.job(ident))[0]["status"] == "awaiting_image"
    assert system.engine.artifacts.read(f"{ident}/{first['id']}/image.webp")
    with pytest.raises(Conflict):
        chatgpt.import_image(system.engine, ident, first["id"], raw, True)


def test_draft_cannot_upload_without_matching_live_google_source(system):
    prepare(system)
    draft = chatgpt.ArticleDraft(row=181, title="Bài thử nghiệm", text="Nội dung bài thử nghiệm đủ dài",
        doc_url="https://docs.google.com/document/d/doc181/edit",
        folder_url="https://drive.google.com/drive/folders/folder181")
    job = chatgpt.import_article(system.engine, draft)
    assert chatgpt.import_article(system.engine, draft)["id"] == job["id"]
    assert job["source_verified"] is False
    images, _ = system.ai.plan(job["document"])
    chatgpt.accept_plan(system.engine, job["id"], ImagePlan(images=images))
    version = active_versions(system.engine.job(job["id"]))[0]
    chatgpt.import_image(system.engine, job["id"], version["id"], png(), True)
    system.workspace.find = lambda ident: (488552004, {}, system.workspace.rows[1])
    run_next(system.engine, job["id"], "image")
    assert not system.workspace.uploaded
    assert not system.workspace.marks
    assert system.engine.job(job["id"])["status"] == "needs_attention"
    system.workspace.docs["doc181"]["source_hash"] = digest(draft.text.encode())
    task = system.engine.job(job["id"])["tasks"][-1]
    system.engine.retry(job["id"], task["id"])
    run_next(system.engine, job["id"], "image")
    assert len(system.workspace.uploaded) == 1
    assert system.engine.job(job["id"])["source_verified"] is True


def test_invalid_plan_and_image_import_endpoints(system):
    ident, _ = prepare(system)
    v = active_versions(system.engine.job(ident))[0]
    headers = {"X-App-Request": "1", "Content-Type": "application/octet-stream"}
    with TestClient(create_app(Environment(), system.engine)) as client:
        assert client.get(f"/api/jobs/{ident}/chatgpt-prompt").status_code == 200
        assert client.get(f"/api/jobs/{ident}/images/{v['id']}/chatgpt-prompt").status_code == 200
        path = f"/api/jobs/{ident}/images/{v['id']}/import-image"
        assert client.post(path, headers=headers, content=png()).status_code == 400
        headers["X-Independent-Image"] = "1"
        assert client.post(path, headers=headers, content=b"not-an-image").status_code == 400
        assert client.post(path, headers=headers, content=png()).status_code == 200
        state = client.get("/api/state").json()
        assert state["secret_storage"] == "windows-dpapi"
        assert "document" not in state["jobs"][0]
    with pytest.raises(ValueError):
        chatgpt.accept_plan(system.engine, ident, ImagePlan(images=[v["brief"], v["brief"]]))


def test_local_defaults_to_chatgpt_without_cloud_credentials(tmp_path):
    engine = services(Environment(data_dir=str(tmp_path)))
    assert isinstance(engine.vault, LocalVault)
    assert engine.settings().generation_mode == "chatgpt"


def test_chatgpt_scanner_accepts_articles_without_openai_key_or_budget(system):
    settings = system.engine.settings().model_copy(update={"generation_mode": "chatgpt",
        "auto_scan_enabled": True, "monthly_budget_micros": 0,
        "planner_reserve_micros": 0, "image_reserve_micros": 0})
    system.engine.configure(settings)
    system.vault.values = {settings.google_secret: "fake-google-oauth"}
    result = system.engine.scan(force=True)
    assert len(result["received"]) == 4
    assert all(job["status"] == "awaiting_plan" and not job["tasks"]
               for job in system.store.list("jobs"))
    assert system.ai.plan_calls == system.ai.image_calls == 0


def test_local_vault_versions_are_encrypted_and_names_are_checked(tmp_path, monkeypatch):
    # Cross-platform CI verifies persistence rules. Windows test below verifies real DPAPI.
    def crypt(data, decrypt=False):
        return bytes(b ^ 19 for b in data)
    monkeypatch.setattr("app.secrets.windows_crypt", crypt)
    vault = LocalVault(tmp_path)
    vault.write("test-secret", "not-a-real-key-version-one")
    vault.write("test-secret", "not-a-real-key-version-two")
    assert vault.read("test-secret") == "not-a-real-key-version-two"
    versions = list(tmp_path.rglob("*.dpapi"))
    assert len(versions) == 2
    assert all(b"not-a-real-key" not in path.read_bytes() for path in versions)
    with pytest.raises(ValueError):
        vault.write("../escape", "bad")
    with pytest.raises(ValueError):
        vault.read("absent")


@pytest.mark.skipif(os.name != "nt", reason="DPAPI cần Windows")
def test_windows_dpapi_real_roundtrip():
    raw = json.dumps({"test": "non-sensitive-test-value"}).encode()
    ciphertext = windows_crypt(raw)
    assert raw not in ciphertext
    assert windows_crypt(ciphertext, decrypt=True) == raw
