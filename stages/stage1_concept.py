"""
阶段1：产品概念解析。

输入：str — 用户自然语言描述
输出：ProductBrief → 桥接到 ProductConcept
"""

from __future__ import annotations

from datetime import datetime

from models.brief import ProductBrief
from models import ProductConcept, SourcedFact, Confidence
from lib.parser import ProductBriefParser


_parser = ProductBriefParser()


def parse_product_brief(user_input: str) -> ProductBrief:
    """
    从自然语言中解析 ProductBrief。

    使用规则驱动的 ProductBriefParser，无需 LLM。
    输出所有字段带归因标注 (user_stated / model_inferred / needs_confirmation)。

    Args:
        user_input: 用户自然语言描述。

    Returns:
        ProductBrief。
    """
    return _parser.parse(user_input)


def _brief_to_concept(brief: ProductBrief) -> ProductConcept:
    """ProductBrief → ProductConcept 桥接（已有实现，保持不变）。"""
    from models.brief import Attribution as Attr

    now = datetime.now()

    def _to_fact(av):
        if av is None:
            return SourcedFact(value=None, source="user_input",
                               collected_at=now, confidence=Confidence.LOW,
                               note="用户未提及")
        conf_map = {
            Attr.USER_STATED: Confidence.HIGH,
            Attr.MODEL_INFERRED: Confidence.MEDIUM,
            Attr.NEEDS_CONFIRMATION: Confidence.LOW,
        }
        return SourcedFact(
            value=av.value,
            source="user_input" if av.attribution == Attr.USER_STATED else "model_inference",
            collected_at=now,
            confidence=conf_map.get(av.attribution, Confidence.LOW),
            note=av.note or av.evidence,
        )

    return ProductConcept(
        product_name=brief.product_name or "",
        one_liner=str(brief.one_liner.value) if brief.one_liner.value else brief.raw_input[:100],
        category=_to_fact(brief.category),
        sub_category=_to_fact(brief.sub_category),
        target_users=_to_fact(brief.target_users),
        core_features=_to_fact(brief.core_features),
        platform=_to_fact(brief.platforms),
        monetization=_to_fact(brief.monetization),
        differentiators=_to_fact(brief.differentiators),
        reference_products=SourcedFact(
            value=brief.reference_products,
            source="user_input",
            collected_at=now,
            confidence=Confidence.HIGH if brief.reference_products else Confidence.LOW,
        ),
        raw_input=brief.raw_input,
        parsed_at=now,
    )


def run(ctx, user_input: str) -> ProductConcept:
    """流水线阶段1。"""
    brief = parse_product_brief(user_input)
    concept = _brief_to_concept(brief)
    summary = brief.attribution_summary()
    ctx.log(
        f"Stage 1: user_stated={summary['user_stated']}, "
        f"model_inferred={summary['model_inferred']}, "
        f"needs_confirmation={summary['needs_confirmation']}"
    )
    if brief.needs_clarification:
        ctx.log(f"Needs clarification: {len(brief.needs_clarification)} question(s)")
    return concept
