"""
7-Step Competitor Discovery & Analysis Assistant (v2).

Steps:
  1. App Store competitor discovery
  2. Base data collection → Excel
  3. Basic analysis & filter to ~9 products
  4. Multi-label classification of ~9 products
  5. Manual Qimai data input + at-least-3 core competitor selection
  6. Deep analysis of selected core competitors
  7. Summary + Word export + unified Excel

This is the v2 workflow. The original 10-stage workflow remains at ../stages/.
"""
from __future__ import annotations

from stages_v2.step1_discovery import run as step1
from stages_v2.step2_base_data import run as step2
from stages_v2.step3_basic_analysis import run as step3
from stages_v2.step4_classification import run as step4
from stages_v2.step5_core_selection import run as step5
from stages_v2.step6_deep_analysis import run as step6
from stages_v2.step7_summary_export import run as step7

__all__ = ["step1", "step2", "step3", "step4", "step5", "step6", "step7"]

# 7-step status constants
STATUS_CREATED = "created"
STATUS_DISCOVERING = "discovering"
STATUS_COLLECTING = "collecting"
STATUS_ANALYZING = "analyzing"
STATUS_CLASSIFYING = "classifying"
STATUS_AWAITING_CORE_SELECTION = "awaiting_core_selection"
STATUS_DEEP_ANALYZING = "deep_analyzing"
STATUS_SUMMARIZING = "summarizing"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"

STEP_NAMES = {
    1: "竞品发现",
    2: "基础数据采集",
    3: "基础分析与筛选",
    4: "多标签分类",
    5: "核心竞品选择",
    6: "深度分析",
    7: "总结与导出",
}

STEP_STATUS_FLOW = [
    STATUS_CREATED,
    STATUS_DISCOVERING,
    STATUS_COLLECTING,
    STATUS_ANALYZING,
    STATUS_CLASSIFYING,
    STATUS_AWAITING_CORE_SELECTION,
    STATUS_DEEP_ANALYZING,
    STATUS_SUMMARIZING,
    STATUS_COMPLETED,
]

WORKFLOW_VERSION = "competitor_assistant_v2"
