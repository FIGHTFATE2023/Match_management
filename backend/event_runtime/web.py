"""Flask适配层：会话、CSRF、文件上传和模板，不承载赛制算法。"""
import io
import json
import re
import secrets
import tempfile
from pathlib import Path

from flask import Blueprint, flash, jsonify, redirect, render_template, request, send_file, session, url_for

from . import admin_auth
from .config import MAX_CONFIG_BYTES
from .errors import EventError
from .store import identifier
from .auth_limits import LoginThrottle

LABELS = {"preparing": "准备中", "pending": "待开始", "prepared": "已编排待发布", "active": "比赛中",
          "running": "进行中", "ready": "可开赛", "waiting": "等待前序结果", "finished": "已完成",
          "awaiting_draw": "待同分抽签", "blocked": "需处理问题", "awaiting_confirmation": "待结束确认",
          "finalized": "已结束并冻结", "cancelled": "已取消", "not_required": "无需进行", "bye": "轮空",
          "void": "已作废", "reserved": "加赛预留", "settled": "已结算", "player": "选手",
          "captain": "队长", "referee": "裁判", "spectator": "观众", "admin": "组织者"}


def admin_csrf_token():
    return session.setdefault(admin_auth.ADMIN_CSRF_KEY, secrets.token_urlsafe(32))


def csrf_token():
    return session.setdefault("event_csrf", secrets.token_urlsafe(32))


# 各分组/编排方式的说明与组织者操作指引（与配置器「option_descriptions.py」保持一致）
GROUP_GUIDANCE = {
    "随机均匀分组": {
        "who": "系统自动完成",
        "what": "运行端按参赛规模随机、均匀分配到各小组并保存结果，刷新页面不会重新分组。",
        "how": "无需手动填写分组，直接点「生成并保存编排」，随后在下方「分组结果」查看各组成员。",
    },
    "组织者手动分组": {
        "who": "由组织者手动完成",
        "what": "由你指定每个小组的成员，各组人数须满足配置确定的规模。",
        "how": "在下方文本框按 JSON 填写分组，键为组名、值为该组成员姓名或队名数组，例如 {\"A\":[\"星火队\",\"远航队\"],\"B\":[\"凌云队\",\"破浪队\"]}，再点「生成并保存编排」。",
    },
    "种子蛇形分组（种子名单运行端录入）": {
        "who": "组织者提供种子顺序，系统按蛇形分配",
        "what": "种子按 A→B→…→末组→…→A 的蛇形顺序分配，非种子随机补齐。",
        "how": "在下方文本框每行填写一名/一队种子顺序（按实力从高到低），再点「生成并保存编排」。",
    },
    "全体同组": {
        "who": "系统自动完成",
        "what": "所有参赛方进入同一个循环组，不需要选择随机或手动分组。",
        "how": "无需手动填写，直接点「生成并保存编排」。",
    },
}

DRAW_GUIDANCE = {
    "随机抽签": {
        "who": "系统自动完成",
        "what": "运行端随机抽签并保存结果，同时满足已选回避要求，空签不产生比赛成绩。",
        "how": "无需手动填写签位，生成成功后直接发布。后续阶段在上一阶段出线名单确定后自动抽签并发布。",
    },
    "组织者手动安排": {
        "who": "由组织者手动完成",
        "what": "由你指定完整签位，发布前须检查人数、轮空和已选回避要求。",
        "how": "前阶段完成出线后，在下方逐场选择双方参赛方；空签选择「轮空」。核对首轮对阵后，点「生成并保存编排」。",
    },
    "两组交叉入签（A1对B2、B1对A2）": {
        "who": "系统自动完成",
        "what": "仅上阶段两组各出线 2 名时适用：A1 对 B2、B1 对 A2 形成两场半决赛。",
        "how": "上一阶段两组的出线名单确定后，系统自动交叉入签并发布。",
    },
    "按上阶段成绩排签（1对2、3对4）": {
        "who": "系统自动完成",
        "what": "按上阶段成绩排出种子顺序，相邻配对：第1对第2、第3对第4，强者更早相遇。排序依据：小组名次→积分→胜场→净胜局→净胜分，同分沿用上阶段抽签顺序。",
        "how": "上一阶段出线名单确定后，系统按成绩自动排签并发布；编排不满足回避约束时会提示处理。",
    },
    "按上阶段成绩排签（1对4、2对3）": {
        "who": "系统自动完成",
        "what": "按上阶段成绩排出种子顺序，交叉配对：第1对最后一名、第2对倒数第二名，强弱分开、决赛前不相遇。排序依据同上。",
        "how": "上一阶段出线名单确定后，系统按成绩自动排签并发布；编排不满足回避约束时会提示处理。",
    },
}


