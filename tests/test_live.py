"""赛事直播模块回归：只验证取址与页面，不访问 B站、不转发视频流量。"""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tests"))

from event_runtime import live
from event_runtime.errors import EventError
from event_runtime import EventService
from test_event_runtime import configuration


def fetcher_for(live_status=1, stream="https://cdn.bilivideo.com/live.m3u8?sign=x"):
    """可注入的假取址器：room_init + playUrl 都走它，不触网。"""
    def fetch(url):
        if "room_init" in url:
            return {"code": 0, "data": {"room_id": 7734200, "live_status": live_status, "title": "测试直播"}}
        if "playUrl" in url:
            return {"code": 0, "data": {"durl": [{"url": stream}]}}
        return {}
    return fetch


def patch_room_conversion(testcase):
    """把保存配置时的短号→真实号转换替换为假实现，避免测试触网。"""
    from unittest import mock
    patcher = mock.patch.object(live, "default_fetcher", side_effect=fetcher_for())
    patcher.start()
    testcase.addCleanup(patcher.stop)


class LiveModuleTests(unittest.TestCase):
    def setUp(self):
        live.clear_cache()

    def test_normalize_room_rejects_non_numeric_and_out_of_range(self):
        for bad in ("", "abc", "12a", "-1", "1234567890123", None):
            with self.assertRaises(EventError):
                live.normalize_room(bad)
        self.assertEqual(live.normalize_room("  6  "), "6")

    def test_resolve_short_room_returns_m3u8_direct_url(self):
        result = live.resolve_source("6", fetcher=fetcher_for(), now_fn=lambda: 100.0)
        self.assertTrue(result["live"])
        self.assertEqual(result["real_room"], "7734200")
        self.assertEqual(result["title"], "测试直播")
        self.assertEqual(result["url"], "https://cdn.bilivideo.com/live.m3u8?sign=x")
        self.assertEqual(result["platform"], "h5")

    def test_not_live_returns_no_url_and_skips_playurl(self):
        def fetch(url):
            if "room_init" in url:
                return {"code": 0, "data": {"room_id": 1, "live_status": 0, "title": ""}}
            self.fail("未开播时不应请求 playUrl")
        result = live.resolve_source("1", fetcher=fetch)
        self.assertFalse(result["live"])
        self.assertIsNone(result["url"])

    def test_repeat_resolve_uses_cache_within_ttl(self):
        calls = []
        def fetch(url):
            calls.append(url)
            return fetcher_for()(url)
        live.resolve_source("6", fetcher=fetch, now_fn=lambda: 100.0)
        first = len(calls)
        live.resolve_source("6", fetcher=fetch, now_fn=lambda: 100.0 + live.CACHE_TTL - 1)
        self.assertEqual(len(calls), first + 1)  # room_init 每次都查，playUrl 走缓存
        self.assertFalse(any("playUrl" in u for u in calls[first:]))

    def test_cache_expires_and_refetches(self):
        calls = []
        def fetch(url):
            calls.append(url)
            return fetcher_for()(url)
        live.resolve_source("6", fetcher=fetch, now_fn=lambda: 100.0)
        live.resolve_source("6", fetcher=fetch, now_fn=lambda: 100.0 + live.CACHE_TTL + 1)
        self.assertEqual(sum("playUrl" in u for u in calls), 2)

    def test_bad_room_init_code_raises(self):
        with self.assertRaises(EventError):
            live.resolve_source("999", fetcher=lambda url: {"code": -400})

    def test_platform_and_quality_validation(self):
        with self.assertRaises(EventError):
            live.resolve_source("6", platform="rtmp", fetcher=fetcher_for())
        result = live.resolve_source("6", qn=1, fetcher=fetcher_for())  # 非法画质回退 10000
        self.assertEqual(result["platform"], "h5")

    def test_parse_room_accepts_digits_live_url_and_shortlink(self):
        # 纯数字
        self.assertEqual(live.parse_room("  7076317  "), "7076317")
        # 直播间完整链接（带分享参数）
        self.assertEqual(live.parse_room(
            "https://live.bilibili.com/7076317?broadcast_type=0&share_source=COPY"), "7076317")
        # b23.tv 短链：注入 fetcher 模拟一次 302 到直播间
        self.assertEqual(live.parse_room(
            "https://b23.tv/s6BLkot",
            fetcher=lambda url: "https://live.bilibili.com/7076317?share_from=live"), "7076317")

    def test_parse_room_rejects_garbage_and_bad_shortlink(self):
        self.assertEqual(live.parse_room(""), "")  # 空串合法：关闭直播
        self.assertEqual(live.parse_room(None), "")  # 同上
        for bad in ("abc", "https://example.com/123"):
            with self.assertRaises(EventError):
                live.parse_room(bad)
        with self.assertRaises(EventError):  # 短链目标里没有房间号
            live.parse_room("https://b23.tv/xxxx", fetcher=lambda url: "https://www.bilibili.com/")

    def test_shortlink_network_failure_gives_readable_error(self):
        """分享短链解析失败必须返回可读的 400，不能冒泡成 500 让前端显示「操作未保存，请重试」。"""
        import urllib.error

        def offline(url):
            raise urllib.error.URLError("network unreachable")

        with self.assertRaises(EventError) as caught:
            live.parse_room("https://b23.tv/s6BLkot", fetcher=offline)
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("暂时无法解析", str(caught.exception))

    def test_default_shortlink_fetcher_stops_at_redirect(self):
        # 真短链只跟随一次重定向，从 Location 里取号，不下载直播页；本用例验证 handler 行为。
        handler = live._RedirectStop()
        self.assertIsNone(handler.location)
        handler.redirect_request(None, None, 302, "", {}, "https://live.bilibili.com/7076317")
        self.assertEqual(handler.location, "https://live.bilibili.com/7076317")

    def test_scene_name_numbers_feeds_in_configuration_order(self):
        self.assertEqual(live.scene_name(1), "第一现场")
        self.assertEqual(live.scene_name(2), "第二现场")
        self.assertEqual(live.scene_name(12), "第十二现场")
        self.assertEqual(live.scene_name(13), "第13现场")

    @staticmethod
    def _matchup_view(is_team, lineup_a, lineup_b):
        return {"is_team_event": is_team, "schedule_live": [{
            "project": {"court": "1", "label_a": "飞鸿队" if is_team else "张三",
                        "label_b": "青松队" if is_team else "李四",
                        "display_lineup_a": lineup_a, "display_lineup_b": lineup_b,
                        "score_display": {"current": {"score_a": 25, "score_b": 12, "number": 1}},
                        "kind": "无限制双打" if is_team else "无限制单打",
                        "sequence": 1, "id": "p1"},
            "match": {"id": "m1"}}]}

    def test_matchup_exposes_lineup_members_only_for_team_events(self):
        team = live.matchup_for(self._matchup_view(True, ["胡佳", "李雷"], ["王五"]), "1")
        self.assertTrue(team["is_team"])
        self.assertEqual(team["members_a"], ["胡佳", "李雷"])
        self.assertEqual(team["members_b"], ["王五"])
        self.assertEqual(team["label_a"], "飞鸿队")
        self.assertEqual(team["score_line"], "25 : 12")
        # 个人赛只显示参赛者姓名，不再重复列出场队员
        solo = live.matchup_for(self._matchup_view(False, ["张三"], ["李四"]), "1")
        self.assertFalse(solo["is_team"])
        self.assertEqual(solo["members_a"], [])
        self.assertEqual(solo["members_b"], [])
        self.assertEqual(solo["label_a"], "张三")


