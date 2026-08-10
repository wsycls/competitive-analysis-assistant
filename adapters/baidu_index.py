"""
百度指数适配器 — BaiduIndexAdapter。

百度指数 (index.baidu.com) 提供关键词搜索热度趋势，可用于：
    - 竞品搜索热度对比
    - 搜索趋势分析（上升/下降/季节性）
    - 地域分布
    - 人群属性（年龄/性别分布）

百度指数没有公开 API，通常通过以下方式获取：
    1. 手动登录百度指数 → 导出 CSV
    2. 使用第三方数据服务（如艾瑞、易观已涵盖）
    3. 自动化抓取（需要 cookie + 解密，稳定性差）

本项目采用方式：
    - 优先使用第三方数据服务（艾瑞/易观）的趋势数据
    - 本适配器提供手动上传 CSV 的解析入口
    - 提供百度指数 URL 构造（供手动查阅）

官网：https://index.baidu.com/
"""

from __future__ import annotations

import csv
from datetime import datetime
from io import StringIO
from typing import Any

from .base import BaseAdapter, AdapterConfig, AdapterResult


class BaiduIndexAdapter(BaseAdapter):
    """
    百度指数适配器。

    由于百度指数没有公开 API，本适配器：
        1. 提供 CSV 导入解析（手动导出后导入）
        2. 提供 URL 构造（用于手动查阅）
        3. 标记为 LOW 可信度（因为数据非自动化获取）
    """

    @property
    def adapter_name(self) -> str:
        return "baidu_index"

    def __init__(self, config: AdapterConfig | None = None):
        if config is None:
            config = AdapterConfig(
                base_url="https://index.baidu.com",
                rate_limit=1,
                timeout=30,
            )
        super().__init__(config)

    def search(
        self, keyword: str, platform: str = "ios", limit: int = 20
    ) -> list[dict]:
        """
        百度指数不支持 App 搜索，此方法返回空。
        建议使用 fetch_trend() 获取关键词热度趋势。
        """
        return []

    def fetch_app_info(self, app_id: str, platform: str = "ios") -> AdapterResult:
        """
        百度指数不提供 App 级信息，此方法返回不支持。
        """
        return AdapterResult(
            success=False,
            error="Baidu Index does not provide app-level data. Use fetch_trend().",
            source_url="",
        )

    # ================================================================
    # 趋势查询
    # ================================================================

    def fetch_trend(self, keyword: str, start_date: str = "", end_date: str = "") -> AdapterResult:
        """
        获取关键词搜索指数趋势。

        通过手动导出 CSV 后解析。CSV 格式：
            日期,搜索指数
            2026-07-01,12345
            2026-07-02,13456

        Args:
            keyword:    关键词。
            start_date: 起始日期。
            end_date:   结束日期。

        Returns:
            AdapterResult — 如果 CSV 文件存在则解析返回。

        Future: 可扩展为自动抓取（需要 cookie + 解密算法）。
        """
        self._rate_limit_wait()

        # 尝试从本地 CSV 文件读取
        import os

        csv_path = f"data/baidu_index_{keyword}_{start_date}_{end_date}.csv"
        if os.path.exists(csv_path):
            try:
                with open(csv_path, "r", encoding="utf-8") as f:
                    content = f.read()
                reader = csv.DictReader(StringIO(content))
                data = list(reader)
                return AdapterResult(
                    success=True,
                    data=data,
                    source_url=f"https://index.baidu.com/v2/main/index.html#/trend/{keyword}",
                )
            except Exception as exc:
                return AdapterResult(success=False, error=str(exc), source_url=csv_path)

        url = f"https://index.baidu.com/v2/main/index.html#/trend/{keyword}"
        return AdapterResult(
            success=False,
            error=(
                "Baidu Index requires manual CSV export. "
                f"Export data from {url} and save to {csv_path}"
            ),
            source_url=url,
        )

    def compare_trends(self, keywords: list[str]) -> AdapterResult:
        """
        对比多个关键词的搜索趋势。

        Args:
            keywords: 关键词列表，最多5个。

        Returns:
            AdapterResult — 各关键词的趋势对比数据。
        """
        self._rate_limit_wait()
        url = (
            "https://index.baidu.com/v2/main/index.html#/trend/"
            + "?words=" + ",".join(keywords)
        )
        return AdapterResult(
            success=False,
            error="Baidu Index trend comparison requires manual export.",
            source_url=url,
        )

    # ================================================================
    # 工具方法
    # ================================================================

    @staticmethod
    def get_index_url(keyword: str) -> str:
        """获取百度指数查询页面 URL。"""
        return f"https://index.baidu.com/v2/main/index.html#/trend/{keyword}"

    @staticmethod
    def get_compare_url(*keywords: str) -> str:
        """获取多关键词对比页面 URL。"""
        words = ",".join(keywords[:5])  # 最多5个
        return f"https://index.baidu.com/v2/main/index.html#/trend/?words={words}"
