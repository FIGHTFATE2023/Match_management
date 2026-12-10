"""统一应用接口：事务、幂等、审计、权限主体与结果推进集中管理。"""
import hashlib

from werkzeug.security import generate_password_hash

from . import access, lifecycle, match_ops, progress, guessing, closing, exceptions, celebration, records, live
from .config import canonical
from .context import event_context, set_context
from .errors import EventError
from .store import Store, one, rows, decode, encode, audit, identifier
from .views import event_view

COMMANDS = {
    "attach_roster": lifecycle.attach_roster, "prepare_stage": lifecycle.prepare_stage,
    "publish_stage": lifecycle.publish_stage, "resolve_ties": progress.resolve_ties,
    "advance_stages": lifecycle.advance_stages,
    "claim": match_ops.claim, "transfer": match_ops.transfer, "save_lineup": match_ops.lineup,
    "publish_lineup": match_ops.publish_lineup, "publish_lineup_all": match_ops.publish_lineup_all,
    "unpublish_lineup": match_ops.unpublish_lineup, "start_project": match_ops.start_project,
    "add_point": match_ops.add_point, "undo_point": match_ops.undo_point,
    "start_break": match_ops.start_break, "end_break": match_ops.end_break,
    "mark_switched": match_ops.mark_switched, "finish_set": match_ops.finish_set, "cancel_set": match_ops.cancel_set,
    "save_guess": guessing.save_guess, "cancel_guess": guessing.cancel_guess, "confirm_end": closing.confirm_end,
    "walkover": exceptions.walkover, "withdraw": exceptions.withdraw,
    "rollback_stage": exceptions.rollback_stage, "cancel_event": exceptions.cancel_event,
}

NO_PROGRESS_COMMANDS = {"confirm_end", "cancel_event", "rollback_stage", "save_guess", "claim", "transfer",
                        "save_lineup", "publish_lineup", "publish_lineup_all", "unpublish_lineup", "cancel_guess", "start_project", "add_point", "undo_point", "mark_switched", "cancel_set", "start_break", "end_break"}


def register_command(name, handler):
    if name in COMMANDS:
        raise ValueError("运行命令重复注册：" + name)
    COMMANDS[name] = handler


