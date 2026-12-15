import copy
import json
import re
import time
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import Settings
from app.media import digest, validate, webp
from app.providers import BROWSER_LANE, Ambiguous, ProviderRejected, SafeRetry
from app.store import save
from app.workspace import job_id


class Conflict(ValueError):
    pass


class Busy(SafeRetry):
    """Another worker already holds this task; pick other work."""


def uid():
    return uuid.uuid4().hex


def new_task(job_id_value, kind, version_id=None):
    return {"id": uid(), "job_id": job_id_value, "kind": kind, "version_id": version_id,
            "status": "pending", "attempts": 0, "lease_until": 0, "external_pending": ""}


BROWSER_MODES = ("chatgpt_web", "muse_web")


def find_version(job, version_id):
    for slot in job["slots"]:
        for version in slot["versions"]:
            if version["id"] == version_id:
                return slot, version
    raise ValueError("Không tìm thấy phiên bản ảnh")


def slugify(text, words=8):
    """ASCII SEO slug from Vietnamese text: 'Kích thước video Facebook' -> 'kich-thuoc-video-facebook'."""
    import unicodedata
    text = unicodedata.normalize("NFD", (text or "").replace("đ", "d").replace("Đ", "D"))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    parts = re.findall(r"[a-z0-9]+", text)[:words]
    slug = "-".join(parts)[:80].strip("-")
    return slug if len(slug) >= 3 else ""


def file_name(job, version_id, taken=()):
    """Name the Drive file after the image slug: slug.webp, then slug-2.webp, slug-3.webp for newer versions."""
    slot, version = find_version(job, version_id)
    slug = version["brief"]["slug"]
    taken = {name.casefold() for name in taken}
    taken |= {(v.get("file_name") or v.get("drive", {}).get("name", "")).casefold()
              for s in job["slots"] for v in s["versions"] if v["id"] != version_id}
    number = next(i for i, v in enumerate(slot["versions"]) if v["id"] == version_id) + 1
    while True:
        name = f"{slug}.webp" if number == 1 else f"{slug}-{number}.webp"
        if name.casefold() not in taken:
            return name
        number += 1


def active_versions(job):
    return [next(v for v in slot["versions"] if v["id"] == slot["active"]) for slot in job["slots"]]


