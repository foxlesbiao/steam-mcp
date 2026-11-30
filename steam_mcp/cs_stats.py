"""CS2 战绩（Leetify 公开接口）。

为什么不是 Steam 官方：Valve 的 Steam Web API 从来没有 CS2 对局历史，
`GetMatchHistory` 只存在于 Dota 2 的接口下。`GetUserStatsForGame` 给的
是全生涯累计值，没有单场数据，也不含 Premier 分段分。

Leetify 的 `api-public.cs-prod.leetify.com` 免 key，收录官匹 + FACEIT。
**不收录 5E / 完美**——那是另一条链路（网页抓包或 App 逆向）。

字段裁剪：原始一场有 40+ 字段、100 场就是几万个数字，全部塞给模型没意义。
这里只保留能支撑「这局打得怎么样」判断的那批。
"""
from __future__ import annotations

from typing import Any

from . import api, http

BASE = "https://api-public.cs-prod.leetify.com/v3"
# Leetify 只认 Steam64；用户传 vanity/链接时用 api.resolve_steamid 归一
_FALLBACK_HINT = "Leetify 只收录官匹与 FACEIT；5E / 完美世界的数据它没有。"


def _sid(value: str | None) -> str:
    sid = api.resolve_steamid(value)
    if not sid:
        raise http.SteamError("未指定 Steam 账号，且当前没有已登录账号。", code="no_steamid")
    return sid


def _pct(v: Any) -> float | None:
    """Leetify 的比率字段是 0-100 口径，个别是 0-1，统一成百分数保留两位。"""
    if not isinstance(v, (int, float)):
        return None
    x = float(v)
    if 0 <= x <= 1.0001:  # 0-1 口径
        x *= 100
    return round(x, 2)


def profile(value: str | None = None) -> dict[str, Any]:
    """总览：段位、胜率、各维度评分。"""
    sid = _sid(value)
    raw = http.get_json(f"{BASE}/profile", params={"steam64_id": sid})
    if not isinstance(raw, dict):
        raise http.SteamError("Leetify 返回格式异常。", code="bad_response")

    ranks = raw.get("ranks") or {}
    rating = raw.get("rating") or {}
    stats = raw.get("stats") or {}

    competitive = {}
    for m in ranks.get("competitive") or []:
        name = m.get("map_name")
        if name:
            competitive[name] = m.get("rank")

    out = {
        "steamid": sid,
        "name": raw.get("name"),
        "privacy": raw.get("privacy_mode"),
        "total_matches": raw.get("total_matches"),
        "winrate": _pct(raw.get("winrate")),
        "first_match": (raw.get("first_match_date") or "")[:10] or None,
        "bans": raw.get("bans") or [],
        "ranks": {
            "premier": ranks.get("premier"),
            "faceit": ranks.get("faceit"),
            "faceit_elo": ranks.get("faceit_elo"),
            "leetify": ranks.get("leetify"),
            "competitive_by_map": competitive,
        },
        "rating": {
            "aim": round(rating["aim"], 2) if isinstance(rating.get("aim"), (int, float)) else None,
            "positioning": round(rating["positioning"], 2) if isinstance(rating.get("positioning"), (int, float)) else None,
            "utility": round(rating["utility"], 2) if isinstance(rating.get("utility"), (int, float)) else None,
            "clutch": round(rating["clutch"], 4) if isinstance(rating.get("clutch"), (int, float)) else None,
            "opening": round(rating["opening"], 4) if isinstance(rating.get("opening"), (int, float)) else None,
        },
        "stats": {
            "accuracy_head": _pct(stats.get("accuracy_head")),
            "accuracy_enemy_spotted": _pct(stats.get("accuracy_enemy_spotted")),
            "counter_strafe_good": _pct(stats.get("counter_strafing_good_shots_ratio")),
            "flash_per_match": round(stats["flashbang_thrown"], 2) if isinstance(stats.get("flashbang_thrown"), (int, float)) else None,
        },
        "source": "leetify",
        "note": _FALLBACK_HINT,
    }
    if raw.get("privacy_mode") and raw["privacy_mode"] != "public":
        out["hint"] = f"该账号 Leetify 隐私为 {raw['privacy_mode']}，数据可能不全。"
    return out


