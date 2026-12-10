# -*- coding: utf-8 -*-
"""配置选项定义（界面数据源）。

v8 变更：
- 删除「团体赛制模板」「交换场地」（与换边提示分冗余）「场地资源池」三项
- 增加「无限制单打/无限制双打」项目；出场锁定改为两选项，不锁定时追加修改权限
- 增加「计分方案」（追分制/独立计分制），每个阶段独立设置
每项字段：layer / module / name / code / type / options / default / note / meaning
- note：用户原始意见（保留存档，界面不显示）
- meaning：选项含义（界面在选项下方显示）
本模块只提供静态数据，不写库、不读配置。
"""
from __future__ import annotations

# 对局编排可选的对局类型（每个阶段「添加对局」时从中选）
GAME_TYPES = [
    "男子单打", "女子单打", "无限制单打",
    "男子双打", "女子双打", "混合双打", "无限制双打",
]

# 无限制项目：不限制参赛方性别（与后端硬编码的混双规则相反，仅作配置态保存）
UNRESTRICTED_GAMES = ("无限制单打", "无限制双打")

# 基础记分数值：v9 起由全局共用改为每个阶段各自一份。
# 这 4 项不在 23 项清单里，但作为阶段配置项参与保存/导出/导入。
BASIC_SCORING_DEFAULTS = {
    "base_step": "15",
    "switch_offset": "8",
    "last_weight": "1",
    "guess_step": "15",
}
BASIC_SCORING_ITEMS = [
    dict(code="base_step", name="每局新增分数", type="数值",
         options="输入正整数",
         meaning="追分制下每条对局累计目标增加的分数。独立计分制请设置每局目标分。"),
    dict(code="switch_offset", name="换边提示分", type="数值",
         options="输入正整数",
         meaning="提示裁判交换场地的分值；追分制按目标分推导，独立计分制直接使用该值。"),
    dict(code="last_weight", name="最后一项对局胜场权重", type="数值",
         options="输入正整数",
         meaning="独立计分的团体赛中，games 最后一项对局获胜的权重；不是 BO 最后一小局的权重。"),
    dict(code="guess_step", name="竞猜判定步长", type="数值",
         options="输入正整数",
         meaning="竞猜中率先新增多少分算预测成功。"),
]

