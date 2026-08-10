"""
阶段2：动态关键词生成。

输入：ProductConcept
输出：list[CategoryKeyword]

使用 KeywordEngine 生成 10 类搜索关键词。
"""

from __future__ import annotations

from models.keyword import CategoryKeyword
from lib.keyword_engine import KeywordEngine


_engine = KeywordEngine()


def run(ctx, concept) -> list[CategoryKeyword]:
    """从产品概念生成多类型搜索关键词。"""
    from models.brief import ProductBrief

    # 从 concept 重建 ProductBrief（以便 KeywordEngine 使用）
    # 使用 concept 的原始 raw_input
    from lib.parser import ProductBriefParser
    parser = ProductBriefParser()
    brief = parser.parse(concept.raw_input)

    keywords = _engine.generate(brief)

    ctx.log(f"Stage 2: generated {len(keywords)} keywords")
    if keywords:
        types = set(k.keyword_type for k in keywords)
        ctx.log(f"  keyword types: {', '.join(sorted(types))}")

    return keywords
