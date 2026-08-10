"""
艾瑞数据适配器 — IResearchAdapter。

艾瑞数据 (iresearch.cn) 是中国互联网行业研究机构，提供：
    - 行业研究报告
    - 用户行为数据
    - 市场规模与趋势
    - 用户画像

API 需要认证（企业账号）。
官网：https://www.iresearch.cn/
数据产品：https://data.iresearch.com.cn/

本项目用于：获取行业市场规模、用户规模、PEST分析素材。
"""

from __future__ import annotations

from typing import Any

from .base import BaseAdapter, AdapterConfig, AdapterResult


class IResearchAdapter(BaseAdapter):
    """
    艾瑞数据适配器。

    提供：
        - 行业报告检索
        - 市场规模数据
        - 用户画像数据
    """

    @property
    def adapter_name(self) -> str:
        return "iresearch"

    def __init__(self, config: AdapterConfig | None = None):
        if config is None:
            config = AdapterConfig(
                base_url="https://data.iresearch.com.cn/api",
                rate_limit=5,
                timeout=60,
            )
        super().__init__(config)

    def search(
        self, keyword: str, platform: str = "ios", limit: int = 20
    ) -> list[dict]:
        """
        搜索行业报告。

        GET /report/search?keyword={keyword}&page_size={limit}

        返回：报告标题、摘要、发布时间、覆盖行业、关键数据点。
        """
        self._rate_limit_wait()
        print(f"[IResearchAdapter.search] API not configured for '{keyword}'.")
        return []

    def fetch_app_info(self, app_id: str, platform: str = "ios") -> AdapterResult:
        """
        艾瑞数据不直接提供 App 级数据，此方法返回不支持。

        建议使用 fetch_industry_report() 获取行业级别数据。
        """
        return AdapterResult(
            success=False,
            error="IResearch does not provide app-level data. Use fetch_industry_report().",
            source_url="",
        )

    def fetch_industry_report(self, industry: str) -> AdapterResult:
        """
        获取行业分析报告。

        GET /industry/report?industry={industry}

        Args:
            industry: 行业名称，如"游戏社区"、"短视频"、"社交"。

        Returns:
            AdapterResult — 包含市场规模、用户数据、趋势等。
        """
        self._rate_limit_wait()
        url = f"{self.config.base_url}/industry/report?industry={industry}"
        print(f"[IResearchAdapter.fetch_industry_report] API not configured.")
        return AdapterResult(
            success=False,
            error="IResearch API key not configured.",
            source_url=url,
        )

    def fetch_user_profile(self, app_id: str) -> AdapterResult:
        """
        获取品类用户画像数据。

        GET /user/profile?industry={industry}

        返回：性别分布、年龄分布、地域分布、兴趣标签等。
        """
        self._rate_limit_wait()
        url = f"{self.config.base_url}/user/profile?appid={app_id}"
        print(f"[IResearchAdapter.fetch_user_profile] API not configured.")
        return AdapterResult(
            success=False,
            error="IResearch API key not configured.",
            source_url=url,
        )