def my_team(view):
    """返回当前登录者所属队伍的信息（队名、队长、成员、是否队长），供选手视角展示。"""
    if not view.get("is_team_event", "团体" in (view.get("config") or {}).get("tournament_mode", "")):
        return None
    actor = view.get("actor") or {}
    entry_id = actor.get("entry_id")
    if not entry_id:
        return None
    for entry in view.get("entries", []):
        if entry.get("id") == entry_id:
            return {"name": entry.get("name", ""), "captain": entry.get("captain", ""),
                    "members": entry.get("members", []),
                    "is_captain": "captain" in actor.get("roles", []),
                    "is_player": "player" in actor.get("roles", [])}
    return None


def roster_summary(participants, participant_count=None, mode_hint=None):
    """从 participants 结构提取可展示的名单摘要，供管理者在赛事页查看。"""
    if not isinstance(participants, dict):
        return None
    mode = participants.get("mode") or ("team" if mode_hint and "团体" in str(mode_hint) else "solo")
    units = participants.get("units") or []
    rows = []
    for unit in units:
        if not isinstance(unit, dict):
            continue
        if mode == "team":
            members = unit.get("all_members") or unit.get("members") or []
            names = [m.get("name", "") for m in members if isinstance(m, dict) and m.get("name")]
            captain = unit.get("captain", "")
            rows.append({"name": unit.get("name", ""), "sub": ("队长：" + captain) if captain else "",
                         "members": names, "count": len(names)})
        else:
            rows.append({"name": unit.get("name", ""), "sub": unit.get("gender", ""),
                         "members": [], "count": 1})
    return {"mode": mode, "source": participants.get("source", ""), "rows": rows,
            "count": participants.get("count", participant_count or len(rows))}


def read_payload():
    if request.is_json:
        body = request.get_json()
        if not isinstance(body, dict):
            raise EventError("请求须为JSON对象。", 400)
        return body.get("payload", {}), body.get("request_id"), body.get("csrf")
    payload = {key: value for key, value in request.form.items() if key not in ("csrf", "request_id", "return_page")}
    for key in ("groups", "slots", "order"):
        if payload.get(key):
            try:
                payload[key] = json.loads(payload[key])
            except ValueError as exc:
                raise EventError(key + "格式须为JSON。", 400) from exc
        else:
            payload.pop(key, None)
    if "slot_entry" in request.form:
        payload.pop("slot_entry", None)
        choices = request.form.getlist("slot_entry")
        if any(not value for value in choices):
            raise EventError("请为每个签位选择参赛方或轮空。", 400)
        payload["slots"] = [None if value == "__bye__" else value for value in choices]
    if payload.get("seeds"):
        payload["seeds"] = [name.strip() for name in payload["seeds"].replace("，", "\n").replace(",", "\n").splitlines() if name.strip()]
    else:
        payload.pop("seeds", None)
    payload["acknowledge"] = payload.get("acknowledge") == "yes"
    assignments = {key[7:]: request.form.getlist(key) for key in request.form if key.startswith("lineup_")}
    if assignments:
        payload["assignments"] = assignments
    return payload, request.form.get("request_id"), request.form.get("csrf")


