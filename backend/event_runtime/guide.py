"""将本赛事的正式规则转换为用户可读说明，不依赖身份或未发布阵容。"""
from . import planning
from .config import is_chase, target_points, bo_count


def build_guide(config, stages, confirmation):
    team = '团体' in config['tournament_mode']
    unit = '支队伍' if team else '名选手'
    result = {'overview': f'本次为{"团体赛" if team else "个人赛"}，参赛规模 {config["participant_count"]} {unit}，共 {len(stages)} 个阶段。',
              'stages': [], 'notes': []}
    for index, stage in enumerate(stages):
        rules = stage['rules']
        kind = rules['stage_type']
        count = len(stage['entries']) or (config['participant_count'] if index == 0 else None)
        arrangements, details = [], []
        if kind == planning.RR:
            groups = len(stage['groups']) or (rules.get('group_count') if rules.get('grouping_method') == '指定组数' else
                                             (count + rules['players_per_group'] - 1) // rules['players_per_group'] if count else None)
            if groups:
                sizes = sorted({len(group) for group in stage['groups'].values()}) if stage['groups'] else (
                    sorted({count // groups, (count + groups - 1) // groups}) if count else [])
                size_text = f'，每组 {"–".join(map(str, sizes))} {unit}' if sizes else ''
                arrangements.append(f'分为 {groups} 组{size_text}，组内各参赛方相互交手一次。')
            else:
                arrangements.append(f'按每组 {rules.get("players_per_group", "规定数量")} {unit}分组，组内单循环。')
            if index < len(stages) - 1 and rules.get('advancement_count'):
                advance = rules['advancement_count']
                arrangements.append(f'每组前 {advance} 名晋级下一阶段' + (f'，共 {groups * advance} 个晋级名额。' if groups else '。'))
            if rules.get('group_assignment'):
                details.append(('分组方式', rules['group_assignment']))
            if rules.get('ranking_method'):
                details.append(('小组排名', rules['ranking_method']))
            if 'points_win' in rules:
                points = [f'胜 {rules["points_win"]} 分', f'负 {rules["points_loss"]} 分']
                if stage.get('show_draws'):
                    points.append(f'平 {rules.get("points_draw", 0)} 分')
                points.append(f'弃权 {rules.get("points_forfeit", 0)} 分')
                details.append(('小组积分', '，'.join(points)))
        elif kind in (planning.SE, planning.DE):
            arrangements.append(f'采用 {rules["draw_size"]} 签位' + ('单败淘汰，负者淘汰。' if kind == planning.SE else '双败淘汰，分胜者组与败者组推进。'))
            if index > 0 and not stage['entries']:
                arrangements.append('上阶段晋级名单确定后' + ('，系统按规则编排并发布。' if stage.get('automatic_draw') else '，由组织者编排并发布。'))
            if index < len(stages) - 1 and rules.get('knockout_qualifiers'):
                arrangements.append(f'本阶段决出 {rules["knockout_qualifiers"]} 个晋级名额。')
            third = rules.get('third_place_match', '')
            if '并列季军' in third:
                arrangements.append('半决赛负者并列季军。')
            elif '增设' in third:
                arrangements.append('增设三、四名决赛。')
            for key, label in (('draw_method', '排签方式'), ('avoidance_rules.knockout', '回避规则')):
                if rules.get(key):
                    details.append((label, rules[key]))
        else:
            arrangements.append('按本阶段配置进行排位对阵，最终名次以积分榜单为准。')
        games = [game['type'] for game in rules['games']]
        if is_chase(rules):
            targets = [str((i + 1) * rules['base_step']) for i in range(len(games))]
            scoring = f'每场 {len(games)} 个项目累计追分，比分跨项目继承；各项目目标分依次为 {" / ".join(targets)} 分。'
            switches = [str(i * rules['base_step'] + rules['switch_offset']) for i in range(len(games))]
            details.append(('换边分值', ' / '.join(switches) + ' 分（' + rules.get('switch_scope', '每个追分段') + '）'))
        else:
            scoring = f'各小局独立计分，每局 {target_points(rules)} 分；{rules["best_of_sets"]}。'
            details.append(('平分与封顶', rules['deuce_and_cap'].replace('N', str(rules['deuce_and_cap_n']))
                            if rules.get('deuce_and_cap_n') else rules['deuce_and_cap']))
            details.append(('换边安排', f'{rules.get("switch_scope", "每小局")}，{rules["switch_offset"]} 分换边'))
            if team and rules.get('team_match_termination'):
                details.append(('整场结束方式', rules['team_match_termination']))
        if team:
            limit = rules.get('team_player_rules.max_appearances', 0)
            details.append(('出场次数', f'每人每场最多 {limit} 次，包含加赛预留项目' if limit else '本阶段不限制每人每场出场次数'))
            details.append(('阵容管理', '队长发布安排后人员只读，需先撤回再调整；' + rules.get('lineup_lock', '对应项目开赛后锁定') +
                            ('；赛中人员' + rules['team_player_rules.order_change_by'] if rules.get('team_player_rules.order_change_by') else '')))
        if config.get('guess_enabled') == '开设比赛竞猜':
            if not is_chase(rules) and bo_count(rules) > 1:
                details.append(('比赛竞猜', '每项对局只预测整场最终胜者；首个小局开赛后锁定选择，整场结束后结算'))
            else:
                prediction = '预测小局胜方' if rules.get('guess_rule') == '按本局胜负判定' else f'预测本局率先新增 {rules["guess_step"]} 分的一方'
                details.append(('比赛竞猜', prediction + '；对应小局开赛后锁定选择'))
        result['stages'].append({'id': stage['id'], 'number': stage['ordinal'] + 1, 'title': kind.split(' ')[0],
                                 'state': stage['state'], 'arrangements': ''.join(arrangements), 'scoring': scoring,
                                 'games': games, 'details': details})
    result['notes'].append('具体对阵、场地及实时进度请查看“查看赛程”；场地由裁判开赛时填写。')
    role = '队长' if confirmation['role'] == 'captain' else '裁判'
    required = '全体' if config['end_confirm_count'] == '全体' else str(confirmation['required']) + '名'
    result['notes'].append(f'全部阶段完成后，需{required}{role}确认赛事结束，最终名次随后冻结。')
    return result
