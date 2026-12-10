"""后台补录个人赛选手：保留原赛程，只追加所在循环组的新对局。"""
import copy
from event_core.execution import project_slots

from . import planning
from .config import MAX_FIXTURES
from .errors import EventError
from .store import decode, encode, identifier, one, rows, audit


def options(conn, event):
    stages = rows(conn, 'SELECT * FROM er_stages WHERE event_id=? ORDER BY ordinal', (event['id'],))
    solo = '团体' not in event['config']['tournament_mode']
    result = {'solo': solo, 'groups': [], 'roster_only': False, 'message': ''}
    if not solo:
        return result
    if event['state'] not in ('preparing', 'running') or not event.get('roster'):
        result['message'] = '赛事已结束或名单尚未导入，不能补录参赛选手。'
        return result
    if all(s['state'] == 'pending' for s in stages):
        result['roster_only'] = True
        return result
    # 入组属于首阶段报名；后续阶段依赖晋级结果，不绕过已经确定的晋级资格。
    first = stages[0] if stages else None
    if (not first or first['state'] not in ('prepared', 'active')
            or decode(first['rules_json'])['stage_type'] != planning.RR
            or any(s['state'] != 'pending' for s in stages[1:])):
        result['message'] = '仅支持向尚未结束的首阶段循环赛补录；淘汰赛或后续阶段已编排时，须先回退相关阶段。'
        return result
    groups = decode(first['groups_json'], {})
    for label, members in groups.items():
        result['groups'].append({'value': first['id'] + ':' + label, 'stage_id': first['id'],
            'group': label, 'count': len(members),
            'label': '阶段%d · %s组（现有%d人，补充%d场）' % (first['ordinal'] + 1, label, len(members), len(members))})
    return result


def add_solo(conn, event, form, group_value):
    policy = options(conn, event)
    target = next((g for g in policy['groups'] if g['value'] == group_value), None)
    if policy['message']:
        raise EventError(policy['message'], 400)
    if not policy['roster_only'] and not target:
        raise EventError('请选择本赛事可补录的循环赛分组。', 400)
    if policy['roster_only'] and group_value:
        raise EventError('赛程尚未编排，请加入参赛名单后再进行分组。', 400)
    count = conn.execute('SELECT count(*) FROM er_entries WHERE event_id=?', (event['id'],)).fetchone()[0]
    if count >= 1024:
        raise EventError('当前运行端每赛事最多支持1024个参赛单位。', 400)
    first_rules = one(conn, 'SELECT rules_json FROM er_stages WHERE event_id=? ORDER BY ordinal LIMIT 1', (event['id'],))
    rules = decode(first_rules['rules_json']) if first_rules else {}
    for game in rules.get('games', []):
        if any(gender and gender != form.get('gender', '') for gender in project_slots(game['type'])):
            raise EventError('新选手的性别不符合本阶段%s的要求。' % game['type'], 400)
    if policy['roster_only']:
        if rules.get('stage_type') in (planning.SE, planning.DE) and count + 1 > rules.get('draw_size', 0):
            raise EventError('新增后超过首阶段淘汰签表容量，请先调整赛事配置。', 400)
    if one(conn, 'SELECT id FROM er_entries WHERE event_id=? AND name=?', (event['id'], form['name'])):
        raise EventError('本赛事已有同名参赛选手。', 400)
    member = {'name': form['name'], 'gender': form.get('gender', '')}
    entry_id = identifier()
    conn.execute('INSERT INTO er_entries(id,event_id,name,members_json) VALUES(?,?,?,?)',
                 (entry_id, event['id'], form['name'], encode([member])))
    event['roster'] = copy.deepcopy(event['roster'])
    event['config'] = copy.deepcopy(event['config'])
    event['roster']['units'].append(member)
    event['roster']['count'] = len(event['roster']['units'])
    event['config']['participant_count'] = count + 1
    event['config']['participants'] = event['roster']
    match_ids = []
    if target:
        stage = one(conn, 'SELECT * FROM er_stages WHERE id=?', (target['stage_id'],))
        rules = decode(stage['rules_json'])
        groups = decode(stage['groups_json'])
        opponents = list(groups[target['group']])
        existing = conn.execute('SELECT count(*) FROM er_matches WHERE stage_id=?', (stage['id'],)).fetchone()[0]
        if existing + len(opponents) > MAX_FIXTURES:
            raise EventError('补录后超出单阶段10000场对阵的限制。', 400)
        last_round = conn.execute('SELECT COALESCE(max(round_no),0) FROM er_matches WHERE stage_id=? AND bracket=?',
                                  (stage['id'], target['group'])).fetchone()[0]
        entries = decode(stage['entries_json']) + [entry_id]
        groups[target['group']].append(entry_id)
        conn.execute('UPDATE er_stages SET entries_json=?,groups_json=? WHERE id=?',
                     (encode(entries), encode(groups), stage['id']))
        withdrawn = decode(stage['draw_json'], {}).get('withdrawn', [])
        for offset, opponent in enumerate(opponents, 1):
            mid = identifier()
            match_ids.append(mid)
            conn.execute('''INSERT INTO er_matches(id,event_id,stage_id,round_no,bracket,slot_no,
                source_a_json,source_b_json,entry_a,entry_b,state,publications_json)
                VALUES(?,?,?,?,?,1,?,?,?,?,'ready',?)''',
                (mid, event['id'], stage['id'], last_round + offset, target['group'],
                 encode({'entry': entry_id}), encode({'entry': opponent}), entry_id, opponent, encode([entry_id, opponent])))
            opponent_name = one(conn, 'SELECT name FROM er_entries WHERE id=?', (opponent,))['name']
            for sequence, game in enumerate(rules['games'], 1):
                weight = rules.get('last_weight', 1) if sequence == len(rules['games']) else 1
                conn.execute('''INSERT INTO er_projects(id,match_id,sequence,kind,weight,lineup_a_json,lineup_b_json)
                    VALUES(?,?,?,?,?,?,?)''', (identifier(), mid, sequence, game['type'], weight,
                                             encode([form['name']]), encode([opponent_name])))
            if opponent in withdrawn:
                from .exceptions import adjudicate
                match = one(conn, 'SELECT * FROM er_matches WHERE id=?', (mid,))
                adjudicate(conn, match, rules, entry_id, event['config']['forfeit_stats'], 'withdrawn')
    audit(conn, event['id'], 'admin', 'solo_player_added',
          {'entry_id': entry_id, 'name': form['name'], 'group': target, 'match_ids': match_ids})
    return entry_id, len(match_ids)
