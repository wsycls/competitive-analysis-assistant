"""
阶段3：竞品广撒网。

输入：list[CategoryKeyword]
输出：list[RawDiscovery]

数据来源：
    - App Store Search API（真实 HTTP 调用）
    - 用户手工添加（CLI --add）
    - CSV/Excel 导入（CLI --import-file）

支持一个关键词获取多条结果，保留原始搜索数据。
"""

from __future__ import annotations

from datetime import datetime

from models.keyword import CategoryKeyword
from models.competitor import RawDiscovery


def _search_app_store(keyword: CategoryKeyword, limit: int = 20) -> list[RawDiscovery]:
    """在 App Store 中搜索。返回 RawDiscovery 列表。"""
    from adapters.app_store import AppStoreAdapter
    adapter = AppStoreAdapter()
    results = adapter.search(keyword.keyword, limit=limit, country="cn")

    discoveries = []
    for item in results:
        discoveries.append(RawDiscovery(
            app_name=item.get("app_name", ""),
            app_id=item.get("app_id", ""),
            platform=item.get("platform", "app_store"),
            category=item.get("category", ""),
            developer=item.get("developer", ""),
            icon_url=item.get("icon_url", ""),
            snippet=item.get("snippet", ""),
            source_keyword=keyword,
            search_rank=item.get("search_rank", 0),
            source_url=f"https://apps.apple.com/cn/app/id{item.get('app_id', '')}",
            discovered_at=datetime.now(),
        ))
    return discoveries


def _import_from_csv(filepath: str, keyword: CategoryKeyword) -> list[RawDiscovery]:
    """从 CSV 文件导入竞品。"""
    import csv
    discoveries = []
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for i, row in enumerate(reader):
                discoveries.append(RawDiscovery(
                    app_name=row.get("app_name", row.get("name", "")),
                    app_id=row.get("app_id", row.get("id", "")),
                    platform=row.get("platform", "manual_import"),
                    category=row.get("category", ""),
                    developer=row.get("developer", ""),
                    icon_url=row.get("icon_url", ""),
                    snippet=row.get("snippet", row.get("description", "")),
                    source_keyword=keyword,
                    search_rank=i + 1,
                    source_url=row.get("source_url", f"csv_import:{filepath}"),
                    discovered_at=datetime.now(),
                ))
    except Exception as exc:
        print(f"[Stage3] CSV import error: {exc}")
        return []
    return discoveries


def run(ctx, keywords: list[CategoryKeyword], extra_entries: list[dict] | None = None,
        import_file: str | None = None) -> list[RawDiscovery]:
    """
    在应用商店中搜索 + 手工添加 + 文件导入。

    Args:
        ctx:           PipelineContext。
        keywords:      list[CategoryKeyword] — 阶段2输出。
        extra_entries: 手工添加的竞品列表 [{"app_name": ..., "app_id": ..., ...}, ...]。
        import_file:   CSV 文件路径。

    Returns:
        list[RawDiscovery] — 合并后的原始发现列表。
    """
    all_discoveries: list[RawDiscovery] = []

    for kw in keywords:
        try:
            results = _search_app_store(kw, limit=10)
            all_discoveries.extend(results)
            ctx.log(f"  keyword '{kw.keyword}': {len(results)} results from App Store")
        except Exception as exc:
            ctx.error(f"App Store search failed for '{kw.keyword}': {exc}")
            # 不抛异常，继续下一个关键词

    # 手工添加
    if extra_entries:
        import_kw = CategoryKeyword(
            keyword="manual_add", keyword_type="manual", category_path=[],
            platform="manual", language="zh-CN", rationale="用户手工添加",
            generated_from="manual", confidence="high", generated_at=datetime.now(),
        )
        for entry in extra_entries:
            all_discoveries.append(RawDiscovery(
                app_name=entry.get("app_name", ""),
                app_id=entry.get("app_id", ""),
                platform=entry.get("platform", "manual"),
                category=entry.get("category", ""),
                developer=entry.get("developer", ""),
                icon_url=entry.get("icon_url", ""),
                snippet=entry.get("snippet", ""),
                source_keyword=import_kw,
                search_rank=0,
                source_url=entry.get("source_url", "manual_add"),
                discovered_at=datetime.now(),
            ))
        ctx.log(f"  manual add: {len(extra_entries)} entries")

    # CSV 导入
    if import_file:
        import_kw2 = CategoryKeyword(
            keyword=f"import:{import_file}", keyword_type="csv_import", category_path=[],
            platform="csv", language="zh-CN", rationale=f"CSV导入: {import_file}",
            generated_from="file", confidence="medium", generated_at=datetime.now(),
        )
        imported = _import_from_csv(import_file, import_kw2)
        all_discoveries.extend(imported)
        ctx.log(f"  CSV import: {len(imported)} entries from {import_file}")

    ctx.log(f"Stage 3: {len(all_discoveries)} total discoveries")
    return all_discoveries
