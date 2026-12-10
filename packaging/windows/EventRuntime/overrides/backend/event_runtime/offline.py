"""主系统离线网页：沿用追分版档案视觉，按配置显示个人赛/团体赛真实记录。"""
import base64
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from . import presentation
from app_paths import RESOURCE_ROOT

ASSETS = RESOURCE_ROOT / 'backend/event_runtime/offline_assets'
LABELS = {'finalized': '已结束并冻结', 'cancelled': '已取消', 'finished': '已结束',
          'running': '进行中', 'pending': '未开始', 'ready': '可开赛', 'waiting': '等待前序结果',
          'bye': '轮空', 'not_required': '无需进行', 'void': '已作废', 'reserved': '加赛预留',
          'prepared': '已编排', 'active': '比赛中', 'blocked': '需处理问题'}


def photos_from(directory):
    if directory is None:
        return []
    directory = Path(directory)
    if not directory.is_dir():
        raise ValueError(f'合影文件夹不存在：{directory}')
    types = {'.jpg': 'jpeg', '.jpeg': 'jpeg', '.png': 'png', '.webp': 'webp', '.gif': 'gif'}
    return [{'caption': path.stem.replace('\u200b', ''),
             'src': f'data:image/{types[path.suffix.lower()]};base64,'
                    + base64.b64encode(path.read_bytes()).decode('ascii')}
            for path in sorted(directory.iterdir()) if path.is_file() and path.suffix.lower() in types]


def render_html(data, view, title=None, photos_dir=None):
    points_by_set = defaultdict(list)
    for point in data['points']:
        points_by_set[point['set_id']].append(point)
    stages = []
    for stage in view['stages']:
        item = dict(stage)
        item['matches'] = []
        for match in stage['matches']:
            copied = dict(match)
            copied['projects'] = []
            for project in match['projects']:
                p = dict(project)
                for side in ('a', 'b'):
                    p['lineup_' + side] = project.get('display_lineup_' + side, project['lineup_' + side])
                p['sets'] = []
                for score_set in project['sets']:
                    score = dict(score_set)
                    a, b = score['start_a'], score['start_b']
                    events = []
                    for point in sorted(points_by_set[score['id']], key=lambda x: x['sequence']):
                        if not point['voided']:
                            a += int(point['side'] == 'a')
                            b += int(point['side'] == 'b')
                        events.append({**point, 'score_a': a, 'score_b': b})
                    score['events'] = events
                    score['active_events'] = [e for e in events if not e['voided']]
                    score['replay_consistent'] = (a, b) == (score['score_a'], score['score_b'])
                    p['sets'].append(score)
                copied['projects'].append(p)
            item['matches'].append(copied)
        stages.append(item)
    names = view['names']
    labels = view['final'].get('placement_labels', [])
    placements = [(labels[i] if i < len(labels) and labels[i] else f'第{r["rank"]}名', names.get(r['entry'], ''))
                  for i, r in enumerate(view['final'].get('placements', []))]
    stage_boards = []
    for stage in stages:
        for group in stage['standings']:
            stage_boards.append({'title': f'第 {stage["ordinal"] + 1} 阶段 · {group["label"]}',
                                 'rows': [(r['rank'], names.get(r['entry'], ''), r['played'], r['wins'],
                                           r['draws'], r['losses'], r['points'], r['net_sets'], r['net_points'])
                                          for r in group['rows']]})
        if stage['results'].get('rows'):
            stage_boards.append({'title': f'第 {stage["ordinal"] + 1} 阶段名次', 'simple': True,
                                 'rows': [(r.get('rank', '—'), names.get(r.get('entry'), ''))
                                          for r in stage['results']['rows']]})
    player_rows = [(i, r['name'], r.get('team') or r.get('group', '—'), r['points'], r['best_streak'],
                    f'{r["wins"]}/{r["set_games"]}' if view.get('player_set_stats') else r['games'])
                   for i, r in enumerate(view['player_standings'], 1)]
    guess_rows = [(i, r['name'], f'{r["score"]:.2f}', r['hits'])
                  for i, r in enumerate(view['guessing']['leaderboard'], 1)]
    colors = presentation.game_colors([p['kind'] for s in stages for m in s['matches'] for p in m['projects']])
    env = Environment(loader=FileSystemLoader(ASSETS), autoescape=select_autoescape(['html']),
                      undefined=StrictUndefined)
    return env.get_template('archive.html').render(
        event=view, stages=stages, title=title or view['name'] + ' · 比赛记录', labels=LABELS,
        generated_at=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds'),
        css=(ASSETS / 'archive.css').read_text(encoding='utf-8'),
        trophy=(ASSETS / 'trophy.svg').read_text(encoding='utf-8'), photos=photos_from(photos_dir),
        placements=placements, stage_boards=stage_boards, player_rows=player_rows, guess_rows=guess_rows,
        colors=colors, match_count=len(data['matches']), set_count=len(data['sets']),
        point_count=len(data['points']), effective_points=sum(not p['voided'] for p in data['points']))
