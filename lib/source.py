"""
来源跟踪器 — SourceTracker。

跟踪流水线中每个数据点的来源信息，支持：
    - 注册新来源
    - 查询某事实的来源链
    - 生成审计报告
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class SourceRecord:
    """单条来源记录。

    Attributes:
        url:          来源 URL。
        title:        来源名称/标题。
        platform:     数据平台名称（app_store, qimai, analysys 等）。
        accessed_at:  访问时间。
        content_hash: 页面内容的 hash，用于检测变更。
    """

    url: str
    title: str = ""
    platform: str = ""
    accessed_at: datetime = field(default_factory=datetime.now)
    content_hash: str = ""


@dataclass
class SourceTracker:
    """
    来源跟踪器。

    维护全局来源注册表。每个 SourcedFact 可通过 source 字符串
    引用注册表中的来源。支持来源去重和审计报告生成。
    """

    records: list[SourceRecord] = field(default_factory=list)
    _url_index: dict[str, int] = field(default_factory=dict)

    def register(
        self,
        url: str,
        title: str = "",
        platform: str = "",
        content_hash: str = "",
    ) -> int:
        """
        注册一个来源。若 URL 已存在，返回已有索引。

        Args:
            url:          来源 URL 或标识符。
            title:        来源名称。
            platform:     数据平台。
            content_hash: 内容哈希。

        Returns:
            int — 来源在 records 中的索引。
        """
        if url in self._url_index:
            return self._url_index[url]

        idx = len(self.records)
        record = SourceRecord(
            url=url,
            title=title,
            platform=platform,
            accessed_at=datetime.now(),
            content_hash=content_hash,
        )
        self.records.append(record)
        self._url_index[url] = idx
        return idx

    def get(self, url: str) -> SourceRecord | None:
        """根据 URL 获取来源记录。"""
        idx = self._url_index.get(url)
        if idx is not None:
            return self.records[idx]
        return None

    def summary(self) -> str:
        """生成来源摘要。"""
        return (
            f"SourceTracker: {len(self.records)} registered source(s)"
        )

    def platform_summary(self) -> dict[str, int]:
        """按平台统计来源数量。"""
        counts: dict[str, int] = {}
        for r in self.records:
            p = r.platform or "unknown"
            counts[p] = counts.get(p, 0) + 1
        return counts

    def audit_report(self) -> str:
        """生成完整的审计报告。"""
        lines = [
            "=" * 60,
            "来源审计报告",
            "=" * 60,
            f"总来源数: {len(self.records)}",
            "",
        ]
        for i, r in enumerate(self.records):
            lines.append(f"{i+1}. [{r.platform}] {r.title or r.url}")
            lines.append(f"   URL: {r.url}")
            lines.append(f"   访问时间: {r.accessed_at.isoformat()}")
            lines.append("")
        return "\n".join(lines)
