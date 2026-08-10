"""
阶段4：去重与筛选漏斗（LLM语义分类 + 规则校验）。

输入：list[RawDiscovery]
输出：FilterResult + 人工确认表
"""

from __future__ import annotations

from lib.dedup import DedupEngine


def run(ctx, raw_items, category_name: str = "",
        features: list[str] = None, target_users: list[str] = None,
        reference_products: list[str] = None,
        concept_brief: dict = None,
        manual_overrides: dict[str, str] | None = None,
        llm_client=None):
    engine = DedupEngine(llm_client=llm_client)
    result = engine.process(
        raw_items, category_name, features, target_users,
        reference_products, concept_brief=concept_brief,
        manual_overrides=manual_overrides,
    )
    ctx.log(f"Stage 4: {result.funnel_summary().replace(chr(10), ' | ')}")
    return result
