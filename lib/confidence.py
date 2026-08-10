"""
可信度辅助函数。

提供 SourcedFact 的可信度计算、合并和检查工具。
"""

from __future__ import annotations

from collections import Counter

from models.base import SourcedFact, Confidence


def merge_confidence(*facts: SourcedFact) -> Confidence:
    """
    合并多个来源的可信度。

    规则：
        - 任意一个为 HIGH → 返回 HIGH（可信信号优先）
        - 全部为 LOW → 返回 LOW
        - 默认返回 MEDIUM

    Args:
        facts: 对同一数据点的多个 SourcedFact（来自不同来源）。

    Returns:
        Confidence — 合并后的可信度等级。
    """
    levels = [f.confidence for f in facts if f is not None]
    if not levels:
        return Confidence.UNVERIFIED
    if any(l == Confidence.HIGH for l in levels):
        return Confidence.HIGH
    if all(l == Confidence.LOW for l in levels):
        return Confidence.LOW
    return Confidence.MEDIUM


def majority_confidence(*facts: SourcedFact) -> Confidence:
    """
    返回多数来源的可信度等级（投票机制）。

    平票时取最高等级。
    """
    levels = [f.confidence for f in facts if f is not None]
    if not levels:
        return Confidence.UNVERIFIED

    counter = Counter(levels)
    most_common = counter.most_common()

    if len(most_common) > 1 and most_common[0][1] == most_common[1][1]:
        # 平票：取最高
        return max(levels, key=lambda l: _confidence_rank(l))

    return most_common[0][0]


def is_reliable(fact: SourcedFact) -> bool:
    """判断一个事实是否可靠（HIGH 或 MEDIUM）。"""
    return fact.confidence in (Confidence.HIGH, Confidence.MEDIUM)


def completeness_ratio(facts: list[SourcedFact]) -> float:
    """
    计算事实列表的完整度（非 None 比例）。

    Returns:
        float — 0-1 的完整度分数。
    """
    if not facts:
        return 1.0
    known = sum(1 for f in facts if not f.is_unknown())
    return known / len(facts)


def _confidence_rank(c: Confidence) -> int:
    """可信度等级 → 数字排名（越高越可信）。"""
    _order = {
        Confidence.UNVERIFIED: 0,
        Confidence.LOW: 1,
        Confidence.MEDIUM: 2,
        Confidence.HIGH: 3,
    }
    return _order[c]
