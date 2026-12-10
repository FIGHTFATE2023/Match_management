"""赛制编排纯函数：输出对阵依赖，名单与抽签结果由调用方持久化。"""
from collections import Counter
from random import SystemRandom

from .errors import EventError
from .store import identifier

RR = "单循环赛 Round Robin"
SE = "单败淘汰赛 Single Elimination"
DE = "双败淘汰赛 Double Elimination"
PLACEMENT = "附加排位赛 Placement Matches"


def automatic_knockout(rules):
    """自动抽签、交叉入签及成绩排签共用发布策略，手动签位保留核对步骤。"""
    return rules.get('stage_type') in (SE, DE) and bool(rules.get('draw_method')) and rules['draw_method'] != '组织者手动安排'


def grouped_entries(entries, count, method, manual=None, seeds=None):
    if count < 1 or len(entries) // count < 2:
        raise EventError("每个循环组至少需要2名实际参赛方。")
    labels = [group_name(i) for i in range(count)]
    if method == "组织者手动分组":
        groups = {label: list((manual or {}).get(label, [])) for label in labels}
        flat = [entry for values in groups.values() for entry in values]
        if Counter(flat) != Counter(entries):
            raise EventError("手动分组必须完整且不重复地包含所有参赛方。")
    else:
        remaining = list(entries)
        groups = {label: [] for label in labels}
        selected = list(seeds or [])
        if len(set(selected)) != len(selected) or not set(selected).issubset(entries):
            raise EventError("种子名单包含重复或非本阶段参赛方。")
        if method.startswith("种子") and not selected:
            raise EventError("种子分组需要录入种子顺序。")
        if method.startswith("种子"):
            for i, entry in enumerate(selected):
                offset = i % count
                group = offset if (i // count) % 2 == 0 else count - 1 - offset
                groups[labels[group]].append(entry)
                remaining.remove(entry)
        SystemRandom().shuffle(remaining)
        for entry in remaining:
            label = min(labels, key=lambda name: (len(groups[name]), labels.index(name)))
            groups[label].append(entry)
    sizes = [len(values) for values in groups.values()]
    if max(sizes) - min(sizes) > 1 or min(sizes) < 2:
        raise EventError("分组人数须均匀且每组至少2名。")
    return groups


def group_name(index):
    name = ""
    while True:
        name = chr(65 + index % 26) + name
        index = index // 26 - 1
        if index < 0:
            return name


def match_spec(a, b, round_no, bracket, slot, purpose="main"):
    return {"id": identifier(), "a": a, "b": b, "round": round_no, "bracket": bracket,
            "slot": slot, "purpose": purpose}


def entry_source(entry):
    return {"entry": entry}


def winner_source(match):
    return {"winner": match["id"]}


def loser_source(match):
    return {"loser": match["id"]}


def round_robin(groups):
    result = []
    for name, entries in groups.items():
        ring = list(entries)
        if len(ring) % 2:
            ring.append(None)
        for round_no in range(1, len(ring)):
            pairs = []
            for i in range(len(ring) // 2):
                a, b = ring[i], ring[-1 - i]
                if a is not None and b is not None:
                    pairs.append((entry_source(a), entry_source(b)))
            # 轮空位跳过之后按实际场次重新编号，避免奇数队时第1轮从「第2场」开始。
            for slot, (a, b) in enumerate(pairs, 1):
                result.append(match_spec(a, b, round_no, name, slot))
            ring = [ring[0], ring[-1], *ring[1:-1]]
    return result


def balanced_positions(size):
    """将轮空均匀分散到各半区，避免随机集中导致名次层级缺席。"""
    positions = [0]
    width = 1
    while width < size:
        positions = [value for p in positions for value in (p, p + width)]
        width *= 2
    return positions


SEED_ADJACENT = "按上阶段成绩排签（1对2、3对4）"
SEED_CROSS = "按上阶段成绩排签（1对4、2对3）"
SEEDED_METHODS = (SEED_ADJACENT, SEED_CROSS)


def seed_order_from_result(entries, previous):
    """按上一阶段成绩给出种子顺序：小组名次→积分→胜场→净胜关系，同分沿用抽签顺序。

    仅对 entries 中的参赛方排序；缺少成绩的排在后面并保持原有相对顺序。
    """
    rows = (previous or {}).get("rows") or []
    stats = {}
    for index, row in enumerate(rows):
        entry = row.get("entry")
        if entry is None:
            continue
        rank = row.get("group_rank") or row.get("rank") or 0
        # 统一成"值越大越强"：名次取负，其余正向；末位用行序（越靠前越强）。
        stats[entry] = (-rank, row.get("points", 0), row.get("wins", 0),
                        row.get("net_sets", 0), row.get("net_points", 0), -index)

    weakest = (-10 ** 6, -10 ** 6, -10 ** 6, -10 ** 6, -10 ** 6, -10 ** 6)
    return sorted(entries, key=lambda entry: stats.get(entry, weakest), reverse=True)


def seeded_positions(seeds, method, size):
    """把已排序种子放进签位，返回长度 size 的签位数组。

    淘汰赛把相邻两个签位配成一场，因此：
    - 相邻配对：种子按名次顺序落位，形成 1对2、3对4……
    - 交叉配对：首尾交替落位，形成 1对末、2对次末……
    轮空（None）与种子一起参与排列，避免末位出现两个轮空相互配对。
    """
    if not (0 < len(seeds) <= size):
        raise EventError("成绩排签要求参赛方数量不超过签表容量。")
    full = list(seeds) + [None] * (size - len(seeds))
    if method == SEED_ADJACENT:
        return full
    ordered = []
    left, right = 0, len(full) - 1
    while left <= right:
        ordered.append(full[left])
        if left != right:
            ordered.append(full[right])
        left, right = left + 1, right - 1
    return ordered


def draw_entries(entries, size, method, manual=None, origins=None, avoidance=None, previous=None):
    if size < len(entries) or size < 2 or size & (size - 1):
        raise EventError("签表容量无效。")
    if method in SEEDED_METHODS:
        seeds = seed_order_from_result(entries, previous)
        order = seeded_positions(seeds, method, size)
        validate_avoidance(order, origins, avoidance)
        return order
    if method.startswith("两组交叉"):
        groups = {}
        for entry in entries:
            origin = (origins or {}).get(entry, {})
            groups[(origin.get("group"), origin.get("rank"))] = entry
        labels = sorted({group for group, _ in groups})
        if len(labels) != 2 or len(entries) != 4:
            raise EventError("两组交叉入签要求4名出线者，且来源为两组各前2名。")
        a, b = labels
        try:
            four = [groups[(a, 1)], groups[(b, 2)], groups[(b, 1)], groups[(a, 2)]]
        except KeyError as exc:
            raise EventError("两组交叉缺少A1、A2、B1或B2来源。") from exc
        order = [None] * size
        for i, entry in enumerate(four):
            order[i * size // 4] = entry
        validate_avoidance(order, origins, avoidance)
        return order
    if method == "组织者手动安排":
        order = [value or None for value in (manual or [])]
        if len(order) != size or Counter(e for e in order if e) != Counter(entries):
            raise EventError("手动签表需填满全部签位，空签用空值，每名参赛方恰好一次。")
        validate_avoidance(order, origins, avoidance)
        return order
    rng = SystemRandom()
    for _ in range(1000):
        shuffled = list(entries)
        rng.shuffle(shuffled)
        order = [None] * size
        for entry, position in zip(shuffled, balanced_positions(size)):
            order[position] = entry
        try:
            validate_avoidance(order, origins, avoidance)
            return order
        except EventError:
            pass
    raise EventError("当前回避约束未找到可行签表，请调整签表或手动安排；未保存失败的抽签。")


def validate_avoidance(order, origins, avoidance):
    if not avoidance or avoidance == "不回避":
        return
    groups = {entry: (origins or {}).get(entry, {}).get("group") for entry in order if entry}
    if not all(groups.values()):
        raise EventError("回避要求缺少来源小组信息。")
    if avoidance.startswith("同小组"):
        for i in range(0, len(order), 2):
            a, b = order[i:i + 2]
            if a and b and groups[a] == groups[b]:
                raise EventError("同组出线者不能首轮相遇。")
    else:
        for half in (order[:len(order) // 2], order[len(order) // 2:]):
            sources = [groups[entry] for entry in half if entry]
            if len(set(sources)) != len(sources):
                raise EventError("同组多人不能处于同一半区。")


def knockout(order, double=False, bronze=False, reset=False):
    result, rounds = [], []
    sources = [entry_source(entry) for entry in order]
    round_no = 1
    while len(sources) > 1:
        current = [match_spec(sources[i], sources[i + 1], round_no, "W", i // 2 + 1)
                   for i in range(0, len(sources), 2)]
        result.extend(current)
        rounds.append(current)
        sources = [winner_source(match) for match in current]
        round_no += 1
    rounds[-1][0]["purpose"] = "w_final" if double else "final"
    if not double:
        if bronze and len(rounds) >= 2:
            result.append(match_spec(loser_source(rounds[-2][0]), loser_source(rounds[-2][1]), round_no, "P", 1, "bronze"))
        return result
    if len(rounds) == 1:
        lb_champion = loser_source(rounds[0][0])
    else:
        lb_round = 1
        first = rounds[0]
        previous = [match_spec(loser_source(first[i]), loser_source(first[i + 1]), lb_round, "L", i // 2 + 1)
                    for i in range(0, len(first), 2)]
        result.extend(previous)
        for r in range(1, len(rounds)):
            lb_round += 1
            wb_losers = list(reversed(rounds[r]))
            current = [match_spec(winner_source(previous[i]), loser_source(wb_losers[i]), lb_round, "L", i + 1)
                       for i in range(len(previous))]
            result.extend(current)
            previous = current
            if r < len(rounds) - 1:
                lb_round += 1
                previous = [match_spec(winner_source(current[i]), winner_source(current[i + 1]), lb_round, "L", i // 2 + 1)
                            for i in range(0, len(current), 2)]
                result.extend(previous)
        previous[0]["purpose"] = "l_final"
        lb_champion = winner_source(previous[0])
    final = match_spec(winner_source(rounds[-1][0]), lb_champion, round_no, "F", 1, "final")
    result.append(final)
    if reset:
        result.append(match_spec(winner_source(final), loser_source(final), round_no + 1, "F", 1, "reset"))
    return result


def placement(entries, crossing, start_rank=1):
    if crossing:
        if len(entries) != 4:
            raise EventError("四人交叉排位必须恰好4名。")
        a = match_spec(entry_source(entries[0]), entry_source(entries[3]), 1, "P", 1, "place_semi")
        b = match_spec(entry_source(entries[1]), entry_source(entries[2]), 1, "P", 2, "place_semi")
        return [a, b, match_spec(winner_source(a), winner_source(b), 2, "P", 1, "rank_%d" % start_rank),
                match_spec(loser_source(a), loser_source(b), 2, "P", 2, "rank_%d" % (start_rank + 2))]
    return [match_spec(entry_source(entries[i]), entry_source(entries[i + 1]), 1, "P", i // 2 + 1,
                       "rank_%d" % (start_rank + i)) for i in range(0, len(entries) - 1, 2)]
