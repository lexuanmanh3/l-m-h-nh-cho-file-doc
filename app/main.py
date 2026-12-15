import logging
import asyncio
from contextlib import suppress
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from app.config import Environment, PILOT_ROWS, Settings
from app import chatgpt
from app.engine import Conflict, Engine, find_version
from app.google_login import COOKIE, LIFETIME, GoogleLogin, LoginError
from app.media import MAX_BYTES, CloudArtifacts, LocalArtifacts
from app.providers import ImagePlan, OpenAIProvider, ProviderRejected, SafeRetry
from app.queue import CloudQueue
from app.secrets import LocalVault, SecretVault, validate_secret_input
from app.store import FirestoreStore, SQLiteStore
from app.workspace import Workspace

log = logging.getLogger("image_automation")
STATIC = Path(__file__).parent / "static"


def services(env):
    env.check_production()
    cloud = env.app_env == "production"
    store = (FirestoreStore(env.google_cloud_project, env.firestore_database) if cloud
             else SQLiteStore(Path(env.data_dir) / "state.db"))
    artifacts = CloudArtifacts(env.google_cloud_project, env.storage_bucket) if cloud else LocalArtifacts(
        Path(env.data_dir) / "artifacts")
    vault = SecretVault(env.google_cloud_project) if cloud else LocalVault(Path(env.data_dir) / "secrets")
    if not cloud and store.get("config/settings") is None:
        from app.store import save
        save(store, "config/settings", Settings(generation_mode="chatgpt").model_dump())
    return Engine(store, artifacts, vault, lambda s: Workspace(s, vault), lambda s: OpenAIProvider(s, vault),
                  CloudQueue(env) if cloud else None,
                  None if cloud else lambda s: browser_provider(env, s))


def chatgpt_web(env, settings):
    from app.browser_ai import ChatGPTWeb, chatgpt_session
    return ChatGPTWeb(chatgpt_session(env.data_dir), settings.max_images)


def muse_web(env, settings):
    from app import style
    from app.browser_ai import ChatSiteWeb, muse_session
    web = ChatSiteWeb(muse_session(env.data_dir, settings.browser_proxy), settings.muse_url, "Muse",
                      settings.max_images)
    batch = web.batch

    def with_style(document, instruction, max_images):
        paths = style.list_images(env.data_dir)
        return batch(document, instruction, max_images, paths,
                     style.style_request(paths, settings.style_description))
    web.batch = with_style
    return web


def browser_provider(env, settings, site=None):
    site = site or ("muse" if settings.generation_mode == "muse_web" else "chatgpt")
    return muse_web(env, settings) if site == "muse" else chatgpt_web(env, settings)


def authenticate(request, env):
    from google.auth.transport.requests import Request as GoogleRequest
    from google.oauth2 import id_token
    if env.app_env == "development":
        host = request.url.hostname
        if host not in {"127.0.0.1", "localhost", "testserver"}:
            raise HTTPException(403, "Chế độ local chỉ cho phép truy cập qua localhost")
        login = getattr(request.app.state, "google_login", None)
        return login.status()["account"].get("email", "local-reviewer") if login else "local-reviewer"
    try:
        if request.url.path.startswith("/worker/"):
            token = request.headers.get("authorization", "").removeprefix("Bearer ")
            claims = id_token.verify_oauth2_token(token, GoogleRequest(), env.worker_url.rstrip("/"))
            if claims.get("email") != env.tasks_service_account or claims.get("email_verified") is not True:
                raise ValueError("Wrong worker identity")
        else:
            token = request.headers.get("x-goog-iap-jwt-assertion", "")
            claims = id_token.verify_token(token, GoogleRequest(), audience=env.iap_audience,
                                           certs_url="https://www.gstatic.com/iap/verify/public_key")
            if claims.get("iss") != "https://cloud.google.com/iap":
                raise ValueError("Wrong issuer")
            allowed = {email.strip().casefold() for email in env.allowed_emails.split(",") if email.strip()}
            if claims.get("email", "").casefold() not in allowed:
                raise ValueError("Email not allowed")
        return claims["email"]
    except Exception:
        raise HTTPException(401, "Chưa đăng nhập hoặc tài khoản chưa được cấp quyền") from None


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SyncBody(StrictBody):
    rows: list[int] = Field(default_factory=lambda: PILOT_ROWS.copy(), min_length=1, max_length=20)


class QueueBody(StrictBody):
    rows: list[int] = Field(min_length=1, max_length=200)


class ApproveBody(StrictBody):
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    reviewed: Literal[True]


