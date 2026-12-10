"""赛事直播源：只解析 B 站直播间的播放地址，不代理任何视频流量。

设计约束：
  * 服务端只向 B 站 API 发几 KB 的取址请求，拿到 m3u8/flv 直链后交给浏览器；
  * 真正占带宽的音视频分片由观众浏览器直连 B 站 CDN（bilivideo.com），
    本服务器不转发、不落盘、不缓存任何视频数据；
  * B 站 API 对携带浏览器 Origin 的请求返回 403，故取址只能在服务端完成；
  * 房间号由组织者在后台赛事页配置，观众不能传入任意房间号，避免本服务被当成公共代理。

本模块不依赖 Flask，只做纯解析 + 进程内短时缓存，便于单元测试注入 fetcher。
"""
from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

from .errors import EventError

API = "https://api.live.bilibili.com"
ROOM_INIT = API + "/room/v1/Room/room_init?id={room}"
PLAY_URL = API + "/room/v1/Room/playUrl?cid={cid}&qn={qn}&platform={platform}"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"
REFERER = "https://live.bilibili.com/"

# 取址结果缓存 TTL（秒）。直播源地址本身带签名和过期时间，短缓存只用于避免刷新时反复打 API。
CACHE_TTL = 30
ROOM_RE = re.compile(r"^\d{1,12}$")
# 分享链接解析：B站直播间 URL 与 b23.tv 短链（短链需服务端跟随一次重定向）
LIVE_URL_RE = re.compile(r"live\.bilibili\.com/(\d{1,12})")
B23_RE = re.compile(r"^https?://b23\.tv/[A-Za-z0-9]+/?(?:\?.*)?$", re.I)

# platform=h5 -> HLS(m3u8)，前端 hls.js 直接播放；web -> http-flv，保留给未来 flv.js 使用。
PLATFORMS = ("h5", "web")
QUALITIES = (80, 150, 250, 400, 10000)

# 进程内缓存：key=(真实房间号, platform, qn) -> (过期时间戳, 结果 dict)
_CACHE: dict[tuple, tuple[float, dict]] = {}

# 按场地绑定的直播画面：每场赛事最多 12 路，场地号与裁判填写的内容对应。
MAX_FEEDS = 12
COURT_MAX = 20
LABEL_MAX = 40
# 前台按配置顺序称呼叫「第一现场 / 第二现场…」，避免直接把场地号当成直播间名展示。
SCENE_NAMES = ("第一现场", "第二现场", "第三现场", "第四现场", "第五现场", "第六现场",
               "第七现场", "第八现场", "第九现场", "第十现场", "第十一现场", "第十二现场")


def scene_name(index: int) -> str:
    """第 N 路画面在前台的显示名（按后台配置顺序，从 1 开始）。"""
    if 1 <= index <= len(SCENE_NAMES):
        return SCENE_NAMES[index - 1]
    return "第%d现场" % index


def normalize_court(value) -> str:
    """规范化后台填写的场地号：全角转半角、去空白，限制 1～20 字。"""
    court = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or ""))).strip()
    if not court or len(court) > COURT_MAX:
        raise EventError("场地号须为1～20个字符。", 400)
    return court


