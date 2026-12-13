import copy
import io
import uuid
from types import SimpleNamespace

import pytest
from PIL import Image

from app.config import Settings
from app.engine import Engine
from app.media import LocalArtifacts, digest
from app.store import SQLiteStore


def png(color="teal"):
    output = io.BytesIO()
    Image.new("RGB", (1536, 864), color).save(output, "PNG")
    return output.getvalue()


class FakeVault:
    def __init__(self):
        self.values = {"ai-image-openai": "unit-test-key-not-a-real-key"}

    def read(self, name):
        return self.values[name]

    def write(self, name, value):
        self.values[name] = value


class FakeWorkspace:
    def __init__(self):
        self.rows = [{"row": n, "doc_id": "doc" + str(n), "folder_id": "folder" + str(n),
                      "doc_url": f"https://docs.google.com/document/d/doc{n}/edit",
                      "folder_url": f"https://drive.google.com/drive/folders/folder{n}",
                      "keyword": "Bài " + str(n), "content_checked": True, "image_checked": False,
                      "error": None} for n in [176, 181, 278, 283]]
        self.docs = {row["doc_id"]: {"title": row["keyword"], "text": "Nội dung " + row["keyword"],
                                    "source_hash": digest(row["keyword"].encode()), "paragraphs": []}
                     for row in self.rows}
        self.uploaded = {}
        self.marks = []

    def sheet(self):
        return 488552004, {}, copy.deepcopy(self.rows)

    def document(self, doc_id):
        return copy.deepcopy(self.docs[doc_id])

    def files(self, folder_id):
        return [{"id": "legacy", "name": "old.png", "mimeType": "image/png"}]

    def new_file_id(self):
        return uuid.uuid4().hex

    def upload(self, file_id, folder_id, name, data, properties):
        if file_id in self.uploaded:
            assert self.uploaded[file_id]["data"] == data
        self.uploaded[file_id] = {"folder": folder_id, "data": data, "properties": properties}
        return {"id": file_id, "url": f"https://drive.google.com/file/d/{file_id}/view", "name": name}

    def verify(self, file_id, folder_id, sha256):
        uploaded = self.uploaded[file_id]
        if uploaded["folder"] != folder_id or digest(uploaded["data"]) != sha256:
            raise ValueError("Checksum hoặc folder không khớp")

    def mark(self, doc_id, folder_id, source_hash, count, checked):
        if self.docs[doc_id]["source_hash"] != source_hash:
            raise ValueError("Nội dung Doc đã thay đổi")
        self.marks.append({"doc_id": doc_id, "count": count, "checked": checked})
        row = next(row for row in self.rows if row["doc_id"] == doc_id)
        row["image_checked"] = checked


class FakeAI:
    def __init__(self):
        self.plan_calls = 0
        self.image_calls = 0
        self.count = 2
        self.error = None

    def plan(self, document):
        self.plan_calls += 1
        return [{"slug": f"anh-{i}", "role": "thumbnail" if i == 0 else "illustration",
                 "section": f"Nội dung {i}", "reason": "Minh họa nội dung riêng của mục",
                 "alt": "Ảnh minh họa", "prompt": "A single independent editorial illustration"}
                for i in range(self.count)], {"request_id": "test-plan", "usage": {"total_tokens": 10}}

    def generate(self, brief):
        self.image_calls += 1
        if self.error:
            raise self.error
        return png(), {"request_id": "test-image", "usage": {"total_tokens": 20}}


class FakeCanva:
    def upload(self, name, data):
        return "upload-1"

    def poll(self, upload_id):
        return "asset-1"

    def design(self, asset_id, title):
        return {"id": "design-1", "url": "https://www.canva.com/design/design-1/edit"}


@pytest.fixture
def system(tmp_path):
    workspace, ai, vault = FakeWorkspace(), FakeAI(), FakeVault()
    store = SQLiteStore(tmp_path / "state.db")
    artifacts = LocalArtifacts(tmp_path / "artifacts")
    engine = Engine(store, artifacts, vault, lambda s: workspace, lambda s: ai, lambda s: FakeCanva())
    engine.configure(Settings(monthly_budget_micros=5_000_000, planner_reserve_micros=10_000,
                              image_reserve_micros=100_000))
    return SimpleNamespace(engine=engine, workspace=workspace, ai=ai, vault=vault, store=store,
                           artifacts=artifacts)


def run_next(engine, ident, kind=None):
    job = engine.job(ident)
    task = next(t for t in job["tasks"] if t["status"] in {"pending", "submitted"} and
                (kind is None or t["kind"] == kind))
    return engine.run(ident, task["id"])


def generate_all(system, row=176):
    engine = system.engine
    ident = engine.sync([row])[0]["id"]
    run_next(engine, ident, "plan")
    for _ in range(system.ai.count):
        run_next(engine, ident, "image")
    return ident