class RegenerateBody(StrictBody):
    prompt: str | None = Field(default=None, min_length=20, max_length=5000)
    acknowledge_uncertain: bool = False


class SecretBody(StrictBody):
    value: str = Field(min_length=1, max_length=60000, repr=False)


class SheetSourceBody(StrictBody):
    spreadsheet_id: str = Field(min_length=1, max_length=2000)
    sheet_name: str = Field(default="", max_length=200)


class TaskBody(StrictBody):
    job_id: str = Field(pattern=r"^[a-f0-9]{40}$")
    task_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class RecoveryBody(StrictBody):
    acknowledged: Literal[True]


def create_app(env=None, engine=None):
    env = env or Environment()

    async def local_lane(app, lane):
        # Lane 0 scans and works; lane 1 takes a second article at the same time in browser modes.
        await asyncio.sleep(lane * 3)
        while True:
            result = None
            try:
                result = await asyncio.to_thread(app.state.engine.run_local_once, lane)
            except Exception as exc:
                log.warning("local_automation lane=%s error_type=%s", lane, type(exc).__name__)
            # Go straight on to the next task after real work; wait a little when there was nothing to do.
            idle = not result or result.get("status") in {"idle", "disabled", "blocked", "failed", "already_handled"}
            await asyncio.sleep(5 if idle else 1)

    async def local_automation(app):
        await asyncio.gather(*(local_lane(app, lane) for lane in range(2)))

    @asynccontextmanager
    async def lifespan(app):
        app.state.engine = engine or services(env)
        app.state.google_login = GoogleLogin(app.state.engine) if env.app_env == "development" else None
        background = (asyncio.create_task(local_automation(app))
                      if env.app_env == "development" and engine is None else None)
        yield
        if background:
            background.cancel()
            with suppress(asyncio.CancelledError):
                await background

    app = FastAPI(title="SnapSave AI Image Automation", docs_url=None, redoc_url=None,
                  openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def protect(request: Request, call_next):
        path = request.url.path
        try:
            if path == "/" and any(key in request.query_params for key in ("code", "state", "error")):
                params = request.query_params
                request.state.google_callback = {key: params.get(key, "") for key in ("code", "state", "error")}
                request.state.google_callback_invalid = any(len(params.getlist(key)) > 1 for key in ("code", "state", "error"))
                # The route uses request.state; remove codes/state from ASGI access-log URLs.
                request.scope["query_string"] = b""
            if path != "/healthz":
                worker = path.startswith("/worker/")
                if env.app_env == "production" and worker != (env.service_role == "worker"):
                    return JSONResponse({"detail": "Không tìm thấy"}, status_code=404)
                request.state.reviewer = authenticate(request, env)
                if request.method not in {"GET", "HEAD", "OPTIONS"} and not worker:
                    if request.headers.get("x-app-request") != "1":
                        raise HTTPException(403, "Thiếu header chống CSRF")
                    origin = request.headers.get("origin")
                    if origin and urlparse(origin).netloc != request.url.netloc:
                        raise HTTPException(403, "Origin không hợp lệ")
                length = request.headers.get("content-length", "0")
                limit = MAX_BYTES if path.endswith("/import-image") or path == "/api/style" else 400000
                if not length.isdigit() or int(length) > limit:
                    raise HTTPException(413, "Nội dung yêu cầu quá lớn")
            response = await call_next(request)
        except HTTPException as exc:
            response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        response.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                                 "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
                                 "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; "
                                 "script-src 'self'; style-src 'self'; frame-ancestors 'none'; "
                                 "base-uri 'self'; form-action 'self'"})
        return response

    @app.exception_handler(Conflict)
    async def conflict_handler(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(ValueError)
    async def value_handler(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request, exc):
        # Validation responses must not echo OAuth client secrets or API-key inputs.
        return JSONResponse({"detail": "Dữ liệu chưa hợp lệ; kiểm tra loại và giới hạn của các trường"}, status_code=422)

    @app.exception_handler(Exception)
    async def error_handler(request, exc):
        log.error("request_failed method=%s path=%s error_type=%s", request.method, request.url.path,
                  type(exc).__name__)
        return JSONResponse({"detail": f"Lỗi {type(exc).__name__}; kiểm tra cấu hình và quyền API"}, status_code=502)

    @app.get("/healthz")
    def health():
        return {"ok": True, "role": env.service_role, "version": "0.9.0"}

    @app.get("/")
    def dashboard(request: Request):
        parameters = getattr(request.state, "google_callback", None)
        if parameters is not None:
            login = request.app.state.google_login
            if not login:
                raise HTTPException(404)
            try:
                if request.state.google_callback_invalid:
                    raise LoginError("Tham số đăng nhập bị trùng; vui lòng thử lại")
                login.complete(parameters, request.cookies.get(COOKIE, ""), str(request.base_url))
            except LoginError:
                return RedirectResponse("/#google=error", status_code=303)
            response = RedirectResponse("/#google=connected", status_code=303)
            response.delete_cookie(COOKIE, path="/")
            return response
        return FileResponse(STATIC / "index.html")

    def local_google(request):
        if env.app_env != "development":
            raise HTTPException(404)
        return request.app.state.google_login

    @app.post("/api/google/client")
    def google_client(body: SecretBody, request: Request):
        local_google(request).configure(body.value)
        return {"saved": True}

    @app.post("/api/google/login")
    def google_login(request: Request):
        url, cookie = local_google(request).start(str(request.base_url))
        response = JSONResponse({"authorization_url": url})
        response.set_cookie(COOKIE, cookie, max_age=LIFETIME, httponly=True, samesite="lax", path="/")
        return response

    @app.post("/api/google/disconnect")
    def google_disconnect(request: Request):
        local_google(request).disconnect()
        return {"disconnected": True}

    @app.get("/api/state")
    def state(request: Request):
        engine = request.app.state.engine
        jobs = sorted(engine.store.list("jobs"), key=lambda j: j["updated_at"], reverse=True)
        # Never expose article bodies or secret values in the dashboard listing.
        result = []
        for job in jobs:
            item = {k: v for k, v in job.items() if k not in {"document", "config", "manual_plan"}}
            item["generation_mode"] = job["config"].get("generation_mode", "api")
            item["title"] = job["document"]["title"]
            result.append(item)
        return {"jobs": result, "settings": engine.settings().model_dump(),
                "budgets": engine.store.list("budgets"), "mode": env.app_env,
                "automation": engine.store.get("automation/scanner") or {"status": "idle"},
                "reviewer": request.state.reviewer, "cloud_project": env.google_cloud_project,
                "secret_storage": "secret-manager" if env.app_env == "production" else "windows-dpapi",
                "google_login": request.app.state.google_login.status() if request.app.state.google_login else {"enabled": False},
                "pilot_rows": PILOT_ROWS}

    @app.put("/api/settings")
    def settings(body: Settings, request: Request):
        if env.app_env == "production" and body.generation_mode != "api":
            raise ValueError("Chế độ ChatGPT nhận ảnh thủ công chỉ dùng trên máy local")
        request.app.state.engine.configure(body)
        return {"saved": True}

    @app.post("/api/sheets/schema")
    def sheet_schema(body: SheetSourceBody, request: Request):
        engine = request.app.state.engine
        candidate = Settings.model_validate({**engine.settings().model_dump(),
                                             "spreadsheet_id": body.spreadsheet_id})
        return engine.workspace_factory(candidate).schema(body.sheet_name)

    @app.post("/api/secrets/{kind}")
    def secret(kind: Literal["google", "openai"], body: SecretBody, request: Request):
        engine = request.app.state.engine
        name = getattr(engine.settings(), kind + "_secret")
        engine.vault.write(name, validate_secret_input(kind, body.value))
        return {"saved": True, "name": name}

    @app.post("/api/preflight")
    def preflight(request: Request):
        engine = request.app.state.engine
        settings = engine.settings()
        result = []
        workspace = engine.workspace_factory(settings)
        try:
            _, _, rows = workspace.sheet()
            result.append({"service": "Google Sheets", "ok": True, "detail": f"Đọc được {len(rows)} dòng có Doc"})
            for row in [r for r in rows if r["row"] in PILOT_ROWS]:
                doc = workspace.document(row["doc_id"])
                files = workspace.files(row["folder_id"])
                result.append({"service": f"Docs/Drive dòng {row['row']}", "ok": True,
                               "detail": f"{doc['title']}: {len(files)} file hiện có; đọc và kiểm tra quyền folder"})
        except Exception as exc:
            result.append({"service": "Google Workspace", "ok": False, "detail": type(exc).__name__})
        optional = ([] if settings.generation_mode == "chatgpt" else [("OpenAI", settings.openai_secret)])
        for name, secret_name in optional:
            try:
                engine.vault.read(secret_name)
                result.append({"service": name, "ok": True,
                               "detail": "Đọc được secret; chưa phải kiểm thử tạo ảnh/design thật"})
            except Exception as exc:
                result.append({"service": name, "ok": False, "detail": "Chưa đọc được secret: " + type(exc).__name__})
        return {"checks": result, "production_verified": False}

    def require_local():
        if env.app_env != "development":
            raise HTTPException(404)

    @app.post("/api/browser/{site}/open")
    def browser_open(site: Literal["chatgpt", "muse"], request: Request):
        require_local()
        try:
            return browser_provider(env, request.app.state.engine.settings(), site).open_login()
        except ImportError:
            raise HTTPException(503, "Chưa cài Playwright; chạy lại start-local.cmd") from None
        except ProviderRejected as exc:
            raise HTTPException(400, str(exc)) from None
        except Exception as exc:
            log.warning("browser_open error_type=%s", type(exc).__name__)
            raise HTTPException(502, "Không mở được trình duyệt: " + type(exc).__name__) from None

    @app.get("/api/browser/{site}/status")
    def browser_status(site: Literal["chatgpt", "muse"], request: Request):
        require_local()
        try:
            return browser_provider(env, request.app.state.engine.settings(), site).status()
        except ProviderRejected as exc:
            return {"logged_in": False, "captcha": False, "error": str(exc)}
        except Exception as exc:
            return {"logged_in": False, "captcha": False, "error": type(exc).__name__}

    @app.get("/api/style")
    def style_list(request: Request):
        require_local()
        from app import style
        paths = style.list_images(env.data_dir)
        return {"images": [p.name for p in paths], "palette": style.palette(paths) if paths else []}

    @app.get("/api/style/{name}")
    def style_image(name: str, request: Request):
        require_local()
        from app import style
        match = [p for p in style.list_images(env.data_dir) if p.name == name]
        if not match:
            raise HTTPException(404, "Không có ảnh mẫu này")
        return FileResponse(match[0], media_type="image/png")

    @app.post("/api/style")
    async def style_add(request: Request):
        require_local()
        from app import style
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > MAX_BYTES:
                raise HTTPException(413, "Ảnh vượt giới hạn 32 MB")
            raw.extend(chunk)
        name = await asyncio.to_thread(style.add_image, env.data_dir, bytes(raw))
        return {"saved": name}

    @app.post("/api/style/describe")
    def style_describe(request: Request):
        """Lấy phong cách: ask Muse to describe the samples (local fallback), then save it in the settings."""
        require_local()
        from app import style
        engine = request.app.state.engine
        settings = engine.settings()
        paths = style.list_images(env.data_dir)
        if not paths:
            raise HTTPException(400, "Tải ảnh mẫu lên trước khi lấy phong cách")
        source, note = "local", ""
        description = ""
        if settings.muse_url:
            try:
                from app.browser_ai import ChatSiteWeb, muse_session
                web = ChatSiteWeb(muse_session(env.data_dir, settings.browser_proxy), settings.muse_url, "Muse")
                description, source = web.describe_style(paths), "muse"
            except Exception as exc:
                note = str(exc) if isinstance(exc, (ProviderRejected, ValueError)) else type(exc).__name__
        if not description:
            description = style.describe_locally(paths)
        engine.configure(settings.model_copy(update={"style_description": description[:2000]}))
        return {"description": description[:2000], "source": source, "note": note}

    @app.delete("/api/style")
    def style_clear(request: Request):
        require_local()
        from app import style
        style.clear(env.data_dir)
        return {"cleared": True}

    @app.post("/api/local/articles")
    def import_article(body: chatgpt.ArticleDraft, request: Request):
        require_local()
        job = chatgpt.import_article(request.app.state.engine, body)
        return {"job_id": job["id"], "status": job["status"], "source_verified": False}

    @app.get("/api/jobs/{ident}/chatgpt-prompt")
    def chatgpt_prompt(ident: str, request: Request):
        require_local()
        return {"prompt": chatgpt.planning_prompt(request.app.state.engine, ident)}

    @app.post("/api/jobs/{ident}/chatgpt-plan")
    def chatgpt_plan(ident: str, body: ImagePlan, request: Request):
        require_local()
        job = chatgpt.accept_plan(request.app.state.engine, ident, body)
        return {"status": job["status"]}

    @app.get("/api/jobs/{ident}/images/{version_id}/chatgpt-prompt")
    def chatgpt_image_prompt(ident: str, version_id: str, request: Request):
        require_local()
        return {"prompt": chatgpt.image_prompt(request.app.state.engine, ident, version_id)}

    @app.post("/api/jobs/{ident}/images/{version_id}/import-image")
    async def chatgpt_image_import(ident: str, version_id: str, request: Request):
        require_local()
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > MAX_BYTES:
                raise HTTPException(413, "Ảnh vượt giới hạn 32 MB")
            raw.extend(chunk)
        independent = request.headers.get("x-independent-image") == "1"
        job = await asyncio.to_thread(chatgpt.import_image, request.app.state.engine, ident,
                                      version_id, bytes(raw), independent)
        return {"status": job["status"]}

    @app.post("/api/sync")
    def sync(body: SyncBody, request: Request):
        if any(row < 2 or row > request.app.state.engine.settings().max_rows for row in body.rows):
            raise ValueError("Số dòng nằm ngoài phạm vi cấu hình")
        return {"job_ids": [job["id"] for job in request.app.state.engine.sync(body.rows)]}

    @app.get("/api/sheet/articles")
    def sheet_articles(request: Request):
        return {"articles": request.app.state.engine.articles()}

    @app.post("/api/queue")
    def queue_rows(body: QueueBody, request: Request):
        if any(row < 2 or row > request.app.state.engine.settings().max_rows for row in body.rows):
            raise ValueError("Số dòng nằm ngoài phạm vi cấu hình")
        return request.app.state.engine.enqueue(body.rows)

    @app.post("/api/dispatch")
    def dispatch(request: Request):
        request.app.state.engine.dispatch()
        return {"dispatched": True}

    @app.post("/api/automation/scan")
    def automation_scan(request: Request):
        engine = request.app.state.engine
        result = engine.scan(force=True)
        engine.dispatch()
        return result

    @app.get("/api/jobs/{ident}/images/{version_id}")
    def image(ident: str, version_id: str, request: Request):
        engine = request.app.state.engine
        _, version = find_version(engine.job(ident), version_id)
        if not version.get("artifact"):
            raise HTTPException(404, "Ảnh chưa được tạo")
        data = engine.artifacts.read(version["artifact"])
        if not data:
            raise HTTPException(404, "Không tìm thấy ảnh đã lưu")
        return Response(data, media_type="image/webp")

    @app.post("/api/jobs/{ident}/images/{version_id}/approve")
    def approve(ident: str, version_id: str, body: ApproveBody, request: Request):
        job = request.app.state.engine.approve(ident, version_id, body.sha256, request.state.reviewer)
        return {"status": job["status"]}

    @app.post("/api/jobs/{ident}/images/{version_id}/regenerate")
    def regenerate(ident: str, version_id: str, body: RegenerateBody, request: Request):
        job = request.app.state.engine.regenerate(ident, version_id, body.prompt, body.acknowledge_uncertain)
        return {"status": job["status"]}

    @app.post("/api/jobs/{ident}/tasks/{task_id}/retry")
    def retry(ident: str, task_id: str, request: Request):
        return {"status": request.app.state.engine.retry(ident, task_id)["status"]}

    @app.post("/api/jobs/{ident}/tasks/{task_id}/recover")
    def recover(ident: str, task_id: str, body: RecoveryBody, request: Request):
        return {"status": request.app.state.engine.recover(ident, task_id, body.acknowledged)["status"]}

    @app.post("/api/jobs/{ident}/reopen")
    def reopen(ident: str, request: Request):
        return {"status": request.app.state.engine.reopen(ident)["status"]}

    @app.post("/api/jobs/{ident}/replan")
    def replan(ident: str, body: RecoveryBody, request: Request):
        return {"status": request.app.state.engine.replan(ident, body.acknowledged)["status"]}

    @app.post("/api/jobs/{ident}/archive")
    def archive(ident: str, body: RecoveryBody, request: Request):
        return {"status": request.app.state.engine.archive(ident)["status"]}

    @app.post("/api/local/run-next")
    def local_run(request: Request):
        if env.app_env != "development":
            raise HTTPException(404)
        engine = request.app.state.engine
        for job in engine.store.list("jobs"):
            for task in job["tasks"]:
                if task["status"] in {"pending", "submitted"}:
                    try:
                        return engine.run(job["id"], task["id"])
                    except SafeRetry as exc:
                        return JSONResponse({"detail": str(exc)}, status_code=503)
        return {"status": "empty"}

    @app.post("/worker/task")
    def worker(body: TaskBody, request: Request):
        try:
            return request.app.state.engine.run(body.job_id, body.task_id)
        except SafeRetry as exc:
            return JSONResponse({"detail": str(exc)}, status_code=503)

    @app.post("/worker/dispatch")
    def worker_dispatch(request: Request):
        return {"dispatched": True, "scan": request.app.state.engine.tick()}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
