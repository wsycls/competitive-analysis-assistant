"""
易观千帆适配器 — AnalysysAdapter。

易观千帆 (analysys.cn) 是国内移动互联网产品用户行为分析平台，提供：
    - 月活/日活数据
    - 用户使用时长、启动次数
    - 用户留存率
    - 用户画像（性别、年龄、地域、消费水平）

API 需要认证（企业账号）。
官网：https://www.analysys.cn/
千帆产品：https://qianfan.analysys.cn/

本项目用于：获取竞品的 DAU/MAU、用户画像、留存率等行为数据。
"""

from __future__ import annotations

from typing import Any

from .base import BaseAdapter, AdapterConfig, AdapterResult


class AnalysysAdapter(BaseAdapter):
    """
    易观千帆适配器。

    提供：
        - App 活跃度查询（DAU/MAU）
        - 用户画像
        - 使用时长/启动次数
        - 留存率
    """

    @property
    def adapter_name(self) -> str:
        return "analysys"

    def __init__(self, config: AdapterConfig | None = None):
        if config is None:
            config = AdapterConfig(
                base_url="https://qianfan.analysys.cn/api",
                rate_limit=10,
                timeout=30,
            )
        super().__init__(config)

    def search(
        self, keyword: str, platform: str = "ios", limit: int = 20
    ) -> list[dict]:
        """
        搜索 App。

        GET /app/search?keyword={keyword}

        Args:
            keyword:  App 名称或关键词。
            platform: ios / android。
            limit:    返回条数。

        Returns:
            list[dict] — App 列表（含 app_id, app_name, category 等）。
        """
        self._rate_limit_wait()
        print(f"[AnalysysAdapter.search] API not configured for '{keyword}'.")
        return []

    def fetch_app_info(self, app_id: str, platform: str = "ios") -> AdapterResult:
        """
        获取 App 基础信息（在千帆中的 ID 和分类）。
        """
        self._rate_limit_wait()
        url = f"{self.config.base_url}/app/info?appid={app_id}"
        return AdapterResult(
            success=False,
            error="Analysys API key not configured.",
            source_url=url,
        )

    # ================================================================
    # 活跃度数据（易观千帆核心能力）
    # ================================================================

    def fetch_active_users(self, app_id: str, period: str = "monthly") -> AdapterResult:
        """
        获取活跃用户数据。

        GET /app/active-users?appid={app_id}&period={period}

        Args:
            app_id: 易观千帆中的 App ID。
            period: "daily" / "monthly"。

        Returns:
            AdapterResult — 包含 DAU/MAU 数据、趋势图数据。
        """
        self._rate_limit_wait()
        url = f"{self.config.base_url}/app/active-users?appid={app_id}&period={period}"
        print(f"[AnalysysAdapter.fetch_active_users] API not configured.")
        return AdapterResult(
            success=False,
            error="Analysys API key not configured.",
            source_url=url,
        )

    def fetch_engagement(self, app_id: str) -> AdapterResult:
        """
        获取用户参与度数据。

        GET /app/engagement?appid={app_id}

        返回：人均使用时长、人均启动次数、人均使用天数。
        """
        self._rate_limit_wait()
        url = f"{self.config.base_url}/app/engagement?appid={app_id}"
        print(f"[AnalysysAdapter.fetch_engagement] API not configured.")
        return AdapterResult(
            success=False,
            error="Analysys API key not configured.",
            source_url=url,
        )

    def fetch_user_profile(self, app_id: str) -> AdapterResult:
        """
        获取用户画像数据。

        GET /app/user-profile?appid={app_id}

        返回：性别分布、年龄分布、地域分布、消费水平分布、兴趣标签。
        """
        self._rate_limit_wait()
        url = f"{self.config.base_url}/app/user-profile?appid={app_id}"
        print(f"[AnalysysAdapter.fetch_user_profile] API not configured.")
        return AdapterResult(
            success=False,
            error="Analysys API key not configured.",
            source_url=url,
        )

    def fetch_retention(self, app_id: str) -> AdapterResult:
        """
        获取留存率数据。

        GET /app/retention?appid={app_id}

        返回：次日/7日/30日留存率。
        """
        self._rate_limit_wait()
        url = f"{self.config.base_url}/app/retention?appid={app_id}"
        print(f"[AnalysysAdapter.fetch_retention] API not configured.")
        return AdapterResult(
            success=False,
            error="Analysys API key not configured.",
            source_url=url,
        )