ITEMS = [
    # ===== 第一层 全局基础 =====
    dict(layer="第一层 全局基础", module="全局赛事基础配置", name="赛事性质",
         code="tournament_mode", type="单选",
         options="单人赛（个人独立参赛）|团体赛（以队伍为单位参赛）",
         note="只保留单人赛和团体赛，当选中团体赛时开启项目与阵容",
         meaning="决定赛事以个人还是队伍为单位参赛，同时决定参赛名单的识别方式。"),

    # ===== 第二层 项目与阵容（并入赛制阶段页） =====
    dict(layer="第二层 项目与阵容", module="单项赛配置 individual_events", name="开设项目（仅团体赛）",
         code="sub_events", type="多选",
         options="男子单打|女子单打|无限制单打|男子双打|女子双打|混合双打|无限制双打",
         note="增加无限制单打和无限制双打，这两种不限制参赛方性别",
         meaning="团体赛包含的单打、双打项目，可多选。无限制单打/双打不限制参赛方性别；单人赛不涉及此项。"),
    dict(layer="第二层 项目与阵容", module="团体赛配置 team_event_config", name="每人每场团体对阵最多出场次数（0为不限）",
         code="team_player_rules.max_appearances", type="数值", default="2",
         options="输入整数（如 2 = 每人最多出场 2 次）",
         note="仅限制出场总次数，不限制是否参与两次双打",
         meaning="每场团体对阵分别计算；每条单打、双打项目各算一次出场，BO小局不重复计次。加赛也计入；0表示不限制。"),
    dict(layer="第二层 项目与阵容", module="团体赛配置 team_event_config", name="出场顺序是否锁定",
         code="team_player_rules.order_locked", type="单选",
         options="锁定（按固定顺序出场）|不锁定（可自由调整）",
         note="锁定=按固定顺序；不锁定=允许临时修改，此时再选由谁修改",
         meaning="锁定则按既定顺序出场；选择不锁定后，下方会出现「临时修改权限」再指定由队长还是裁判改人。"),
    dict(layer="第二层 项目与阵容", module="团体赛配置 team_event_config", name="未开赛项目改人权限",
         code="team_player_rules.order_change_by", type="单选", default="由队长修改",
         options="由队长修改|由裁判修改",
         note="仅当出场顺序选择“不锁定”时显示",
         meaning="出场顺序不锁定时，指定谁有权临时调整选手：队长或裁判。"),
    dict(layer="第二层 项目与阵容", module="团体赛配置 team_event_config", name="团体赛终止条件",
         code="team_match_termination", type="单选",
         options="见胜即止 Knockout Style|打满全场 Full Play",
         note="保留",
         meaning="团体赛何时结束：见胜即止（先达标即结束）或打满全场（所有场次都打完）。"),

    # ===== 第三层 赛制流水线 =====
    dict(layer="第三层 赛制流水线", module="阶段拓扑结构 stage_type", name="阶段类型",
         code="stage_type", type="单选",
         options="单循环赛 Round Robin|单败淘汰赛 Single Elimination|双败淘汰赛 Double Elimination|附加排位赛 Placement Matches",
         note="阶段类型的选项放在赛制阶段的第一个选项",
         meaning="本阶段采用的赛制，决定下方出现哪些子项：循环赛出分组/晋级，淘汰赛出签表/季军/回避，双败出总决赛重置。"),
    dict(layer="第三层 赛制流水线", module="阶段拓扑结构 stage_type", name="分组方式",
         code="grouping_method", type="单选",
         options="指定组数|指定每组人数（自动计算组数）|指定每组队伍数量（自动计算组数）",
         note="仅循环赛显示",
         meaning="可指定组数，或按个人赛每组人数、团体赛每组队伍数量自动计算组数。"),
    dict(layer="第三层 赛制流水线", module="阶段拓扑结构 stage_type", name="分组数量（指定组数时）",
         code="group_count", type="数值", default="1",
         options="输入正整数（如 4 = 分 4 组）",
         note="选「指定组数」后显示",
         meaning="选「指定组数」时在此填写组数；选另一种分组方式时不显示。"),
    dict(layer="第三层 赛制流水线", module="阶段拓扑结构 stage_type", name="每组人数（自动算组数）",
         code="players_per_group", type="数值", default="4",
         options="输入正整数（如 4 = 每组 4 人/队）",
         note="选「指定每组人数」后显示",
         meaning="选「指定每组人数」时在此填写每组人数，系统据此自动计算组数；选另一种分组方式时不显示。"),
    dict(layer="第三层 赛制流水线", module="阶段拓扑结构 stage_type", name="晋级名额",
         code="advancement_count", type="数值",
         options="每组前 N 名晋级（N=?）",
         note="仅循环赛显示；团体赛按队伍数计",
         meaning="循环赛每组的晋级名额，即每组前 N 名进入下一阶段；团体赛按队伍数计。"),
    dict(layer="第三层 赛制流水线", module="阶段拓扑结构 stage_type", name="签表大小",
         code="draw_size", type="数值", default="16",
         options="使用右侧上下按钮选择 2、4、8、16、32…",
         note="仅淘汰赛显示；改为手动输入数字",
         meaning="淘汰赛签表位数必须为不小于 2 的 2 的幂，多出的签位作为轮空。"),
    dict(layer="第三层 赛制流水线", module="阶段拓扑结构 stage_type", name="季军产生方式",
         code="third_place_match", type="单选",
         options="增设三、四名决赛|不设决赛（半决赛负者并列季军）",
         note="单败淘汰赛显示",
         meaning="淘汰赛是否增设三、四名决赛，或由半决赛负者并列季军。"),
    dict(layer="第三层 赛制流水线", module="阶段拓扑结构 stage_type", name="总决赛重置规则",
         code="grand_final_reset", type="单选",
         options="启用重置（败者组冠军需连赢两场）|不重置（总决赛一场定胜负）",
         note="仅双败淘汰赛显示",
         meaning="启用重置时，败者组冠军须先赢一场，再赢重置决赛；不重置时双方一场定胜负。"),
    dict(layer="第三层 赛制流水线", module="种子与抽签避让", name="首轮回避（淘汰赛）",
         code="avoidance_rules.knockout", type="单选",
         options="同小组出线选手首轮回避（如A1对B2）|同组出线分入上下半区，决赛才可能相遇|不回避",
         note="仅淘汰赛显示",
         meaning="淘汰赛首轮回避规则：同组出线者首轮不相遇，或分入上下半区决赛才可能相遇。"),
    dict(layer="第三层 赛制流水线", module="同分排名算法 tie_breaking_rules", name="国际标准级联规则",
         code="tie_breaking_rules.intl", type="级联",
         options="启用（总积分→Head-to-Head→净胜局→净胜分→抽签）|不启用",
         note="保留",
         meaning="同分时的国际标准排序：总积分→相互战绩→净胜局→净胜分→抽签。"),
    dict(layer="第三层 赛制流水线", module="同分排名算法 tie_breaking_rules", name="简化全算规则",
         code="tie_breaking_rules.simple", type="级联",
         options="启用（总胜场→总净胜局→总净胜分）|不启用",
         note="保留",
         meaning="同分时的简化排序：总胜场→总净胜局→总净胜分。"),

    # ===== 阶段计分规则（每个阶段独立设置） =====
    dict(layer="第三层 赛制流水线", module="阶段计分规则 scoring_rules", name="计分方案",
         code="scoring_scheme", type="单选", default="追分制（多局累计总分定胜负）",
         options="追分制（多局累计总分定胜负）|独立计分制（每局独立胜负）",
         note="计分规则部分缺少追分制方案，增加该选项；每阶段可不同",
         meaning="本阶段采用的计分方案：追分制按多局累计总分定胜负，独立计分制每小局独立计胜负。各阶段可分别设置。"),
    dict(layer="第三层 赛制流水线", module="阶段计分规则 scoring_rules", name="每项对局局制（BO）",
         code="best_of_sets", type="单选",
         options="1局定胜负（紧凑赛程）|三局两胜 BO3|五局三胜 BO5|七局四胜 BO7",
         note="保留",
         meaning="单场比赛的局制：1 局定胜负、三局两胜、五局三胜或七局四胜。"),
    dict(layer="第三层 赛制流水线", module="阶段计分规则 scoring_rules", name="每局目标分",
         code="points_per_set", type="单选", default="15分制",
         options="11分制|21分制|15分制|31分制|自定义分数（仅允许奇数）",
         note="保留",
         meaning="每局的目标分数，可选 11/21/15/31 分或自定义奇数分。"),
    dict(layer="第三层 赛制流水线", module="阶段计分规则 scoring_rules", name="平分与封顶",
         code="deuce_and_cap", type="单选",
         options="净胜2分，无封顶|净胜2分，最高N分封顶|无平分追分·金球制",
         note="保留；选择最高N分封顶时出现N分输入框",
         meaning="平分时的处理：净胜 2 分无封顶、净胜 2 分最高 N 分封顶，或金球制无平分。"),
    dict(layer="第三层 赛制流水线", module="阶段计分规则 scoring_rules", name="封顶分数 N",
         code="deuce_and_cap_n", type="数值", default="30",
         options="输入整数（如 30 = 29 平后 30 分封顶）",
         note="仅当平分与封顶选择最高N分封顶时显示",
         meaning="封顶分数 N，仅当选择「最高 N 分封顶」时填写。"),

    # ===== 第四层 运行与异常 =====
    dict(layer="第四层 运行与异常", module="异常与退赛处理", name="赛前弃权/迟到判负",
         code="walkover", type="单选",
         options="裁判页按钮判定（赛前弃权/迟到判负，系统不计时）|不启用",
         note="裁判页手动判定，系统不计时",
         meaning="赛前弃权或迟到判负的处理：由裁判在裁判页手动判定，系统不自动计时。"),
    dict(layer="第四层 运行与异常", module="异常与退赛处理", name="退出阶段或赛事的成绩处理",
         code="retirement", type="单选",
         options="清除已有成绩|保留已完赛成绩（未打判负）",
         note="保留",
         meaning="中途退赛的成绩处理：全部成绩清零，或保留已完赛成绩、未打场次判负。"),
]

