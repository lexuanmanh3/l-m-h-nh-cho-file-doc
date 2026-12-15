import threading
import time

from fastapi.testclient import TestClient

from app.config import Environment, Settings
from app.main import create_app
from app.providers import BROWSER_LANE
from conftest import png

HEADERS = {"X-App-Request": "1"}


class LaneWeb:
    """Fake browser provider that records which lane each call ran on."""

    def __init__(self):
        self.lanes, self.count = [], 0

    def plan(self, document):
        self.lanes.append(BROWSER_LANE.get())
        return [{"slug": "anh-bia", "role": "thumbnail", "section": "Mục", "reason": "Giải thích",
                 "alt": "Ảnh", "prompt": "Một cảnh minh họa độc lập rõ ràng"}], {"provider": "fake"}

    def generate(self, brief):
        self.lanes.append(BROWSER_LANE.get())
        self.count += 1
        return png(["orange", "navy", "olive", "maroon", "teal"][self.count % 5]), {"provider": "fake"}


def browser_mode(system, workers=2):
    web = LaneWeb()
    system.engine.browser_factory = lambda s: web
    system.engine.configure(system.engine.settings().model_copy(update={
        "generation_mode": "chatgpt_web", "browser_workers": workers}))
    return web


def test_articles_list_shows_sheet_rows_with_state(system):
    system.workspace.rows[1]["content_checked"] = False
    system.workspace.rows[2]["image_checked"] = True
    system.workspace.rows[3]["error"] = "Link Doc không hợp lệ"
    system.engine.sync([176])
    with TestClient(create_app(Environment(), system.engine)) as client:
        items = client.get("/api/sheet/articles", headers=HEADERS).json()["articles"]
    states = {i["row"]: (i["state"], i["selectable"]) for i in items}
    assert states[176][1] is False and states[176][0] != "ready"
    assert states[181] == ("content_unchecked", False)
    assert states[278] == ("done", False)
    assert states[283] == ("error", False)


def test_queue_accepts_many_rows_and_reports_bad_ones(system):
    system.workspace.rows[1]["content_checked"] = False
    with TestClient(create_app(Environment(), system.engine)) as client:
        result = client.post("/api/queue", headers=HEADERS, json={"rows": [283, 176, 181, 278]}).json()
        items = client.get("/api/sheet/articles", headers=HEADERS).json()["articles"]
    assert [r["row"] for r in result["received"]] == [176, 278, 283]
    assert [e["row"] for e in result["errors"]] == [181]
    assert not any(i["selectable"] for i in items if i["row"] in {176, 278, 283})


def test_queued_articles_run_one_after_another_oldest_first(system):
    web = browser_mode(system, workers=1)
    system.engine.enqueue([278, 176])
    order = []
    for _ in range(10):
        found = system.engine.next_task(("chatgpt_web",))
        if not found:
            break
        order.append(system.engine.job(found[0])["source"]["row"])
        system.engine.run_local_once()
    assert order == [176, 176, 278, 278]
    assert system.engine.run_local_once()["status"] == "idle"
    assert all(system.engine.job(j["id"])["status"] == "awaiting_review" for j in system.store.list("jobs"))
    assert web.lanes == [0, 0, 0, 0]


def test_second_lane_takes_a_different_article(system):
    browser_mode(system)
    first, second = (j["job_id"] for j in system.engine.enqueue([176, 181])["received"])

    def hold(job):
        job["tasks"][0].update(status="running", lease_until=time.time() + 100)
    system.engine.change(first, hold)
    # The other lane skips the busy article and starts the next one.
    assert system.engine.next_task(("chatgpt_web",))[0] == second


def test_two_lanes_work_at_the_same_time_on_separate_articles(system):
    web = browser_mode(system)
    system.engine.enqueue([176, 181, 278, 283])
    barrier = threading.Barrier(2, timeout=10)
    original = web.plan

    def plan(document):
        barrier.wait()  # both lanes must be inside a plan call at once
        return original(document)
    web.plan = plan
    threads = [threading.Thread(target=system.engine.run_local_once, args=(lane,)) for lane in (0, 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(15)
    assert sorted(web.lanes) == [0, 1]
    planned = [j for j in system.store.list("jobs") if j["slots"]]
    assert len(planned) == 2


def test_second_lane_stays_idle_outside_browser_modes_or_with_one_worker(system):
    system.engine.enqueue([176])
    assert system.engine.run_local_once(1) == {"status": "idle"}
    browser_mode(system, workers=1)
    assert system.engine.run_local_once(1) == {"status": "idle"}


def test_browser_workers_setting_is_limited():
    assert Settings().browser_workers == 2
    for bad in (0, 3):
        try:
            Settings(browser_workers=bad)
        except ValueError:
            continue
        raise AssertionError("browser_workers ngoài 1-2 phải bị từ chối")


def test_session_runs_each_lane_on_its_own_thread_and_tab(tmp_path):
    from app.browser_ai import BrowserSession

    class Page:
        def __init__(self):
            self.closed = False

        def is_closed(self):
            return self.closed

    class Context:
        def __init__(self):
            self.pages = []

        def new_page(self):
            page = Page()
            self.pages.append(page)
            return page

    shared = Context()
    attached = []
    session = BrowserSession(tmp_path / "profile", launcher=lambda d, p: shared,
                             connector=lambda s, lane: attached.append(lane) or shared)
    threads = {}

    def grab():
        threads[session.lane()] = threading.current_thread().name
        return session.page()

    first = session.call(grab)
    token = BROWSER_LANE.set(1)
    try:
        second = session.call(grab)
        assert session.call(grab) is second  # the lane keeps its tab
    finally:
        BROWSER_LANE.reset(token)
    assert first is not second and attached == [1]
    assert threads[0] != threads[1]
    second.closed = True
    assert session.call(grab, lane=1) is not second  # a closed tab is replaced
    session.close()
