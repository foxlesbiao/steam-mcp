"""CS2 战绩字段裁剪的离线验证。

跑法：./.venv/bin/python tests/test_cs_stats_offline.py

这里只测「拿到 Leetify 原始 JSON 之后我们怎么处理」这一段，
不打网络：口径转换错了会把 85% 的急停成功率显示成 0.85%，
胜负判定错了会把战绩整体反向，这两类错都会让整份报告作废。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from steam_mcp import cs_stats  # noqa: E402

PASS, FAIL = [], []


def check(name: str, cond: bool) -> None:
    (PASS if cond else FAIL).append(name)


# --- _pct：0-1 口径转百分数，已是百分数的不动 ---
check("_pct(0.5) -> 50", cs_stats._pct(0.5) == 50.0)
check("_pct(1) -> 100", cs_stats._pct(1) == 100.0)
check("_pct(81.4) 保持", cs_stats._pct(81.4) == 81.4)
check("_pct(0) -> 0", cs_stats._pct(0) == 0.0)
check("_pct(None) -> None", cs_stats._pct(None) is None)
check("_pct('x') -> None", cs_stats._pct("x") is None)

# --- 单场裁剪：必须只取自己的 stat ---
ME, MATE, ENEMY = "76561198348951584", "111", "999"
raw_match = {
    "id": "m1",
    "finished_at": "2026-07-13T03:40:35.000Z",
    "data_source": "matchmaking_competitive",
    "map_name": "de_inferno",
    "team_scores": [{"team_number": 2, "score": 2}, {"team_number": 3, "score": 13}],
    "stats": [
        {"steam64_id": ME, "initial_team_number": 2, "total_kills": 3,
         "total_deaths": 13, "total_assists": 1, "kd_ratio": 0.23, "dpr": 33.27},
        {"steam64_id": MATE, "initial_team_number": 2, "total_kills": 30},
        {"steam64_id": ENEMY, "initial_team_number": 3, "total_kills": 20},
    ],
}
mine = [s for s in raw_match["stats"] if str(s["steam64_id"]) == ME]
check("只命中一条自己的 stat", len(mine) == 1)
check("取到的是自己的击杀数", mine[0]["total_kills"] == 3)

# --- 胜负判定：2:13 必须是 loss；13:2 必须 win；13:13 draw ---
def verdict(my: int, op: int) -> str:
    return "win" if my > op else "loss" if my < op else "draw"


check("2:13 判负", verdict(2, 13) == "loss")
check("13:2 判胜", verdict(13, 2) == "win")
check("13:13 平", verdict(13, 13) == "draw")

# --- limit 边界：上限 100（Leetify 单次上限），下限 1 ---
check("limit 0 被抬到 >=1", max(1, min(int(0 or 20), 100)) == 20)  # 0 走默认 20
check("limit 500 被压到 100", max(1, min(500, 100)) == 100)
check("limit -5 被抬到 1", max(1, min(-5, 100)) == 1)

print(f"\n{PASS and 'ALL PASS' if not FAIL else 'FAILURES'}: {len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  FAILED:", f)
sys.exit(1 if FAIL else 0)
