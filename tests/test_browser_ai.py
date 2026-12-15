import pytest

from app.browser_ai import extract_json, proxy_settings, validate_plan
from app.config import Settings
from app.engine import active_versions
from app.providers import ProviderRejected
from conftest import png, run_next


def brief(slug, role="illustration"):
    return {"slug": slug, "role": role, "section": "Mục", "reason": "Giải thích bằng hình",
            "alt": "Ảnh minh họa", "prompt": "Một cảnh minh họa độc lập rõ ràng cho bài viết"}


def test_proxy_accepts_local_socks5_and_rejects_bad_values():
    assert proxy_settings("") is None
    assert proxy_settings("socks5://127.0.0.1:60000") == {"server": "socks5://127.0.0.1:60000"}
    for bad in ["127.0.0.1:60000", "ftp://127.0.0.1:1", "socks5://127.0.0.1", "socks5://u:p@127.0.0.1:1"]:
        with pytest.raises(ValueError):
            proxy_settings(bad)
    with pytest.raises(ValueError):
        Settings(browser_proxy="not-a-proxy")


def test_extract_json_from_chat_reply_with_fences():
    reply = 'Đây là kế hoạch:\n```json\n{"images": [{"slug": "anh-bia"}]}\n```\nChúc bạn thành công'
    assert extract_json(reply) == {"images": [{"slug": "anh-bia"}]}
    # The page also shows the prompt (with the schema); only the last plan-shaped object counts.
    page = ('Schema {"properties": {"images": {"type": "array"}}} ... '
            '{"images": [{"slug": "cu"}]} rồi {"images": [{"slug": "moi"}]}')
    assert extract_json(page)["images"][0]["slug"] == "moi"
    with pytest.raises(ProviderRejected):
        extract_json("Xin lỗi, tôi không thể giúp")


def test_validate_plan_requires_one_thumbnail_and_unique_slugs():
    good = {"images": [brief("anh-bia", "thumbnail"), brief("buoc-mot")]}
    assert [i["slug"] for i in validate_plan(good, 5)] == ["anh-bia", "buoc-mot"]
    with pytest.raises(ProviderRejected):
        validate_plan({"images": [brief("a-b-c"), brief("d-e-f")]}, 5)
    with pytest.raises(ProviderRejected):
        validate_plan(good, 1)


class FakeChatGPTWeb:
    def __init__(self):
        self.plans = self.images = 0

    def plan(self, document):
        self.plans += 1
        return [brief("anh-bia", "thumbnail"), brief("buoc-mot")], {"provider": "chatgpt-web"}

    def generate(self, b):
        self.images += 1
        return png(["orange", "navy", "olive", "maroon"][self.images % 4]), {"provider": "chatgpt-web"}


def test_chatgpt_web_mode_runs_pipeline_without_api_budget(system):
    web = FakeChatGPTWeb()
    system.engine.browser_factory = lambda s: web
    system.engine.configure(system.engine.settings().model_copy(update={
        "generation_mode": "chatgpt_web", "monthly_budget_micros": 0}))
    ident = system.engine.sync([176])[0]["id"]
    run_next(system.engine, ident, "plan")
    run_next(system.engine, ident, "image")
    run_next(system.engine, ident, "image")
    job = system.engine.job(ident)
    assert web.plans == 1 and web.images == 2 and system.ai.image_calls == 0
    assert not job["charges"] or all(c["reserved_micros"] == 0 for c in job["charges"].values())
    assert [v["file_name"] for v in active_versions(job)] == ["anh-bia.webp", "buoc-mot.webp"]
    assert all(v["status"] == "awaiting_review" for v in active_versions(job))


def test_chatgpt_web_failure_is_retryable_not_reconcile(system):
    class Broken(FakeChatGPTWeb):
        def plan(self, document):
            raise ProviderRejected("ChatGPT đang hiện captcha")
    system.engine.browser_factory = lambda s: Broken()
    system.engine.configure(system.engine.settings().model_copy(update={"generation_mode": "chatgpt_web"}))
    ident = system.engine.sync([176])[0]["id"]
    run_next(system.engine, ident, "plan")
    task = system.engine.job(ident)["tasks"][0]
    assert task["status"] == "failed" and "captcha" in task["error"]


def test_login_window_blocks_automation_until_closed(tmp_path):
    import sys

    from app.browser_ai import BrowserSession, ChatGPTWeb
    launched = []
    session = BrowserSession(tmp_path / "profile", launcher=lambda d, p: launched.append(d) or object())
    web = ChatGPTWeb(session)
    # Stand-in for Chrome: a process that stays open briefly, like the sign-in window.
    session.open_plain("https://chatgpt.com/", executable=sys.executable)
    session.login_process.kill()
    session.login_process.wait()
    session.login_process = __import__("subprocess").Popen([sys.executable, "-c", "import time; time.sleep(5)"])
    assert web.status()["login_window_open"] is True
    with pytest.raises(ProviderRejected):
        session.call(session._launch)
    session.login_process.kill()
    session.login_process.wait()
    assert not session.login_window_open()
    session.call(session._launch)
    assert launched


