"""项目配色：沿用原版三种项目颜色，其余项目使用独立的柔和颜色。"""
from hashlib import sha256


GAME_COLORS = {
    "混合双打": "#8ec5ff", "男子双打": "#9ce0b2", "男子单打": "#f0cf85",
    "女子单打": "#c5afe5", "女子双打": "#e1abc7",
    "无限制单打": "#dda98d", "无限制双打": "#8dcacb",
}


def game_colors(kinds):
    colors = {kind: GAME_COLORS[kind] for kind in kinds if kind in GAME_COLORS}
    used = set(GAME_COLORS.values())
    for kind in sorted(set(kinds) - colors.keys()):
        # 新增配置项目无需修改模板；稳定生成柔和色，并避开已有项目色。
        digest = sha256(kind.encode("utf-8")).digest()
        channels = [145 + value % 80 for value in digest[:3]]
        color = "#%02x%02x%02x" % tuple(channels)
        while color in used:
            channels[0] = 145 + (channels[0] - 144) % 80
            color = "#%02x%02x%02x" % tuple(channels)
        colors[kind] = color
        used.add(color)
    return colors