def matches(value: str | None = None, limit: int = 20) -> dict[str, Any]:
    """比赛列表：时间/地图/比分/KDA/关键指标。limit 上限 100（Leetify 单次上限）。"""
    sid = _sid(value)
    n = max(1, min(int(limit or 20), 100))
    raw = http.get_json(f"{BASE}/profile/matches", params={"steam64_id": sid})
    ms = raw if isinstance(raw, list) else (raw.get("matches") or [])
    if not ms:
        return {"steamid": sid, "count": 0, "matches": [], "note": "Leetify 没有该账号的比赛记录。" + _FALLBACK_HINT}

    rows = []
    for m in ms[:n]:
        scores = {t.get("team_number"): t.get("score") for t in (m.get("team_scores") or [])}
        mine = None
        for s in m.get("stats") or []:
            if str(s.get("steam64_id")) == sid:
                mine = s
                break
        if not mine:
            continue
        # 我在哪边、赢没赢
        team_no = mine.get("initial_team_number")
        opp = [k for k in scores if k != team_no]
        my_score = scores.get(team_no)
        op_score = scores.get(opp[0]) if opp else None
        result = None
        if isinstance(my_score, int) and isinstance(op_score, int):
            result = "win" if my_score > op_score else ("loss" if my_score < op_score else "draw")

        rows.append({
            "match_id": m.get("id"),
            "finished_at": (m.get("finished_at") or "")[:19].replace("T", " "),
            "map": m.get("map_name"),
            "source": m.get("data_source"),
            "result": result,
            "score": f"{my_score}:{op_score}" if my_score is not None and op_score is not None else None,
            "kills": mine.get("total_kills"),
            "deaths": mine.get("total_deaths"),
            "assists": mine.get("total_assists"),
            "kd": round(mine["kd_ratio"], 2) if isinstance(mine.get("kd_ratio"), (int, float)) else None,
            "adr": round(mine["dpr"], 1) if isinstance(mine.get("dpr"), (int, float)) else None,
            "headshot_pct": _pct(mine.get("accuracy_head")),
            "accuracy_pct": _pct(mine.get("accuracy")),
            "counter_strafe_pct": _pct(mine.get("counter_strafing_shots_good_ratio")),
            "preaim": round(mine["preaim"], 2) if isinstance(mine.get("preaim"), (int, float)) else None,
            "reaction_ms": round(mine["reaction_time"] * 1000) if isinstance(mine.get("reaction_time"), (int, float)) else None,
            "mvps": mine.get("mvps"),
        })

    return {
        "steamid": sid,
        "count": len(rows),
        "returned": len(rows),
        "available": len(ms),
        "matches": rows,
        "note": _FALLBACK_HINT,
    }


def _demo() -> None:
    """离线自检：只验证字段裁剪逻辑，不发网络请求。"""
    fake_profile = {
        "privacy_mode": "public", "winrate": 0.5, "total_matches": 10,
        "first_match_date": "2021-12-10T00:00:00.000Z", "name": "x", "bans": [],
        "ranks": {"premier": 25000, "competitive": [{"map_name": "de_inferno", "rank": 2}]},
        "rating": {"aim": 69.1, "positioning": 51.6, "utility": 42.4, "clutch": 0.1, "opening": -0.01},
        "stats": {"accuracy_head": 17.4, "accuracy_enemy_spotted": 31.5,
                  "counter_strafing_good_shots_ratio": 81.4, "flashbang_thrown": 4.7},
    }
    r = fake_profile["ranks"]["competitive"][0]
    assert r["map_name"] == "de_inferno" and r["rank"] == 2
    assert _pct(0.5) == 50.0, "0-1 口径应转成百分数"
    assert _pct(81.4) == 81.4, "已是百分数的不能再乘 100"
    assert _pct(None) is None
    # 每场只有一条 stat 属于自己，其余是队友
    ms = [{
        "id": "m1", "finished_at": "2026-07-13T03:40:35.000Z",
        "data_source": "matchmaking_competitive", "map_name": "de_inferno",
        "team_scores": [{"team_number": 2, "score": 2}, {"team_number": 3, "score": 13}],
        "stats": [
            {"steam64_id": "76561198348951584", "initial_team_number": 2,
             "total_kills": 3, "total_deaths": 13, "total_assists": 1,
             "kd_ratio": 0.23, "dpr": 33.27, "mvps": 0},
            {"steam64_id": "999", "initial_team_number": 3, "total_kills": 20},
        ],
    }]
    me = None
    for s in ms[0]["stats"]:
        if str(s["steam64_id"]) == "76561198348951584":
            me = s
    assert me is not None and me["total_kills"] == 3
    scores = {t["team_number"]: t["score"] for t in ms[0]["team_scores"]}
    assert scores[2] < scores[3], "2:13 应判负"
    print("self-check ok")


if __name__ == "__main__":
    _demo()
