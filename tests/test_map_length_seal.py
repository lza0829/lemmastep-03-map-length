# -*- coding: utf-8 -*-
"""映射长度收口与单一真源回归：钉死五件套 + 台/对读/导出同源。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.modules import 对读票, 导出闸, 权威账本, 并发窗  # noqa: E402
from app.scanner import ProofWorkspace  # noqa: E402

PROOFS = ROOT / "proofs"
CHECK_MS_LIMIT = 8000.0


def _ws() -> ProofWorkspace:
    return ProofWorkspace(PROOFS)


def test_map_length_really_sealed_no_gap_marker():
    text = (PROOFS / "Lemmastep" / "ListStep.lean").read_text(encoding="utf-8")
    block = text[text.index("theorem length_map_gap"):text.index("end Lemmastep.ListStep")]
    for marker in ("sorry", "admit", "unimplemented"):
        assert marker not in block, f"映射长度证明仍含缺口标记 {marker}"


def test_scan_marks_map_length_sealed():
    ws = _ws()
    scan = ws.full_scan()
    row = next(r for r in scan["条目"] if r["标题"] == "映射长度卡点")
    assert row["状态"] == "已收口"
    assert scan["统计"]["偷渡句"] == 0
    assert scan["异常条目"] == []
    assert scan["耗时毫秒"] <= CHECK_MS_LIMIT


def test_other_p02_sealed_entries_not_regressed():
    ws = _ws()
    scan = ws.full_scan()
    p02 = {r["标题"]: r["状态"] for r in scan["条目"] if r["包编号"] == "P02"}
    for title in ("空表长度", "拼接长度可加", "反转长度不变"):
        assert p02[title] == "已收口"
    # 应留卡点仍在
    for title in ("反转拼接辅证", "反转对合卡点"):
        assert p02[title] == "未收口"


def test_snapshot_fingerprint_stable_across_scans():
    ws = _ws()
    s1 = ws.full_scan()
    s2 = ws.full_scan()
    assert s1["快照指纹"] == s2["快照指纹"] == 对读票.快照指纹(s1)


def test_gap_view_same_source_as_compare():
    ws = _ws()
    scan = ws.full_scan()
    gaps = ws.gap_view()
    compare_n = sum(1 for r in scan["条目"] if r["状态"] == "未收口")
    assert gaps["卡点条数"] == compare_n == scan["统计"]["未收口"]
    assert gaps["快照指纹"] == scan["快照指纹"]
    assert gaps["真源分裂"] == []


def test_channels_unified_and_authority_scan_axis():
    assert len(set(对读票.通道世代().values())) == 1
    assert 权威账本.选定权威() == "扫描"
    assert 并发窗.允许旁路扫描() is True


def test_export_gate_matches_gates_not_smuggle_alone():
    red = {"偷渡句": {"通过": True}, "异常缺口": {"通过": False}}
    assert 导出闸.摘要是否通过({"统计": {"偷渡句": 0}}, red) is False
    green = {k: {"通过": True} for k in ("进程异常", "偷渡句", "异常缺口", "收口耗时")}
    assert 导出闸.摘要是否通过({"统计": {"偷渡句": 0}}, green) is True


def test_drill_e03_passes_and_process_clean():
    ws = _ws()
    row = ws.run_drill("E03")
    assert row["核对通过"] is True
    assert row["进程异常"] == 0
    assert ws.stats.process_faults == 0
