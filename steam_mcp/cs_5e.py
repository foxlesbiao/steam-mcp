"""5E 平台战绩（纯 HTTP，不开浏览器）。

为什么能不用浏览器：5E 有两道门，只有第一道挡网页。
    ① 网页 arena.5eplay.com  阿里云 WAF（acw_sc__v2）  ← 只挡页面
    ② API  gate.5eplay.com   网关签名（x-ca-signature）← 算对就能过

签名算法（阿里云 API 网关）：
    StringToSign = HTTPMethod \n Accept \n Content-MD5 \n Content-Type \n Date \n Headers \n PathAndParameters
    Signature    = base64(HMAC-SHA256(secret, StringToSign))

两个易错点：
  · Content-MD5 是 base64(MD5(body))，不是 body 的 base64
  · GET/DELETE 的 Content-Type 必须为空串

secret 是前端硬编码的，取一次永久有效，不随会话变化。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from . import http

HOST = "https://gate.5eplay.com"
BASE = "/cranenew/http/api"
SECRET = "28137ed61f21705e2cddf498e22fae8f"
X_CA_KEY = "5eplay"
ACCEPT = "application/json, text/plain, */*"
UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)


def _sign(path: str, params: dict, headers: dict,
          method: str = "GET", body: str | None = None) -> dict:
    clean = {k: v for k, v in params.items() if v is not None}
    qs = "?" + "&".join(f"{k}={clean[k]}" for k in sorted(clean)) if clean else ""
    signed = sorted([k for k in headers if k.lower() not in ("accept", "content-type")],
                    key=str.lower)
    hstr = "\n".join(f"{k.lower()}:{str(headers[k]).strip()}" for k in signed)
    content_md5 = base64.b64encode(hashlib.md5(body.encode()).digest()).decode() if body else ""
    ct = "" if method in ("GET", "DELETE") else headers.get("Content-Type", "application/json")
    sts = "\n".join([method, headers.get("Accept", "*/*"), content_md5, ct, "", hstr, path + qs])
    sig = base64.b64encode(hmac.new(SECRET.encode(), sts.encode(), hashlib.sha256).digest()).decode()
    return {
        "Content-MD5": content_md5,
        "x-ca-key": X_CA_KEY,
        "x-ca-signature-method": "HmacSHA256",
        "x-ca-signature": sig,
        "x-ca-signature-headers": ",".join(signed),
    }


def _request(path: str, params: dict | None = None, *, method: str = "GET",
             body: dict | None = None, timeout: int = 20) -> Any:
    params = params or {}
    body_str = json.dumps(body, separators=(",", ":")) if body is not None else None
    headers = {
        "Accept": ACCEPT,
        "Accept-Language": "zh-cn",
        "Authorization": "",
        "User-Agent": UA,
        "Referer": "https://view-arena.5eplay.com/",
        "Origin": "https://view-arena.5eplay.com",
    }
    if body_str:
        headers["Content-Type"] = "application/json"
    headers.update(_sign(path, params, headers, method=method, body=body_str))

    qs = urllib.parse.urlencode(params)
    url = f"{HOST}{path}" + (f"?{qs}" if qs else "")
    req = urllib.request.Request(url, data=body_str.encode() if body_str else None,
                                 headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", "replace")
        raise http.SteamError(
            f"5E 接口 HTTP {e.code}: {txt[:120]}",
            code=f"5e_http_{e.code}",
            hint="签名失效或接口变更（5E 改过 secret 就要重新取）" if e.code in (401, 403)
                 else None,
        )
    except urllib.error.URLError as e:
        raise http.SteamError(f"5E 网络错误: {e.reason}", code="5e_network")

    try:
        d = json.loads(raw)
    except Exception:
        raise http.SteamError(f"5E 返回非 JSON: {raw[:120]}", code="5e_bad_response")
    ok = d.get("status", d.get("success", d.get("code") in ("0", 0, None)))
    if not ok:
        raise http.SteamError(
            d.get("message") or d.get("msg") or "5E 接口返回失败",
            code="5e_api_failed",
        )
    return d.get("data")


def _get(path: str, params: dict | None = None, timeout: int = 20) -> Any:
    return _request(path, params, method="GET", timeout=timeout)


def _fmt_time(ts: Any) -> str | None:
    if not ts:
        return None
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(int(ts)))
    except (ValueError, OSError):
        return None


def _f(v: Any, ndigits: int | None = None) -> float | None:
    if v is None or v == "":
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return round(x, ndigits) if ndigits is not None else x


def _i(v: Any) -> int | None:
    if v is None or v == "":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- 对外能力


def resolve(source: str) -> dict[str, Any]:
    """把 5E 主页 slug（如 king_ajeupv）或 uuid 归一成 uuid。"""
    if "-" in source and len(source) == 36:
        return {"ok": True, "domain": None, "uuid": source}
    d = _request(
        "/userauthinterface/http/v1/userinterface/idTransfer",
        method="POST", body={"trans": {"domain": source}},
    )
    uuid = (d or {}).get("uuid")
    if not uuid:
        raise http.SteamError(
            f"5E 找不到玩家 {source}",
            code="5e_player_not_found",
            hint="传 5E 个人主页 URL 里 /data/player/ 后面那一段",
        )
    return {"ok": True, "domain": source, "uuid": uuid}


def search(keyword: str, page: int = 1, limit: int = 16) -> dict[str, Any]:
    """按昵称搜 5E 玩家。

    这个接口在 arena 站内（`/api/search/player/...`），不走 gate 网关签名，
    也不需要登录——和另外几个接口不是同一套。返回的 domain 就是主页 slug，
    可以直接传给 profile/history。
    """
    url = (f"https://arena.5eplay.com/api/search/player/{max(1, page)}/"
           f"{max(1, min(limit, 50))}?keywords={urllib.parse.quote(keyword)}")
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": ACCEPT,
        "Referer": "https://arena.5eplay.com/",
    })
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.URLError as e:
        raise http.SteamError(f"5E 搜索失败: {e.reason}", code="5e_search_network")
    try:
        d = json.loads(raw)
    except Exception:
        raise http.SteamError(f"5E 搜索返回非 JSON: {raw[:100]}", code="5e_search_bad_response")
    if not d.get("success"):
        raise http.SteamError(d.get("message") or "5E 搜索失败", code="5e_search_failed")

    u = (d.get("data") or {}).get("user") or {}
    players = [{
        "username": p.get("username"),
        "domain": p.get("domain"),
        "avatar": p.get("avatar_url"),
    } for p in (u.get("list") or [])]
    return {
        "ok": True,
        "keyword": keyword,
        "total": u.get("total", len(players)),
        "count": len(players),
        "players": players,
        # 只认昵称：slug 和 uid 都搜不到，别让调用方白试
        "hint": None if players else "只认昵称关键词；slug 和 uid 搜不到",
        "source": "5eplay",
    }


def profile(source: str) -> dict[str, Any]:
    """生涯 + 赛季 + 角色评分，一次性给全。"""
    uuid = resolve(source)["uuid"]
    career_raw = _get(f"{BASE}/data/player_career", {"uuid": uuid}) or {}
    home_raw = _get(f"{BASE}/data/v3/player/home", {"uuid": uuid}) or {}
    adv_raw = _get(f"{BASE}/data/player/advanced", {"uuid": uuid}) or {}

    c = career_raw.get("career_data") or {}
    total = _i(c.get("match_total")) or 0
    win = _i(c.get("win_total")) or 0

    hc = home_raw.get("career") or {}
    modes = (home_raw.get("elo_info") or {}).get("modes") or {}
    m9 = modes.get("9") or {}
    sd = home_raw.get("season_data") or {}

    adv = adv_raw.get("advanced") or {}
    role = adv_raw.get("role_info") or {}
    dims = {
        k.replace("_scores", ""): (adv[k] or {}).get("final_score")
        for k in ("lurker_scores", "entry_scores", "utility_scores",
                  "game_understanding_scores", "sniper_scores")
        if k in adv
    }

    return {
        "ok": True,
        "uuid": uuid,
        "career": {
            "elo": _f(c.get("elo_9"), 2),
            "level_id": _i(c.get("level_id_9")),
            "matches": total,
            "wins": win,
            "ties": _i(c.get("tie_total")),
            "losses": _i(c.get("loss_total")),
            "winrate_pct": round(win / total * 100, 1) if total else None,
            "rating": _f(c.get("rating"), 3),
            "rws": _f(c.get("rws"), 2),
            "adr": _f(c.get("adr"), 2),
            "kpr": _f(c.get("kpr"), 3),
            "playtime_hours": round((_i(c.get("match_time_total")) or 0) / 3600, 1),
            "best_season": c.get("best_season"),
            "rank": _i(c.get("rank")),
            "win_streak": _i(c.get("win_streak")),
        },
        "season": {
            "id": m9.get("season"),
            "elo": _f(m9.get("elo"), 2),
            "level_id": _i(m9.get("level_id")),
            "matches": _i(m9.get("match_total")),
            "rank": _i(m9.get("rank")),
            "recent5": home_raw.get("match_list"),
            "rating": _f(sd.get("avg_rating"), 3),
            "rws": _f(sd.get("avg_rws"), 2),
            "adr": _f(sd.get("avg_adr"), 2),
            "kpr": _f(sd.get("avg_kpr"), 3),
            "impact": _f(sd.get("avg_impact"), 3),
        },
        "role": {
            "title": adv_raw.get("role"),
            "subtitle": role.get("role"),
            "desc": role.get("desc"),
            "final_score": adv.get("final_score"),
            "dimensions": dims,
        },
        "source": "5eplay",
    }


def history(source: str, limit: int = 20, days: int = 90,
            page: int = 1, match_type: int = -1) -> dict[str, Any]:
    """历史战绩：多杀、MVP/SVP、段位、ELO 变化。days=0 表示不限。"""
    uuid = resolve(source)["uuid"]
    now = int(time.time())
    params = {
        "uuid": uuid,
        "page": max(1, page),
        "limit": max(1, min(limit, 50)),
        "match_type": match_type,
        "date": 0,
        "start_time": (now - days * 86400) if days else 0,
        "end_time": now,
    }
    raw = _get(f"{BASE}/data/match/list", params) or []
    rows = []
    for m in raw:
        rows.append({
            "match_id": m.get("match_id"),
            "date": _fmt_time(m.get("start_time")),
            "map": m.get("map_name") or m.get("map"),
            "result": "win" if m.get("is_win") else "loss",
            "score": f"{m.get('group1_all_score')}:{m.get('group2_all_score')}",
            "mode": m.get("game_type"),
            "kills": _i(m.get("kill")),
            "deaths": _i(m.get("death")),
            "rws": _f(m.get("rws"), 2),
            "adr": _f(m.get("adr"), 2),
            "rating": _f(m.get("rating"), 2),
            "elo_change": _f(m.get("change_elo"), 2),
            "rounds": _i(m.get("round_total")),
            "multi_kills": {
                "2k": _i(m.get("kill_2")) or 0,
                "3k": _i(m.get("kill_3")) or 0,
                "4k": _i(m.get("kill_4")) or 0,
                "5k": _i(m.get("kill_5")) or 0,
            },
            "mvp": bool(m.get("is_mvp")),
            "svp": bool(m.get("is_svp")),
            "level": (m.get("level_info") or {}).get("level_name"),
        })
    return {
        "ok": True,
        "uuid": uuid,
        "days": days,
        "count": len(rows),
        "matches": rows,
        "source": "5eplay",
    }


def _team_rows(raw: dict[str, Any], winner: int) -> dict[str, list[dict[str, Any]]]:
    """把比赛的 group_1/group_2 摊平成人名 + 战绩，方便直接看谁在混。"""
    teams: dict[str, list[dict[str, Any]]] = {}
    for group in ("group_1", "group_2"):
        rows = []
        for p in raw.get(group) or []:
            fight = p.get("fight") or {}
            user = (p.get("user_info") or {}).get("user_data") or {}
            rows.append({
                "uid": str(user.get("uid") or ""),
                "name": user.get("username"),
                "kills": _i(fight.get("kill")),
                "deaths": _i(fight.get("death")),
                "assists": _i(fight.get("assist")),
                "adr": _f(fight.get("adr"), 2),
                "rws": _f(fight.get("rws"), 2),
                "rating": _f(fight.get("rating2") or fight.get("rating"), 2),
                "kast": _f(fight.get("kast"), 3),
                # per_headshot 是 0-1 的比例，不是百分数
                "hs_pct": round((_f(fight.get("per_headshot"), 3) or 0) * 100, 1),
            })
        teams[group] = sorted(rows, key=lambda r: -(r["adr"] or 0))
    # is_mvp/is_svp 字段在同一队里会给多人打勾，不可信；按 Rating 自己判
    for group, is_winner in (("group_1", winner == 1), ("group_2", winner == 2)):
        rows = teams.get(group) or []
        if not rows:
            continue
        top = max(rows, key=lambda r: r["rating"] or 0)
        for r in rows:
            r["mvp"] = is_winner and r is top
            r["svp"] = (not is_winner) and r is top
    return teams


def match_detail(match_id: str, include_plus: bool = True) -> dict[str, Any]:
    """单场详情：比分、双方 UID、demo 直链、双方五人战绩；可选 KAST/AWP/首死/伤害。"""
    raw = _get(f"{BASE}/data/match/{match_id}") or {}
    main = raw.get("main") or {}
    out: dict[str, Any] = {
        "ok": True,
        "match_id": match_id,
        "map": main.get("map_desc") or main.get("map"),
        "score": f"{main.get('group1_all_score')}:{main.get('group2_all_score')}",
        "location": main.get("location_full") or main.get("location"),
        "demo_url": main.get("demo_url"),
        "group1_elo": _f(main.get("group1_origin_elo"), 2),
        "group2_elo": _f(main.get("group2_origin_elo"), 2),
        "group1_uids": [u for u in (main.get("group1_uids") or "").split(",") if u],
        "group2_uids": [u for u in (main.get("group2_uids") or "").split(",") if u],
        "teams": _team_rows(raw, _i(main.get("match_winner")) or 0),
        "source": "5eplay",
    }
    if include_plus:
        try:
            plus = _get(f"{BASE}/data/vip_plus_match_data/{match_id}") or {}
        except http.SteamError:
            plus = {}
        out["advanced"] = {
            uid: {
                "kast": _f(v.get("kast"), 3),
                "awp_kills": _i(v.get("awp_kill")),
                "first_deaths_t": _i(v.get("fd_t")),
                "first_deaths_ct": _i(v.get("fd_ct")),
                "damage": _i(v.get("damage_stats")),
            }
            for uid, v in plus.items()
        } or None
    return out