def court_key(value) -> str:
    """场地比较键：全角转半角、忽略大小写与空白。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or ""))).strip().lower()


def courts_match(a, b) -> bool:
    """判断裁判录入的场地与直播绑定场地是否一致。

    先做规范化全等比较；再退一步比较其中的数字序列，使「1」「1号场地」「１号场地」
    视为同一场地。两边都没有数字时不做模糊匹配，避免误绑定 A/B 之类文字场地。
    """
    left, right = court_key(a), court_key(b)
    if not left or not right:
        return False
    if left == right:
        return True
    left_digits, right_digits = re.findall(r"\d+", left), re.findall(r"\d+", right)
    return bool(left_digits and left_digits == right_digits)


def find_feed(feeds, court: str) -> dict | None:
    """先按规范化场地号精确选画面，再退到数字模糊匹配，避免近似场地串错画面。"""
    key = court_key(court)
    if not key:
        return None
    for feed in feeds:
        if court_key(feed.get("court", "")) == key:
            return feed
    for feed in feeds:
        if courts_match(feed.get("court", ""), court):
            return feed
    return None


def normalize_label(value) -> str:
    label = str(value or "").strip()
    if len(label) > LABEL_MAX:
        raise EventError("画面备注不能超过40字。", 400)
    return label


def default_fetcher(url: str, timeout: float = 5.0) -> dict:
    """服务端取址请求。刻意不带 Origin（B 站对浏览器跨域请求返回 403）。"""
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": REFERER})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def normalize_room(value) -> str:
    """校验并规范化房间号：只接受 1～12 位纯数字（短号或真实号均可）。"""
    room = str(value or "").strip()
    if not ROOM_RE.match(room):
        raise EventError("B站房间号必须是 1～12 位数字。", 400)
    return room


class _RedirectStop(urllib.request.HTTPRedirectHandler):
    """在第一次 302 时截取 Location 并停止，避免下载直播页面本体。"""
    def __init__(self):
        self.location = None

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.location = newurl
        return None  # 返回 None 让 opener 抛出 HTTPError，不再跟随


def _default_shortlink_fetcher(url: str, timeout: float = 5.0) -> str:
    """把 b23.tv 短链跟随一次重定向，返回目标 URL（含真实房间号）。"""
    handler = _RedirectStop()
    opener = urllib.request.build_opener(handler)
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        # 302 被主动截断时 opener 抛 HTTPError，Location 已由 handler 记录；
        # 少数服务端直接返回 3xx 时改从响应头兜底读取。
        if not handler.location and exc.headers:
            handler.location = exc.headers.get("Location") or ""
    except (urllib.error.URLError, OSError, TimeoutError):
        return ""  # 网络不可达交给 parse_room 转成可读校验错误，不冒泡成 500
    return handler.location or ""


def parse_room(value, fetcher: Callable[[str], str] | None = None) -> str:
    """从用户粘贴的内容里解析房间号，返回 1～12 位纯数字。

    支持三种输入：
      1. 纯数字房间号（短号或真实号）；
      2. 直播间完整链接 https://live.bilibili.com/7076317?...；
      3. b23.tv 分享短链 https://b23.tv/s6BLkot（服务端跟随一次重定向取号）。

    只做「输入解析」，不访问 B站取流 API；短链解析用注入的 fetcher 便于测试。
    """
    text = str(value or "").strip()
    if not text:
        return ""
    if ROOM_RE.match(text):
        return text
    match = LIVE_URL_RE.search(text)
    if match:
        return match.group(1)
    if B23_RE.match(text):
        try:
            target = (fetcher or _default_shortlink_fetcher)(text)
        except EventError:
            raise
        except Exception:
            target = ""  # 短链解析的任何网络异常都转成可读校验错误，不冒泡成 500
        match = LIVE_URL_RE.search(target or "")
        if match:
            return match.group(1)
        raise EventError("分享链接暂时无法解析，请改用 live.bilibili.com 直播间完整链接或纯数字房间号，或稍后重试。", 400)
    raise EventError("请填写 B站房间号，或粘贴 live.bilibili.com / b23.tv 的直播分享链接。", 400)


def _resolve_real_room(room: str, fetcher: Callable[[str], dict]) -> tuple[str, int, str]:
    """把短号换成真实房间号，并返回直播状态与标题。room_init 对真实号也适用。"""
    data = fetcher(ROOM_INIT.format(room=urllib.parse.quote(room))) or {}
    if data.get("code") != 0 or not isinstance(data.get("data"), dict):
        raise EventError("无法获取该 B站直播间信息，请检查房间号是否正确。", 400)
    info = data["data"]
    real = str(info.get("room_id") or room)
    if not ROOM_RE.match(real):
        raise EventError("B站返回的房间号无效。", 400)
    return real, int(info.get("live_status") or 0), str(info.get("title") or "")


def to_real_room(room: str, fetcher: Callable[[str], dict] | None = None) -> str:
    """把短号转成真实房间号（官方 iframe 的 cid 只接受真实号）。

    失败时抛 EventError；调用方按需降级保留原值。fetcher 可注入以便测试不触网。
    """
    return _resolve_real_room(normalize_room(room), fetcher or default_fetcher)[0]


def _extract_url(data: dict, platform: str) -> str | None:
    """从 playUrl 响应中取出第一条直链。h5 返回 durl[].url(m3u8)，web 返回 flv。"""
    if data.get("code") != 0 or not isinstance(data.get("data"), dict):
        return None
    durl = data["data"].get("durl") or []
    for item in durl:
        url = item.get("url") if isinstance(item, dict) else None
        if isinstance(url, str) and url.startswith("https://"):
            return url
    return None


def resolve_source(room: str, platform: str = "h5", qn: int = 10000,
                   fetcher: Callable[[str], dict] | None = None,
                   now_fn: Callable[[], float] | None = None) -> dict:
    """返回可直接交给播放器的直播源描述；不含任何视频字节。

    返回结构：{room, real_room, live_status, live, title, platform, url, expires_in}
    未开播（live_status=0）时 url 为 None，前端据此显示"未开播"。
    """
    room = normalize_room(room)
    if platform not in PLATFORMS:
        raise EventError("不支持的直播流格式。", 400)
    qn = int(qn) if qn in QUALITIES else 10000
    fetcher = fetcher or default_fetcher
    now_fn = now_fn or time.time

    real, status, title = _resolve_real_room(room, fetcher)
    live = status == 1  # 1=直播中；2=轮播；0=未开播
    result = {"room": room, "real_room": real, "live_status": status, "live": live,
              "title": title, "platform": platform, "url": None, "expires_in": CACHE_TTL}
    if not live:
        return result

    key = (real, platform, qn)
    cached = _CACHE.get(key)
    if cached and cached[0] > now_fn():
        result["url"] = cached[1]["url"]
        return result

    data = fetcher(PLAY_URL.format(cid=urllib.parse.quote(real), qn=qn, platform=platform)) or {}
    url = _extract_url(data, platform)
    if url:
        _CACHE[key] = (now_fn() + CACHE_TTL, {"url": url})
    result["url"] = url
    return result


def clear_cache() -> None:
    """清空取址缓存（测试与手动刷新用）。"""
    _CACHE.clear()


def matchup_for(view: dict, court: str) -> dict | None:
    """从赛事只读视图中找出该场地正在进行的项目及其比分。"""
    for game in view.get("schedule_live") or []:
        project = game.get("project") or {}
        if not courts_match(project.get("court", ""), court):
            continue
        match = game.get("match") or {}
        display = project.get("score_display") or {}
        current = display.get("current") or {}
        score_a, score_b = current.get("score_a", 0), current.get("score_b", 0)
        # 从有效逐分记录的末尾计数，承接分与已撤销的得分不计入连得分。
        streak_side, streak_count = None, 0
        for rally in reversed(current.get("rallies") or []):
            side = rally.get("side")
            if side not in ("a", "b") or (streak_side and side != streak_side):
                break
            streak_side = side
            streak_count += 1
        meta = []
        if current.get("number"):
            meta.append("第%s小局" % current["number"])
        if not display.get("chase") and (display.get("best_of") or 0) > 1:
            meta.append("小局比分 %s:%s" % (display.get("wins_a", 0), display.get("wins_b", 0)))
        is_team = bool(view.get("is_team_event"))
        # 团体赛显示本局出场队员（已发布的 display_lineup_*，未发布时为空）；
        # 个人赛的参赛者姓名就是 label_a/label_b，不再额外列队员，避免重复。
        members_a = [str(name) for name in (project.get("display_lineup_a") or [])] if is_team else []
        members_b = [str(name) for name in (project.get("display_lineup_b") or [])] if is_team else []
        return {"label_a": project.get("label_a") or match.get("label_a") or "待定",
                "label_b": project.get("label_b") or match.get("label_b") or "待定",
                "members_a": members_a, "members_b": members_b, "is_team": is_team,
                "score_a": score_a, "score_b": score_b,
                "streak": {"side": streak_side, "count": streak_count},
                "break_started_at": current.get("break_started_at"),
                "score_line": "%s : %s" % (score_a, score_b),
                "meta": " · ".join(meta), "kind": project.get("kind", ""),
                "sequence": project.get("sequence", 1), "court": project.get("court") or "",
                "state": display.get("state_label", "进行中"),
                "match_id": match.get("id", ""), "project_id": project.get("id", "")}
    return None


def results_for(view: dict, court: str) -> list[dict]:
    """仅返回该场地已正式结束且有明确胜方的项目，不把暂停或断流当作结束。"""
    results = []
    for stage in view.get("stages") or []:
        for match in stage.get("schedule_matches") or []:
            for project in match.get("projects") or []:
                display = project.get("score_display") or {}
                winner = display.get("winner")
                adjudicated = (match.get("state") == "finished" and match.get("result_kind") in ("forfeit", "withdrawn")
                               and project.get("state") == "void" and bool(match.get("winner"))
                               and match.get("winner") in (match.get("entry_a"), match.get("entry_b")))
                if adjudicated:
                    winner = "a" if match["winner"] == match["entry_a"] else "b"
                if (not adjudicated and project.get("state") != "finished") or winner not in ("a", "b"):
                    continue
                if not courts_match(project.get("court", ""), court):
                    continue
                results.append({"project_id": project["id"], "match_id": match["id"],
                                "winner": winner,
                                "winner_name": project.get("label_" + winner) or match.get("label_" + winner) or "待定",
                                "members": list(project.get("display_lineup_" + winner) or []) if view.get("is_team_event") else [],
                                "kind": project.get("kind", ""), "court": project.get("court", ""),
                                "adjudicated": adjudicated, "result_kind": match.get("result_kind", "played") if adjudicated else "played"})
    return results


def series_for(view: dict, court: str) -> list[dict]:
    series = []
    for stage in view.get("stages") or []:
        for match in stage.get("schedule_matches") or []:
            for project in match.get("projects") or []:
                display = project.get("score_display") or {}
                if display.get("chase") or (display.get("best_of") or 1) <= 1 or not courts_match(project.get("court"), court):
                    continue
                series.append({"project_id": project["id"], "match_id": match["id"], "state": project["state"],
                               "best_of": display["best_of"], "wins_a": display.get("wins_a", 0), "wins_b": display.get("wins_b", 0),
                               "sets": [dict(number=s["number"], score_a=s["score_a"], score_b=s["score_b"],
                                             winner="a" if s["score_a"] > s["score_b"] else "b")
                                        for s in project.get("sets", []) if s["state"] == "finished" and s["score_a"] != s["score_b"]]})
    return series


def context(view: dict, court: str = "") -> dict:
    """组装直播页所需的场地画面、对阵与比分上下文；不含任何 Flask 依赖。

    court 为空时优先选中当前有比赛进行中的画面，否则取第一个画面；
    传入场地号时只选匹配的画面，找不到则返回未配置态，绝不静默换成别的画面。
    """
    # 只认后台按场地绑定的画面；旧版 er_events.live_room 仅作历史数据保留，不再驱动直播功能。
    feeds = [dict(feed) for feed in (view.get("live_feeds") or [])]
    for index, feed in enumerate(feeds, 1):
        feed["kind"] = "feed"
        feed["display"] = scene_name(index)
    requested = normalize_court(court) if str(court or "").strip() else ""
    selected = None
    if requested:
        selected = find_feed([item for item in feeds if item["court"]], requested)
    elif feeds:
        selected = next((item for item in feeds if item["court"] and matchup_for(view, item["court"])), None) or feeds[0]
    matchup = matchup_for(view, selected["court"]) if selected and selected.get("court") else None
    if selected and matchup:
        title = "%s · %s 对 %s" % (selected["court"], matchup["label_a"], matchup["label_b"])
    elif selected and selected.get("court"):
        title = "%s · 暂无进行中的比赛" % selected["court"]
    else:
        title = "本赛事尚未配置直播源"
    results = results_for(view, selected["court"]) if selected else []
    return {"feeds": feeds, "selected": selected, "matchup": matchup, "results": results, "result_schema": 2,
            "series": series_for(view, selected["court"]) if selected else [], "title": title,
            "requested_court": requested, "revision": view.get("revision", 0)}
