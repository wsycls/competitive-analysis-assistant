"""
基础数据模型 — SourcedFact 和 Confidence。

系统中的所有事实数据都必须使用 SourcedFact 包装，包含来源、
采集日期和可信度。严禁出现裸数据（未包装的 str/int/list 等）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Generic, Optional, TypeVar


class Confidence(Enum):
    """
    可信度等级。

    HIGH       — 官方来源（应用商店页面、公司官网、监管文件），
                 或多个独立可靠来源交叉验证。
    MEDIUM     — 单一可靠来源（七麦数据、艾瑞、易观千帆等权威数据平台）。
    LOW        — 间接推断、非权威来源（论坛、博客、自媒体）。
    UNVERIFIED — 待验证，尚未经过来源核验。
    """

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    UNVERIFIED = "unverified"


T = TypeVar("T")


@dataclass
class SourcedFact(Generic[T]):
    """
    所有事实数据的原子包装。

    value=None 表示"已查询但未找到此信息"，与"未查询"有本质区别。
    每个 SourcedFact 都可通过 source + collected_at 追溯到原始出处。

    Attributes:
        value:        实际数据值；None 表示经查询未找到。
        source:       数据来源（URL、数据平台名称、搜索词、文档）。
        collected_at: 数据采集时间（ISO 8601）。
        confidence:   可信度等级。
        note:         补充说明，如"七麦数据未收录此App"或"官方未公开MAU"。
    """

    value: Optional[T]
    source: str
    collected_at: datetime
    confidence: Confidence
    note: str = ""

    def is_unknown(self) -> bool:
        """该事实是否未知（经查询但未找到）。"""
        return self.value is None

    def is_verified(self) -> bool:
        """该事实是否已经过可信度验证（HIGH 或 MEDIUM）。"""
        return self.confidence in (Confidence.HIGH, Confidence.MEDIUM)

    def is_reliable(self) -> bool:
        """该事实是否可靠（HIGH 或 MEDIUM）。"""
        return self.is_verified()

    def to_dict(self) -> dict:
        """序列化为可 JSON 化的字典。"""
        return {
            "value": self.value,
            "source": self.source,
            "collected_at": self.collected_at.isoformat(),
            "confidence": self.confidence.value,
            "note": self.note,
        }


def unknown_fact(
    source: str = "unknown",
    collected_at: datetime | None = None,
    note: str = "",
) -> SourcedFact:
    """快速创建一个"未知"事实。"""
    return SourcedFact(
        value=None,
        source=source,
        collected_at=collected_at or datetime.now(),
        confidence=Confidence.LOW,
        note=note or "数据未被找到",
    )


def high_confidence(
    value: T, source: str, collected_at: datetime | None = None
) -> SourcedFact[T]:
    """快速创建高可信度事实。"""
    return SourcedFact(
        value=value,
        source=source,
        collected_at=collected_at or datetime.now(),
        confidence=Confidence.HIGH,
    )


def medium_confidence(
    value: T, source: str, collected_at: datetime | None = None
) -> SourcedFact[T]:
    """快速创建中等可信度事实。"""
    return SourcedFact(
        value=value,
        source=source,
        collected_at=collected_at or datetime.now(),
        confidence=Confidence.MEDIUM,
    )
