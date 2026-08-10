"""
Google Play 适配器 — GooglePlayAdapter。

Google Play 没有官方公开 API。推荐方式：
    1. google-play-scraper (Python 库) — 零依赖，直接抓取
    2. Play Store 内部 API — 需要 token，不稳定

本项目采用 google-play-scraper 方案：
    pip install google-play-scraper

接口：
    search:     google_play_scraper.search(keyword, country, lang)
    app_info:   google_play_scraper.app(app_id, country, lang)
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .base import BaseAdapter, AdapterConfig, AdapterResult


class GooglePlayAdapter(BaseAdapter):
    """
    Google Play 适配器。

    使用 google-play-scraper 库搜索和获取 App 信息。
    不需要 API Key，但需处理可能的风控限制。
    """

    @property
    def adapter_name(self) -> str:
        return "google_play"

    def __init__(self, config: AdapterConfig | None = None):
        if config is None:
            config = AdapterConfig(
                rate_limit=5,  # Google Play 风控较严，建议低频
                timeout=30,
            )
        super().__init__(config)

    # ================================================================
    # 搜索接口
    # ================================================================

    def search(
        self,
        keyword: str,
        platform: str = "android",
        limit: int = 20,
        country: str = "cn",
        lang: str = "zh",
    ) -> list[dict]:
        """
        在 Google Play 中搜索应用。

        Args:
            keyword:  搜索关键词。
            platform: 固定为 "android"。
            limit:    返回条数上限。
            country:  国家代码。
            lang:     语言代码。

        Returns:
            list[dict] — 搜索结果。
        """
        self._rate_limit_wait()

        try:
            from google_play_scraper import search as gp_search

            results = gp_search(
                keyword,
                lang=lang,
                country=country,
                n_hits=limit,
            )

            formatted = []
            for i, item in enumerate(results):
                formatted.append({
                    "app_name": item.get("title", ""),
                    "app_id": item.get("appId", ""),
                    "platform": "google_play",
                    "category": item.get("genre", ""),
                    "developer": item.get("developer", ""),
                    "icon_url": item.get("icon", ""),
                    "snippet": item.get("summary", "")[:200],
                    "search_rank": i + 1,
                    "rating": item.get("score"),
                    "rating_count": item.get("ratings"),
                    "installs": item.get("installs", ""),
                    "price": item.get("price", 0),
                    "free": item.get("free", True),
                })
            return formatted
        except ImportError:
            print(
                "[GooglePlayAdapter] google-play-scraper not installed. "
                "Run: pip install google-play-scraper"
            )
            return []
        except Exception as exc:
            print(f"[GooglePlayAdapter.search] Error for '{keyword}': {exc}")
            return []

    # ================================================================
    # 详情接口
    # ================================================================

    def fetch_app_info(
        self, app_id: str, platform: str = "android", lang: str = "zh", country: str = "cn"
    ) -> AdapterResult:
        """
        获取单个 App 的详细信息。

        Args:
            app_id:  Google Play package name。
            platform: 固定为 "android"。
            lang:    语言代码。
            country: 国家代码。

        Returns:
            AdapterResult。
        """
        self._rate_limit_wait()

        try:
            from google_play_scraper import app as gp_app

            data = gp_app(app_id, lang=lang, country=country)

            return AdapterResult(
                success=True,
                data=data,
                source_url=f"https://play.google.com/store/apps/details?id={app_id}",
            )
        except ImportError:
            return AdapterResult(
                success=False,
                error="google-play-scraper not installed. Run: pip install google-play-scraper",
                source_url=f"https://play.google.com/store/apps/details?id={app_id}",
            )
        except Exception as exc:
            return AdapterResult(
                success=False,
                error=str(exc),
                source_url=f"https://play.google.com/store/apps/details?id={app_id}",
            )