def test_local_loop_processes_chatgpt_web_jobs_without_auto_scan(system):
    web = FakeChatGPTWeb()
    system.engine.browser_factory = lambda s: web
    system.engine.configure(system.engine.settings().model_copy(update={
        "generation_mode": "chatgpt_web", "auto_scan_enabled": False}))
    ident = system.engine.sync([176])[0]["id"]
    for _ in range(3):
        system.engine.run_local_once()
    assert web.plans == 1 and web.images == 2
    assert system.engine.run_local_once()["status"] == "idle"
    assert system.engine.job(ident)["status"] == "awaiting_review"


def test_muse_mode_uses_browser_provider_and_validates_url(system):
    web = FakeChatGPTWeb()
    modes = []
    system.engine.browser_factory = lambda s: modes.append(s.generation_mode) or web
    system.engine.configure(system.engine.settings().model_copy(update={
        "generation_mode": "muse_web", "muse_url": "https://muse.example/chat", "simple_prompt": False,
        "browser_proxy": "socks5://127.0.0.1:60000"}))
    system.engine.sync([176])
    for _ in range(3):
        system.engine.run_local_once()
    assert web.images == 2 and set(modes) == {"muse_web"}
    with pytest.raises(ValueError):
        Settings(muse_url="http://muse.example")


def test_chat_site_requires_url():
    from app.browser_ai import BrowserSession, ChatSiteWeb
    with pytest.raises(ProviderRejected):
        ChatSiteWeb(BrowserSession("/tmp/unused-profile"), "")


def test_duplicate_picture_from_browser_is_rejected_and_retry_gets_new_one(system):
    class Repeats(FakeChatGPTWeb):
        def generate(self, b):
            self.images += 1
            return png("orange" if self.images <= 2 else "purple"), {"provider": "muse-web"}
    web = Repeats()
    system.engine.browser_factory = lambda s: web
    system.engine.configure(system.engine.settings().model_copy(update={"generation_mode": "muse_web",
                                                                         "muse_url": "https://muse.example",
                                                                         "simple_prompt": False}))
    ident = system.engine.sync([176])[0]["id"]
    run_next(system.engine, ident, "plan")
    run_next(system.engine, ident, "image")
    run_next(system.engine, ident, "image")
    job = system.engine.job(ident)
    failed = [t for t in job["tasks"] if t["status"] == "failed"]
    assert len(failed) == 1 and "trùng" in failed[0]["error"]
    system.engine.retry(ident, failed[0]["id"])
    run_next(system.engine, ident, "image")
    shas = [v["checks"]["sha256"] for v in active_versions(system.engine.job(ident))]
    assert len(shas) == 2 and len(set(shas)) == 2


def test_parse_captions_reads_numbered_alt_lines():
    from app.browser_ai import parse_captions
    reply = ("Xong rồi, bộ 4 ảnh:\n1. Thumbnail — đặt đầu bài. Alt: Kích thước video Facebook chuẩn.\n"
             "2. Bảng kích thước đề xuất — đặt ở mục Bảng kích thước. Alt: Bảng kích thước video\n")
    captions = parse_captions(reply)
    assert captions[0] == {"section": "Thumbnail — đặt đầu bài", "alt": "Kích thước video Facebook chuẩn"}
    assert captions[1]["alt"] == "Bảng kích thước video"


def test_slugify_vietnamese():
    from app.engine import slugify
    assert slugify("Kích thước video Facebook chuẩn theo vị trí đăng") == "kich-thuoc-video-facebook-chuan-theo-vi-tri"
    assert slugify("Đường đi") == "duong-di"
    assert slugify("!!") == ""


def test_simple_mode_sends_whole_article_once_and_keeps_every_picture(system):
    class Batch:
        def __init__(self):
            self.calls = []

        def batch(self, document, instruction, max_images):
            self.calls.append((document["title"], instruction, max_images))
            return [{"data": png("orange"), "section": "Thumbnail — đặt đầu bài", "alt": "Kích thước video Facebook"},
                    {"data": png("navy"), "section": "Bảng — đặt ở mục bảng", "alt": "Bảng kích thước"},
                    {"data": png("olive")}]
    web = Batch()
    system.engine.browser_factory = lambda s: web
    system.engine.configure(system.engine.settings().model_copy(update={
        "generation_mode": "muse_web", "muse_url": "https://muse.example/chat"}))
    ident = system.engine.sync([176])[0]["id"]
    for _ in range(5):
        system.engine.run_local_once()
    job = system.engine.job(ident)
    assert len(web.calls) == 1 and web.calls[0][1] == "bạn làm cho mình bộ hình này theo style mẫu"
    versions = active_versions(job)
    assert [v["brief"]["role"] for v in versions] == ["thumbnail", "illustration", "illustration"]
    assert versions[0]["file_name"] == "kich-thuoc-video-facebook.webp"
    assert versions[1]["brief"]["alt"] == "Bảng kích thước"
    assert all(v["status"] == "awaiting_review" for v in versions)
