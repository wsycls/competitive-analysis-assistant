"""
API 适配器包。

提供 7 个数据源适配器：

    AppStoreAdapter     — App Store Search API (免费，无需 Key)
    GooglePlayAdapter   — Google Play (google-play-scraper)
    QimaiAdapter        — 七麦数据 (qimai.cn) — 下载量、排名、收入预估
    AppGrowingAdapter   — AppGrowing — 广告投放情报
    IResearchAdapter    — 艾瑞数据 — 行业报告、市场规模
    AnalysysAdapter     — 易观千帆 — DAU/MAU、用户画像
    BaiduIndexAdapter   — 百度指数 — 搜索热度趋势

使用方式：

    from adapters import AppStoreAdapter, QimaiAdapter

    app_store = AppStoreAdapter()
    results = app_store.search("社交", limit=50)

    qimai = QimaiAdapter(AdapterConfig(api_key="...", api_secret="..."))
    info = qimai.fetch_app_info("1234567890")
"""

from .base import BaseAdapter, AdapterConfig, AdapterResult
from .app_store import AppStoreAdapter
from .google_play import GooglePlayAdapter
from .qimai import QimaiAdapter
from .appgrowing import AppGrowingAdapter
from .iresearch import IResearchAdapter
from .analysys import AnalysysAdapter
from .baidu_index import BaiduIndexAdapter

__all__ = [
    "BaseAdapter",
    "AdapterConfig",
    "AdapterResult",
    "AppStoreAdapter",
    "GooglePlayAdapter",
    "QimaiAdapter",
    "AppGrowingAdapter",
    "IResearchAdapter",
    "AnalysysAdapter",
    "BaiduIndexAdapter",
]