class Engine:
    def __init__(self, store, artifacts, vault, workspace_factory, openai_factory, queue=None, browser_factory=None):
        self.store, self.artifacts, self.vault = store, artifacts, vault
        self.workspace_factory, self.openai_factory = workspace_factory, openai_factory
        self.browser_factory = browser_factory
        self.queue = queue

    def settings(self):
        return Settings.model_validate(self.store.get("config/settings") or {})

    def configure(self, settings):
        save(self.store, "config/settings", settings.model_dump())

    def job(self, ident):
        job = self.store.get("jobs/" + ident)
        if job is None:
            raise ValueError("Không tìm thấy bài")
        return job

    def change(self, ident, fn, task_id=None, owner=None):
        key = "jobs/" + ident

        def update(values):
            job = values[key]
            if not job:
                raise ValueError("Không tìm thấy bài")
            if task_id:
                task = next(t for t in job["tasks"] if t["id"] == task_id)
                if task.get("owner") != owner:
                    raise Conflict("Worker đã mất quyền xử lý tác vụ")
            result = fn(job)
            job["updated_at"] = time.time()
            return result
        return self.store.atomic([key], update)

    def sync(self, rows, *, _source_rows=None, _settings=None, _dispatch=True):
        settings = _settings or self.settings()
        workspace = self.workspace_factory(settings)
        source_rows = _source_rows
        if source_rows is None:
            _, _, source_rows = workspace.sheet()
        selected = [row for row in source_rows if row["row"] in rows]
        if len(selected) != len(set(rows)):
            raise ValueError("Có dòng chưa có Link Doc hoặc vượt phạm vi quét")
        if len({row["doc_id"] for row in selected}) != len(selected):
            raise ValueError("Danh sách có Google Doc trùng nhau")
        results = []
        for row in selected:
            if row.get("error"):
                raise ValueError(row["error"])
            if not row["content_checked"]:
                raise ValueError(f"Dòng {row['row']} chưa duyệt nội dung")
            document = workspace.document(row["doc_id"])
            ident = job_id(settings.spreadsheet_id, row["doc_id"], document["source_hash"])
            existing = self.store.get("jobs/" + ident)
            if existing:
                results.append(existing)
                continue
            if row["image_checked"]:
                raise ValueError(f"Dòng {row['row']} đã Check hình; không tự tạo lại")
            files = workspace.files(row["folder_id"])
            if any(f.get("appProperties", {}).get("job_id") == ident for f in files):
                raise ValueError("Drive đã có ảnh của job này. Cần khôi phục nhật ký trước khi tạo tiếp")
            job = {"id": ident, "source": row, "document": document, "config": settings.model_dump(),
                   "status": "awaiting_plan" if settings.generation_mode == "chatgpt" else "planning",
                   "slots": [], "tasks": [] if settings.generation_mode == "chatgpt" else [new_task(ident, "plan")],
                   "charges": {},
                   "existing_files": files, "created_at": time.time(), "updated_at": time.time(), "error": ""}
            key = "jobs/" + ident
            # One active source revision per document, even when syncs race.
            source_key = "sources/" + digest((settings.spreadsheet_id + row["doc_id"]).encode())

            def create(values, job=job, key=key, source_key=source_key):
                if values[key]:
                    return values[key]
                previous = values[source_key]
                if previous and previous.get("job_id") and previous["job_id"] != job["id"]:
                    raise Conflict("Doc đã có một job với nội dung khác. Cần lưu trữ job cũ trước khi tạo lại")
                values[key] = job
                values[source_key] = {"job_id": job["id"]}
                return job
            results.append(self.store.atomic([key, source_key], create))
        if _dispatch:
            self.dispatch()
        return results

    def scan(self, force=False):
        """Discover approved articles. No paid calls and no automatic image approvals here."""
        from app.config import PILOT_ROWS
        settings = self.settings()
        key, owner, started = "automation/scanner", uid(), time.time()
        if not settings.auto_scan_enabled:
            return {"status": "disabled", "received": [], "errors": []}

        def claim(values):
            current = values[key] or {}
            if current.get("lease_until", 0) > started:
                return None
            if not force and current.get("next_scan_at", 0) > started:
                return None
            scope = [settings.spreadsheet_id, settings.sheet_name, settings.auto_scan_scope]
            cursor = current.get("cursor", 0) if current.get("scope") == scope else 0
            values[key] = {"status": "running", "scope": scope, "owner": owner,
                           "lease_until": started + 1250, "started_at": started,
                           "next_scan_at": started + 300, "cursor": cursor, "received": [], "errors": []}
            return cursor
        cursor = self.store.atomic([key], claim)
        if cursor is None:
            return {"status": "waiting", "received": [], "errors": []}
        result = {"status": "success", "received": [], "errors": [], "cursor": cursor, "eligible": 0}

        def finish(values):
            current = values[key]
            if current and current.get("owner") == owner:
                current.update(result, lease_until=0, finished_at=time.time())

        try:
            if settings.generation_mode == "api" and (
                    settings.monthly_budget_micros <= 0 or settings.image_reserve_micros <= 0 or
                    settings.planner_reserve_micros <= 0):
                result.update(status="blocked", message="Cần cấu hình ngân sách và mức dự phòng API lớn hơn 0")
                return result
            # Check access before accepting articles; secret values never enter persistent scan state.
            for name in [settings.google_secret] + (
                    [settings.openai_secret] if settings.generation_mode == "api" else []):
                try:
                    self.vault.read(name)
                except Exception as exc:
                    result.update(status="blocked", message="Chưa đọc được secret " + name +
                                  "; kiểm tra tài khoản và kho khóa (" + type(exc).__name__ + ")")
                    return result
            workspace = self.workspace_factory(settings)
            _, _, rows = workspace.sheet()
            candidates = []
            seen = set()
            for row in sorted(rows, key=lambda r: r["row"]):
                if settings.auto_scan_scope == "pilot" and row["row"] not in PILOT_ROWS:
                    continue
                if not row.get("content_checked") or row.get("image_checked"):
                    continue
                if row.get("error") or not row.get("doc_id") or not row.get("folder_id"):
                    result["errors"].append({"row": row["row"], "message": "Link Doc hoặc folder chưa hợp lệ"})
                    continue
                if row["doc_id"] in seen:
                    result["errors"].append({"row": row["row"], "message": "Doc xuất hiện nhiều lần trong Sheet"})
                    candidates = [r for r in candidates if r["doc_id"] != row["doc_id"]]
                    continue
                seen.add(row["doc_id"])
                source_key = "sources/" + digest((settings.spreadsheet_id + row["doc_id"]).encode())
                source = self.store.get(source_key)
                if source and source.get("job_id"):
                    # Keep failed/ambiguous/completed source revisions for explicit operator recovery.
                    continue
                candidates.append(row)
            result["eligible"] = len(candidates)
            candidates = ([r for r in candidates if r["row"] > cursor] +
                          [r for r in candidates if r["row"] <= cursor])
            for row in candidates[:settings.auto_scan_batch_size]:
                if not self.settings().auto_scan_enabled:
                    result["status"] = "stopped"
                    break
                state = self.store.get(key)
                if not state or state.get("owner") != owner or state.get("lease_until", 0) <= time.time():
                    raise Conflict("Đã mất lease quét Sheet; lần chạy sau sẽ tiếp tục")
                result["cursor"] = row["row"]
                try:
                    job = self.sync([row["row"]], _source_rows=rows, _settings=settings, _dispatch=False)[0]
                    result["received"].append({"row": row["row"], "job_id": job["id"]})
                except Exception as exc:
                    message = str(exc) if isinstance(exc, ValueError) else "Lỗi " + type(exc).__name__
                    result["errors"].append({"row": row["row"], "message": message})
            if result["errors"]:
                result["status"] = "partial" if result["received"] else "needs_attention"
            result["errors"] = result["errors"][:20]
        except Exception as exc:
            result.update(status="failed", message="Không quét được Google Sheet (" + type(exc).__name__ + ")")
        finally:
            self.store.atomic([key], finish)
        return result

    def tick(self):
        result = self.scan()
        self.dispatch()
        return result

    def run_local_once(self, lane=0):
        """One step of the local worker. Lane 0 also scans; extra lanes only work in browser modes."""
        settings = self.settings()
        if lane and (settings.generation_mode not in BROWSER_MODES or lane >= settings.browser_workers):
            return {"status": "idle"}
        if not settings.auto_scan_enabled:
            # Browser modes cost no API budget, so keep working through accepted articles by itself.
            if settings.generation_mode in BROWSER_MODES:
                return self.run_pending(BROWSER_MODES, lane)
            return {"status": "disabled"}
        if lane == 0:
            self.scan()
            scanner = self.store.get("automation/scanner") or {}
            if scanner.get("status") in {"blocked", "failed"}:
                return {"status": scanner["status"], "message": scanner.get("message", "")}
        # Re-read the switch after scanning in case the operator disabled it during I/O.
        if not self.settings().auto_scan_enabled:
            return {"status": "disabled"}
        return self.run_pending(None, lane)

    def next_tasks(self, modes=None):
        """Oldest article first, finishing one before starting the next; work another lane holds goes last."""
        now = time.time()
        jobs = sorted(self.store.list("jobs"), key=lambda j: (j.get("created_at", 0), j["id"]))
        candidates = []
        for job in jobs:
            if job["status"] == "archived":
                continue
            if modes and job["config"].get("generation_mode") not in modes:
                continue
            busy = any(t.get("lease_until", 0) > now for t in job["tasks"])
            for task in job["tasks"]:
                if task["status"] in {"pending", "submitted"} and task.get("lease_until", 0) <= now:
                    candidates.append((busy, job["id"], task["id"]))
                    break
        # Stable sort: a fresh article goes to this lane before helping with one already being worked on.
        candidates.sort(key=lambda item: item[0])
        return [item[1:] for item in candidates]

    def next_task(self, modes=None):
        found = self.next_tasks(modes)
        return found[0] if found else None

    def run_pending(self, modes=None, lane=0):
        token = BROWSER_LANE.set(lane)
        try:
            for ident, task_id in self.next_tasks(modes):
                try:
                    return self.run(ident, task_id)
                except Busy:
                    continue  # the other lane claimed it a moment ago
            return {"status": "idle"}
        finally:
            BROWSER_LANE.reset(token)

    def enqueue(self, rows):
        """Accept several Sheet rows at once; one bad row does not stop the others."""
        settings = self.settings()
        _, _, source_rows = self.workspace_factory(settings).sheet()
        received, errors = [], []
        for row in sorted(dict.fromkeys(rows)):
            try:
                job = self.sync([row], _source_rows=source_rows, _settings=settings, _dispatch=False)[0]
                received.append({"row": row, "job_id": job["id"]})
            except Exception as exc:
                message = str(exc) if isinstance(exc, ValueError) else "Lỗi " + type(exc).__name__
                errors.append({"row": row, "message": message})
        self.dispatch()
        return {"received": received, "errors": errors}

    def articles(self):
        """Rows of the Sheet with their state here, for picking which articles to make images for."""
        settings = self.settings()
        _, _, rows = self.workspace_factory(settings).sheet()
        jobs = {}
        for job in self.store.list("jobs"):
            if job["status"] != "archived":
                jobs[job["source"]["doc_id"]] = job
        result = []
        for row in rows:
            job = jobs.get(row["doc_id"])
            if row.get("error"):
                state, ready = "error", False
            elif row.get("image_checked"):
                state, ready = "done", False
            elif job:
                state, ready = job["status"], False
            elif not row.get("content_checked"):
                state, ready = "content_unchecked", False
            elif not row.get("folder_id"):
                state, ready = "no_folder", False
            else:
                state, ready = "ready", True
            result.append({"row": row["row"], "keyword": row.get("keyword", ""), "doc_url": row.get("doc_url", ""),
                           "folder_url": row.get("folder_url", ""), "state": state, "selectable": ready,
                           "error": row.get("error") or "", "job_id": job["id"] if job else ""})
        return result

    def dispatch(self):
        if not self.queue:
            return
        for job in self.store.list("jobs"):
            if job["status"] == "archived":
                continue
            for task in job["tasks"]:
                if task["status"] == "pending":
                    self.queue.submit(task)

                    def submitted(current, ident=task["id"]):
                        item = next(t for t in current["tasks"] if t["id"] == ident)
                        if item["status"] == "pending":
                            item["status"] = "submitted"
                    self.change(job["id"], submitted)

    def reserve(self, ident, task_id, owner, amount):
        if amount <= 0:
            raise ProviderRejected("Chưa cấu hình mức dự phòng chi phí cho lượt gọi API")
        month = datetime.now(ZoneInfo("Asia/Bangkok")).strftime("%Y-%m")
        key, budget_key = "jobs/" + ident, "budgets/" + month

        def reserve(values):
            job = values[key]
            task = next(t for t in job["tasks"] if t["id"] == task_id)
            if task.get("owner") != owner:
                raise Conflict("Worker đã mất lease")
            if task_id in job["charges"]:
                return
            budget = values[budget_key] or {"month": month, "reserved_micros": 0, "requests": 0}
            # Use the latest cap, including reductions made while jobs are queued.
            current = values["config/settings"] or {}
            cap = min(job["config"]["monthly_budget_micros"], current.get("monthly_budget_micros", 0))
            if budget["reserved_micros"] + amount > cap:
                raise ProviderRejected("Đã chạm ngân sách tháng; tác vụ dừng trước khi gọi API")
            budget["reserved_micros"] += amount
            budget["requests"] += 1
            values[budget_key] = budget
            job["charges"][task_id] = {"month": month, "reserved_micros": amount,
                                       "kind": task["kind"], "created_at": time.time()}
            task["external_pending"] = "openai"
        self.store.atomic([key, budget_key, "config/settings"], reserve)

    def release_rejected(self, ident, task_id, owner):
        job = self.job(ident)
        charge = job["charges"].get(task_id)
        if not charge:
            return
        key, budget_key = "jobs/" + ident, "budgets/" + charge["month"]

        def release(values):
            current = values[key]
            task = next(t for t in current["tasks"] if t["id"] == task_id)
            if task.get("owner") != owner:
                raise Conflict("Worker đã mất lease")
            entry = current["charges"].pop(task_id, None)
            if entry:
                values[budget_key]["reserved_micros"] -= entry["reserved_micros"]
                values[budget_key]["requests"] -= 1
            task["external_pending"] = ""
        self.store.atomic([key, budget_key], release)

    def run(self, ident, task_id):
        owner, now = uid(), time.time()

        def claim(job):
            task = next((t for t in job["tasks"] if t["id"] == task_id), None)
            if not task:
                raise ValueError("Tác vụ không thuộc bài này")
            if job["status"] == "archived" or task["status"] in {"done", "failed", "needs_reconcile"}:
                return None
            if task.get("lease_until", 0) > now:
                raise Busy("Tác vụ đang được worker khác xử lý")
            if any(other["id"] != task_id and other.get("lease_until", 0) > now and
                   ((task.get("version_id") and other.get("version_id") == task["version_id"]) or
                    (task["kind"] == "plan" and other["kind"] == "plan")) for other in job["tasks"]):
                raise Busy("Phiên bản này đang được tác vụ khác xử lý")
            if task["attempts"] >= 8:
                task["status"] = "needs_reconcile" if task["external_pending"] else "failed"
                job["error"] = "Đã hết số lần thử. Kiểm tra và thử lại thủ công"
                return None
            task.update({"owner": owner, "lease_until": now + 1250, "status": "running",
                         "attempts": task["attempts"] + 1})
            return copy.deepcopy(task)
        task = self.change(ident, claim)
        if not task:
            self.dispatch()
            return {"status": "already_handled"}

        def update(fn):
            return self.change(ident, fn, task_id, owner)

        try:
            job = self.job(ident)
            settings = Settings.model_validate(job["config"])
            if task["kind"] == "plan":
                self.plan(job, task, owner, settings, update)
            elif task["kind"] == "image":
                self.image(job, task, owner, settings, update)
            elif task["kind"] == "finalize":
                self.finalize(job, settings)
                update(lambda j: j.update(status="completed", completed_at=time.time(), error=""))
            else:
                raise ValueError("Loại tác vụ không hợp lệ")

            def finish(current):
                item = next(t for t in current["tasks"] if t["id"] == task_id)
                item.update(status="done", lease_until=0, external_pending="")
            update(finish)
        except SafeRetry as exc:
            retry_message = str(exc)
            if self.job(ident)["tasks"]:
                current = next(t for t in self.job(ident)["tasks"] if t["id"] == task_id)
                if current.get("external_pending") == "openai":
                    self.release_rejected(ident, task_id, owner)

            def pending(current):
                item = next(t for t in current["tasks"] if t["id"] == task_id)
                item.update(status="submitted", lease_until=0, external_pending="", error=retry_message)
            update(pending)
            raise
        except Exception as exc:
            uncertain = isinstance(exc, Ambiguous)
            current_task = next(t for t in self.job(ident)["tasks"] if t["id"] == task_id)
            uncertain = uncertain or bool(current_task.get("external_pending"))
            if isinstance(exc, (ValueError, ProviderRejected, Ambiguous)):
                message = str(exc)
            else:
                # Never expose provider response bodies, request headers, credentials or traces to clients.
                message = f"Lỗi {type(exc).__name__}; kiểm tra quyền, cấu hình và nhật ký hệ thống"

            def failed(current):
                item = next(t for t in current["tasks"] if t["id"] == task_id)
                item.update(status="needs_reconcile" if uncertain else "failed", lease_until=0, error=message)
                current.update(status="needs_attention", error=message)
                if task.get("version_id"):
                    _, version = find_version(current, task["version_id"])
                    version.update(status=item["status"], error=message)
            update(failed)
        self.dispatch()
        return {"status": self.job(ident)["status"]}

    def generator(self, settings):
        """OpenAI API, or a signed-in browser window for the chatgpt_web mode (no API budget)."""
        if settings.generation_mode in BROWSER_MODES:
            if not self.browser_factory:
                raise Conflict("Chế độ ChatGPT tự động chỉ chạy trên máy local")
            return self.browser_factory(settings)
        return self.openai_factory(settings)

    def plan(self, job, task, owner, settings, update):
        if settings.generation_mode == "chatgpt":
            raise Conflict("Chế độ ChatGPT nhận kế hoạch từ ChatGPT; không gọi OpenAI API")
        key = f"{job['id']}/plan.json"
        receipt = self.artifacts.read(key)
        if receipt is None and settings.generation_mode == "muse_web" and settings.simple_prompt:
            receipt = self.simple_batch(job, settings, key)
        if receipt is None:
            if task["external_pending"]:
                raise Ambiguous("Lượt phân tích trước chưa rõ kết quả; cần đối soát")
            if settings.generation_mode == "api":
                self.reserve(job["id"], task["id"], owner, settings.planner_reserve_micros)
            images, meta = self.generator(settings).plan(job["document"])
            receipt = json.dumps({"images": images, "provider": meta}, ensure_ascii=False).encode()
            self.artifacts.write(key, receipt, "application/json")
        plan = json.loads(receipt)

        def planned(current):
            item = next(t for t in current["tasks"] if t["id"] == task["id"])
            item["external_pending"] = ""
            if current["slots"]:
                return
            for index, brief in enumerate(plan["images"]):
                version = {"id": plan.get("version_ids", [])[index] if plan.get("version_ids") else uid(),
                           "status": "queued", "created_at": time.time(), "brief": brief,
                           "approved": False, "error": ""}
                current["slots"].append({"id": uid(), "active": version["id"], "versions": [version]})
                current["tasks"].append(new_task(current["id"], "image", version["id"]))
            current.update(status="processing", planner=plan["provider"], error="")
        update(planned)

    def simple_batch(self, job, settings, key):
        """Send the whole article plus one short request; keep every picture the AI returns, in order."""
        results = self.generator(settings).batch(job["document"], settings.simple_prompt_text,
                                                 settings.max_images)  # the provider adds the style samples
        if not results:
            raise ProviderRejected("AI không trả ảnh nào; xem cửa sổ trình duyệt rồi thử lại")
        base = slugify(job["source"].get("keyword") or job["document"]["title"]) or "anh"
        briefs, version_ids, used = [], [], set()
        for index, item in enumerate(results):
            version_id = uid()
            self.artifacts.write(f"{job['id']}/{version_id}/source.png", item["data"], "image/png")
            slug = slugify(item.get("alt", "")) or (base if index == 0 else f"{base}-{index + 1}")
            while slug in used:
                slug = f"{slug}-{index + 1}"
            used.add(slug)
            section = (item.get("section") or ("Thumbnail" if index == 0 else f"Ảnh {index + 1}"))[:300]
            alt = (item.get("alt") or job["document"]["title"])[:400]
            briefs.append({"slug": slug, "role": "thumbnail" if index == 0 else "illustration",
                           "section": section, "reason": "AI tự chọn khi làm cả bộ ảnh theo style mẫu",
                           "alt": alt,
                           "prompt": f"Làm lại riêng ảnh này theo đúng style mẫu: {section}. Nội dung ảnh: {alt}"})
            version_ids.append(version_id)
        receipt = json.dumps({"images": briefs, "version_ids": version_ids,
                              "provider": {"provider": "muse-web", "mode": "simple"}},
                             ensure_ascii=False).encode()
        self.artifacts.write(key, receipt, "application/json")
        return receipt

    def image(self, job, task, owner, settings, update):
        slot, version = find_version(job, task["version_id"])
        if slot["active"] != version["id"]:
            return
        prefix = f"{job['id']}/{version['id']}"
        data = self.artifacts.read(prefix + "/image.webp")
        if data is None:
            raw = self.artifacts.read(prefix + "/source.png")
            if raw is None:
                if settings.generation_mode == "chatgpt":
                    raise Conflict("Hãy tạo riêng ảnh này trong ChatGPT rồi nhập vào dashboard")
                if task["external_pending"]:
                    raise Ambiguous("Lượt tạo ảnh trước chưa rõ kết quả; cần đối soát trước khi tạo phiên bản khác")
                if settings.generation_mode == "api":
                    self.reserve(job["id"], task["id"], owner, settings.image_reserve_micros)
                raw, meta = self.generator(settings).generate(version["brief"])
                if settings.generation_mode in BROWSER_MODES:
                    # A browser source can hand back a picture that belongs to another slot; never reuse it.
                    # Checked before saving so a retry asks for a fresh picture.
                    sha = validate(webp(raw))["sha256"]
                    current = self.job(job["id"])
                    if any(v.get("checks", {}).get("sha256") == sha for s in current["slots"]
                           for v in s["versions"] if v["id"] != version["id"]):
                        raise ProviderRejected("Ảnh nhận về trùng với ảnh khác của bài; bấm Thử lại để tạo lại ảnh này")
                self.artifacts.write(prefix + "/source.png", raw, "image/png")
                self.artifacts.write(prefix + "/provider.json", json.dumps(meta).encode(), "application/json")
            data = webp(raw)
            self.artifacts.write(prefix + "/image.webp", data, "image/webp")
        checks = validate(data)

        def staged(current):
            _, v = find_version(current, version["id"])
            v.update(status="uploading", checks=checks, artifact=prefix + "/image.webp")
            item = next(t for t in current["tasks"] if t["id"] == task["id"])
            if item["external_pending"] == "openai":
                item["external_pending"] = ""
        update(staged)
        provider_receipt = self.artifacts.read(prefix + "/provider.json")
        if provider_receipt:
            update(lambda j: find_version(j, version["id"])[1].update(provider=json.loads(provider_receipt)))
        workspace = self.workspace_factory(settings)
        if job.get("source_verified") is False:
            _, _, row = workspace.find(job["source"]["doc_id"])
            document = workspace.document(row["doc_id"])
            if (not row["content_checked"] or row["image_checked"] or
                    row["folder_id"] != job["source"]["folder_id"] or
                    document["source_hash"] != job["document"]["source_hash"]):
                raise Conflict("Bản nháp không còn khớp Sheet/Doc; cần tiếp nhận lại nguồn hiện tại")
            files = workspace.files(row["folder_id"])
            if any(f.get("appProperties", {}).get("job_id") == job["id"] for f in files):
                raise Conflict("Folder đã có ảnh của job này; cần khôi phục nhật ký trước khi upload")
            update(lambda j: j.update(source_verified=True, existing_files=files))
        latest = find_version(self.job(job["id"]), version["id"])[1]
        if not latest.get("drive_id"):
            file_id = workspace.new_file_id()
            update(lambda j: find_version(j, version["id"])[1].update(drive_id=file_id))
        latest = find_version(self.job(job["id"]), version["id"])[1]
        if not latest.get("file_name") and not latest.get("drive"):
            taken = {f.get("name", "") for f in workspace.files(job["source"]["folder_id"])}
            chosen = file_name(self.job(job["id"]), version["id"], taken)
            update(lambda j: find_version(j, version["id"])[1].update(file_name=chosen))
        name = find_version(self.job(job["id"]), version["id"])[1].get("file_name", "")
        if not latest.get("drive"):
            drive = workspace.upload(latest["drive_id"], job["source"]["folder_id"], name, data,
                                     {"job_id": job["id"], "version_id": version["id"],
                                      "sha256": checks["sha256"], "alt": version["brief"]["alt"]})
            update(lambda j: find_version(j, version["id"])[1].update(drive=drive))

        def ready(current):
            _, v = find_version(current, version["id"])
            v.update(status="awaiting_review", error="")
            current["status"] = "awaiting_review" if all(
                v["status"] in {"awaiting_review", "approved"} for v in active_versions(current)) else "processing"
            current["error"] = ""
        update(ready)

    def approve(self, ident, version_id, sha256, reviewer):
        job = self.job(ident)
        slot, version = find_version(job, version_id)
        if slot["active"] != version_id or version["status"] not in {"awaiting_review", "approved"}:
            raise Conflict("Ảnh đã thay đổi hoặc chưa đủ điều kiện duyệt")
        data = self.artifacts.read(version["artifact"])
        if validate(data)["sha256"] != sha256 or version["checks"]["sha256"] != sha256:
            raise Conflict("Ảnh khác với bản đã xem trước; cần kiểm tra lại")
        self.workspace_factory(Settings.model_validate(job["config"])).verify(
            version["drive_id"], job["source"]["folder_id"], sha256)

        def approve(current):
            slot, v = find_version(current, version_id)
            if current["status"] in {"completed", "finalizing", "reopening", "archived"}:
                if v.get("approved"):
                    return
                raise Conflict("Bài đã khóa duyệt")
            if slot["active"] != version_id or v["status"] not in {"awaiting_review", "approved"}:
                raise Conflict("Ảnh đã thay đổi trong lúc kiểm tra")
            v.update(approved=True, status="approved", reviewer=reviewer, approved_at=time.time())
            if all(v.get("approved") for v in active_versions(current)):
                current["status"] = "finalizing"
                current["tasks"].append(new_task(ident, "finalize"))
        self.change(ident, approve)
        self.dispatch()
        return self.job(ident)

    def finalize(self, job, settings):
        if job["status"] != "finalizing" or not job["slots"]:
            raise Conflict("Bài chưa khóa đủ ảnh để hoàn tất")
        workspace = self.workspace_factory(settings)
        versions = active_versions(job)
        for version in versions:
            if not version.get("approved") or version["status"] != "approved":
                raise Conflict("Còn ảnh chưa duyệt")
            data = self.artifacts.read(version["artifact"])
            if validate(data)["sha256"] != version["checks"]["sha256"]:
                raise Conflict("Ảnh đã đổi sau khi duyệt")
            workspace.verify(version["drive_id"], job["source"]["folder_id"], version["checks"]["sha256"])
        workspace.mark(job["source"]["doc_id"], job["source"]["folder_id"],
                       job["document"]["source_hash"], len(versions), True)

    def regenerate(self, ident, version_id, prompt=None, acknowledge_uncertain=False):
        def regenerate(current):
            if current["status"] in {"completed", "finalizing", "reopening", "archived"}:
                raise Conflict("Bài đã khóa; mở lại bài trước khi tạo phiên bản ảnh mới")
            slot, previous = find_version(current, version_id)
            if previous.get("import_until", 0) > time.time():
                raise Conflict("Đang nhập ảnh; chờ hoàn tất trước khi tạo phiên bản mới")
            if len(slot["versions"]) >= 8:
                raise Conflict("Đã có 8 phiên bản cho ảnh này; cần lưu trữ lịch sử trước khi tạo thêm")
            if slot["active"] != version_id:
                raise Conflict("Chỉ tạo lại từ phiên bản đang chọn")
            tasks = [t for t in current["tasks"] if t.get("version_id") == version_id]
            if any(t.get("lease_until", 0) > time.time() for t in tasks):
                raise Conflict("Ảnh đang xử lý; chờ worker kết thúc")
            if any(t.get("external_pending") for t in tasks) and not acknowledge_uncertain:
                raise Conflict("Cần xác nhận đã đối soát lượt gọi chưa rõ kết quả trước khi tạo ảnh mới")
            brief = copy.deepcopy(previous["brief"])
            if prompt:
                brief["prompt"] = prompt
            manual = current["config"].get("generation_mode") == "chatgpt"
            version = {"id": uid(), "status": "awaiting_image" if manual else "queued",
                       "brief": brief, "approved": False,
                       "created_at": time.time(), "error": ""}
            slot["versions"].append(version)
            slot["active"] = version["id"]
            if not manual:
                current["tasks"].append(new_task(ident, "image", version["id"]))
            current.update(status="awaiting_image" if manual else "processing", error="")
        self.change(ident, regenerate)
        self.dispatch()
        return self.job(ident)

    def retry(self, ident, task_id):
        def retry(current):
            task = next(t for t in current["tasks"] if t["id"] == task_id)
            if task["status"] != "failed" or task.get("external_pending"):
                raise Conflict("Chỉ thử lại tác vụ lỗi đã biết kết quả. Tác vụ chưa rõ kết quả cần đối soát")
            if current["status"] in {"completed", "reopening", "archived"}:
                raise Conflict("Bài đang khóa")
            if task.get("version_id"):
                slot, _ = find_version(current, task["version_id"])
                if slot["active"] != task["version_id"]:
                    raise Conflict("Phiên bản này đã được thay thế")
            task["status"] = "done"
            current["tasks"].append(new_task(ident, task["kind"], task.get("version_id")))
            current["status"] = "finalizing" if task["kind"] == "finalize" else "processing"
            current["error"] = ""
        self.change(ident, retry)
        self.dispatch()
        return self.job(ident)

    def reopen(self, ident):
        job = self.job(ident)
        if job["status"] not in {"completed", "reopening"}:
            raise Conflict("Chỉ mở lại bài đã hoàn tất")
        # Lock first, then clear the external checkbox before permitting any regeneration.
        def lock(current):
            if current["status"] not in {"completed", "reopening"}:
                raise Conflict("Bài đã thay đổi trạng thái")
            current["status"] = "reopening"
        self.change(ident, lock)
        workspace = self.workspace_factory(Settings.model_validate(job["config"]))
        workspace.mark(job["source"]["doc_id"], job["source"]["folder_id"],
                       job["document"]["source_hash"], len(job["slots"]), False)

        def reopen(current):
            for version in active_versions(current):
                version.update(approved=False, status="awaiting_review")
            current.update(status="awaiting_review", error="")
        self.change(ident, reopen)
        return self.job(ident)

    def recover(self, ident, task_id, acknowledged=False):
        """Manual recovery after the operator inspects exhausted queues/provider requests."""
        job = self.job(ident)
        task = next(t for t in job["tasks"] if t["id"] == task_id)
        if task.get("lease_until", 0) > time.time():
            raise Conflict("Worker vẫn còn lease; chưa được phục hồi")
        if task["status"] not in {"running", "submitted", "needs_reconcile"}:
            raise Conflict("Tác vụ không cần phục hồi")
        if not acknowledged:
            raise Conflict("Cần xác nhận đã đối soát hàng đợi và lượt gọi nhà cung cấp")
        receipt = (self.artifacts.read(f"{ident}/plan.json") if task["kind"] == "plan" else
                   self.artifacts.read(f"{ident}/{task['version_id']}/source.png")
                   if task["kind"] == "image" else b"idempotent")
        if task.get("external_pending") and not receipt:
            raise Conflict("Chưa có biên nhận kết quả. Tạo phiên bản mới sau khi đối soát, không retry tự động")

        def recover(current):
            item = next(t for t in current["tasks"] if t["id"] == task_id)
            if item["status"] not in {"running", "submitted", "needs_reconcile"}:
                raise Conflict("Tác vụ đã được phục hồi")
            if item.get("lease_until", 0) > time.time():
                raise Conflict("Worker vừa nhận lại lease")
            item["status"] = "done"
            current["tasks"].append(new_task(ident, item["kind"], item.get("version_id")))
            current.update(status="finalizing" if item["kind"] == "finalize" else "processing", error="")
        self.change(ident, recover)
        self.dispatch()
        return self.job(ident)

    def replan(self, ident, acknowledged):
        def replan(current):
            if not acknowledged or current["slots"] or current["status"] != "needs_attention":
                raise Conflict("Chỉ phân tích lại khi chưa có bộ ảnh và đã xác nhận chi phí")
            if any(t.get("lease_until", 0) > time.time() for t in current["tasks"]):
                raise Conflict("Worker vẫn đang xử lý")
            for task in current["tasks"]:
                task["status"] = "done"
            current["tasks"].append(new_task(ident, "plan"))
            current.update(status="planning", error="")
        self.change(ident, replan)
        self.dispatch()
        return self.job(ident)

    def archive(self, ident):
        job = self.job(ident)
        document = self.workspace_factory(Settings.model_validate(job["config"])).document(job["source"]["doc_id"])
        if document["source_hash"] == job["document"]["source_hash"]:
            raise Conflict("Nội dung chưa thay đổi; dùng Mở lại bài hoặc Tạo phiên bản mới")
        key = "jobs/" + ident
        source_key = "sources/" + digest((job["config"]["spreadsheet_id"] + job["source"]["doc_id"]).encode())

        def archive(values):
            current = values[key]
            if any(t.get("lease_until", 0) > time.time() for t in current["tasks"]):
                raise Conflict("Worker vẫn đang xử lý")
            current["status"] = "archived"
            for task in current["tasks"]:
                task["status"] = "done"
            if values[source_key] and values[source_key].get("job_id") == ident:
                values[source_key] = {"job_id": ""}
        self.store.atomic([key, source_key], archive)
        return self.job(ident)