# v10：排名方案互斥，自定义分数有独立输入。
ITEMS.extend([
    dict(layer="第一层 全局基础", module="竞猜设置", code="guess_enabled", name="是否开设比赛竞猜", type="单选",
         default="开设比赛竞猜", options="开设比赛竞猜|不开设比赛竞猜", meaning="关闭后不需要设置各阶段的竞猜判定方式与步长。"),
    dict(layer="第三层 赛制流水线", module="竞猜设置", code="guess_rule", name="竞猜判定方式", type="单选",
         default="按本局新增得分判定", options="按本局新增得分判定|按本局胜负判定", meaning="独立计分制可根据新增得分或该局胜负判定竞猜。追分制使用新增得分。"),
    dict(layer="第三层 赛制流水线", module="附加排位", code="placement_format", name="附加排位赛方案", type="单选",
         default="相邻名次排位（1对2、3对4…）", options="相邻名次排位（1对2、3对4…）|四人交叉排位（1对4、2对3）",
         meaning="相邻排位逐对确定相邻名次；四人交叉先分两场比赛，再由胜者与负者分别争所排名次。"),
    dict(layer="第三层 赛制流水线", module="排位赛", code="placement_source", name="排位赛参赛来源", type="单选",
         options="上一阶段各组出线者（争最终名次）|上一阶段半决赛负者（争季军）|上一阶段四分之一决赛负者（争第5至8名）",
         meaning="循环赛使用各组出线者；单败后可为半决赛负者或四分之一决赛负者补排名。"),
    dict(layer="第三层 赛制流水线", module="排位赛", code="placement_seeding", name="排位赛种子顺序", type="单选",
         options="小组名次→胜率→净胜分率→抽签|抽签确定种子顺序",
         meaning="多组出线者需要统一种子顺序；单败四分之一决赛负者通过抽签确定排位签位。"),
    dict(layer="第四层 运行与异常", module="赛事结束", code="end_confirm_count", name="整场赛事结束确认人数", type="确认人数",
         default="1", options="1|全体", meaning="从 1 人到所选判定身份的全体人员；全体人数由队长数或裁判名单推导。"),
    dict(layer="第三层 赛制流水线", module="最终名次", code="round_robin_final", name="冠亚季军产生方式", type="单选",
         options="直接比较各组成绩|出线后再比赛",
         meaning="单阶段循环赛可直接比较成绩；选择出线后再比赛会明确增加第二阶段。"),
    dict(layer="第三层 赛制流水线", module="最终名次", code="cross_group_ranking", name="跨组成绩比较规则", type="单选",
         options="胜率→净胜分率→抽签|总胜场→总净胜分→抽签（各组场次相同）",
         meaning="多个小组直接比较成绩时须明确统一排序规则；组规模不同时应使用胜率口径。"),
    dict(layer="第一层 全局基础", module="裁判设置", code="referee_source", name="裁判的选择", type="单选",
         default="由参赛选手作为裁判", options="由参赛选手作为裁判|单独设置裁判",
         meaning="选择由参赛选手兼任裁判，或另外设置独立裁判名单。"),
    dict(layer="第四层 运行与异常", module="赛事结束", code="match_end_decider", name="整场赛事结束确认方式", type="单选",
         default="由裁判判定", options="由裁判判定|由队长判定",
         meaning="指定整场赛事结束的确认人；单人赛固定由裁判判定，团体赛可选择裁判或队长。"),
    dict(layer="第三层 赛制流水线", module="同分排名", code="ranking_method", name="同分排名方式", type="单选",
         default="简化全算（总胜场→总净胜局→总净胜分）",
         options="国际级联（总积分→相互战绩→净胜局→净胜分→抽签）|简化全算（总胜场→总净胜局→总净胜分）",
         meaning="循环赛同分时采用的一套排序方式，只能选择一种。"),
    dict(layer="第三层 赛制流水线", module="阶段计分规则", code="custom_points", name="自定义目标分", type="数值", default="21",
         options="输入正奇数", meaning="选择自定义分数时使用的每局目标分。"),
])

