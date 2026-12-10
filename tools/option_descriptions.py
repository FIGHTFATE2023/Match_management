"""根据当前选项和前置设置生成解释。"""
import config_options as O
import config_dependencies as D

EXPLANATIONS = {
    "lineup_lock": ("发布阵容后即锁定人员；发布前由队长编排，发布后不能通过临时改人绕过锁定。", "本场团体对阵开赛前，可由所选角色修改人员；任一项目开赛后整场阵容锁定。", "每个项目在自身开赛时锁定，尚未开赛的项目仍可由所选角色改人；不能改变项目顺序。"),
    "team_tie_policy": ("常规项目全部打完后加权胜场相同则记为平局；仅循环赛允许，双方按平局积分记分。", "加权胜场相同即加赛下方指定项目，加赛胜者赢得整场对阵。", "加权胜场相同先比全部已打小局的净胜小局数，再比净胜分；仍相同加赛指定项目。"),
    "knockout_finish": ("继续进行到本阶段冠军产生，再取前N名；同轮并列名次不能拆开，实际签表无法唯一选取时禁止发布。", "每次实际淘汰后检查剩余未出局人数，达到N即结束；这些人全部晋级，本阶段不再额外争夺冠亚军。"),
    "group_assignment": ("运行端随机均匀分配参赛方并保存抽签结果，刷新不重新分组。", "组织者在运行端手动分配参赛方；各组人数仍须满足前面确定的规模。", "种子序号按A到末组再折返A的蛇形顺序分配，非种子随机补齐；实际种子名单在运行端录入。", "所有参赛方进入同一个循环组，不需要另选随机或手动分组。"),
    "draw_method": ("运行端随机抽签并保存结果，同时满足已选回避要求，空签不产生比赛成绩。", "组织者在运行端手动安排签位，发布前须检查人数、轮空和已选回避要求。", "仅上阶段两组各出线2名时适用：A1对B2、B1对A2形成两场半决赛。", "按上阶段成绩自动排种子，相邻配对：第1对第2、第3对第4，强者更早相遇；排序依据为小组名次→积分→胜场→净胜局→净胜分，同分沿用上阶段抽签顺序，不手动填签位。", "按上阶段成绩自动排种子，交叉配对：第1对最后一名、第2对倒数第二名，强弱分开、决赛前不相遇；排序依据同上，不手动填签位。"),
    "retirement_scope": ("只对退出时所在阶段应用清除或保留成绩政策，已结束的前阶段成绩保留。", "对所有阶段应用清除或保留成绩政策；已产生的晋级资格和后续比赛必须重新核验。"),
    "forfeit_stats": ("异常对阵只记胜负、排名积分和胜率场次，不计净胜小局、净胜分和得失分比率；不伪造得分流水。", "独立计分按所需胜局数、各小局目标分对0统计；追分按全部接力段目标对0统计。仅作为统计成绩，不生成真实得分流水。"),
    "guess_exception_policy": ("竞猜对象因弃权、退赛或取消无法正常完赛时，作废并返还相应竞猜积分。", "存在正式裁定胜方时按该胜方结算；没有裁定胜方则作废返还积分。成绩更正必须冲正旧结算，不能重复发分。"),
    "switch_scope": ("BO中的每一小局在到达换边提示分时提示一次，不改变场地编号。", "仅BO3第3小局、BO5第5小局或BO7第7小局到达提示分时提醒；提前结束不触发。", "每条接力段以该段目标起点加换边提示分作为累计提示分，不重置比分。"),
    "guess_enabled": ("开放比赛竞猜，并在每个阶段设置适用的竞猜判定规则。", "整场赛事不开设竞猜，所有阶段均无需填写竞猜判定步长。"),
    "guess_rule": ("独立计分以BO中的每个小局为竞猜对象；该小局率先新增指定分数的一方成功，需填写步长。追分按每条接力段计算。", "以BO中的每个小局最终胜负判定竞猜，不是整项BO对局的胜负；裁判确认小局后结算，无需步长。"),
    "placement_format": ("按种子顺序两两配对，分别确定相邻名次；奇数最后一名保留对应名次。", "仅适用于4名排位参赛方：1对4、2对3先比赛，胜者与负者分别争对应名次。"),
    "placement_source": ("使用上一循环阶段各组明确出线的参赛方；单组沿用排名，多组且超过2名时需选择统一种子规则。", "仅适用于单败后补季军：上一阶段至少4名实际参赛方，取两名半决赛负者；冠亚军不变。", "仅适用于单败后补第5至8名：上一阶段至少8名实际参赛方，取四名四分之一决赛负者；冠亚军不变，半决赛负者并列季军。"),
    "placement_seeding": ("先按小组名次（数字小者在前），再比胜率、净胜分率，仍相同则抽签。胜率=胜场数÷已完成比赛数，净胜分率=（总得分−总失分）÷（总得分＋总失分），分母为0记0。", "所有排位参赛方抽签取得不重复的种子序号，再按所选排位方案比赛。"),
    "round_robin_final": ("不增加比赛。单组按组内排名，多组按下方跨组规则将全部参赛方统一排序，前三名为冠亚季军。", "立即增加第二阶段，保留当前已填设置；第一阶段填写每组出线名额，第二阶段另行选择赛制与计分规则。"),
    "cross_group_ranking": ("先比较胜场数÷已完成比赛数，再比较（总得分−总失分）÷（总得分＋总失分），仍相同则抽签；分母为0时该比率记0。不同小组的对手强弱差异不会被此规则消除。", "先比较总胜场，再比较总得分−总失分，仍相同则抽签；仅适用于各组循环场次相同的情况。"),
    "referee_source": ("参赛选手兼任裁判，裁判候选范围来自参赛名单，无需另填裁判名单。", "使用单独维护的裁判名单，请在下方逐行填写裁判姓名；参赛选手不会自动获得裁判资格。"),
    "match_end_decider": ("整场赛事是否结束由裁判确认，队长不负责此项确认。", "整场赛事是否结束由参赛队伍的队长确认；此方式仅适用于团体赛。"),
    "tournament_mode": ("按个人统计参赛规模，每名选手占一个参赛名额；导入个人名单时会自动选择此项。", "按队伍统计参赛规模，队员人数不等于参赛队伍数；导入队伍名单时会自动选择此项。"),
    "stage_type": ("每组参赛方相互交手，再按本阶段排名规则选出晋级者。", "输一场即被淘汰，获胜者进入下一轮；签表可包含轮空。", "分为胜者组和败者组，通常累计两次失利后出局；总决赛按重置规则处理。", "安排额外比赛确定名次；对局及其顺序由本阶段列表指定。"),
    "grouping_method": ("由你指定组数，系统按本阶段参赛规模计算每组人数范围。", "由你指定每组人数上限，系统计算需要的组数，并尽量均匀分组。", "由你指定每组队伍数量上限，系统计算组数并均匀分配队伍。"),
    "third_place_match": ("两名半决赛负者另打一场，决定第三、第四名。", "不另打季军赛，两名半决赛负者并列第三名。"),
    "grand_final_reset": ("败者组冠军先赢总决赛后，双方再打一场重置决赛；胜者组冠军首场获胜即可夺冠。", "双方只打一场总决赛，获胜者直接夺冠。"),
    "avoidance_rules.knockout": ("同一小组晋级者不会在淘汰赛首轮相遇，后续轮次仍可能相遇。", "同一小组至多2名出线者分入不同半区，仅决赛可能相遇；超过2名不提供此选项。", "不按来源小组限制签位，仍按选择的抽签或手动编排方式安排。"),
    "ranking_method": ("先按下方胜、平、负、弃权赋分求总积分；同分者相互战绩只取同分集合内部比赛，再比该集合净胜小局、净胜分，仍相同抽签，不递归重算子集合。", "依次比较全组总胜场、总净胜小局、总净胜分，完全相同则抽签，不使用队名或录入顺序裁定。"),
    "scoring_scheme": ("比分跨对局继承，每条对局的累计目标依次增加一个步长。", "每条对局从 0:0 开始，分别判定胜负，不继承上一条对局的比分。"),
    "best_of_sets": ("一局决定本场对局胜负。", "本场对局最多打三局，先赢两局者获胜。", "本场对局最多打五局，先赢三局者获胜。", "本场对局最多打七局，先赢四局者获胜。"),
    "points_per_set": ("每局目标为 11 分，结束条件还受平分和封顶规则影响。", "每局目标为 21 分，结束条件还受平分和封顶规则影响。", "每局目标为 15 分，结束条件还受平分和封顶规则影响。", "每局目标为 31 分，结束条件还受平分和封顶规则影响。", "在下方填写正奇数作为本阶段每局目标分。"),
    "deuce_and_cap": ("达到目标后还须领先两分才能结束，不设置最高分。", "原则上须领先两分；达到下方设置的封顶分时，领先一分也可结束。", "先到目标分即获胜，无需领先两分。"),
    "walkover": ("由裁判手动判定赛前弃权或迟到判负，不自动计时。", "不启用赛前弃权和迟到判负按钮；不影响中途退赛成绩规则。"),
    "retirement": ("在下方指定的影响范围内清除退赛者已有成绩；后续资格必须重新核验。", "在指定影响范围内保留已完成对阵的成绩，尚未完成的对阵按下方判负统计规则处理。"),
}


