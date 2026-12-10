"""赛事记录导出及结束后的删除；删除前在同一事务中保留审计档案。"""
import io
import json
import re
import zipfile

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from .errors import EventError
from .store import rows, one, decode, audit, now

ENDED = ('finalized', 'cancelled')


def require_ended(event):
    if event['state'] not in ENDED:
        raise EventError('赛事正式结束或取消后，才能导出比赛记录。')


def snapshot(conn, event_id):
    data = {'event': one(conn, 'SELECT * FROM er_events WHERE id=?', (event_id,))}
    for table in ('stages', 'entries', 'people', 'matches', 'confirmations', 'guesses', 'commands', 'audit', 'celebration_dismissals'):
        data[table] = rows(conn, 'SELECT * FROM er_' + table + ' WHERE event_id=? ORDER BY rowid', (event_id,))
    data['projects'] = rows(conn, '''SELECT p.* FROM er_projects p JOIN er_matches m ON m.id=p.match_id
        WHERE m.event_id=? ORDER BY m.stage_id,m.round_no,m.slot_no,p.sequence''', (event_id,))
    data['sets'] = rows(conn, '''SELECT s.* FROM er_sets s JOIN er_projects p ON p.id=s.project_id
        JOIN er_matches m ON m.id=p.match_id WHERE m.event_id=? ORDER BY p.id,s.number''', (event_id,))
    data['points'] = rows(conn, '''SELECT x.* FROM er_points x JOIN er_sets s ON s.id=x.set_id
        JOIN er_projects p ON p.id=s.project_id JOIN er_matches m ON m.id=p.match_id
        WHERE m.event_id=? ORDER BY s.id,x.sequence''', (event_id,))
    return data


def public_record(value):
    """JSON 明细解码嵌套快照，同时排除登录凭据和幂等响应。"""
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if re.search(r'(^|_)(pin|password|passcode|csrf|token|stamp|secret|hash)($|_)', key.lower()):
                continue
            if key.endswith('_json'):
                key, item = key[:-5], decode(item)
            result[key] = public_record(item)
        return result
    if isinstance(value, list):
        return [public_record(item) for item in value]
    return value