class LiveServiceTests(unittest.TestCase):
    def setUp(self):
        patch_room_conversion(self)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.service = EventService(Path(self.temp.name) / "live.db")
        self.service.import_config(json.dumps(configuration(count=4)))
        self.event = self.service.active_id()

    def test_set_and_clear_room_requires_admin(self):
        with self.assertRaises(EventError):
            self.service.set_live_room(self.event, "6", admin=False)
        result = self.service.set_live_room(self.event, "6", admin=True)
        self.assertTrue(result["ok"])
        self.assertTrue(result["resolved"])  # 短号已规范化为真实号
        self.assertEqual(self.service.live_room(self.event)["room"], "7734200")
        self.service.set_live_room(self.event, "", admin=True)
        self.assertEqual(self.service.live_room(self.event)["room"], "")

    def test_set_room_degrades_when_bilibili_unreachable(self):
        from unittest import mock
        with mock.patch.object(live, "default_fetcher", side_effect=Exception("network down")):
            result = self.service.set_live_room(self.event, "12345", admin=True)
        self.assertTrue(result["ok"])
        self.assertFalse(result["resolved"])
        self.assertEqual(self.service.live_room(self.event)["room"], "12345")  # 保留原号

    def test_set_room_is_audited(self):
        self.service.set_live_room(self.event, "6", admin=True)
        actions = [row["action"] for row in self.service.audit_records(self.event)]
        self.assertIn("set_live_room", actions)

    def test_set_room_accepts_share_link_and_stores_digits_only(self):
        from unittest import mock
        with mock.patch.object(live, "_default_shortlink_fetcher",
                               return_value="https://live.bilibili.com/7076317?share_from=live"):
            self.service.set_live_room(self.event, "https://b23.tv/s6BLkot", admin=True)
        # 分享链接解析出 7076317 后，保存时再规范化为真实号（此处 fake fetcher 返回 7734200）
        self.assertEqual(self.service.live_room(self.event)["room"], "7734200")

    def test_live_source_uses_configured_room_without_accepting_input(self):
        self.service.set_live_room(self.event, "6", admin=True)
        source = self.service.live_source(self.event, fetcher=fetcher_for())
        self.assertEqual(source["real_room"], "7734200")
        self.assertIn("bilivideo.com", source["url"])

    def test_live_source_without_room_raises(self):
        with self.assertRaises(EventError):
            self.service.live_source(self.event, fetcher=fetcher_for())

    def test_view_exposes_live_room(self):
        self.service.set_live_room(self.event, "6", admin=True)
        self.assertEqual(self.service.view(self.event, admin=True)["live_room"], "7734200")

    def test_context_ignores_legacy_live_room(self):
        """旧默认源只保留在库里，不再被直播上下文当作一路画面。"""
        self.service.set_live_room(self.event, "6", admin=True)
        ctx = live.context(self.service.view(self.event, admin=True))
        self.assertEqual(ctx["feeds"], [])
        self.assertIsNone(ctx["selected"])


