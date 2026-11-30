"""5E 客户端的离线验证：签名拼法与字段转换。

跑法：./.venv/bin/python tests/test_cs_5e_offline.py

不打网络。锁住的是最容易错、错了又看不出来的东西：
Content-MD5 的口径、GET 的 Content-Type、参数排序、数值/时间转换。
"""
from __future__ import annotations

import base64
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from steam_mcp import cs_5e  # noqa: E402

PASS, FAIL = [], []


def check(name: str, cond: bool) -> None:
    (PASS if cond else FAIL).append(name)


# --- 1. Content-MD5 = base64(MD5(body))，不是 body 的 base64 ---
body = '{"trans":{"domain":"king_ajeupv"}}'
md5_b64 = base64.b64encode(hashlib.md5(body.encode()).digest()).decode()
body_b64 = base64.b64encode(body.encode()).decode()
check("md5_b64 长度 24", len(md5_b64) == 24)
check("md5_b64 != body_b64", md5_b64 != body_b64)

hdr = cs_5e._sign("/x", {}, {"Accept": "*/*", "Content-Type": "application/json"},
                  method="POST", body=body)
check("POST Content-MD5 用 md5 摘要", hdr["Content-MD5"] == md5_b64)

# --- 2. GET 的 Content-MD5 必须为空 ---
hdr_get = cs_5e._sign("/x", {"uuid": "u1"},
                      {"Accept": "*/*", "Accept-Language": "zh-cn"}, method="GET")
check("GET Content-MD5 为空", hdr_get["Content-MD5"] == "")
check("签名非空", len(hdr_get["x-ca-signature"]) == 44)
check("signature-headers 含 accept-language",
      "accept-language" in hdr_get["x-ca-signature-headers"].lower())
check("Accept 不参与签名",
      "accept" not in [x.lower() for x in hdr_get["x-ca-signature-headers"].split(",")])

# --- 3. 参数排序影响签名，必须稳定 ---
a = cs_5e._sign("/z", {"b": 2, "a": 1, "c": 3}, {"Accept": "*/*"})
b = cs_5e._sign("/z", {"c": 3, "a": 1, "b": 2}, {"Accept": "*/*"})
check("参数顺序不影响签名（内部排序）", a["x-ca-signature"] == b["x-ca-signature"])
c = cs_5e._sign("/z", {"b": 3, "a": 1, "c": 3}, {"Accept": "*/*"})
check("参数值变了签名也变", a["x-ca-signature"] != c["x-ca-signature"])

# --- 4. 数值转换：空串/None 不能变成 0 ---
check("_f(None) -> None", cs_5e._f(None) is None)
check("_f('') -> None", cs_5e._f("") is None)
check("_f('2.64') -> 2.64", cs_5e._f("2.64") == 2.64)
check("_f('2.644', 2) -> 2.64", cs_5e._f("2.644", 2) == 2.64)
check("_i('') -> None", cs_5e._i("") is None)
check("_i('24') -> 24", cs_5e._i("24") == 24)
check("_i('x') -> None", cs_5e._i("x") is None)

# --- 5. 时间戳转换 ---
check("_fmt_time(None) -> None", cs_5e._fmt_time(None) is None)
check("_fmt_time(0) -> None", cs_5e._fmt_time(0) is None)
ts = cs_5e._fmt_time(1795949662)
check("_fmt_time 产出 YYYY-MM-DD HH:MM", bool(ts) and len(ts) == 16 and ts[4] == "-")

# --- 6. resolve：36 位带横线直接当 uuid，不发请求 ---
r = cs_5e.resolve("436fbd01-a7ca-11ea-8109-ec0d9a7185b0")
check("uuid 原样返回", r["uuid"] == "436fbd01-a7ca-11ea-8109-ec0d9a7185b0")
check("uuid 路径不发网络", r["domain"] is None)

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES'}: {len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  FAILED:", f)
sys.exit(1 if FAIL else 0)
