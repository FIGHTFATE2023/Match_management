"""独立后台登录、赛事管理流程及前后台会话隔离。"""
import io
import json
import tempfile
import unittest
from pathlib import Path
from flask import Flask
from test_event_runtime import ROOT, configuration
from event_runtime import EventService, admin_auth
from event_runtime.web import create_blueprint


class AdminNavigationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.service = EventService(Path(self.temp.name) / 'admin.db')
        admin_auth.ensure_admin_table(self.service.store)
        self.config = configuration(count=2, team=True)
        self.eid = self.service.import_config(self.config, True)['event_id']
        self.app = Flask(__name__, template_folder=str(ROOT / 'frontend/templates'), static_folder=str(ROOT / 'frontend/static'))
        self.app.secret_key = 'admin-navigation-test'
        self.app.testing = True
        self.app.register_blueprint(create_blueprint(self.service, lambda: admin_auth.current_admin(self.service.store)))
        self.client = self.app.test_client()
        self.front = '/events/' + self.eid
        self.manage = '/admin/competitions/' + self.eid

    def token(self, admin=False):
        with self.client.session_transaction() as state:
            return state['event_admin_csrf' if admin else 'event_csrf']

    def login_admin(self):
        self.client.get('/admin/login')
        response = self.client.post('/admin/login', data={'csrf': self.token(True), 'username': 'admin', 'password': 'admin123'})
        self.assertEqual(response.location, '/admin/')

    def login_person(self, name='队1甲', pin='1234'):
        self.client.get(self.front + '/login')
        response = self.client.post(self.front + '/login', data={'csrf': self.token(), 'name': name, 'pin': pin})
        self.assertEqual(response.status_code, 303)

    def login_elsewhere(self, name, pin):
        client = self.app.test_client()
        client.get(self.front + '/login')
        with client.session_transaction() as state:
            csrf = state['event_csrf']
        response = client.post(self.front + '/login', data={'csrf': csrf, 'name': name, 'pin': pin})
        self.assertEqual(response.status_code, 303)
        return client

    def test_public_entry_requires_event_identity_and_keeps_management_in_admin(self):
        html = self.client.get('/events/').get_data(as_text=True)
        self.assertIn(self.front + '/login', html)
        self.assertNotIn('导入并创建赛事', html)
        self.assertNotIn('组织者登录', html)
        self.assertEqual(self.client.get(self.front).location, self.front + '/login')
        self.assertEqual(self.client.get(self.front + '/api').status_code, 401)
        self.assertEqual(self.client.get('/events/missing/login').status_code, 404)
        self.assertEqual(self.client.get('/events/admin-login').location, '/admin/login')
        response = self.client.get(self.manage)
        self.assertIn('/admin/login?next=', response.location)
        self.assertIn('后台管理', self.client.get('/admin/login').get_data(as_text=True))

    def test_admin_import_prepare_publish_and_frontend_separation(self):
        self.login_admin()
        for path in ('/admin/', '/admin/competitions', '/admin/competitions/new', '/admin/accounts', '/admin/spectators', self.manage, self.manage + '/audit'):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        response = self.client.post('/admin/competitions/import', data={'csrf': self.token(True), 'config': (io.BytesIO(json.dumps(self.config).encode()), 'event.json')}, content_type='multipart/form-data')
        self.assertEqual(response.location, self.manage)
        stage = self.service.view(self.eid, admin=True)['stages'][0]['id']
        for action in ('prepare_stage', 'publish_stage'):
            response = self.client.post(self.manage + '/commands/' + action, json={'csrf': self.token(True), 'request_id': action, 'payload': {'stage_id': stage}})
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(self.front).location, self.front + '/login')
        self.login_person()
        html = self.client.get(self.front).get_data(as_text=True)
        self.assertIn('队1 · 队长', html)
        self.assertNotIn('操作与回退归档', html)
        api = self.client.get(self.front + '/api').json
        self.assertFalse(api['actor'].get('admin'))
        self.assertNotIn('participants', api['config'])
        denied = self.client.post(self.front + '/commands/cancel_event', json={'csrf': self.token(), 'request_id': 'no-front-admin', 'payload': {'reason': 'not allowed'}})
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(self.client.get(self.manage).status_code, 200)
        self.client.post('/admin/logout', data={'csrf': self.token(True)})
        self.assertEqual(self.client.get(self.front).status_code, 200)
        self.assertEqual(self.client.get(self.manage).status_code, 303)

    def test_admin_csrf_login_error_and_account_reset(self):
        self.client.get('/events/')
        csrf = self.token()
        self.client.get('/admin/login')
        self.assertNotEqual(csrf, self.token(True))
        response = self.client.post('/admin/login', json={'csrf': csrf}, headers={'X-Requested-With': 'XMLHttpRequest'})
        self.assertEqual(response.status_code, 403)
        response = self.client.post('/admin/login', data={'csrf': self.token(True), 'username': 'admin', 'password': 'wrong'})
        self.assertEqual(response.status_code, 403)
        self.assertIn('管理员账号或验证码错误', response.get_data(as_text=True))
        self.login_person()
        self.login_admin()
        person = next(p for p in self.service.view(self.eid, admin=True)['people'] if p['name'] == '队1甲')
        response = self.client.post('/admin/accounts/' + person['id'] + '/reset-pin', data={'csrf': self.token(True)})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(self.client.get(self.front).location, self.front + '/login')
        self.assertEqual(self.client.get(self.manage).status_code, 200)
        self.assertIn('reset_pin', self.client.get(self.manage + '/audit').get_data(as_text=True))
        self.assertIn('队1甲', self.client.get('/admin/accounts?q=队1甲').get_data(as_text=True))
        self.assertNotIn('队1甲', self.client.get('/admin/accounts?q=不存在').get_data(as_text=True))

    def test_account_team_role_filters_and_pagination(self):
        from html.parser import HTMLParser
        from urllib.parse import parse_qs, urlsplit
        class Table(HTMLParser):
            def __init__(self):
                super().__init__(); self.body = False; self.cell = None; self.names = []; self.links = []
            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == 'tbody': self.body = True
                if tag == 'tr': self.first = True
                if tag == 'td' and self.body:
                    self.cell = '' if self.first else None
                    self.first = False
                if tag == 'a': self.links.append(attrs.get('href', ''))
            def handle_data(self, data):
                if self.cell is not None: self.cell += data
            def handle_endtag(self, tag):
                if tag == 'tbody': self.body = False
                if tag == 'td' and self.cell is not None:
                    self.names.append(self.cell.strip()); self.cell = None
        self.login_admin()
        entries = self.service.view(self.eid, admin=True)['entries']
        team = entries[0]
        response = self.client.get('/admin/accounts', query_string={'event_id':self.eid, 'entry_id':team['id'], 'role':'captain'})
        parsed = Table(); parsed.feed(response.get_data(as_text=True))
        self.assertEqual(parsed.names, [team['captain']])
        response = self.client.get('/admin/accounts', query_string={'entry_id':team['id'], 'role':'player'})
        parsed = Table(); parsed.feed(response.get_data(as_text=True))
        self.assertEqual(set(parsed.names), {m['name'] for m in team['members']})
        response = self.client.get('/admin/accounts?entry_id=unassigned&role=referee')
        parsed = Table(); parsed.feed(response.get_data(as_text=True))
        self.assertEqual(set(parsed.names), {'裁判甲','裁判乙'})
        config = configuration(count=2, team=True)
        for unit in config['event']['participants']['units']:
            unit['all_members'].extend({'name':unit['name']+'补'+str(i), 'gender':'男'} for i in range(8))
        second = self.service.import_config(config, True)['event_id']
        team = self.service.view(second, admin=True)['entries'][0]
        filters = {'event_id':second, 'entry_id':team['id'], 'role':'player', 'q':team['name']}
        response = self.client.get('/admin/accounts', query_string=filters)
        parsed = Table(); parsed.feed(response.get_data(as_text=True))
        self.assertEqual(len(parsed.names), 10)
        next_link = next(link for link in parsed.links if 'page=2' in link)
        query = parse_qs(urlsplit(next_link).query)
        for key, value in filters.items(): self.assertEqual(query[key], [value])
        second_page = Table(); second_page.feed(self.client.get(next_link).get_data(as_text=True))
        self.assertEqual(len(second_page.names), 2)
        self.assertFalse(set(parsed.names) & set(second_page.names))
        self.assertEqual(set(parsed.names + second_page.names), {m['name'] for m in team['members']})

    def test_password_change_validation_and_session_invalidation(self):
        self.login_person()
        self.login_admin()
        other = self.app.test_client()
        other.get('/admin/login')
        with other.session_transaction() as state:
            other_csrf = state[admin_auth.ADMIN_CSRF_KEY]
        other.post('/admin/login', data={'csrf':other_csrf, 'username':'admin', 'password':'admin123'})
        # 升级前的旧会话没有版本字段；初始版本继续有效，改密后同样失效。
        with other.session_transaction() as state:
            state.pop(admin_auth.ADMIN_VERSION_KEY, None)
        self.assertEqual(other.get('/admin/').status_code, 200)
        page = self.client.get('/admin/change-password').get_data(as_text=True)
        self.assertNotIn('密码',page)
        self.assertIn('修改验证码',page)
        self.assertIn('credential-visibility.js',page)
        self.assertIn('name="current_password"', page)
        self.assertIn('name="confirm_password"', page)
        self.assertNotIn('class="admin-avatar"', page)
        self.assertNotIn('class="admin-user-name"', page)
        token = self.token(True)
        cases = [
            ('wrong','updated-admin-456','updated-admin-456',403,'当前验证码不正确'),
            ('admin123','','',400,'请输入新验证码'),
            ('admin123','updated-admin-456','different-password',400,'不一致'),
            ('admin123','admin123','admin123',400,'不能与当前验证码相同'),
        ]
        for old,new,confirmation,status,message in cases:
            with self.subTest(message=message):
                response = self.client.post('/admin/change-password', data={'csrf':token,
                    'current_password':old, 'new_password':new, 'confirm_password':confirmation})
                self.assertEqual(response.status_code,status)
                html = response.get_data(as_text=True)
                self.assertIn(message,html)
                if new:
                    self.assertNotIn('value="'+new+'"',html)
                self.assertIsNotNone(admin_auth.verify_login(self.service.store,'admin','admin123'))
        denied = self.client.post('/admin/change-password', json={'csrf':self.token()}, headers={'X-Requested-With':'XMLHttpRequest'})
        self.assertEqual(denied.status_code,403)
        response = self.client.post('/admin/change-password', data={'csrf':token,
            'current_password':'admin123','new_password':'updated-admin-456','confirm_password':'updated-admin-456'})
        self.assertEqual(response.status_code,303)
        self.assertEqual(response.location,'/admin/login')
        self.assertIsNone(admin_auth.verify_login(self.service.store,'admin','admin123'))
        self.assertIsNotNone(admin_auth.verify_login(self.service.store,'admin','updated-admin-456'))
        self.assertEqual(other.get('/admin/').status_code,303)
        page = self.client.get('/admin/login').get_data(as_text=True)
        self.assertIn('验证码已修改',page)
        self.assertEqual(self.client.get(self.front).status_code,200)
        bad = self.client.post('/admin/login',data={'csrf':self.token(True),'username':'admin','password':'admin123'})
        self.assertEqual(bad.status_code,403)
        good = self.client.post('/admin/login',data={'csrf':self.token(True),'username':'admin','password':'updated-admin-456'})
        self.assertEqual(good.status_code,303)
        self.assertEqual(self.client.get('/admin/').status_code,200)
        admin_auth.ensure_admin_table(self.service.store)
        self.assertIsNone(admin_auth.verify_login(self.service.store,'admin','admin123'))

    def test_password_change_requires_admin_and_upgrades_existing_accounts(self):
        from werkzeug.security import generate_password_hash
        from event_runtime.store import Store
        for method in ('get','post'):
            response = getattr(self.client,method)('/admin/change-password')
            self.assertEqual(response.status_code,303)
            self.assertIn('/admin/login',response.location)
        self.login_person()
        self.assertEqual(self.client.get('/admin/change-password').status_code,303)
        legacy = Store(Path(self.temp.name)/'legacy.db')
        with legacy.connection(write=True) as conn:
            conn.execute('CREATE TABLE er_admins (id INTEGER PRIMARY KEY, username TEXT UNIQUE, password_hash TEXT, display_name TEXT, enabled INTEGER, created_at TEXT)')
            conn.execute('INSERT INTO er_admins VALUES (1,?,?,?,?,?)',('legacy',generate_password_hash('existing-password'),'组织者',1,'2026-01-01'))
        admin_auth.ensure_admin_table(legacy)
        verified = admin_auth.verify_login(legacy,'legacy','existing-password')
        self.assertEqual(verified['session_version'],0)
        self.assertIsNone(admin_auth.verify_login(legacy,'admin','admin123'))
        admin_auth.change_password(legacy,1,'existing-password','new-legacy-password','new-legacy-password')
        admin_auth.ensure_admin_table(legacy)
        self.assertEqual(admin_auth.verify_login(legacy,'legacy','new-legacy-password')['session_version'],1)

    def test_password_length_has_no_minimum_or_maximum(self):
        self.login_admin()
        current = 'admin123'
        for new in ('短','p'*512):
            with self.subTest(length=len(new)):
                page = self.client.get('/admin/change-password').get_data(as_text=True)
                self.assertNotIn('minlength=',page)
                self.assertNotIn('maxlength=',page)
                response = self.client.post('/admin/change-password',data={'csrf':self.token(True),
                    'current_password':current,'new_password':new,'confirm_password':new})
                self.assertEqual(response.status_code,303)
                self.assertIsNone(admin_auth.verify_login(self.service.store,'admin',current))
                self.client.get('/admin/login')
                response = self.client.post('/admin/login',data={'csrf':self.token(True),'username':'admin','password':new})
                self.assertEqual(response.status_code,303)
                self.assertEqual(self.client.get('/admin/').status_code,200)
                current = new

    def test_dashboard_quick_links_do_not_repeat_account_management(self):
        self.login_admin()
        html = self.client.get('/admin/').get_data(as_text=True)
        import re
        quick = re.search(r'<section class="quick-links">(.*?)</section>', html, re.S)
        self.assertIsNotNone(quick)
        self.assertIn('新增赛事', quick.group(1))
        self.assertNotIn('账号管理', quick.group(1))
        self.assertIn('账号管理', html)  # 侧边导航仍保留入口

    def test_account_add_replace_delete_syncs_team_and_config(self):
        self.login_admin()
        team = self.service.view(self.eid, admin=True)['entries'][0]
        form = self.client.get('/admin/accounts/new').get_data(as_text=True)
        self.assertIn('name="name"', form)
        self.assertIn('name="roles"', form)
        response = self.client.post('/admin/accounts/new', data={'csrf': self.token(True),
            'event_id': self.eid, 'name': '测试新队员', 'roles': ['player'],
            'entry_id': team['id'], 'pin': '4321', 'return_to': 'accounts'})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.location, '/admin/accounts')
        view = self.service.view(self.eid, admin=True)
        person = next(p for p in view['people'] if p['name'] == '测试新队员')
        self.assertEqual(person['roles'], ['player'])
        self.assertEqual(person['entry_id'], team['id'])
        self.assertIn('测试新队员', [m['name'] for m in
            next(e for e in view['entries'] if e['id'] == team['id'])['members']])
        unit = next(u for u in view['config']['participants']['units'] if u['name'] == team['name'])
        self.assertIn('测试新队员', [m['name'] for m in unit['all_members']])
        client = self.login_elsewhere('测试新队员', '4321')
        self.assertEqual(client.get(self.front).status_code, 200)

        response = self.client.post('/admin/accounts/' + person['id'] + '/replace', data={'csrf': self.token(True),
            'name': '测试替换队员', 'roles': ['player'], 'entry_id': team['id'],
            'pin': '5678', 'return_to': 'accounts'})
        self.assertEqual(response.status_code, 303)
        view = self.service.view(self.eid, admin=True)
        self.assertNotIn('测试新队员', [p['name'] for p in view['people']])
        renamed = next(p for p in view['people'] if p['name'] == '测试替换队员')
        self.assertEqual(renamed['id'], person['id'])
        self.assertIn('测试替换队员', [m['name'] for m in
            next(e for e in view['entries'] if e['id'] == team['id'])['members']])
        unit = next(u for u in view['config']['participants']['units'] if u['name'] == team['name'])
        self.assertIn('测试替换队员', [m['name'] for m in unit['all_members']])
        self.assertEqual(client.get(self.front).location, self.front + '/login')
        self.login_elsewhere('测试替换队员', '5678')

        response = self.client.post('/admin/accounts/' + person['id'] + '/delete', data={'csrf': self.token(True),
            'return_to': 'accounts'})
        self.assertEqual(response.status_code, 303)
        view = self.service.view(self.eid, admin=True)
        self.assertNotIn('测试替换队员', [p['name'] for p in view['people']])
        self.assertNotIn('测试替换队员', [m['name'] for m in
            next(e for e in view['entries'] if e['id'] == team['id'])['members']])
        unit = next(u for u in view['config']['participants']['units'] if u['name'] == team['name'])
        self.assertNotIn('测试替换队员', [m['name'] for m in unit['all_members']])
        audit_html = self.client.get(self.manage + '/audit').get_data(as_text=True)
        for action in ('account_new', 'account_replace', 'account_delete'):
            self.assertIn(action, audit_html)

    def test_spectator_add_delete_and_return_to_spectator_page(self):
        self.login_admin()
        page = self.client.get('/admin/spectators').get_data(as_text=True)
        self.assertIn('添加观众', page)
        response = self.client.post('/admin/accounts/new?return_to=spectators', data={'csrf': self.token(True),
            'event_id': self.eid, 'name': '测试观众', 'roles': ['spectator'],
            'entry_id': '', 'pin': '', 'return_to': 'spectators'})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.location, '/admin/spectators')
        view = self.service.view(self.eid, admin=True)
        person = next(p for p in view['people'] if p['name'] == '测试观众')
        self.assertEqual(person['roles'], ['spectator'])
        self.assertIn('测试观众', self.client.get('/admin/spectators').get_data(as_text=True))
        shown = self.client.get('/admin/spectators?q=测试观众').get_data(as_text=True)
        self.assertIn('替换', shown)
        self.assertIn('删除', shown)
        response = self.client.post('/admin/accounts/' + person['id'] + '/reset-pin', data={'csrf': self.token(True),
            'return_to': 'spectators'})
        self.assertTrue(response.location.startswith('/admin/spectators'))
        response = self.client.post('/admin/accounts/' + person['id'] + '/delete', data={'csrf': self.token(True),
            'return_to': 'spectators'})
        self.assertEqual(response.location, '/admin/spectators')
        self.assertNotIn('测试观众', [p['name'] for p in self.service.view(self.eid, admin=True)['people']])

    def test_account_form_rejects_duplicate_name_and_bad_pin(self):
        self.login_admin()
        original = self.service.view(self.eid, admin=True)['people'][0]['name']
        response = self.client.post('/admin/accounts/new', data={'csrf': self.token(True),
            'event_id': self.eid, 'name': original, 'roles': ['referee'], 'pin': '1234'})
        self.assertEqual(response.status_code, 400)
        self.assertIn('同名账号', response.get_data(as_text=True))
        response = self.client.post('/admin/accounts/new', data={'csrf': self.token(True),
            'event_id': self.eid, 'name': '验证码测试', 'roles': ['referee'], 'pin': 'abcd'})
        self.assertEqual(response.status_code, 400)
        self.assertIn('4 位数字', response.get_data(as_text=True))
        response = self.client.post('/admin/accounts/new', data={'csrf': self.token(True),
            'event_id': self.eid, 'name': '身份测试', 'roles': ['spectator', 'referee'], 'pin': '1234'})
        self.assertEqual(response.status_code, 400)
        self.assertIn('不能与参赛身份', response.get_data(as_text=True))

    def test_logout_from_event_page_returns_directly_to_front_event(self):
        self.login_admin()
        self.login_person()
        page = self.client.get(self.manage).get_data(as_text=True)
        self.assertIn('name="event_id"', page)
        response = self.client.post('/admin/logout', data={'csrf': self.token(True), 'event_id': self.eid})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.location, self.front)
        self.assertEqual(self.client.get('/admin/').status_code, 303)  # 管理员会话已清除
        front = self.client.get(self.front)
        self.assertEqual(front.status_code, 200)  # 前台身份不受影响，直接看到赛事
        self.assertIn('已退出后台管理', front.get_data(as_text=True))

    def test_logout_from_dashboard_returns_to_front_event_list(self):
        self.login_admin()
        page = self.client.get('/admin/').get_data(as_text=True)
        self.assertNotIn('name="event_id"', page)
        response = self.client.post('/admin/logout', data={'csrf': self.token(True)})
        self.assertEqual(response.location, '/events/')
        self.assertEqual(self.client.get('/admin/').status_code, 303)
        self.assertIn('选择你要进入的赛事', self.client.get('/events/').get_data(as_text=True))

    def test_logout_without_front_identity_lands_on_front_event_login(self):
        self.login_admin()
        response = self.client.post('/admin/logout', data={'csrf': self.token(True), 'event_id': self.eid})
        self.assertEqual(response.location, self.front)
        self.assertEqual(self.client.get(self.front).location, self.front + '/login')

    def test_logout_ignores_unknown_event_id(self):
        self.login_admin()
        response = self.client.post('/admin/logout', data={'csrf': self.token(True), 'event_id': 'not-a-real-event'})
        self.assertEqual(response.location, '/events/')

    def test_admin_login_back_link_goes_straight_to_front(self):
        html = self.client.get('/admin/login').get_data(as_text=True)
        self.assertIn('href="/events/"', html)
