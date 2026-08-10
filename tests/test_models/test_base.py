"""
测试 models/base.py — SourcedFact、Confidence 及工厂函数。
"""

from datetime import datetime

import pytest

from models.base import (
    SourcedFact,
    Confidence,
    unknown_fact,
    high_confidence,
    medium_confidence,
)


class TestConfidence:
    def test_enum_values(self):
        assert Confidence.HIGH.value == "high"
        assert Confidence.MEDIUM.value == "medium"
        assert Confidence.LOW.value == "low"
        assert Confidence.UNVERIFIED.value == "unverified"

    def test_enum_membership(self):
        assert Confidence("high") == Confidence.HIGH
        assert Confidence("low") == Confidence.LOW


class TestSourcedFact:
    def test_construction_with_value(self):
        now = datetime.now()
        fact = SourcedFact(
            value="游戏社区",
            source="user_input",
            collected_at=now,
            confidence=Confidence.HIGH,
        )
        assert fact.value == "游戏社区"
        assert fact.source == "user_input"
        assert fact.collected_at == now
        assert fact.confidence == Confidence.HIGH
        assert fact.note == ""

    def test_construction_with_none(self):
        """value=None 是合法的，表示已查询但未找到。"""
        fact = SourcedFact(
            value=None,
            source="https://example.com",
            collected_at=datetime.now(),
            confidence=Confidence.LOW,
            note="官网未提及定价",
        )
        assert fact.value is None
        assert fact.note == "官网未提及定价"

    def test_is_unknown_true(self):
        fact = unknown_fact(source="test")
        assert fact.is_unknown() is True
        assert fact.value is None

    def test_is_unknown_false(self):
        fact = SourcedFact("hello", "s", datetime.now(), Confidence.HIGH)
        assert fact.is_unknown() is False

    def test_is_verified_high(self):
        fact = SourcedFact("x", "s", datetime.now(), Confidence.HIGH)
        assert fact.is_verified() is True
        assert fact.is_reliable() is True

    def test_is_verified_unverified(self):
        fact = SourcedFact("x", "s", datetime.now(), Confidence.UNVERIFIED)
        assert fact.is_verified() is False
        assert fact.is_reliable() is False

    def test_is_reliable_low(self):
        fact = SourcedFact("x", "s", datetime.now(), Confidence.LOW)
        assert fact.is_reliable() is False

    def test_to_dict(self):
        now = datetime.now()
        fact = SourcedFact("value", "src", now, Confidence.HIGH, "note")
        d = fact.to_dict()
        assert d["value"] == "value"
        assert d["source"] == "src"
        assert d["confidence"] == "high"
        assert d["note"] == "note"
        # 确保可 JSON 序列化
        import json
        json.dumps(d)


class TestFactoryFunctions:
    def test_unknown_fact_defaults(self):
        fact = unknown_fact()
        assert fact.value is None
        assert fact.source == "unknown"
        assert fact.confidence == Confidence.LOW
        assert "未被找到" in fact.note

    def test_high_confidence(self):
        fact = high_confidence("data", "source_url")
        assert fact.value == "data"
        assert fact.confidence == Confidence.HIGH
        assert fact.source == "source_url"

    def test_medium_confidence(self):
        fact = medium_confidence("data", "qimai")
        assert fact.value == "data"
        assert fact.confidence == Confidence.MEDIUM
