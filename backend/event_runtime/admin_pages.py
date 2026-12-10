"""后台页面：沿用追分版的概览、筛选列表和独立管理会话。

账号管理在本模块内直接维护 er_people（登录身份）以及与之关联的
er_entries.members_json / er_events.config_json / roster_json，
保证「账号列表」「队伍名单」「管理者看到的导入名单」三处一致。
"""
import copy
import math
import re

from flask import flash, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from .errors import EventError
from .store import rows, one, decode, encode, audit, identifier
from .replacements import ReplacementHistory, reconcile_event
from . import registration

NAME_RE = re.compile(r"^[\u4e00-\u9fffA-Za-z0-9_·\-]{1,120}$")
ACCOUNT_ROLES = ('captain', 'player', 'referee', 'spectator')
PLAY_ROLES = ('captain', 'player')


def install_admin_pages(bp, service, require_admin):
    def paginate(items):
        try:
            page = max(1, int(request.args.get('page', 1)))
        except ValueError:
            page = 1
        pages = max(1, math.ceil(len(items) / 10))
        page = min(page, pages)
        return dict(rows=items[(page-1)*10:page*10], total=len(items), page=page, pages=pages)

    def people(spectators=False):
        with service.store.connection() as conn:
            records = rows(conn, '''SELECT p.id,p.event_id,p.entry_id,p.name,p.roles_json,e.name AS event_name,
                t.name AS team FROM er_people p JOIN er_events e ON e.id=p.event_id
                LEFT JOIN er_entries t ON t.id=p.entry_id ORDER BY e.created_at DESC,p.name''')
        for record in records:
            record['roles'] = decode(record.pop('roles_json'))
        return [p for p in records if 'spectator' in p['roles']] if spectators else records

    def load_event(event_id):
        with service.store.connection() as conn:
            event = one(conn, "SELECT * FROM er_events WHERE id=?", (event_id,))
        if not event:
            raise EventError("赛事不存在。", 404)
        if event['state'] in ('finalized', 'cancelled'):
            raise EventError("赛事已结束或取消，账号不可变更。", 400)
        event['config'] = decode(event['config_json'])
        event['roster'] = decode(event['roster_json'])
        return event

    def return_page(default='accounts'):
        value = request.form.get('return_to') or request.args.get('return_to') or default
        return value if value in ('accounts', 'spectators') else default

    # ------------------------------------------------------------------
    # 账号变更：同步人员表、队伍名单、配置快照，并递增赛事版本供前台刷新
    # ------------------------------------------------------------------
    def apply_change(conn, event, before, after, pin=None, action='account_new'):
        event_id = event['id']
        old_name = before['name'] if before else None
        new_name = after['name'] if after else None
        old_roles = before['roles'] if before else []
        new_roles = after['roles'] if after else []
        old_entry_id = before['entry_id'] if before else None
        new_entry_id = after['entry_id'] if after else None
        name_changed = bool(before and after and new_name != old_name)
        completed_sets = ReplacementHistory(conn, event_id).capture(conn, event_id, old_entry_id, old_name) if name_changed else {}
        entry_changed = bool(before and after and old_entry_id != new_entry_id)
        entries = rows(conn, "SELECT * FROM er_entries WHERE event_id=? ORDER BY rowid", (event_id,))
        by_id = {entry['id']: entry for entry in entries}
        old_member = None
        if old_entry_id in by_id and old_name:
            old_member = next((member for member in decode(by_id[old_entry_id]['members_json'], [])
                               if isinstance(member, dict) and member.get('name') == old_name), None)
        old_entry_name = by_id[old_entry_id]['name'] if old_entry_id in by_id else None
        new_entry_name = by_id[new_entry_id]['name'] if new_entry_id in by_id else None

        # 1) 队伍成员与队长（前台选手「我的队伍」、阵容校验均以此为准）
        for entry in entries:
            members = decode(entry['members_json'], [])
            changed = False
            if (old_name and entry['id'] == old_entry_id and any(role in old_roles for role in PLAY_ROLES)
                    and (name_changed or entry_changed or after is None)):
                kept = [m for m in members if not (isinstance(m, dict) and m.get('name') == old_name)]
                if len(kept) != len(members):
                    members, changed = kept, True
            if (new_name and entry['id'] == new_entry_id and any(role in new_roles for role in PLAY_ROLES)
                    and (name_changed or entry_changed or before is None)):
                if not any(isinstance(m, dict) and m.get('name') == new_name for m in members):
                    added = dict(old_member) if (old_member and name_changed) else {'name': new_name, 'gender': after.get('gender', '')}
                    added['name'] = new_name
                    members = members + [added]
                    changed = True
            if (entry['id'] == old_entry_id and entry['captain'] == old_name
                    and (after is None or entry_changed or 'captain' not in new_roles)):
                entry['captain'] = ''
                changed = True
            if (new_name and entry['id'] == new_entry_id and 'captain' in new_roles
                    and entry['captain'] != new_name):
                entry['captain'] = new_name
                changed = True
            if changed:
                conn.execute("UPDATE er_entries SET members_json=?,captain=? WHERE id=?",
                             (encode(members), entry['captain'], entry['id']))

        # 2) 名单快照与配置快照（管理者名单、赛事配置原文保持一致）
        roster = copy.deepcopy(event['roster']) if event['roster'] is not None else None
        config = copy.deepcopy(event['config'])
        if roster is not None and isinstance(roster.get('units'), list):
            is_team = roster.get('mode') == 'team'
            if not is_team and before and after and new_name != old_name and any(role in old_roles for role in PLAY_ROLES):
                for unit in roster['units']:
                    if isinstance(unit, dict) and unit.get('name') == old_name:
                        unit['name'] = new_name
            for unit in roster['units']:
                if not isinstance(unit, dict) or not is_team:
                    continue
                units_members = unit.get('all_members')
                if not isinstance(units_members, list):
                    continue
                if (old_name and unit.get('name') == old_entry_name
                        and any(role in old_roles for role in PLAY_ROLES)
                        and (name_changed or entry_changed or after is None)):
                    unit['all_members'] = [m for m in units_members
                                           if not (isinstance(m, dict) and m.get('name') == old_name)]
                if (new_name and unit.get('name') == new_entry_name
                        and any(role in new_roles for role in PLAY_ROLES)
                        and (name_changed or entry_changed or before is None)):
                    if not any(isinstance(m, dict) and m.get('name') == new_name for m in unit['all_members']):
                        added = dict(old_member) if (old_member and name_changed) else {'name': new_name, 'gender': after.get('gender', '')}
                        added['name'] = new_name
                        unit['all_members'] = unit['all_members'] + [added]
                if (unit.get('name') == old_entry_name and unit.get('captain') == old_name
                        and (after is None or entry_changed or 'captain' not in new_roles)):
                    unit['captain'] = ''
                if (unit.get('name') == new_entry_name and 'captain' in new_roles):
                    unit['captain'] = new_name
            config['participants'] = roster
        referees = list(config.get('referees') or [])
        if old_name and 'referee' in old_roles and old_name in referees:
            referees.remove(old_name)
        if new_name and 'referee' in new_roles and new_name not in referees:
            referees.append(new_name)
        if config.get('referee_source') == '单独设置裁判':
            config['referees'] = referees
        else:
            config.pop('referees', None)
        # config_hash 保留导入时的指纹：再次导入原配置仍视为同一赛事、恢复原有进度。
        conn.execute("UPDATE er_events SET roster_json=?,config_json=?,revision=revision+1 WHERE id=?",
                     (encode(roster) if roster is not None else None, encode(config), event_id))

        # 3) 人员表本身（替换保留 id，历史竞猜与确认记录不丢失）
        if before is None:
            person_id = identifier()
            password_hash = generate_password_hash(str(pin or '1234'), method='pbkdf2:sha256:120000')
            conn.execute("INSERT INTO er_people VALUES(?,?,?,?,?,?)",
                         (person_id, event_id, new_name, encode(new_roles), new_entry_id, password_hash))
        elif after is None:
            person_id = before['id']
            conn.execute("DELETE FROM er_guesses WHERE event_id=? AND person_id=?", (event_id, person_id))
            conn.execute("DELETE FROM er_confirmations WHERE event_id=? AND person_id=?", (event_id, person_id))
            conn.execute("DELETE FROM er_people WHERE id=?", (person_id,))
        else:
            person_id = before['id']
            password_hash = (generate_password_hash(str(pin), method='pbkdf2:sha256:120000')
                             if pin else before['pin_hash'])
            conn.execute("UPDATE er_people SET name=?,roles_json=?,entry_id=?,pin_hash=? WHERE id=?",
                         (new_name, encode(new_roles), new_entry_id, password_hash, person_id))
        audit(conn, event_id, 'admin', action,
              {'person_id': person_id, 'from': old_name, 'to': new_name, 'roles': new_roles or old_roles,
               'from_roles': old_roles, 'from_entry_id': old_entry_id, 'to_entry_id': new_entry_id,
               'completed_sets': completed_sets})
        if name_changed:
            reconcile_event(conn, event_id)

    def read_form(conn, event, exclude_id=None, replacing=False, solo_person=False):
        name = request.form.get('name', '').strip()
        roles = [role for role in request.form.getlist('roles') if role in ACCOUNT_ROLES]
        entry_id = request.form.get('entry_id', '').strip() or None
        pin = request.form.get('pin', '').strip()
        gender = request.form.get('gender', '').strip()
        errors = []
        if gender not in ('', '男', '女'):
            errors.append('性别须为男、女或未填写。')
        if not name or len(name) > 120 or not NAME_RE.match(name):
            errors.append('姓名须为 1-120 个中文字、字母、数字、下划线、连字符或间隔号。')
        if not roles:
            errors.append('请至少选择一种身份。')
        if 'spectator' in roles and len(roles) > 1:
            errors.append('观众身份不能与队员、队长或裁判同时选择。')
        if 'captain' in roles and 'player' not in roles:
            roles.append('player')
        if pin and (not pin.isdigit() or len(pin) != 4):
            errors.append('验证码须为 4 位数字；留空表示保持原验证码。')
        if not replacing and not pin:
            pin = '1234'
        duplicate = one(conn, "SELECT id FROM er_people WHERE event_id=? AND name=?", (event['id'], name))
        if duplicate and duplicate['id'] != exclude_id:
            errors.append('本赛事已有同名账号，请换一个姓名。')
        entry = None
        if entry_id:
            entry = one(conn, "SELECT id,name FROM er_entries WHERE id=? AND event_id=?", (entry_id, event['id']))
            if not entry:
                errors.append('所属队伍不属于本赛事。')
        playing = any(role in roles for role in PLAY_ROLES)
        solo = '团体' not in event['config']['tournament_mode']
        if playing and not entry_id and not solo:
            errors.append('队员或队长必须选择所属队伍。')
        if not replacing and solo:
            if 'captain' in roles or entry_id:
                errors.append('个人赛新增账号不设置队长或所属队伍；参赛选手请选择加入分组。')
        if not replacing and playing and event['config'].get('referee_source') == '由参赛选手作为裁判' and 'referee' not in roles:
            roles.append('referee')
        if replacing and solo_person and (not playing or entry_id):
            errors.append('个人赛参赛账号只能改名或换验证码，不能改为观众或指定队伍。')
        return {'name': name, 'roles': roles, 'entry_id': entry_id, 'pin': pin, 'gender': gender}, errors

    def account_form(mode, data, error=None, status=200):
        with service.store.connection() as conn:
            events = rows(conn, "SELECT id,name FROM er_events ORDER BY created_at DESC,rowid DESC")
            registration_by_event = {}
            for event in rows(conn, 'SELECT id,state,config_json,roster_json FROM er_events'):
                event['config'], event['roster'] = decode(event['config_json']), decode(event['roster_json'])
                registration_by_event[event['id']] = registration.options(conn, event)
            all_entries = rows(conn, "SELECT id,event_id,name FROM er_entries ORDER BY event_id,name")
            entries = rows(conn, "SELECT id,name,captain FROM er_entries WHERE event_id=? ORDER BY name", (data.get('event_id'),)) if data.get('event_id') else []
        grouped = {}
        for entry in all_entries:
            grouped.setdefault(entry['event_id'], []).append({'id': entry['id'], 'name': entry['name']})
        return render_template('admin/account_form.html', mode=mode, data=data, error=error,
                               events=events, entries=entries, entries_by_event=grouped,
                               registration_by_event=registration_by_event,
                               role_choices=ACCOUNT_ROLES, return_to=return_page()), status

    @bp.get('/admin')
    def admin_root():
        return redirect(url_for('events.admin_dashboard'), code=302)

    @bp.get('/admin/')
    def admin_dashboard():
        require_admin()
        events = service.list_events()
        accounts = people()
        return render_template('admin/dashboard.html', events=events[:5], comp_total=len(events),
                               comp_running=sum(e['state'] == 'running' for e in events),
                               acc_total=len(accounts), spectator_total=sum('spectator' in p['roles'] for p in accounts))

    @bp.get('/admin/competitions')
    def admin_competitions():
        require_admin()
        events = service.list_events()
        q, status = request.args.get('q', '').strip(), request.args.get('status', '')
        filtered = [e for e in events if q.casefold() in e['name'].casefold() and (not status or e['state'] == status)]
        return render_template('admin/competitions.html', q=q, status=status,
                               status_choices=['preparing','running','awaiting_confirmation','finalized','cancelled'], **paginate(filtered))

    @bp.get('/admin/competitions/new')
    def admin_competition_new():
        require_admin()
        return render_template('admin/competition_form.html')

    @bp.get('/admin/accounts')
    @bp.get('/admin/spectators', endpoint='admin_spectators')
    def admin_accounts():
        require_admin()
        spectators = request.endpoint == 'events.admin_spectators'
        q = request.args.get('q', '').strip()
        event_id = request.args.get('event_id', '')
        entry_id = request.args.get('entry_id', '')
        role = request.args.get('role', '')
        accounts = [p for p in people(spectators) if not event_id or p['event_id'] == event_id]
        teams = {p['entry_id']: {'id': p['entry_id'], 'name': p['team'], 'event_name': p['event_name']}
                 for p in accounts if p['entry_id']}
        filtered = [p for p in accounts if
                    (not entry_id or (not p['entry_id'] if entry_id == 'unassigned' else p['entry_id'] == entry_id)) and
                    (not role or role in p['roles']) and
                    (not q or q.casefold() in (p['name']+' '+p['event_name']+' '+(p['team'] or '')).casefold())]
        target = 'spectators' if spectators else 'accounts'
        return render_template('admin/accounts.html', spectators=spectators, q=q, event_id=event_id,
                               entry_id=entry_id, role=role, target=target,
                               team_choices=sorted(teams.values(), key=lambda team: (team['event_name'], team['name'])),
                               role_choices=ACCOUNT_ROLES,
                               pagination_filters={'q': q, 'event_id': event_id, 'entry_id': entry_id, 'role': role},
                               events=service.list_events(), **paginate(filtered))

    @bp.route('/admin/accounts/new', methods=['GET', 'POST'])
    def admin_account_new():
        require_admin()
        target = return_page()
        data = {'event_id': request.args.get('event_id', ''), 'name': '', 'roles': ['spectator'] if target == 'spectators' else ['player'],
                'entry_id': '', 'pin': '1234', 'gender': '', 'group': ''}
        if request.method == 'POST':
            data.update(name=request.form.get('name', ''), event_id=request.form.get('event_id', ''),
                        entry_id=request.form.get('entry_id', ''), pin=request.form.get('pin', ''),
                        gender=request.form.get('gender', ''), group=request.form.get('group', ''))
            data['roles'] = [role for role in request.form.getlist('roles') if role in ACCOUNT_ROLES]
            if not data['event_id']:
                return account_form('new', data, '请选择赛事。', 400)
            try:
                event = load_event(data['event_id'])
            except EventError as exc:
                return account_form('new', data, str(exc), exc.status)
            with service.store.connection(write=True) as conn:
                # 在写事务内重新读取，避免填表期间成绩推进后使用过期阶段或名单。
                event = one(conn, 'SELECT * FROM er_events WHERE id=?', (data['event_id'],))
                if not event or event['state'] in ('finalized', 'cancelled'):
                    raise EventError('赛事已结束或取消，账号不可变更。', 400)
                event['config'], event['roster'] = decode(event['config_json']), decode(event['roster_json'])
                form, errors = read_form(conn, event)
                data.update(form)
                if errors:
                    return account_form('new', data, ' '.join(errors), 400)
                added_matches = None
                if 'player' in form['roles'] and '团体' not in event['config']['tournament_mode']:
                    try:
                        form['entry_id'], added_matches = registration.add_solo(conn, event, form, data['group'])
                    except EventError as exc:
                        # 错误可能发生在写入新参赛方之后；整笔新增必须回滚。
                        conn.rollback()
                        return account_form('new', data, str(exc), exc.status)
                apply_change(conn, event, None, {**form, 'entry_id': form['entry_id']}, form['pin'], 'account_new')
            flash(('选手「%s」已添加，已补充%d场对局；原有比赛记录保留。' % (form['name'], added_matches)) if added_matches is not None
                  else '账号「%s」已添加；相关队伍名单已同步。' % form['name'], 'ok')
            return redirect(url_for('events.admin_spectators' if target == 'spectators' else 'events.admin_accounts'), code=303)
        return account_form('new', data)

    @bp.route('/admin/accounts/<person_id>/replace', methods=['GET', 'POST'])
    def admin_account_replace(person_id):
        require_admin()
        with service.store.connection() as conn:
            record = one(conn, "SELECT * FROM er_people WHERE id=?", (person_id,))
        if not record:
            raise EventError('账号不存在。', 404)
        event = load_event(record['event_id'])
        roles = decode(record['roles_json'], [])
        solo_person = bool(record['entry_id'] is None and any(role in roles for role in PLAY_ROLES))
        data = {'id': person_id, 'event_id': record['event_id'], 'event_name': event['name'],
                'name': record['name'], 'roles': roles, 'entry_id': record['entry_id'] or '', 'pin': ''}
        endpoint = 'events.admin_spectators' if return_page() == 'spectators' else 'events.admin_accounts'
        if request.method == 'POST':
            data.update(name=request.form.get('name', ''), entry_id=request.form.get('entry_id', ''),
                        pin=request.form.get('pin', ''))
            data['roles'] = [role for role in request.form.getlist('roles') if role in ACCOUNT_ROLES]
            with service.store.connection(write=True) as conn:
                form, errors = read_form(conn, event, exclude_id=person_id, replacing=True,
                                         solo_person=solo_person)
                data.update(form)
                if errors:
                    return account_form('replace', data, ' '.join(errors), 400)
                before = {**record, 'roles': roles}
                apply_change(conn, event, before, form, form['pin'] or None, 'account_replace')
            flash('账号「%s」已替换为「%s」；历史竞猜与比赛记录保留。' % (record['name'], form['name']), 'ok')
            return redirect(url_for(endpoint), code=303)
        return account_form('replace', data)

    @bp.post('/admin/accounts/<person_id>/delete')
    def admin_account_delete(person_id):
        require_admin()
        with service.store.connection() as conn:
            record = one(conn, "SELECT * FROM er_people WHERE id=?", (person_id,))
        if not record:
            raise EventError('账号不存在。', 404)
        event = load_event(record['event_id'])
        roles = decode(record['roles_json'], [])
        if record['entry_id'] is None and any(role in roles for role in PLAY_ROLES):
            raise EventError('个人赛参赛账号不能删除，请在账号管理中使用「替换」更换姓名。', 400)
        if record['entry_id'] and any(role in roles for role in PLAY_ROLES):
            with service.store.connection() as conn:
                entry = one(conn, "SELECT members_json FROM er_entries WHERE id=?", (record['entry_id'],))
                members = decode(entry['members_json'], []) if entry else []
            if len([m for m in members if isinstance(m, dict) and m.get('name') != record['name']]) < 1:
                raise EventError('该队伍仅剩这一名成员，删除后队伍将无人可参赛；请先添加替补，或使用「替换」更换姓名。', 400)
        with service.store.connection(write=True) as conn:
            apply_change(conn, event, {**record, 'roles': roles}, None, action='account_delete')
        flash('账号「%s」已删除；相关队伍名单已同步，历史比赛记录不变。' % record['name'], 'ok')
        return redirect(url_for('events.admin_spectators' if return_page('accounts') == 'spectators' else 'events.admin_accounts'), code=303)

    @bp.post('/admin/accounts/<person_id>/reset-pin')
    def admin_reset_pin(person_id):
        require_admin()
        with service.store.connection(write=True) as conn:
            person = one(conn, 'SELECT id,event_id,name FROM er_people WHERE id=?', (person_id,))
            if not person:
                raise EventError('账号不存在。', 404)
            conn.execute('UPDATE er_people SET pin_hash=? WHERE id=?',
                         (generate_password_hash('1234', method='pbkdf2:sha256:120000'),person_id))
            conn.execute('UPDATE er_events SET revision=revision+1 WHERE id=?', (person['event_id'],))
            audit(conn, person['event_id'], 'admin', 'reset_pin', {'person_id':person_id})
        flash('已重置「%s」的验证码为1234，原登录会话已失效。' % person['name'], 'ok')
        return redirect(url_for('events.admin_spectators' if return_page() == 'spectators' else 'events.admin_accounts',
                                event_id=person['event_id']), code=303)