class LiveWebTests(unittest.TestCase):
    def setUp(self):
        patch_room_conversion(self)
        from flask import Flask, session
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.service = EventService(Path(self.temp.name) / "live.db")
        self.service.import_config(json.dumps(configuration(count=4)))
        self.event = self.service.active_id()
        app = Flask(__name__, template_folder=str(ROOT / "frontend/templates"), static_folder=str(ROOT / "frontend/static"))
        app.secret_key = "test-only"
        app.testing = True
        from event_runtime.web import create_blueprint
        app.register_blueprint(create_blueprint(self.service, lambda: {"username": "admin", "display_name": "管理员"} if session.get("test_admin") else None))
        self.client = app.test_client()

    def admin_session(self):
        with self.client.session_transaction() as state:
            state["test_admin"] = True

    def person_session(self):
        view = self.service.view(self.event, admin=True)
        pid = view["people"][0]["id"]
        with self.client.session_transaction() as state:
            state["event_identity"] = {"event_id": self.event, "person_id": pid,
                                       "stamp": self.service.session_stamp(self.event, pid)}
        return pid

    def test_live_page_requires_login(self):
        self.assertEqual(self.client.get(f"/events/{self.event}/live").status_code, 303)

    def test_live_url_requires_login(self):
        self.assertEqual(self.client.get(f"/events/{self.event}/live/url").status_code, 401)

    def test_admin_page_has_room_form(self):
        self.admin_session()
        html = self.client.get(f"/admin/competitions/{self.event}").get_data(as_text=True)
        self.assertIn("赛事直播画面", html)
        self.assertIn('name="room"', html)
        # 「默认直播源」设置已关闭，只保留按场地绑定的多画面表单
        self.assertNotIn("默认直播源", html)
        self.assertNotIn("live-room", html)

    def test_live_url_returns_source_after_login(self):
        from unittest import mock
        self.person_session()
        self.service.set_live_room(self.event, "6", admin=True)
        fake = {"room": "6", "real_room": "7734200", "live": True, "title": "测试直播",
                "platform": "h5", "url": "https://cdn.bilivideo.com/live.m3u8", "live_status": 1}
        with mock.patch.object(self.service, "live_source", return_value=fake) as patched:
            response = self.client.get(f"/events/{self.event}/live/url")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["real_room"], "7734200")
        patched.assert_called_once_with(self.event, platform="h5")

    def test_live_page_renders_player_when_feed_configured(self):
        self.service.add_live_feed(self.event, "1号场地", "6", "主机位", admin=True)
        self.person_session()
        html = self.client.get(f"/events/{self.event}/live").get_data(as_text=True)
        self.assertIn("live-panel", html)
        self.assertIn("赛事直播", html)
        # 官方 iframe 播放器：内嵌规范化后的真实房间号、不依赖 hls.js（避免 B站 CDN 跨域拦截）
        self.assertIn('blackboard/live/live-activity-player.html?cid=7734200', html)
        self.assertIn('id="live-frame"', html)
        self.assertNotIn('hls.min.js', html)

    def test_live_page_without_feed_is_hidden(self):
        self.person_session()
        response = self.client.get(f"/events/{self.event}/live")
        self.assertEqual(response.status_code, 404)
        html = response.get_data(as_text=True)
        self.assertNotIn("live-panel", html)
        self.assertNotIn('id="live-frame"', html)
        self.assertNotIn("尚未配置直播源", html)

    def test_no_feed_hides_live_nav_and_endpoints(self):
        self.person_session()
        home = self.client.get(f"/events/{self.event}").get_data(as_text=True)
        self.assertNotIn('赛事直播</a>', home)
        self.assertEqual(self.client.get(f"/events/{self.event}/live").status_code, 404)
        self.assertEqual(self.client.get(f"/events/{self.event}/live/info").status_code, 404)

    def test_legacy_room_does_not_enable_live_feature(self):
        self.service.set_live_room(self.event, "6", admin=True)
        self.person_session()
        home = self.client.get(f"/events/{self.event}").get_data(as_text=True)
        self.assertNotIn('赛事直播</a>', home)  # 旧默认源不再让功能出现
        self.assertEqual(self.client.get(f"/events/{self.event}/live").status_code, 404)
        self.assertEqual(self.client.get(f"/events/{self.event}/live/info").status_code, 404)

    def test_feed_enables_live_nav_and_endpoints(self):
        self.service.add_live_feed(self.event, "1号场地", "6", "主机位", admin=True)
        self.person_session()
        home = self.client.get(f"/events/{self.event}").get_data(as_text=True)
        self.assertIn('赛事直播</a>', home)
        self.assertEqual(self.client.get(f"/events/{self.event}/live").status_code, 200)
        self.assertEqual(self.client.get(f"/events/{self.event}/live/info").status_code, 200)

    def test_save_live_room_route_is_closed(self):
        self.admin_session()
        self.client.get(f"/admin/competitions/{self.event}")
        with self.client.session_transaction() as state:
            csrf = state["event_admin_csrf"]
        response = self.client.post(f"/admin/competitions/{self.event}/live-room",
                                    data={"csrf": csrf, "room": "6"})
        self.assertEqual(response.status_code, 404)


