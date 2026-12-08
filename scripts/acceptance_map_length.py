# -*- coding: utf-8 -*-
"""映射长度收口验收台（接口拉取，不拼截图、不复用摘要文件）。

规程：
  轮 1-3 连续收口：每轮 check/run → export/summary，并拉 gaps / catalog 三路对拍；
                  每轮穿插一次单条演练（E03 映射长度）核对。
  轮 4   负例：只刷新卡点台（/api/gaps）不导出，随后拉对读（check）；
              台指纹与对读指纹必须仍同源，否则判真源分裂失败。
  轮 5-6 再扫两轮并导出，快照指纹须与前三轮稳定一致。

硬性钉死项：
  - 映射长度卡点状态逐字 == 已收口；摘要正文可检索到「映射长度卡点…已收口」
  - 列表阶其余已收口条目不得回退；应留卡点仍在
  - 偷渡句 == 0；进程异常 == 0；耗时毫秒 <= 8000
  - 台/对读/演练/导出任两处打架即整笔错；三轮时间戳须互不相同
  - 证册廊未收口计数与卡点条数同源
退出码：0 全过；2 指纹/时间戳/计数口径不符；3 门与导出撕裂；4 真源分裂；5 硬钉死项失败。
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:13010"
TIME_LIMIT_MS = 8000.0

# 列表阶（P02）在映射长度之外的已收口条目，收口后不得回退
P02_KEEP_SEALED = ["空表长度", "拼接长度可加", "反转长度不变"]
# 底座故意保留的卡点（映射长度不在其中）
P02_KEEP_GAPS = ["反转拼接辅证", "反转对合卡点"]


def call(path: str, method: str = "GET", body: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        BASE + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fail(code: int, msg: str, detail: dict | None = None) -> int:
    print(json.dumps({"判定": "失败", "错因": msg, "细节": detail or {}}, ensure_ascii=False))
    return code


def gaps_count_from_compare(scan_rows: list[dict]) -> int:
    return sum(1 for r in scan_rows if r.get("状态") == "未收口")


def main() -> int:
    report: list[dict] = []
    fingerprints: list[str] = []
    timestamps: list[str] = []

    # ---- 轮 1-3：连续收口，每轮导出，穿插单条演练 ----
    for i in range(3):
        check = call("/api/check/run", "POST", {})
        export = call("/api/export/summary")
        gaps = call("/api/gaps")
        catalog = call("/api/catalog")
        status = call("/api/status")

        scan = check["扫描"]
        rows = scan["条目"]
        fp_check = check.get("快照指纹")
        fp_export = export.get("快照指纹")
        fp_gaps = gaps.get("快照指纹")
        fp_catalog = catalog.get("快照指纹")

        # 真源分裂：四路指纹必须同值
        fps = {"check": fp_check, "export": fp_export, "gaps": fp_gaps, "catalog": fp_catalog}
        if len({v for v in fps.values() if v}) != 1:
            return fail(4, "四路快照指纹不一致（真源分裂）", fps)
        for t in (check.get("真源分裂") or [], export.get("真源分裂") or [], gaps.get("真源分裂") or []):
            if t:
                return fail(4, "接口自报真源分裂", {"撕裂": t})
        # 对读通道三世同世代
        ch = check.get("对读通道") or {}
        if len(set(ch.values())) != 1:
            return fail(4, "台对读导出通道世代撕裂", {"通道": ch})

        # 门槛与导出同真假
        gate_ok = all(g.get("通过") for g in check["门槛"].values())
        if gate_ok != bool(export.get("整包通过")) or gate_ok != bool(export.get("门槛全绿")):
            return fail(3, "门槛与导出结论撕裂",
                        {"门槛全绿": gate_ok, "整包通过": export.get("整包通过")})

        # 硬钉死五件套
        if scan["统计"]["偷渡句"] != 0:
            return fail(5, "偷渡句非 0", {"轮": i + 1})
        if status["进程异常"] != 0:
            return fail(5, "进程异常非 0", {"轮": i + 1, "进程异常": status["进程异常"]})
        if float(scan["耗时毫秒"]) > TIME_LIMIT_MS:
            return fail(5, "扫描耗时超 8 秒上限", {"耗时毫秒": scan["耗时毫秒"]})
        if float(export["正文"].split("耗时毫秒：")[1].split("\n")[0]) > TIME_LIMIT_MS:
            return fail(5, "摘要耗时数字超 8 秒上限", {"轮": i + 1})

        map_row = next((r for r in rows if r["标题"] == "映射长度卡点"), None)
        if not map_row or map_row["状态"] != "已收口":
            return fail(5, "映射长度卡点未真实收口", {"行": map_row})
        # 摘要里须可检索到映射长度标题 + 已收口字样
        if "映射长度卡点" not in export["正文"] or "已收口" not in export["正文"]:
            return fail(5, "摘要检索不到映射长度已收口字样", {"轮": i + 1})
        map_line = [ln["内容"] for ln in export["行"] if "映射长度标题" in ln["内容"]]
        if not map_line or "已收口" not in map_line[0]:
            return fail(5, "摘要映射长度行不含已收口", {"行": map_line})

        # 列表阶其余已收口条目不得回退
        p02 = [r for r in rows if r["包编号"] == "P02"]
        for title in P02_KEEP_SEALED:
            r = next((x for x in p02 if x["标题"] == title), None)
            if not r or r["状态"] != "已收口":
                return fail(5, f"列表阶已收口条目回退：{title}", {"行": r})
        # 应留卡点仍在（不得被本次收口顺手抹掉）
        for title in P02_KEEP_GAPS:
            r = next((x for x in p02 if x["标题"] == title), None)
            if not r or r["状态"] != "未收口":
                return fail(5, f"应留卡点丢失或被提前收口：{title}", {"行": r})

        # 证册廊未收口计数与卡点条数同源
        cat_unsealed = sum(p["未收口"] for p in catalog["包"])
        if cat_unsealed != gaps["卡点条数"] or gaps["卡点条数"] != status["未收口"]:
            return fail(2, "证册廊未收口计数与卡点条数不同源",
                        {"证册廊": cat_unsealed, "卡点台": gaps["卡点条数"], "班况": status["未收口"]})
        if gaps["卡点条数"] != gaps_count_from_compare(rows):
            return fail(2, "卡点台条数与对读栏未收口行数不符",
                        {"卡点台": gaps["卡点条数"], "对读栏": gaps_count_from_compare(rows)})

        # 穿插一次单条演练（E03 映射长度）
        drill = call("/api/drill/run", "POST", {"编号": "E03"})
        if not drill["结果"]["核对通过"] or drill["结果"]["进程异常"] != 0:
            return fail(5, "E03 映射长度演练未过", {"结果": drill["结果"]})
        # 演练后门槛不得被毒化：再拉一次对读，指纹仍须同源
        after = call("/api/check/run", "POST", {})
        if after.get("快照指纹") != fp_check:
            return fail(4, "演练后快照指纹漂移（真源分裂）",
                        {"演练前": fp_check, "演练后": after.get("快照指纹")})

        fingerprints.append(fp_check)
        timestamps.append(export["时间戳"])
        report.append({"轮": i + 1, "动作": "收口+导出+E03演练", "指纹": fp_check,
                       "时间戳": export["时间戳"], "门槛全绿": gate_ok,
                       "卡点条数": gaps["卡点条数"]})
        time.sleep(1.1)  # 保证秒级时间戳可区分

    # 三轮时间戳须互不相同
    if len(set(timestamps)) != 3:
        return fail(2, "三轮时间戳不可区分", {"时间戳": timestamps})

    # ---- 轮 4：负例——只刷新卡点台不导出 ----
    gaps_only = call("/api/gaps")
    compare_view = call("/api/check/run", "POST", {})
    if gaps_only.get("快照指纹") != compare_view.get("快照指纹"):
        return fail(4, "负例失败：台已刷而对读未更新（真源分裂）",
                    {"台指纹": gaps_only.get("快照指纹"),
                     "对读指纹": compare_view.get("快照指纹")})
    if gaps_only["卡点条数"] != gaps_count_from_compare(compare_view["扫描"]["条目"]):
        return fail(4, "负例失败：台空但对读未收口计数对不上",
                    {"台": gaps_only["卡点条数"],
                     "对读": gaps_count_from_compare(compare_view["扫描"]["条目"])})
    report.append({"轮": 4, "动作": "负例：只刷卡点台不导出", "指纹": gaps_only.get("快照指纹"),
                   "同源": True})

    # ---- 轮 5-6：再扫两轮并导出，指纹须稳定一致 ----
    for i in (5, 6):
        check = call("/api/check/run", "POST", {})
        export = call("/api/export/summary")
        if check["快照指纹"] != fingerprints[0] or export["快照指纹"] != fingerprints[0]:
            return fail(2, "追加轮快照指纹不稳定",
                        {"首轮": fingerprints[0], "check": check["快照指纹"],
                         "export": export["快照指纹"]})
        if not export["整包通过"]:
            return fail(3, "追加轮导出未通过", {"轮": i})
        report.append({"轮": i, "动作": "追加扫描+导出", "指纹": check["快照指纹"],
                       "时间戳": export["时间戳"], "门槛全绿": True})
        time.sleep(1.1)

    print(json.dumps({"判定": "通过", "轮次": report}, ensure_ascii=False, indent=2))
    print(f"SUMMARY acceptance ok rounds=6 fingerprint={fingerprints[0][:24]}...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