def create_blueprint(service, admin_lookup):
    bp = Blueprint("events", __name__, url_prefix="")
    from .license_support import create_source_download
    bp.add_url_rule("/community-source", "community_source", create_source_download(), methods=["GET"])

    @bp.app_context_processor
    def community_license_context():
        return {"community_license_enabled": True}
    login_throttle = LoginThrottle()

    def admin_mode():
        return request.path.startswith("/admin/") and bool(admin_lookup())

    def person_id(event_id):
        identity = session.get("event_identity", {})
        if identity.get("event_id") != event_id:
            return None
        stamp = service.session_stamp(event_id, identity.get("person_id"))
        if not stamp or identity.get("stamp") != stamp:
            session.pop("event_identity", None)
            return None
        return identity.get("person_id")

    def require_admin():
        if not admin_mode():
            raise EventError("请先登录后台管理。", 403)

    @bp.before_request
    def secure_commands():
        if request.path.startswith("/admin/") and request.endpoint not in ("events.admin_login", "events.admin_login_page") and not admin_lookup():
            return redirect(url_for("events.admin_login_page", next=request.path), code=303)
        if request.method == "POST":
            provided = request.headers.get("X-CSRF-Token")
            if not provided:
                provided = request.get_json(silent=True).get("csrf") if request.is_json and isinstance(request.get_json(silent=True), dict) else request.form.get("csrf")
            expected = session.get(admin_auth.ADMIN_CSRF_KEY if request.path.startswith("/admin/") else "event_csrf")
            if not expected or not provided or not secrets.compare_digest(str(provided), expected):
                raise EventError("页面校验已失效，请刷新后重试。", 403)

    @bp.errorhandler(EventError)
    def handle_error(exc):
        if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest" or "/api" in request.path:
            return jsonify(ok=False, error=str(exc), issues=getattr(exc, "issues", [])), exc.status
        if request.method == "GET":
            template = "admin/error.html" if admin_mode() else "events/error.html"
            return render_template(template, message=str(exc)), exc.status
        if (request.view_args or {}).get("action") in ("save_lineup", "publish_lineup", "unpublish_lineup", "publish_lineup_all"):
            response = render_lineup_failure(exc)
            if response is not None:
                return response
        flash(str(exc), "error")
        event_id = (request.view_args or {}).get("event_id")
        if request.path.startswith("/admin/"):
            return redirect(url_for("events.admin_event", event_id=event_id) if event_id else url_for("events.admin_competitions"), code=303)
        return redirect(url_for("events.board", event_id=event_id) if event_id else url_for("events.index"), code=303)

    def render_lineup_failure(exc):
        """普通表单也保留提交内容；仅回显当前身份有权编辑的阵容，不写入比赛数据。"""
        event_id = (request.view_args or {}).get("event_id")
        pid = person_id(event_id)
        if not admin_mode() and not pid:
            return None
        try:
            view = service.view(event_id, pid, admin_mode())
        except EventError:
            return None
        if request.form.get('stage_id') and (request.view_args or {}).get('action') == 'publish_lineup_all':
            stage = next((s for s in view['stages'] if s['id'] == request.form['stage_id']), None)
            bulk = stage.get('bulk_lineup') if stage else None
            if not bulk or not bulk['count'] or bulk['entry']['id'] != request.form.get('entry_id'):
                return None
            bulk['error'] = str(exc) + '\n本次填写已保留，请调整后重新发布。'
            for project in bulk['projects']:
                key = 'lineup_' + str(project['sequence'])
                if key in request.form:
                    project['lineup_a'] = request.form.getlist(key)
            return render_template('events/board.html', event=view, page='home'), exc.status
        match = next((m for s in view["stages"] for m in s["matches"] if m["id"] == request.form.get("match_id")), None)
        if not match:
            return None
        match["lineup_error"] = str(exc)
        retained = False
        for side in match["lineup_sides"]:
            if side["editable"] and side["entry"]["id"] == request.form.get("entry_id"):
                match["draft_entry_id"] = side["entry"]["id"]
                for project in match["projects"]:
                    key = "lineup_" + str(project["sequence"])
                    if key in request.form and project["state"] in ("pending", "reserved"):
                        project["lineup_" + side["side"]] = request.form.getlist(key)
                        retained = True
        if retained:
            match["lineup_error"] += "\n本次填写已保留，请调整后重新保存。"
        page = request.form.get("return_page", "home")
        if page not in ("home", "schedule", "referee"):
            page = "home"
        template = "admin/event.html" if admin_mode() else "events/board.html"
        return render_template(template, event=view, page=page, config_text=json.dumps(view["config"], ensure_ascii=False, indent=2)), exc.status

    @bp.context_processor
    def template_tools():
        from event_core.options import ITEMS, BASIC_SCORING_ITEMS
        names = {item["code"]: item["name"] for item in ITEMS + BASIC_SCORING_ITEMS}
        names.update(team_result_basis="团体胜负依据", guess_unit="竞猜对象单位", ranking_tie_fallback="同分最终处理")
        return {"event_csrf": admin_csrf_token() if request.path.startswith("/admin/") else csrf_token(), "admin_csrf": admin_csrf_token(), "admin_user": admin_lookup(), "asset_v": "runtime-champion-12", "runtime_admin": admin_mode(), "has_admin_session": bool(admin_lookup()),
                "runtime_labels": LABELS, "new_request_id": identifier, "rule_names": names,
                "group_guidance": GROUP_GUIDANCE, "draw_guidance": DRAW_GUIDANCE,
                "roster_summary": roster_summary, "my_team": my_team}

    @bp.get("/events/")
    def index():
        return render_template("events/index.html", events=service.list_events())

    @bp.get("/events/admin-login")
    def legacy_admin_login():
        return redirect(url_for("events.admin_login_page"), code=302)

    @bp.get("/admin/login")
    def admin_login_page():
        if admin_lookup():
            return redirect(url_for("events.admin_dashboard"), code=303)
        return render_template("admin/login.html")

    @bp.post("/admin/login")
    def admin_login():
        name = request.form.get("username", "").strip()
        key = ("admin", request.remote_addr, name)
        remaining = login_throttle.remaining(key)
        if remaining:
            return render_template("admin/login.html", error="尝试过多，请%d秒后再试。" % remaining), 429
        admin = admin_auth.verify_login(service.store, name, request.form.get("password", ""))
        if not admin:
            login_throttle.fail(key)
            return render_template("admin/login.html", error="管理员账号或验证码错误。"), 403
        login_throttle.clear(key)
        admin_auth.login_session(admin)
        flash("已登录后台管理。", "ok")
        target = request.form.get("next", "")
        # Only accept known local admin pages; never redirect to an external URL.
        if not target.startswith("/admin/") or target.startswith("//") or "\\" in target or "?" in target:
            target = url_for("events.admin_dashboard")
        return redirect(target, code=303)

    @bp.post("/admin/logout")
    def admin_logout():
        admin_auth.logout_session()
        flash("已退出后台管理，返回前台赛事页面。", "ok")
        # 退出后直接回到前台：赛事详情页返回对应赛事前台，其余后台页返回赛事列表。
        # 只接受库内真实存在的赛事 id，再由 url_for 生成地址，避免开放重定向。
        event_id = request.form.get("event_id", "")
        if event_id and any(item["id"] == event_id for item in service.list_events()):
            return redirect(url_for("events.board", event_id=event_id), code=303)
        return redirect(url_for("events.index"), code=303)

    @bp.route("/admin/change-password", methods=["GET", "POST"])
    def admin_change_password():
        require_admin()
        if request.method == "POST":
            admin = admin_lookup()
            key = ("admin-password", request.remote_addr, str(admin["id"]))
            remaining = login_throttle.remaining(key)
            if remaining:
                return render_template("admin/change_password.html", error="尝试过多，请%d秒后再试。" % remaining), 429
            try:
                admin_auth.change_password(service.store, admin["id"], request.form.get("current_password", ""),
                                           request.form.get("new_password", ""), request.form.get("confirm_password", ""))
            except EventError as exc:
                if exc.status == 403:
                    login_throttle.fail(key)
                return render_template("admin/change_password.html", error=str(exc)), exc.status
            login_throttle.clear(key)
            admin_auth.logout_session()
            flash("验证码已修改，请使用新验证码重新登录后台。", "ok")
            return redirect(url_for("events.admin_login_page"), code=303)
        return render_template("admin/change_password.html")

    @bp.post("/admin/competitions/import")
    def import_config():
        require_admin()
        uploaded = request.files.get("config")
        if not uploaded:
            raise EventError("请选择校验导出的v4正式配置。", 400)
        result = service.import_config(uploaded.read(MAX_CONFIG_BYTES + 1), request.form.get("new_instance") == "yes")
        flash("已创建独立赛事实例。" if result["created"] else "相同配置已存在，已恢复原有比赛进度。", "ok")
        return redirect(url_for("events.admin_event", event_id=result["event_id"]), code=303)

    @bp.get("/admin/competitions/<event_id>", endpoint="admin_event")
    @bp.get("/events/<event_id>")
    @bp.get("/events/<event_id>/<page>")
    def board(event_id, page="home"):
        if page not in ("home", "schedule", "guess", "standings", "referee", "live"):
            raise EventError("页面不存在。", 404)
        pid = person_id(event_id)
        if not admin_mode() and not pid:
            service.revision(event_id)  # Validate the event before redirecting.
            return redirect(url_for("events.login", event_id=event_id), code=303)
        view = service.view(event_id, pid, admin_mode())
        if admin_mode():
            return render_template("admin/event.html", event=view, page="home", config_text=json.dumps(view["config"], ensure_ascii=False, indent=2))
        if page == "referee" and "referee" not in view["actor"].get("roles", []):
            raise EventError("请登录本赛事裁判身份后进入裁判台。", 403)
        if page == "guess" and not view["actor"].get("can_guess", True):
            raise EventError("裁判不参与比赛竞猜。", 403)
        if page == "live" and not view["live_feeds"]:
            raise EventError("本赛事未开启赛事直播。", 404)
        live_context = None
        if page == "live":
            live_context = service.live_context(event_id, request.args.get("court", ""),
                                                person_id=pid, admin=admin_mode(), view=view)
        return render_template("events/board.html", event=view, page=page, live_context=live_context,
                               config_text=json.dumps(view["config"], ensure_ascii=False, indent=2))

    @bp.get("/events/<event_id>/live/info")
    def live_info(event_id):
        """直播页标题与比分的轻量数据接口；只返回当前场地的赛事信息，不含视频数据。"""
        pid = person_id(event_id)
        if not pid and not admin_mode():
            raise EventError("请先登录本赛事身份。", 401)
        if not service.live_feeds(event_id):
            raise EventError("本赛事未开启赛事直播。", 404)
        return jsonify(service.live_context(event_id, request.args.get("court", ""),
                                            person_id=pid, admin=admin_mode()))

    @bp.get("/events/<event_id>/live/url")
    def live_url(event_id):
        """返回 B站直播播放地址（仅地址，不含视频数据）；须登录本赛事身份。

        仅供诊断旧版「默认直播源」数据；前台直播只认按场地绑定的画面，不依赖本接口。
        """
        pid = person_id(event_id)
        if not pid and not admin_mode():
            raise EventError("请先登录本赛事身份。", 401)
        platform = request.args.get("platform", "h5")
        return jsonify(service.live_source(event_id, platform=platform))

    @bp.post("/admin/competitions/<event_id>/live-feeds")
    def save_live_feed(event_id):
        """组织者新增/修改/删除按场地绑定的直播画面。

        后台页由局部同步脚本以 AJAX 提交：返回明确的 JSON 结果，避免依赖
        「303 重定向 → HTML 页面」这条链路（任一环节非 2xx 都会退化成
        「操作未保存，请重试」且看不到真实的校验错误）。普通表单提交仍走重定向。
        """
        require_admin()
        feed_id = request.form.get("feed_id", "").strip()
        if request.form.get("action") == "delete":
            if not feed_id:
                raise EventError("请选择要删除的直播画面。", 400)
            service.delete_live_feed(event_id, feed_id, admin=True)
            message = "直播画面已删除。"
        elif feed_id:
            # 后台表单已移除「画面备注」：未提交该字段时保留库里的旧值，不误清空历史数据。
            label = request.form.get("label")
            if label is None:
                label = next((f["label"] for f in service.live_feeds(event_id) if f["id"] == feed_id), "")
            service.update_live_feed(event_id, feed_id, request.form.get("court", ""),
                                     request.form.get("room", ""), label, admin=True)
            message = "直播画面已更新，场地与直播源即时生效。"
        else:
            service.add_live_feed(event_id, request.form.get("court", ""),
                                  request.form.get("room", ""), request.form.get("label", ""), admin=True)
            message = "已新增直播画面。"
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify(ok=True, message=message, revision=service.revision(event_id)["revision"])
        flash(message, "ok")
        return redirect(url_for("events.admin_event", event_id=event_id), code=303)

    @bp.get('/admin/competitions/<event_id>/export')
    def export_records(event_id):
        require_admin()
        name, content = service.export_records(event_id, admin=True)
        filename = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', name).strip(' .')[:100] or '赛事'
        response = send_file(io.BytesIO(content), mimetype='application/zip', as_attachment=True,
                             download_name=filename + '_比赛记录.zip', max_age=0)
        response.headers['Cache-Control'] = 'private, no-store'
        return response

    @bp.get('/admin/competitions/<event_id>/export/html')
    def export_html(event_id):
        require_admin()
        name, content = service.export_records(event_id, admin=True, file_format='html')
        filename = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', name).strip(' .')[:100] or '赛事'
        response = send_file(io.BytesIO(content), mimetype='text/html', as_attachment=True,
                             download_name=filename + '_比赛记录.html', max_age=0)
        response.headers['Cache-Control'] = 'private, no-store'
        return response

    @bp.route('/admin/competitions/<event_id>/delete', methods=['GET', 'POST'])
    def delete_event(event_id):
        require_admin()
        if request.method == 'POST':
            service.delete_event(event_id, request.form, admin=True, actor=str(admin_lookup()['id']))
            identity = session.get('event_identity', {})
            if identity.get('event_id') == event_id:
                session.pop('event_identity', None)
            flash('赛事及关联账号、比赛记录已从系统移除。', 'ok')
            return redirect(url_for('events.admin_competitions'), code=303)
        view = service.view(event_id, admin=True)
        return render_template('admin/delete_event.html', event=view)

    @bp.get("/events/<event_id>/api")
    def api(event_id):
        pid = person_id(event_id)
        if not pid:
            raise EventError("请先登录本赛事身份。", 401)
        return jsonify(service.view(event_id, pid))

    @bp.get("/events/<event_id>/revision")
    def revision(event_id):
        return jsonify(service.revision(event_id))

    @bp.get("/events/<event_id>/celebration")
    def champion_celebration(event_id):
        return jsonify(service.celebration(event_id, person_id(event_id)))

    @bp.post("/events/<event_id>/celebration/dismiss")
    def dismiss_champion_celebration(event_id):
        data = request.get_json(silent=True) if request.is_json else request.form
        if not isinstance(data, dict) and not hasattr(data, "get"):
            raise EventError("关闭记录参数无效。", 400)
        key = data.get("result")
        if not isinstance(key, str) or len(key) != 64:
            raise EventError("冠军结果标识无效。", 400)
        return jsonify(service.dismiss_celebration(event_id, person_id(event_id), key))

    def render_login_page(event_id, error=None, status=200, name_value=""):
        event = next((item for item in service.list_events() if item["id"] == event_id), None)
        if not event:
            raise EventError("赛事不存在。", 404)
        return render_template("events/login.html", event_id=event_id, event=event,
                               error=error, name_value=name_value), status

    @bp.route("/events/<event_id>/login", methods=["GET", "POST"])
    def login(event_id):
        if request.method == "GET":
            if person_id(event_id):
                return redirect(url_for("events.board", event_id=event_id), code=303)
            return render_login_page(event_id)
        name = request.form.get("name", "").strip()
        key = (request.remote_addr, event_id, name)
        remaining = login_throttle.remaining(key)
        if remaining:
            return render_login_page(event_id, "尝试次数过多，请 %d 秒后再试。" % remaining, 429, name_value=name)
        try:
            pid = service.login(event_id, name, request.form.get("pin", ""))
        except EventError as exc:
            if exc.status in (400, 403):
                login_throttle.fail(key)
            return render_login_page(event_id, str(exc), exc.status, name_value=name)
        login_throttle.clear(key)
        session["event_identity"] = {"event_id": event_id, "person_id": pid, "stamp": service.session_stamp(event_id, pid)}
        return redirect(url_for("events.board", event_id=event_id), code=303)

    @bp.post("/events/<event_id>/logout")
    def logout(event_id):
        session.pop("event_identity", None)
        return redirect(url_for("events.login", event_id=event_id), code=303)

    @bp.post("/admin/competitions/<event_id>/activate")
    def activate(event_id):
        require_admin()
        service.activate(event_id)
        return redirect(url_for("events.admin_event", event_id=event_id), code=303)

    @bp.post("/events/<event_id>/pin")
    def pin(event_id):
        pid = person_id(event_id)
        service.change_pin(event_id, pid, request.form.get("old_pin", ""), request.form.get("new_pin", ""))
        session["event_identity"]["stamp"] = service.session_stamp(event_id, pid)
        flash("验证码已修改。", "ok")
        return redirect(url_for("events.board", event_id=event_id), code=303)

    @bp.post("/admin/competitions/<event_id>/roster")
    def roster(event_id):
        require_admin()
        uploaded = request.files.get("roster")
        text = request.form.get("roster_json", "").strip()
        if uploaded and uploaded.filename:
            content = uploaded.read(MAX_CONFIG_BYTES + 1)
            if len(content) > MAX_CONFIG_BYTES:
                raise EventError("名单不能超过2MB。", 400)
            suffix = Path(uploaded.filename).suffix.lower()
            if suffix == ".json":
                try:
                    data = json.loads(content.decode("utf-8-sig"))
                except (UnicodeError, ValueError) as exc:
                    raise EventError("名单JSON不可识别。", 400) from exc
            elif suffix in (".xlsx", ".xlsm", ".csv"):
                from event_core.roster_import import parse_roster_auto, to_participants_json
                with tempfile.TemporaryDirectory() as directory:
                    path = Path(directory) / ("roster" + suffix)
                    path.write_bytes(content)
                    try:
                        result = parse_roster_auto(path)
                    except Exception as exc:
                        raise EventError("名单不可识别：" + str(exc), 400) from exc
                    if not result.ok:
                        raise EventError("名单不可识别：" + "；".join(result.errors), 400)
                    data = to_participants_json(result)
            else:
                raise EventError("名单支持xlsx、xlsm、csv或participants结构JSON。", 400)
        else:
            try:
                data = json.loads(text)
            except ValueError as exc:
                raise EventError("请选择名单文件或填写名单JSON。", 400) from exc
        service.command(event_id, "attach_roster", {"roster": data}, admin=True, request_id=request.form.get("request_id"))
        return redirect(url_for("events.admin_event", event_id=event_id), code=303)

    @bp.post("/admin/competitions/<event_id>/commands/<action>", endpoint="admin_command")
    @bp.post("/events/<event_id>/commands/<action>")
    def command(event_id, action):
        payload, request_id, _ = read_payload()
        if not request_id:
            raise EventError("操作缺少请求编号，请刷新页面后重试。", 400)
        if not isinstance(payload, dict):
            raise EventError("命令参数须为对象。", 400)
        if action in ("add_point", "undo_point", "mark_switched", "finish_set", "cancel_set", "start_break", "end_break") and payload.get("set_version") is None:
            raise EventError("计分操作缺少比分版本，请刷新页面后重试。", 400)
        if action == "prepare_stage":
            view = service.view(event_id, person_id(event_id), admin_mode())
            lookup = {entry["name"]: entry["id"] for entry in view["entries"]}
            lookup.update({entry["id"]: entry["id"] for entry in view["entries"]})
            def entry(value):
                if value in ("", None):
                    return None
                if not isinstance(value, str) or value not in lookup:
                    raise EventError("编排名单包含未知参赛方。", 400)
                return lookup[value]
            if "groups" in payload:
                if not isinstance(payload["groups"], dict) or any(not isinstance(values, list) for values in payload["groups"].values()):
                    raise EventError("手动分组须为组名到姓名数组的对象。", 400)
                payload["groups"] = {name: [entry(value) for value in values] for name, values in payload["groups"].items()}
            for key in ("slots", "seeds"):
                if key in payload:
                    if not isinstance(payload[key], list):
                        raise EventError(key + "须为名单数组。", 400)
                    payload[key] = [entry(value) for value in payload[key]]
        result = service.command(event_id, action, payload, person_id(event_id), admin_mode(), request_id)
        if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify(result)
        flash('已统一本阶段%d场并发布，保留%d场已有发布或比赛记录。' % (result['published_count'], result['skipped_count'])
              if action == 'publish_lineup_all' else "操作已保存。", "ok")
        anchor = "set-" + result["set_id"] if result.get("set_id") else "match-" + str(result.get("match_id", payload.get("match_id", "")))
        if payload.get("stage_id") and not result.get("set_id") and not result.get("match_id") and not payload.get("match_id"):
            anchor = "stage-" + payload["stage_id"]
        if action == 'publish_lineup_all' and payload.get('stage_id') and not admin_mode():
            anchor = 'lineup-stage-' + payload['stage_id']
        if admin_mode():
            return redirect(url_for("events.admin_event", event_id=event_id) + "#" + anchor, code=303)
        page = request.form.get("return_page", "home")
        if page not in ("home", "schedule", "guess", "standings", "referee"):
            page = "home"
        return redirect(url_for("events.board", event_id=event_id, page=page) + "#" + anchor, code=303)

    @bp.get("/admin/competitions/<event_id>/audit")
    def audit_page(event_id):
        require_admin()
        return render_template("admin/audit.html", event=service.view(event_id, admin=True), records=service.audit_records(event_id))

    @bp.get("/admin/competitions/<event_id>/audit.json")
    def audit_download(event_id):
        require_admin()
        response = jsonify(event_id=event_id, records=service.audit_records(event_id))
        response.headers["Content-Disposition"] = 'attachment; filename="event-audit.json"'
        return response

    from .admin_pages import install_admin_pages
    install_admin_pages(bp, service, require_admin)
    return bp


def register_runtime(app, database_path, admin_lookup=None):
    from .service import EventService
    service = EventService(database_path)
    admin_auth.ensure_admin_table(service.store)
    if admin_lookup is None:
        admin_lookup = lambda: admin_auth.current_admin(service.store)
    app.extensions["event_runtime"] = service
    app.register_blueprint(create_blueprint(service, admin_lookup))
    return service