def meaning(item, value, app=None, index=None):
    code = item["code"]
    if code == "team_match_termination" and value:
        return ("按各项目胜场加权合计；当领先权重超过所有未打项目的总权重时即结束，其余项目标记无需进行。" if value.startswith("见胜") else "按顺序完成全部常规项目，再以项目胜场加权合计判定整场胜负；总胜场相同按平局处理规则执行。")
    if code == "team_player_rules.order_change_by" and value:
        return value + "尚未锁定的项目人员；不能更改任何已经开赛的项目，项目顺序始终按对局列表。"
    if app is not None and index is not None and code == "placement_format" and value:
        return D.outcome_text(app, index)
    if code == "end_confirm_count" and app is not None:
        total = D.confirmation_pool(app)
        return (f"需要全部 {total} 人分别确认后赛事才结束。" if value == "全体" and total else f"需要 {value} 位有权判定的人员分别确认；全体人数为 {total or '待识别'}。")
    if code == "grouping_method" and app is not None:
        if value == "指定组数":
            return "填写小组数量，系统按参赛规模计算各组具体人数或队伍数量。"
        unit = "队伍数量" if "团体" in app._event_mode_value() else "人数"
        return f"填写每组{unit}上限，系统自动计算组数并均匀分配。"
    if app is not None and index is not None and not D.positive(value) and code in ("group_count", "players_per_group", "advancement_count", "draw_size"):
        context = D.stage_context(app, index)
        limit = context["min_size"] if code == "advancement_count" else context["available"]
        return ("待选择：可选 2、4、8、16…，且须容纳本阶段全部参赛方。" if code == "draw_size" else f"待确定：可选择 1～{limit}。" if limit else "请先确定本阶段参赛规模，再填写数量。")
    options = O.choices(item)
    if code in EXPLANATIONS and value in options:
        if code == "stage_type" and app is not None and index is not None and D.is_final(app, index) and value == D.RR:
            return "本阶段先进行循环比赛，再按下方的最终名次方案确定冠亚季军，不向下一阶段晋级。"
        if code == "stage_type" and app is not None and index is not None and value == D.PLACEMENT:
            return "附加排位赛仅用于最后阶段。循环赛后可由出线者争最终名次；单败后可为指定负者补季军或第5至8名，前阶段已经产生的冠亚军保留。"
        return EXPLANATIONS[code][options.index(value)]
    if not str(value).strip():
        return "请填写或选择后查看对应说明。"
    unit = "队" if app and "团体" in app._event_mode_value() else "人"
    number = D.positive(value)
    numeric = {
        "team_player_rules.max_appearances": "每人每场团体对阵不限制出场项目次数，双打仍须两名不同队员。" if str(value) == "0" else f"每人每场团体对阵最多出场{value}项，含可能的加赛；BO小局不重复计次。",
        "knockout_qualifiers": f"本阶段输出{value}{unit}进入下一阶段；普通后续阶段必须至少2名参赛方。",
        "points_win": f"每场对阵获胜获得{value}个排名积分，不乘以项目胜场权重。",
        "points_draw": f"每场平局双方各获得{value}个排名积分。",
        "points_loss": f"正常完成对阵但失利者获得{value}个排名积分。",
        "points_forfeit": f"弃权或退赛判负者获得{value}个排名积分，获胜方仍使用获胜积分。",
        "group_count": f"本阶段分为 {value} 个小组。",
        "players_per_group": f"每组最多安排 {value}{unit}，实际组数按本阶段参赛规模计算。",
        "advancement_count": f"每组排名前 {value} 的参赛方进入下一阶段。",
        "draw_size": f"签表共有 {value} 个位置，多于实际参赛数的位置作为轮空。",
        "base_step": f"每条对局累计目标增加 {value} 分，例如首条 {value} 分，第二条 {number * 2 if number else '待确认'} 分。",
        "switch_offset": f"本阶段换边提示使用 {value} 分；追分制在各对局起始目标上增加该值。",
        "last_weight": f"最后一条对局获胜折算为 {value} 个胜场。",
        "guess_step": f"本局率先新增 {value} 分的参赛方为竞猜成功方。",
        "custom_points": f"本阶段每局目标为 {value} 分，须填写正奇数。",
        "deuce_and_cap_n": f"本阶段最高打到 {value} 分，先到该分数者获胜。",
    }
    result = numeric.get(code, item.get("meaning", ""))
    if app and index is not None and code in ("group_count", "players_per_group", "advancement_count", "draw_size"):
        result += " " + D.context_text(app, index)
    return result
