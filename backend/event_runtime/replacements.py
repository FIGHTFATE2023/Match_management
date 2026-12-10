"""稳定账号身份的替换历史；原始已完赛出场人员不改写。"""
from .store import rows, one, decode, encode, audit


class ReplacementHistory:
    def __init__(self, conn, event_id):
        self.people = {p['id']: p for p in rows(conn, 'SELECT id,name,entry_id,roles_json FROM er_people WHERE event_id=?', (event_id,))}
        self.chains, self.aliases, self.set_lineups = {}, {}, {}
        for record in rows(conn, "SELECT payload_json FROM er_audit WHERE event_id=? AND action IN ('account_replace','account_replacement_repair') ORDER BY id", (event_id,)):
            change = decode(record['payload_json'], {})
            for sid, sides in change.get('completed_sets', {}).items():
                for side, names in sides.items():
                    self.set_lineups.setdefault((sid, side), names)
            pid = change.get('person_id')
            if pid not in self.people or not change.get('from') or change.get('from') == change.get('to'):
                continue
            self.chains.setdefault(pid, []).append(change)
        for pid, chain in self.chains.items():
            person = self.people[pid]
            for change in chain:
                eid = change.get('from_entry_id') or person['entry_id']
                self.aliases[(eid, change['from'])] = person['name']

    def current(self, name, entry_id):
        return self.aliases.get((entry_id, name), name)

    def label(self, name, entry_id):
        current = self.current(name, entry_id)
        return f'{current}（{name}）' if current != name else name

    def entry_label(self, entry_id, current):
        origins = [chain[0]['from'] for pid, chain in self.chains.items()
                   if self.people[pid]['entry_id'] == entry_id and 'player' in decode(self.people[pid]['roles_json'], [])]
        return f'{current}（{origins[0]}）' if origins and origins[0] != current else current

    def identity_label(self, name, entry_id):
        for pid, chain in self.chains.items():
            if self.people[pid]['name'] == name and self.people[pid]['entry_id'] == entry_id:
                return f'{name}（{chain[0]["from"]}）' if name != chain[0]['from'] else name
        return name

    def notice(self, person_id):
        chain = self.chains.get(person_id, [])
        if not chain:
            return None
        labels = {'player': '参赛选手', 'captain': '队长', 'referee': '裁判', 'spectator': '观众'}
        roles = chain[0].get('from_roles', chain[0].get('roles', []))
        return {'from': chain[0]['from'], 'role': '、'.join(labels[r] for r in roles if r in labels),
                'previous_names': list(dict.fromkeys(c['from'] for c in chain))}

    def capture(self, conn, event_id, entry_id, old_name):
        snapshots = {}
        if not entry_id:
            return snapshots
        for row in rows(conn, '''SELECT s.id,p.lineup_a_json,p.lineup_b_json,m.entry_a,m.entry_b
            FROM er_sets s JOIN er_projects p ON p.id=s.project_id JOIN er_matches m ON m.id=p.match_id
            WHERE m.event_id=? AND s.state='finished' AND (m.entry_a=? OR m.entry_b=?)''', (event_id, entry_id, entry_id)):
            side = 'a' if row['entry_a'] == entry_id else 'b'
            names = decode(row['lineup_' + side + '_json'], [])
            if any(self.current(n, entry_id) == old_name for n in names):
                snapshots[row['id']] = {side: self.set_lineups.get((row['id'], side), names)}
        return snapshots


def reconcile_event(conn, event_id):
    """同步可接续对局和个人赛参赛方名称，不变更比分、结果或已完赛阵容。"""
    history = ReplacementHistory(conn, event_id)
    event = one(conn, 'SELECT config_json FROM er_events WHERE id=?', (event_id,))
    solo = '团体' not in decode(event['config_json'])['tournament_mode']
    changed = 0
    snapshots = {}
    for pid in history.chains:
        p = history.people[pid]
        for sid, sides in history.capture(conn, event_id, p['entry_id'], p['name']).items():
            for side, names in sides.items():
                if (sid, side) not in history.set_lineups:
                    snapshots.setdefault(sid, {})[side] = names
    if snapshots:
        audit(conn, event_id, 'system', 'account_replacement_repair', {'completed_sets': snapshots})
    for pid in history.chains:
        person = history.people[pid]
        if solo and person['entry_id'] and 'player' in decode(person['roles_json'], []):
            conn.execute('UPDATE er_entries SET name=? WHERE id=? AND name<>?', (person['name'], person['entry_id'], person['name']))
            changed += conn.execute('SELECT changes()').fetchone()[0]
    for project in rows(conn, '''SELECT p.*,m.entry_a,m.entry_b FROM er_projects p
        JOIN er_matches m ON m.id=p.match_id WHERE m.event_id=? AND p.state IN ('pending','reserved','running')''', (event_id,)):
        for side in ('a', 'b'):
            names = decode(project['lineup_' + side + '_json'], [])
            updated = [history.current(name, project['entry_' + side]) for name in names]
            if names != updated:
                conn.execute('UPDATE er_projects SET lineup_' + side + '_json=? WHERE id=?', (encode(updated), project['id']))
                changed += 1
    return changed
