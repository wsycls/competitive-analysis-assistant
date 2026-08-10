"""
AppGrowing 广告情报适配器 — AppGrowingAdapter。

AppGrowing (appgrowing.cn) 是国内移动广告情报分析平台，提供：
    - 广告素材监测
    - 广告投放趋势
    - 投放渠道分析
    - 竞品推广策略分析

API 需要认证（企业账号）。
官方 API 地址：https://api.appgrowing.cn/

本项目用于：分析竞品的推广策略、广告投放力度、获客成本等。
"""

from __future__ import annotations

from typing import Any

from .base import BaseAdapter, AdapterConfig, AdapterResult


class AppGrowingAdapter(BaseAdapter):
    """
    AppGrowing 广告情报适配器。

    提供：
        - 搜索广告素材
        - 获取 App 投放概况
        - 投放趋势分析
    """

    @property
    def adapter_name(self) -> str:
        return "appgrowing"

    def __init__(self, config: AdapterConfig | None = None):
        if config is None:
            config = AdapterConfig(
                base_url="https://api.appgrowing.cn",
                rate_limit=10,
                timeout=30,
            )
        super().__init__(config)

    def search(
        self, keyword: str, platform: str = "ios", limit: int = 20
    ) -> list[dict]:
        """
        搜索广告素材。

        GET /ad/search?keyword={keyword}&platform={platform}

        Args:
            keyword:  搜索关键词（App 名称或品类）。
            platform: ios / android。
            limit:    返回条数。

        Returns:
            list[dict] — 广告素材列表。
        """
        self._rate_limit_wait()
        print(
            f"[AppGrowingAdapter.search] API not configured for keyword '{keyword}'."
        )
        return []

    def fetch_app_info(self, app_id: str, platform: str = "ios") -> AdapterResult:
        """
        获取 App 的广告投放概况。

        返回：投放素材数量、投放天数、主要投放渠道、素材类型分布等。
        """
        self._rate_limit_wait()
        url = f"{self.config.base_url}/app/ad-overview?appid={app_id}"
        return AdapterResult(
            success=False,
            error="AppGrowing API key not configured.",
            source_url=url,
        )

    def fetch_ad_trend(self, app_id: str, days: int = 30) -> AdapterResult:
        """
        获取广告投放趋势。

        GET /app/ad-trend?appid={app_id}&days={days}
        """
        self._rate_limit_wait()
        url = f"{self.config.base_url}/app/ad-trend?appid={app_id}&days={days}"
        return AdapterResult(
            success=False,
            error="AppGrowing API key not configured.",
            source_url=url,
        )
