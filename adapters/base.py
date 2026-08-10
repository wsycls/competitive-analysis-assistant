"""
API 适配器基类 — BaseAdapter。

所有数据源适配器的抽象基类。每个适配器负责：
    1. 搜索/查询接口（如适用）
    2. 数据提取与格式化为 SourcedFact
    3. 速率限制与错误处理

数据源适配器列表：
    AppStoreAdapter     — App Store Search API (itunes.apple.com)
    GooglePlayAdapter   — Google Play 搜索
    QimaiAdapter        — 七麦数据 API (qimai.cn)
    AppGrowingAdapter   — AppGrowing 广告情报 API
    IResearchAdapter    — 艾瑞数据 API
    AnalysysAdapter     — 易观千帆 API
    BaiduIndexAdapter   — 百度指数
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional


@dataclass
class AdapterConfig:
    """适配器配置。

    Attributes:
        api_key:     API 密钥（如需要）。
        api_secret:  API 密钥对（如需要）。
        base_url:    API 基础 URL。
        rate_limit:  每秒最大请求数。
        timeout:     请求超时秒数。
    """

    api_key: str = ""
    api_secret: str = ""
    base_url: str = ""
    rate_limit: int = 10
    timeout: int = 30


@dataclass
class AdapterResult:
    """适配器查询结果。

    Attributes:
        success:    是否成功。
        data:       返回的原始数据。
        error:      错误信息（如果失败）。
        source_url: 数据来源 URL。
        fetched_at: 数据获取时间。
    """

    success: bool
    data: Any = None
    error: str = ""
    source_url: str = ""
    fetched_at: datetime = field(default_factory=datetime.now)


class BaseAdapter(ABC):
    """
    数据源适配器抽象基类。

    子类必须实现：
        - adapter_name: 适配器名称（用于 data_sources 记录）。
        - search(): 搜索接口（如适用）。
        - fetch_app_info(): 获取单个 App 的详细信息。

    子类可选实现：
        - fetch_market_data(): 获取市场数据。
        - fetch_user_profile(): 获取用户画像数据。
    """

    @property
    @abstractmethod
    def adapter_name(self) -> str:
        """适配器名称，如 'qimai', 'app_store'。"""
        ...

    def __init__(self, config: AdapterConfig | None = None):
        self.config = config or AdapterConfig()
        self._last_request_at: datetime | None = None

    @abstractmethod
    def search(
        self, keyword: str, platform: str = "ios", limit: int = 20
    ) -> list[dict]:
        """
        按关键词搜索应用。

        Args:
            keyword:  搜索关键词。
            platform: 目标平台。
            limit:    返回条目数上限。

        Returns:
            list[dict] — 搜索结果列表，每条包含 app_name, app_id, category 等。
        """
        ...

    @abstractmethod
    def fetch_app_info(self, app_id: str, platform: str = "ios") -> AdapterResult:
        """
        获取单个 App 的详细信息。

        Args:
            app_id:   应用商店唯一 ID。
            platform: 目标平台。

        Returns:
            AdapterResult。
        """
        ...

    def fetch_market_data(self, app_id: str) -> AdapterResult:
        """
        获取市场数据（下载量、MAU等）。默认不支持，子类可重写。

        Args:
            app_id: 应用商店 ID。

        Returns:
            AdapterResult — 默认返回 not supported。
        """
        return AdapterResult(
            success=False,
            error=f"Market data not supported by {self.adapter_name}",
            source_url="",
        )

    def fetch_user_profile(self, app_id: str) -> AdapterResult:
        """
        获取用户画像数据。默认不支持，子类可重写。

        Args:
            app_id: 应用商店 ID。

        Returns:
            AdapterResult — 默认返回 not supported。
        """
        return AdapterResult(
            success=False,
            error=f"User profile not supported by {self.adapter_name}",
            source_url="",
        )

    def _rate_limit_wait(self) -> None:
        """简单的速率限制：确保两次请求间隔 >= 1/rate_limit 秒。"""
        if self._last_request_at is None:
            self._last_request_at = datetime.now()
            return
        import time

        elapsed = (datetime.now() - self._last_request_at).total_seconds()
        min_interval = 1.0 / self.config.rate_limit
        if elapsed < min_interval:
            time.sleep(min_interval - elapsed)
        self._last_request_at = datetime.now()