# 执行合同 v4：新增选项的界面初始值仍由编辑器统一设为空白。
ITEMS.extend([
    dict(code="lineup_lock", name="出场人员锁定时点", type="单选",
         options="阵容发布后锁定|整场对阵开赛后锁定|对应项目开赛后锁定",
         meaning="项目顺序由对局列表固定；此项只决定人员何时不能再更换，已开赛项目始终锁定。"),
    dict(code="team_tie_policy", name="团体总胜场相同时的处理", type="单选",
         options="允许平局（仅循环赛）|加赛指定项目|净胜小局→净胜分→加赛指定项目",
         meaning="仅在常规项目的加权胜场可能相同时需要选择；淘汰和排位必须产生胜者。"),
    dict(code="team_tiebreak_event", name="加赛项目", type="单选", options="|".join(GAME_TYPES),
         meaning="加赛继承本阶段BO、目标分与平分封顶规则；加赛胜者赢得整场对阵，不使用末项权重。加赛出场也计入次数上限。"),
    dict(code="knockout_finish", name="本阶段淘汰赛结束目标", type="单选",
         options="打完整阶段后前N名晋级|剩余N名即结束并全部晋级",
         meaning="前者继续决出本阶段冠军，再取前N名；后者达到N名晋级者即结束，不额外比赛争冠军。"),
    dict(code="knockout_qualifiers", name="淘汰阶段晋级人数或队伍数", type="数值", default="2", options="输入2、4、8等2的幂",
         meaning="普通后续阶段接收的总人数或队伍数，至少2且不能超过本阶段规模；名次边界不得拆开并列名次。"),
    dict(code="group_assignment", name="参赛方分配到小组的方式", type="单选",
         options="随机均匀分组|组织者手动分组|种子蛇形分组（种子名单运行端录入）|全体同组",
         meaning="组数与规模保持前面的设置；具体分组结果在运行端生成或录入并保存，刷新页面不重新分组。"),
    dict(code="draw_method", name="淘汰签位编排方式", type="单选",
         options="随机抽签|组织者手动安排|两组交叉入签（A1对B2、B1对A2）|按上阶段成绩排签（1对2、3对4）|按上阶段成绩排签（1对4、2对3）",
         meaning="两组交叉只适用于前阶段两组各出线2名；两种成绩排签按上阶段名次与积分自动排种子，前者强弱早碰、后者强弱分开，均不手动填签位；具体签表由运行端保存。"),
    dict(code="points_win", name="循环赛获胜积分", type="数值", default="2", options="输入非负整数",
         meaning="每场对阵获胜一方的排名积分；独立计分的项目胜场权重不作为此项的乘数。"),
    dict(code="points_draw", name="循环赛平局积分", type="数值", default="1", options="输入非负整数",
         meaning="允许团体平局时双方各得的排名积分。"),
    dict(code="points_loss", name="循环赛正常失利积分", type="数值", default="1", options="输入非负整数",
         meaning="正常完成比赛但失利的一方获得的排名积分。"),
    dict(code="points_forfeit", name="循环赛弃权判负积分", type="数值", default="0", options="输入非负整数",
         meaning="弃权或退赛判负一方获得的排名积分；获胜方使用获胜积分。轮空不产生排名积分。"),
    dict(code="forfeit_stats", name="弃权及退赛判负的比分统计", type="单选",
         options="仅记胜负，不计净胜局与净胜分|按本阶段标准完胜比分统计",
         meaning="标准完胜：独立计分按所需胜局数、每小局目标分对0；追分按全部接力段目标对0。不生成真实得分流水，竞猜按异常政策处理。"),
    dict(code="retirement_scope", name="退出赛事的成绩影响范围", type="单选",
         options="仅当前阶段|整场赛事",
         meaning="将前面的清除或保留成绩政策应用于当前阶段或所有阶段；已产生的后续参赛资格必须重新核验。"),
    dict(code="guess_exception_policy", name="竞猜遇到弃权、退赛或取消", type="单选",
         options="作废并返还竞猜积分|按裁定胜方结算（无裁定胜方则作废）",
         meaning="存在有效裁定胜方时可按裁定结算；否则作废并返还积分。正常赛果更正须重算，不能重复发放积分。"),
    dict(code="switch_scope", name="换边提示适用小局", type="单选",
         options="每小局|仅决胜小局|每个追分段",
         meaning="BO多小局可选每小局或仅第3/5/7局提示；BO1固定每小局，追分固定每个接力段，无需重复选择。此项仅提示换边，不决定场地。"),
])

NONNEGATIVE_CODES = {"team_player_rules.max_appearances", "points_win", "points_draw", "points_loss", "points_forfeit"}
NEW_STAGE_CODES = ("lineup_lock", "team_player_rules.max_appearances", "team_player_rules.order_change_by",
                   "team_match_termination", "team_tie_policy", "team_tiebreak_event", "knockout_finish", "knockout_qualifiers",
                   "group_assignment", "draw_method", "points_win", "points_draw", "points_loss", "points_forfeit", "switch_scope")
NEW_GLOBAL_CODES = ("forfeit_stats", "retirement_scope", "guess_exception_policy")
for _item in ITEMS:
    _item.setdefault("layer", "第四层 运行与异常" if _item["code"] in NEW_GLOBAL_CODES else "第三层 赛制流水线")
    _item.setdefault("module", "执行规则")

LAYER_ORDER = [
    "第一层 全局基础", "第二层 项目与阵容", "第三层 赛制流水线", "第四层 运行与异常",
]


def items_by_layer(layer: str):
    return [it for it in ITEMS if it["layer"] == layer]


def choices(item: dict) -> list[str]:
    return [c.strip() for c in item["options"].split("|") if c.strip()]