def export_bundle(data, view):
    record = public_record({key: value for key, value in data.items() if key not in ('commands', 'celebration_dismissals')})
    record.update(format='event-records-v1', exported_at=now(), player_standings=view['player_standings'],
                  guessing=view['guessing'], player_set_stats=view.get('player_set_stats',False),
                  player_mixed_scoring=view.get('player_mixed_scoring',False),
                  stage_standings=[{'id': s['id'], 'standings': s['standings']} for s in view['stages']])
    names = view['names']
    people = {p['id']: p['name'] for p in data['people']}
    stages = {s['id']: s for s in view['stages']}
    workbook = Workbook()
    workbook.remove(workbook.active)

    def sheet(title, headings, values):
        ws = workbook.create_sheet(title)
        ws.append(headings)
        for values_row in values:
            ws.append([re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', value)[:32767] if isinstance(value, str) else value for value in values_row])
        for row in ws:
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = 's'  # 队名或姓名以 = 开头时仍作为文字导出。
        for cell in ws[1]:
            cell.font = Font(color='FFFFFF', bold=True)
            cell.fill = PatternFill('solid', fgColor='243C60')
        ws.freeze_panes = 'A2'
        ws.auto_filter.ref = ws.dimensions
        for column in ws.columns:
            ws.column_dimensions[column[0].column_letter].width = min(44, max(14, max(len(str(c.value or '')) for c in column) + 2))

    sheet('赛事信息', ['项目', '内容'], [
        ['赛事名称', view['name']], ['状态', view['state']], ['创建时间', data['event']['created_at']],
        ['正式结束时间', view['final'].get('finalized_at', '')], ['导出时间', record['exported_at']],
        ['赛事编号', view['id']], ['说明', '完整配置、阶段结果及历史更正记录见同包的比赛明细.json。']])
    final_placements = view['final'].get('placements', [])
    final_labels = view['final'].get('placement_labels', [])
    sheet('最终名次', ['名次', '参赛方'], [
        [final_labels[i] if i < len(final_labels) and final_labels[i] else r.get('rank'), names.get(r.get('entry'), '')]
        for i, r in enumerate(final_placements)])
    sheet('参赛名单', ['参赛方', '队长', '成员'], [[e['name'], e.get('captain', ''), '、'.join(m.get('name', '') if isinstance(m, dict) else str(m) for m in e['members'])] for e in view['entries']])
    sheet('阶段积分', ['阶段', '赛制', '组别', '名次', '参赛方', '已赛', '胜', '平', '负', '积分', '净胜小局', '净胜分'], [
        [s['ordinal'] + 1, s['rules']['stage_type'], group['label'], row.get('rank'), names.get(row['entry'], ''), row.get('played'), row.get('wins'), row.get('draws'), row.get('losses'), row.get('points'), row.get('net_sets'), row.get('net_points')]
        for s in view['stages'] for group in s['standings'] for row in group['rows']])
    sheet('阶段名次', ['阶段', '赛制', '名次', '参赛方'], [
        [s['ordinal'] + 1, s['rules']['stage_type'], row.get('rank'), names.get(row.get('entry'), '')]
        for s in view['stages'] for row in s['results'].get('rows', [])])
    sheet('对阵记录', ['对阵编号', '阶段', '赛制', '组别或签表', '轮次', '场次', '甲方', '乙方', '状态', '胜方', '结果类型', '裁定原因', '场地', '裁判', '统计'], [
        [m['id'], stages[m['stage_id']]['ordinal'] + 1, stages[m['stage_id']]['rules']['stage_type'], m['bracket'], m['round_no'], m['slot_no'], names.get(m['entry_a'], ''), names.get(m['entry_b'], ''), m['state'], names.get(m['winner'], ''), m['result_kind'], m['result_reason'], m['court_input'], people.get(m['referee_id'], ''), m['statistics_json']]
        for m in data['matches']])
    sheet('出场与项目', ['项目编号', '对阵编号', '顺序', '类别', '甲方选手', '乙方选手', '状态', '胜方', '场地', '裁判'], [
        [p['id'], p['match_id'], p['sequence'], p['kind'], ' / '.join(decode(p['lineup_a_json'], [])), ' / '.join(decode(p['lineup_b_json'], [])), p['state'], names.get(p['winner'], p['winner'] or ''), p['court_input'], people.get(p['referee_id'], '')]
        for p in data['projects']])
    sheet('小局比分', ['小局编号', '项目编号', '小局序号', '状态', '承接甲分', '承接乙分', '结束甲分', '结束乙分', '本局甲分', '本局乙分', '已换边', '版本'], [
        [s['id'], s['project_id'], s['number'], s['state'], s['start_a'], s['start_b'], s['score_a'], s['score_b'], s['score_a'] - s['start_a'], s['score_b'] - s['start_b'], s['switched'], s['version']]
        for s in data['sets']])
    sheet('逐分记录', ['小局编号', '记分顺序', '得分方', '已撤回', '记录时间'], [[p['set_id'], p['sequence'], p['side'], p['voided'], p['created_at']] for p in data['points']])
    sheet('选手积分', ['名次', '选手', '队伍', '得分', '最高连得', '获胜/参与' if view.get('player_set_stats') else '参与局数'],
          [[i, p['name'], p.get('team', ''), p['points'], p['best_streak'], str(p['wins'])+'/'+str(p['set_games']) if view.get('player_set_stats') else p['games']]
           for i, p in enumerate(view['player_standings'], 1)])
    sheet('竞猜记录', ['姓名', '类型', '竞猜对象编号', '选择', '结算状态', '命中', '积分', '退还'], [[p['name'], p['kind'], p['ref'], names.get(p['pick'], p['pick']), p['status'], p['hit'], p['gain'], p['returned']] for p in view['guessing']['records']])
    sheet('竞猜积分', ['名次', '姓名', '积分', '命中数'], [[i, p['name'], p['score'], p['hits']] for i, p in enumerate(view['guessing']['leaderboard'], 1)])
    sheet('结束确认', ['姓名', '结果版本', '确认时间'], [[people.get(p['person_id'], ''), str(p['result_version']), p['created_at']] for p in data['confirmations']])
    excel = io.BytesIO()
    workbook.save(excel)
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr('比赛记录.xlsx', excel.getvalue())
        bundle.writestr('比赛明细.json', json.dumps(record, ensure_ascii=False, indent=2))
        from .offline import render_html
        bundle.writestr('比赛记录.html', render_html(data, view))
    return output.getvalue()


def delete(conn, event, payload, actor):
    if payload.get('confirm_name') != event['name']:
        raise EventError('请完整输入赛事名称，确认删除的是这场赛事。', 400)
    if str(payload.get('expected_revision', '')) != str(event['revision']):
        raise EventError('赛事数据已变化，请重新打开删除页面核对。')
    data = snapshot(conn, event['id'])
    # 审计表没有赛事外键；保留原数据供管理员恢复误删时核查。
    audit(conn, event['id'], actor, 'delete_event_archive', {'name': event['name'], 'data': data})
    for table in ('points', 'sets', 'projects'):
        for item in data[table]:
            conn.execute('DELETE FROM er_' + table + ' WHERE id=?', (item['id'],))
    for table in ('celebration_dismissals', 'confirmations', 'guesses', 'commands', 'matches', 'stages', 'people', 'entries'):
        conn.execute('DELETE FROM er_' + table + ' WHERE event_id=?', (event['id'],))
    conn.execute('DELETE FROM er_audit WHERE event_id=? AND action<>?', (event['id'], 'delete_event_archive'))
    conn.execute('DELETE FROM er_events WHERE id=?', (event['id'],))
    if event['active'] and not one(conn, 'SELECT id FROM er_events WHERE active=1'):
        next_event = one(conn, 'SELECT id FROM er_events ORDER BY created_at DESC,rowid DESC LIMIT 1')
        if next_event:
            conn.execute('UPDATE er_events SET active=1 WHERE id=?', (next_event['id'],))