class EventService:
    def __init__(self, path, initialize=True):
        self.store = Store(path)
        if initialize:
            self.store.initialize()

    def import_config(self, content, new_instance=False):
        with self.store.connection(write=True) as conn:
            return lifecycle.import_event(conn, content, new_instance)

    def list_events(self):
        with self.store.connection() as conn:
            return rows(conn, "SELECT id,name,state,revision,active,created_at FROM er_events ORDER BY created_at DESC,rowid DESC")

    def active_id(self):
        with self.store.connection() as conn:
            row = one(conn, "SELECT id FROM er_events WHERE active=1 ORDER BY rowid DESC LIMIT 1")
            return row["id"] if row else None

    def export_records(self, event_id, admin=False, file_format='zip', title=None, photos_dir=None):
        if not admin:
            raise EventError('请先登录后台管理。', 403)
        if file_format not in ('zip', 'html'):
            raise EventError('不支持的导出格式。', 400)
        with self.store.connection() as conn:
            conn.execute('BEGIN')
            event = event_context(conn, event_id)
            records.require_ended(event)
            data = records.snapshot(conn, event_id)
            view = event_view(conn, event, access.resolve_actor(conn, event_id, None, True))
        if file_format == 'html':
            from .offline import render_html
            return event['name'], render_html(data, view, title, photos_dir).encode('utf-8')
        return event['name'], records.export_bundle(data, view)

    def delete_event(self, event_id, payload, admin=False, actor='admin'):
        if not admin:
            raise EventError('请先登录后台管理。', 403)
        with self.store.connection(write=True) as conn:
            records.delete(conn, event_context(conn, event_id), payload, actor)
        return {'ok': True}

    def audit_records(self, event_id):
        with self.store.connection() as conn:
            event_context(conn, event_id)
            records = rows(conn, "SELECT * FROM er_audit WHERE event_id=? ORDER BY id DESC", (event_id,))
            for record in records:
                record["payload"] = decode(record.pop("payload_json"))
            return records

    def activate(self, event_id):
        with self.store.connection(write=True) as conn:
            event_context(conn, event_id)
            conn.execute("UPDATE er_events SET active=0")
            conn.execute("UPDATE er_events SET active=1 WHERE id=?", (event_id,))

    def set_live_room(self, event_id, room, admin=False, fetcher=None):
        """组织者设置本赛事的 B站直播房间号；空串表示关闭直播。

        保存时把短号规范化成真实号（官方 iframe 的 cid 只认真实号）；
        若此刻 B站不可达则降级保留原号，不影响保存。fetcher 可注入以便测试不触网。
        写操作带审计并推进 revision，符合其他后台写命令的约束。
        """
        if not admin:
            raise EventError('请先登录后台管理。', 403)
        room = live.parse_room(room) if str(room or '').strip() else ''
        resolved = False
        if room:
            try:
                room = live.to_real_room(room, fetcher=fetcher)
                resolved = True
            except Exception:
                pass  # 网络不通时保留用户填写的号，不阻塞保存
        with self.store.connection(write=True) as conn:
            event_context(conn, event_id)
            conn.execute("UPDATE er_events SET live_room=?, revision=revision+1 WHERE id=?", (room, event_id))
            audit(conn, event_id, 'admin', 'set_live_room', {'room': room, 'resolved': resolved})
        return {'ok': True, 'resolved': resolved, **self._revision_local(event_id)}

    def live_room(self, event_id):
        """读取本赛事配置的直播房间号（观众/组织者均可读，用于页面显示）。"""
        with self.store.connection() as conn:
            event = event_context(conn, event_id)
            return {'room': event.get('live_room') or ''}

    def live_feeds(self, event_id):
        """读取按场地绑定的全部直播画面（观众可读，用于页面显示）。"""
        with self.store.connection() as conn:
            event_context(conn, event_id)
            return rows(conn, "SELECT id,court,room,label FROM er_live_feeds WHERE event_id=? ORDER BY rowid", (event_id,))

    @staticmethod
    def _live_feed_input(court, room, label, fetcher=None, shortlink_fetcher=None):
        """校验并规范化一路画面；短号尽力转真实号，B站不可达时降级保留原号。"""
        court = live.normalize_court(court)
        room = live.parse_room(room, fetcher=shortlink_fetcher)
        if not room:
            raise EventError("请填写B站直播间号或分享链接。", 400)
        label = live.normalize_label(label)
        resolved = False
        try:
            room = live.to_real_room(room, fetcher=fetcher)
            resolved = True
        except Exception:
            pass  # 网络不通不阻塞后台保存
        return {'court': court, 'room': room, 'label': label}, resolved

    def add_live_feed(self, event_id, court, room, label='', admin=False,
                      fetcher=None, shortlink_fetcher=None):
        """新增一路「场地号 → B站直播画面」绑定。"""
        if not admin:
            raise EventError('请先登录后台管理。', 403)
        feed, resolved = self._live_feed_input(court, room, label, fetcher, shortlink_fetcher)
        with self.store.connection(write=True) as conn:
            event_context(conn, event_id)
            existing = rows(conn, "SELECT court FROM er_live_feeds WHERE event_id=?", (event_id,))
            if len(existing) >= live.MAX_FEEDS:
                raise EventError("每场赛事最多配置%d路直播画面。" % live.MAX_FEEDS, 400)
            if any(live.court_key(item["court"]) == live.court_key(feed["court"]) for item in existing):
                raise EventError("该场地已绑定直播画面，请直接修改。", 400)
            feed_id = identifier()
            conn.execute("INSERT INTO er_live_feeds(id,event_id,court,room,label) VALUES(?,?,?,?,?)",
                         (feed_id, event_id, feed["court"], feed["room"], feed["label"]))
            conn.execute("UPDATE er_events SET revision=revision+1 WHERE id=?", (event_id,))
            audit(conn, event_id, 'admin', 'add_live_feed', {'feed_id': feed_id, **feed, 'resolved': resolved})
        return {'ok': True, 'feed': {**feed, 'id': feed_id}, 'resolved': resolved, **self._revision_local(event_id)}

    def update_live_feed(self, event_id, feed_id, court, room, label='', admin=False,
                         fetcher=None, shortlink_fetcher=None):
        """修改已配置画面的场地号、直播源或备注；场地可用于纠正裁判录入口径。"""
        if not admin:
            raise EventError('请先登录后台管理。', 403)
        feed, resolved = self._live_feed_input(court, room, label, fetcher, shortlink_fetcher)
        with self.store.connection(write=True) as conn:
            event_context(conn, event_id)
            current = one(conn, "SELECT id FROM er_live_feeds WHERE id=? AND event_id=?", (feed_id, event_id))
            if not current:
                raise EventError("直播画面不存在或已被删除。", 404)
            for item in rows(conn, "SELECT court FROM er_live_feeds WHERE event_id=? AND id<>?", (event_id, feed_id)):
                if live.court_key(item["court"]) == live.court_key(feed["court"]):
                    raise EventError("该场地已绑定其他直播画面。", 400)
            conn.execute("UPDATE er_live_feeds SET court=?,room=?,label=? WHERE id=?",
                         (feed["court"], feed["room"], feed["label"], feed_id))
            conn.execute("UPDATE er_events SET revision=revision+1 WHERE id=?", (event_id,))
            audit(conn, event_id, 'admin', 'update_live_feed', {'feed_id': feed_id, **feed, 'resolved': resolved})
        return {'ok': True, 'feed': {**feed, 'id': feed_id}, 'resolved': resolved, **self._revision_local(event_id)}

    def delete_live_feed(self, event_id, feed_id, admin=False):
        if not admin:
            raise EventError('请先登录后台管理。', 403)
        with self.store.connection(write=True) as conn:
            event_context(conn, event_id)
            current = one(conn, "SELECT id FROM er_live_feeds WHERE id=? AND event_id=?", (feed_id, event_id))
            if not current:
                raise EventError("直播画面不存在或已被删除。", 404)
            conn.execute("DELETE FROM er_live_feeds WHERE id=?", (feed_id,))
            conn.execute("UPDATE er_events SET revision=revision+1 WHERE id=?", (event_id,))
            audit(conn, event_id, 'admin', 'delete_live_feed', {'feed_id': feed_id})
        return {'ok': True, **self._revision_local(event_id)}

    def live_context(self, event_id, court='', person_id=None, admin=False, view=None):
        """直播页上下文：画面列表、当前画面、随赛事同步的对阵与比分。"""
        return live.context(view if view is not None else self.view(event_id, person_id, admin), court)

    def live_source(self, event_id, platform='h5', qn=10000, fetcher=None):
        """按本赛事配置的房间号取播放地址。只返回地址，不返回视频数据。"""
        with self.store.connection() as conn:
            event = event_context(conn, event_id)
            room = event.get('live_room') or ''
        if not room:
            raise EventError('本赛事尚未配置直播源。', 404)
        return live.resolve_source(room, platform=platform, qn=qn, fetcher=fetcher)

    def _revision_local(self, event_id):
        with self.store.connection() as conn:
            return self._revision(conn, event_id)

    def login(self, event_id, name, pin):
        with self.store.connection(write=True) as conn:
            event = event_context(conn, event_id)
            if not event["roster_json"]:
                raise EventError("请组织者先导入实际名单。")
            return access.login(conn, event_id, name, pin)

    def change_pin(self, event_id, person_id, old_pin, new_pin):
        if len(str(new_pin)) != 4 or not str(new_pin).isdigit():
            raise EventError("新验证码须为4位数字。", 400)
        with self.store.connection(write=True) as conn:
            actor = access.resolve_actor(conn, event_id, person_id)
            verified = access.login(conn, event_id, actor["name"], old_pin, False)
            conn.execute("UPDATE er_people SET pin_hash=? WHERE id=?", (generate_password_hash(str(new_pin), method="pbkdf2:sha256:120000"), verified))
            audit(conn, event_id, person_id, "change_pin", {})

    def session_stamp(self, event_id, person_id):
        """验证码修改后让该账号的旧会话失效，不在浏览器存储验证码哈希。"""
        with self.store.connection() as conn:
            person = one(conn, "SELECT pin_hash FROM er_people WHERE event_id=? AND id=?", (event_id, person_id))
            return hashlib.sha256(person["pin_hash"].encode()).hexdigest() if person else None

    def view(self, event_id, person_id=None, admin=False):
        with self.store.connection() as conn:
            # 比分、承接分与逐分记录来自同一只读快照，避免记分中混用两个版本。
            conn.execute("BEGIN")
            event = event_context(conn, event_id)
            actor = access.resolve_actor(conn, event_id, person_id, admin) if person_id or admin else None
            return event_view(conn, event, actor)

    def revision(self, event_id):
        with self.store.connection() as conn:
            event = event_context(conn, event_id)
            return {"revision": event["revision"], "state": event["state"]}

    def celebration(self, event_id, person_id):
        with self.store.connection() as conn:
            conn.execute("BEGIN")
            event = event_context(conn, event_id)
            actor = access.resolve_actor(conn, event_id, person_id)
            return celebration.state(conn, event, actor)

    def dismiss_celebration(self, event_id, person_id, result_key):
        with self.store.connection(write=True) as conn:
            event = event_context(conn, event_id)
            actor = access.resolve_actor(conn, event_id, person_id)
            return celebration.dismiss(conn, event, actor, result_key)

    def command(self, event_id, action, payload=None, person_id=None, admin=False, request_id=None):
        if action not in COMMANDS:
            raise EventError("未知运行命令。", 404)
        payload = {} if payload is None else payload
        if not isinstance(payload, dict):
            raise EventError("命令参数须为对象。", 400)
        for key in ("stage_id", "match_id", "project_id", "set_id", "entry_id", "person_id", "winner", "pick"):
            if key in payload and (not isinstance(payload[key], str) or not 1 <= len(payload[key]) <= 120):
                raise EventError("对象编号无效：" + key, 400)
        if request_id is not None and (not isinstance(request_id, str) or not 1 <= len(request_id) <= 120):
            raise EventError("请求编号无效。", 400)
        with self.store.connection(write=True) as conn:
            event = event_context(conn, event_id)
            actor = access.resolve_actor(conn, event_id, person_id, admin)
            fingerprint = hashlib.sha256(canonical({"actor": actor["id"], "action": action, "payload": payload}).encode("utf-8")).hexdigest()
            previous = one(conn, "SELECT * FROM er_commands WHERE event_id=? AND request_id=?", (event_id, request_id)) if request_id else None
            if previous:
                if previous["fingerprint"] != fingerprint:
                    raise EventError("相同请求编号不能用于不同操作。", 400)
                return decode(previous["response_json"])
            if event["state"] in ("finalized", "cancelled") and action != "rollback_stage":
                raise EventError("赛事已冻结；组织者须经明确回退归档后才能更正。")
            if payload.get("expected_revision") is not None and str(payload["expected_revision"]) != str(event["revision"]):
                raise EventError("赛事数据已变化，请刷新后重试。")
            response = COMMANDS[action](conn, event, actor, payload) or {}
            if action not in NO_PROGRESS_COMMANDS:
                progress.advance_event(conn, event_id)
            conn.execute("UPDATE er_events SET revision=revision+1 WHERE id=?", (event_id,))
            audit(conn, event_id, actor["id"], action, payload)
            response = {"ok": True, **response, **self._revision(conn, event_id)}
            if action in ("add_point", "undo_point", "mark_switched", "start_break", "end_break"):
                score_set, project, match, _, rules = set_context(conn, event_id, payload["set_id"])
                from .scoring import can_finish, switch_due, serve_hint
                points = rows(conn, "SELECT side FROM er_points WHERE set_id=? AND voided=0 ORDER BY sequence", (payload["set_id"],))
                response["score_set"] = {**score_set, "can_finish": can_finish(score_set["score_a"], score_set["score_b"], rules, project["sequence"]), "switch_due": switch_due(score_set, project, rules), "serve": serve_hint(score_set, points)}
            if request_id:
                conn.execute("INSERT INTO er_commands VALUES(?,?,?,?)", (event_id, request_id, fingerprint, encode(response)))
            return response

    @staticmethod
    def _revision(conn, event_id):
        return one(conn, "SELECT revision,state FROM er_events WHERE id=?", (event_id,))
