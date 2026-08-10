"""
测试 lib/confidence.py — 可信度辅助函数。
"""

from datetime import datetime

import pytest

from models.base import SourcedFact, Confidence
from lib.confidence import (
    merge_confidence,
    majority_confidence,
    is_reliable,
    completeness_ratio,
)


class TestMergeConfidence:
    def test_one_high_wins(self):
        f1 = SourcedFact("a", "s1", datetime.now(), Confidence.HIGH)
        f2 = SourcedFact("a", "s2", datetime.now(), Confidence.LOW)
        assert merge_confidence(f1, f2) == Confidence.HIGH

    def test_all_low(self):
        f1 = SourcedFact("a", "s1", datetime.now(), Confidence.LOW)
        f2 = SourcedFact("a", "s2", datetime.now(), Confidence.LOW)
        assert merge_confidence(f1, f2) == Confidence.LOW

    def test_mixed_medium(self):
        f1 = SourcedFact("a", "s1", datetime.now(), Confidence.MEDIUM)
        f2 = SourcedFact("a", "s2", datetime.now(), Confidence.LOW)
        assert merge_confidence(f1, f2) == Confidence.MEDIUM

    def test_empty_returns_unverified(self):
        assert merge_confidence() == Confidence.UNVERIFIED


class TestMajorityConfidence:
    def test_majority_wins(self):
        f1 = SourcedFact("a", "s1", datetime.now(), Confidence.HIGH)
        f2 = SourcedFact("a", "s2", datetime.now(), Confidence.HIGH)
        f3 = SourcedFact("a", "s3", datetime.now(), Confidence.LOW)
        assert majority_confidence(f1, f2, f3) == Confidence.HIGH

    def test_tie_takes_highest(self):
        f1 = SourcedFact("a", "s1", datetime.now(), Confidence.HIGH)
        f2 = SourcedFact("a", "s2", datetime.now(), Confidence.LOW)
        assert majority_confidence(f1, f2) == Confidence.HIGH


class TestCompletenessRatio:
    def test_all_known(self):
        facts = [
            SourcedFact("a", "s", datetime.now(), Confidence.HIGH),
            SourcedFact("b", "s", datetime.now(), Confidence.HIGH),
        ]
        assert completeness_ratio(facts) == 1.0

    def test_half_unknown(self):
        facts = [
            SourcedFact("a", "s", datetime.now(), Confidence.HIGH),
            SourcedFact(None, "s", datetime.now(), Confidence.LOW, "缺失"),
        ]
        assert completeness_ratio(facts) == 0.5

    def test_empty_list(self):
        assert completeness_ratio([]) == 1.0
