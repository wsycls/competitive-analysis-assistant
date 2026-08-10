"""
App Store 适配器 — AppStoreAdapter。

基于 iTunes Search API (itunes.apple.com/lookup 和 /search)。

API 文档：https://developer.apple.com/library/archive/documentation/AudioVideo/Conceptual/iTuneSearchAPI/

接口：
    - search:   GET https://itunes.apple.com/search?term={keyword}&country={country}&entity=software&limit={limit}
    - lookup:   GET https://itunes.apple.com/lookup?id={app_id}&country={country}

无需 API Key，但有限速（建议 ~20 次/分钟）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import quote

from .base import BaseAdapter, AdapterConfig, AdapterResult


class AppStoreAdapter(BaseAdapter):
    """
    App Store Search API 适配器。

    无需认证，通过 iTunes Search API 查询。
    支持按关键词搜索和按 ID 查询详情。
    """

    @property
    def adapter_name(self) -> str:
        return "app_store"

    def __init__(self, config: AdapterConfig | None = None):
        if config is None:
            config = AdapterConfig(
                base_url="https://itunes.apple.com",
                rate_limit=20,
                timeout=30,
            )
        super().__init__(config)

    # ================================================================
    # 搜索接口
    # ================================================================

    def search(
        self, keyword: str, platform: str = "ios", limit: int = 20, country: str = "cn"
    ) -> list[dict]:
        """
        在 App Store 中搜索应用。

        GET https://itunes.apple.com/search
            ?term={keyword}&country={country}&entity=software&limit={limit}

        Args:
            keyword:  搜索关键词。
            platform: 固定为 "ios"。
            limit:    返回条数上限。
            country:  国家代码，默认 cn。

        Returns:
            list[dict] — 搜索结果，每条包含：
                - trackId:       App ID
                - trackName:     App 名称
                - primaryGenreName: 分类
                - sellerName:    开发者
                - description:   描述
                - artworkUrl512: 图标
                - version:       版本号
                - currentVersionReleaseDate: 最后更新
                - averageUserRating: 评分
                - userRatingCount:    评分数
        """
        self._rate_limit_wait()

        import json
        import urllib.request

        try:
            url = (
                f"{self.config.base_url}/search"
                f"?term={quote(keyword)}"
                f"&country={country}"
                f"&entity=software"
                f"&limit={limit}"
            )
            req = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            results = data.get("results", [])
            formatted = []
            for i, item in enumerate(results):
                formatted.append({
                    "app_name": item.get("trackName", ""),
                    "app_id": str(item.get("trackId", "")),
                    "platform": "app_store",
                    "category": item.get("primaryGenreName", ""),
                    "developer": item.get("sellerName", ""),
                    "icon_url": item.get("artworkUrl512", ""),
                    "snippet": item.get("description", "")[:200],
                    "search_rank": i + 1,
                    "version": item.get("version", ""),
                    "last_updated": item.get("currentVersionReleaseDate", ""),
                    "rating": item.get("averageUserRating"),
                    "rating_count": item.get("userRatingCount"),
                    "bundle_id": item.get("bundleId", ""),
                })
            return formatted
        except Exception as exc:
            # 返回空列表而非抛出异常，保持流水线韧性
            print(f"[AppStoreAdapter.search] Error for '{keyword}': {exc}")
            return []

    # ================================================================
    # 详情接口
    # ================================================================

    def fetch_app_info(self, app_id: str, platform: str = "ios", country: str = "cn") -> AdapterResult:
        """
        获取单个 App 的详细信息。

        GET https://itunes.apple.com/lookup?id={app_id}&country={country}

        Args:
            app_id:   App Store trackId。
            platform: 固定为 "ios"。
            country:  国家代码，默认 cn。

        Returns:
            AdapterResult — 包含完整的 App 信息。
        """
        self._rate_limit_wait()

        import json
        import urllib.request

        url = f"{self.config.base_url}/lookup?id={app_id}&country={country}"
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            results = data.get("results", [])
            if results:
                return AdapterResult(
                    success=True,
                    data=results[0],
                    source_url=f"https://apps.apple.com/cn/app/id{app_id}",
                )
            return AdapterResult(
                success=False,
                error=f"App {app_id} not found",
                source_url=url,
            )
        except Exception as exc:
            return AdapterResult(
                success=False,
                error=str(exc),
                source_url=url,
            )