class LiveCourtBindingTests(unittest.TestCase):
    """场地绑定直播画面：多画面配置、赛程跳转按钮、直播页赛事联动。"""
    def setUp(self):
        patch_room_conversion(self)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.service = EventService(Path(self.temp.name) / "court.db")
        self.event = self.service.import_config(json.dumps(configuration(count=4)), new_instance=True)["event_id"]
        self.ref = self.service.login(self.event, "裁判甲", "1234")
        self.stage = self.view()["stages"][0]["id"]
        self.service.command(self.event, "prepare_stage", {"stage_id": self.stage}, admin=True)
        self.service.command(self.event, "publish_stage", {"stage_id": self.stage}, admin=True)
        self.match = next(match for match in self.view()["stages"][0]["matches"]
                          if match["entry_a"] and match["entry_b"])
        self.project = self.match["projects"][0]
        from flask import Flask, session
        from event_runtime.web import create_blueprint
        app = Flask(__name__, template_folder=str(ROOT / "frontend/templates"),
                    static_folder=str(ROOT / "frontend/static"))
        app.secret_key = "court-test"
        app.testing = True
        app.register_blueprint(create_blueprint(
            self.service, lambda: {"username": "admin", "display_name": "管理员"} if session.get("test_admin") else None))
        self.client = app.test_client()

    def view(self):
        return self.service.view(self.event, admin=True)

    def person_session(self):
        pid = self.view()["people"][0]["id"]
        with self.client.session_transaction() as state:
            state["event_identity"] = {"event_id": self.event, "person_id": pid,
                                       "stamp": self.service.session_stamp(self.event, pid)}
        return pid

    def admin_session(self):
        with self.client.session_transaction() as state:
            state["test_admin"] = True

    def add_feed(self, court="1号场地", room="6", label="主机位"):
        return self.service.add_live_feed(self.event, court, room, label, admin=True)["feed"]

    def start_on(self, court):
        return self.service.command(self.event, "start_project",
                                    {"project_id": self.project["id"], "court": court},
                                    person_id=self.ref)["set_id"]

    def test_court_matching_accepts_variants_but_not_different_courts(self):
        self.assertTrue(live.courts_match("1", "1号场地"))
        self.assertTrue(live.courts_match("１号场地", "1号场"))
        self.assertTrue(live.courts_match("A场", " a 场"))
        self.assertFalse(live.courts_match("1号场地", "2号场地"))
        self.assertFalse(live.courts_match("A场", "B场"))
        self.assertFalse(live.courts_match("", "1号场地"))
        self.assertEqual(live.normalize_court(" １号场地 "), "1号场地")
        feeds = [{"court": "1号场地"}, {"court": "1号场地A"}]
        self.assertIs(live.find_feed(feeds, "1号场地A"), feeds[1])  # 精确优先于数字模糊
        with self.assertRaises(EventError):
            live.normalize_court("场" * 21)

    def test_add_update_delete_feeds_with_audit_and_duplicate_guard(self):
        first = self.add_feed()
        second = self.add_feed("2号场地", "12345", "副场地")
        self.assertEqual([(f["court"], f["room"], f["label"]) for f in self.service.live_feeds(self.event)],
                         [("1号场地", "7734200", "主机位"), ("2号场地", "7734200", "副场地")])
        with self.assertRaises(EventError):
            self.add_feed("１号场地", "6")
        with self.assertRaises(EventError):
            self.service.add_live_feed(self.event, "3号场地", "6", admin=False)
        updated = self.service.update_live_feed(self.event, second["id"], "3号场地", "6", "改到3号", admin=True)
        self.assertEqual(updated["feed"]["court"], "3号场地")
        self.assertEqual([f["court"] for f in self.service.live_feeds(self.event)], ["1号场地", "3号场地"])
        self.service.delete_live_feed(self.event, first["id"], admin=True)
        self.assertEqual([f["court"] for f in self.service.live_feeds(self.event)], ["3号场地"])
        actions = [row["action"] for row in self.service.audit_records(self.event)]
        for action in ("add_live_feed", "update_live_feed", "delete_live_feed"):
            self.assertIn(action, actions)

    def test_context_tracks_running_match_and_scores_on_bound_court(self):
        self.add_feed()
        sid = self.start_on("1")  # 裁判在裁判台输入「1」，与后台「1号场地」匹配
        for _ in range(3):
            self.service.command(self.event, "add_point", {"set_id": sid, "side": "a"}, person_id=self.ref)
        ctx = self.service.live_context(self.event, "1号场地", person_id=self.ref)
        self.assertEqual(ctx["selected"]["room"], "7734200")
        self.assertEqual(ctx["matchup"]["score_a"], 3)
        self.assertEqual(ctx["matchup"]["score_b"], 0)
        self.assertIn("3 : 0", ctx["matchup"]["score_line"])
        self.assertIn("1号场地", ctx["title"])
        self.assertIn("对", ctx["title"])
        game = next(game for game in self.view()["schedule_live"] if game["project"]["id"] == self.project["id"])
        self.assertEqual(game["live_feed"]["court"], "1号场地")

    def test_live_context_reports_confirmed_winner_on_bound_court(self):
        self.add_feed()
        sid = self.start_on("1")
        before = self.service.live_context(self.event, "1", person_id=self.ref)
        self.assertEqual(before["results"], [])
        for _ in range(11):
            self.service.command(self.event, "add_point", {"set_id": sid, "side": "b"}, person_id=self.ref)
        # 达到目标分还不算正式结束，要等裁判确认。
        self.assertEqual(self.service.live_context(self.event, "1", person_id=self.ref)["results"], [])
        self.service.command(self.event, "finish_set", {"set_id": sid}, person_id=self.ref)
        after = self.service.live_context(self.event, "1", person_id=self.ref)
        self.assertIsNone(after["matchup"])
        self.assertEqual(len(after["results"]), 1)
        result = after["results"][0]
        self.assertEqual(result["winner"], "b")
        self.assertEqual(result["winner_name"], before["matchup"]["label_b"])
        self.assertEqual(result["project_id"], self.project["id"])
        self.assertEqual(live.results_for(self.view(), "9"), [])
        self.person_session()
        html = self.client.get(f"/events/{self.event}/live?court=1").get_data(as_text=True)
        payload = re.search(r'<script type="application/json" id="live-completed-results">(.*?)</script>', html, re.S)
        self.assertEqual(json.loads(payload.group(1))[0]["winner_name"], result["winner_name"])

    def test_live_results_ignore_incomplete_projects_and_unknown_winners(self):
        project = {"id": "p", "court": "1", "state": "running", "score_display": {"winner": "a"}}
        view = {"stages": [{"schedule_matches": [{"id": "m", "projects": [project]}]}]}
        self.assertEqual(live.results_for(view, "1"), [])
        project["state"] = "finished"
        project["score_display"]["winner"] = None
        self.assertEqual(live.results_for(view, "1"), [])

    def test_schedule_shows_jump_button_only_for_bound_court(self):
        self.person_session()
        self.add_feed()
        self.start_on("1")
        html = self.client.get(f"/events/{self.event}/schedule").get_data(as_text=True)
        self.assertIn("观看1号现场直播", html)
        self.assertTrue(re.search(r'href="[^"]*/live\?court=', html))
        unmatched = self.service.live_context(self.event, "9号场地", person_id=self.ref)
        self.assertIsNone(unmatched["selected"])

    def test_schedule_hides_jump_button_without_any_feed(self):
        """没有绑定画面时，即使有比赛正在进行也不露出直播跳转按钮。"""
        self.person_session()
        self.start_on("1")
        html = self.client.get(f"/events/{self.event}/schedule").get_data(as_text=True)
        self.assertNotIn("live-jump", html)
        self.assertNotIn("观看1号现场直播", html)

    def test_live_page_renders_feed_switch_title_and_scores(self):
        self.person_session()
        self.add_feed()
        sid = self.start_on("1")
        self.service.command(self.event, "add_point", {"set_id": sid, "side": "a"}, person_id=self.ref)
        html = self.client.get(f"/events/{self.event}/live?court=1").get_data(as_text=True)
        self.assertIn("blackboard/live/live-activity-player.html?cid=7734200", html)
        self.assertIn("1号场地", html)
        self.assertIn("1 : 0", html)  # 当前小局比分，随计分更新
        self.assertIn('id="live-scoreboard"', html)
        info = self.client.get(f"/events/{self.event}/live/info?court=1")
        self.assertEqual(info.status_code, 200)
        self.assertEqual(info.get_json()["matchup"]["score_a"], 1)
        self.assertIn("1号场地", info.get_json()["title"])

    def test_live_page_without_match_or_feed_shows_placeholder(self):
        self.person_session()
        self.add_feed()
        html = self.client.get(f"/events/{self.event}/live").get_data(as_text=True)
        self.assertIn("暂无进行中的比赛", html)
        self.assertIn('id="live-scoreboard" hidden', html)
        unmatched = self.client.get(f"/events/{self.event}/live?court=9号场地").get_data(as_text=True)
        self.assertIn("9号场地尚未配置直播画面", unmatched)

    def test_admin_routes_add_update_delete_feed(self):
        self.admin_session()
        self.client.get(f"/admin/competitions/{self.event}")
        with self.client.session_transaction() as state:
            csrf = state["event_admin_csrf"]
        url = f"/admin/competitions/{self.event}/live-feeds"
        response = self.client.post(url, data={"csrf": csrf, "court": "1号场地", "room": "6", "label": "主机位"})
        self.assertEqual(response.status_code, 303)
        feed = self.service.live_feeds(self.event)[0]
        response = self.client.post(url, data={"csrf": csrf, "feed_id": feed["id"],
                                               "court": "2号场地", "room": "12345", "label": "改后"})
        self.assertEqual(response.status_code, 303)
        updated = self.service.live_feeds(self.event)[0]
        self.assertEqual((updated["court"], updated["room"]), ("2号场地", "7734200"))
        response = self.client.post(url, data={"csrf": csrf, "feed_id": feed["id"], "action": "delete"})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(self.service.live_feeds(self.event), [])

    def test_admin_feed_forms_return_json_for_ajax_submission(self):
        """后台局部同步以 AJAX 提交时返回明确 JSON，不再依赖 303 重定向链路。"""
        self.admin_session()
        self.client.get(f"/admin/competitions/{self.event}")
        with self.client.session_transaction() as state:
            csrf = state["event_admin_csrf"]
        url = f"/admin/competitions/{self.event}/live-feeds"
        headers = {"X-Requested-With": "XMLHttpRequest"}
        added = self.client.post(url, data={"csrf": csrf, "court": "1号场地", "room": "6", "label": "主机位"},
                                 headers=headers)
        self.assertEqual(added.status_code, 200)
        self.assertTrue(added.is_json)
        self.assertTrue(added.get_json()["ok"])
        self.assertIn("新增", added.get_json()["message"])
        feed = self.service.live_feeds(self.event)[0]
        updated = self.client.post(url, data={"csrf": csrf, "feed_id": feed["id"], "court": "2号场地",
                                              "room": "12345", "label": "改后"}, headers=headers)
        self.assertEqual(updated.status_code, 200)
        self.assertTrue(updated.get_json()["ok"])
        self.assertIn("更新", updated.get_json()["message"])
        self.assertEqual(self.service.live_feeds(self.event)[0]["court"], "2号场地")
        deleted = self.client.post(url, data={"csrf": csrf, "feed_id": feed["id"], "action": "delete"},
                                   headers=headers)
        self.assertEqual(deleted.status_code, 200)
        self.assertTrue(deleted.get_json()["ok"])
        self.assertEqual(self.service.live_feeds(self.event), [])

    def test_admin_feed_ajax_validation_error_is_readable(self):
        """异步提交校验失败时返回具体原因，而不是笼统的「操作未保存，请重试」。"""
        self.admin_session()
        self.client.get(f"/admin/competitions/{self.event}")
        with self.client.session_transaction() as state:
            csrf = state["event_admin_csrf"]
        url = f"/admin/competitions/{self.event}/live-feeds"
        self.add_feed("1号场地", "6")
        conflict = self.client.post(url, data={"csrf": csrf, "court": "1号场地", "room": "6"},
                                    headers={"X-Requested-With": "XMLHttpRequest"})
        self.assertEqual(conflict.status_code, 400)
        self.assertFalse(conflict.get_json()["ok"])
        self.assertIn("该场地已绑定", conflict.get_json()["error"])

    def test_admin_page_lists_every_feed_with_edit_and_delete_forms(self):
        self.admin_session()
        self.add_feed()
        self.add_feed("2号场地", "12345", "副场地")
        html = self.client.get(f"/admin/competitions/{self.event}").get_data(as_text=True)
        self.assertIn("赛事直播画面（按场地绑定）", html)
        self.assertIn('name="feed_id"', html)
        self.assertIn('value="delete"', html)
        self.assertIn("1号场地", html)
        self.assertIn("2号场地", html)
        self.assertEqual(html.count('action="/admin/competitions/' + self.event + '/live-feeds"'), 3)
        self.assertNotIn('name="label"', html)
        self.assertNotIn("画面备注", html)

    def test_admin_form_has_no_label_field_and_keeps_legacy_label(self):
        """后台表单不再有备注输入框；未提交 label 的修改不清空历史备注。"""
        self.admin_session()
        feed = self.add_feed("1号场地", "6", "旧备注")
        html = self.client.get(f"/admin/competitions/{self.event}").get_data(as_text=True)
        self.assertNotIn('name="label"', html)
        with self.client.session_transaction() as state:
            csrf = state["event_admin_csrf"]
        response = self.client.post(f"/admin/competitions/{self.event}/live-feeds",
                                    data={"csrf": csrf, "feed_id": feed["id"], "court": "2号场地", "room": "6"},
                                    headers={"X-Requested-With": "XMLHttpRequest"})
        self.assertEqual(response.status_code, 200)
        updated = self.service.live_feeds(self.event)[0]
        self.assertEqual((updated["court"], updated["label"]), ("2号场地", "旧备注"))

    def test_context_numbers_feeds_as_scenes(self):
        """切换器按后台配置顺序叫第一现场/第二现场，场地号仍保留用于赛事匹配。"""
        self.add_feed("1号场地")
        self.add_feed("2号场地", "12345", "副场地")
        ctx = self.service.live_context(self.event, "1号场地", person_id=self.ref)
        self.assertEqual([f["display"] for f in ctx["feeds"]], ["第一现场", "第二现场"])
        self.assertEqual([f["court"] for f in ctx["feeds"]], ["1号场地", "2号场地"])

    def test_live_page_uses_scene_chips_and_drops_picture_button(self):
        self.person_session()
        self.add_feed("1号场地")
        self.add_feed("2号场地", "12345", "副场地")
        html = self.client.get(f"/events/{self.event}/live?court=1").get_data(as_text=True)
        self.assertIn("第一现场", html)
        self.assertIn("第二现场", html)
        self.assertNotIn('>直播画面</a>', html)
        self.assertNotIn('aria-label="切换直播画面"', html)
        self.assertIn('title="场地 1号场地"', html)
        self.assertIn('data-live-feed-court="1号场地"', html)

    def test_scoreboard_omits_redundant_labels_and_keeps_score_line(self):
        """参赛方A/B、左右单独比分、第N小局都不再渲染；中间比分保留。"""
        self.person_session()
        self.add_feed()
        self.start_on("1")
        html = self.client.get(f"/events/{self.event}/live?court=1").get_data(as_text=True)
        for redundant in ("参赛方 A", "参赛方 B", "第1小局", 'data-live-score="a"',
                          'data-live-score="b"', 'data-live-score-meta'):
            self.assertNotIn(redundant, html)
        self.assertIn('data-live-score-line', html)
        self.assertIn('0 : 0', html)
        self.assertIn('id="live-scoreboard"', html)

    def test_individual_event_scoreboard_shows_names_only(self):
        """个人赛不列队员，成员节点隐藏。"""
        self.person_session()
        self.add_feed()
        self.start_on("1")
        html = self.client.get(f"/events/{self.event}/live?court=1").get_data(as_text=True)
        self.assertIn('data-live-members="a" hidden', html)
        self.assertIn('data-live-members="b" hidden', html)
        info = self.client.get(f"/events/{self.event}/live/info?court=1").get_json()["matchup"]
        self.assertFalse(info["is_team"])
        self.assertEqual(info["members_a"], [])
        self.assertEqual(info["members_b"], [])
        self.assertEqual(info["score_a"], 0)

    def test_team_event_scoreboard_shows_lineup_members(self):
        """团体赛在队名下方显示本局出场队员，且仍不显示冗余标签。"""
        from unittest import mock
        self.person_session()
        self.add_feed()
        ctx = {"feeds": [{"id": "f1", "court": "1号场地", "room": "7734200", "label": "",
                          "kind": "feed", "display": "第一现场"}],
               "selected": {"id": "f1", "court": "1号场地", "room": "7734200", "label": "",
                            "kind": "feed", "display": "第一现场"},
               "matchup": {"label_a": "飞鸿队", "label_b": "青松队",
                           "members_a": ["胡佳", "李雷"], "members_b": ["王五", "赵六"],
                           "is_team": True, "score_a": 25, "score_b": 12,
                           "score_line": "25 : 12", "meta": "第1小局 · 小局比分 1:0",
                           "kind": "无限制双打", "sequence": 1, "court": "1号场地",
                           "state": "进行中", "match_id": "m1", "project_id": "p1"},
               "title": "1号场地 · 飞鸿队 对 青松队",
               "requested_court": "1号场地", "revision": 1}
        with mock.patch.object(self.service, "live_context", return_value=ctx):
            html = self.client.get(f"/events/{self.event}/live?court=1").get_data(as_text=True)
        self.assertIn("胡佳 / 李雷", html)
        self.assertIn("王五 / 赵六", html)
        self.assertNotIn('data-live-members="a" hidden', html)
        self.assertNotIn("参赛方 A", html)
        self.assertNotIn("第1小局", html)
        self.assertIn("25 : 12", html)


if __name__ == "__main__":
    unittest.main()
