"""
Keyword suggestion API endpoints.

POST /api/v1/keyword-suggestions — generate keywords without creating a Run (stateless preview)

This endpoint is intentionally stateless:
- Does NOT create a Run
- Does NOT generate a Run directory
- Does NOT start a workflow
- Does NOT call App Store search
- Does NOT write to completed_steps
- Does NOT produce formal task records
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from services.keyword_suggestion_service import (
    generate_keyword_suggestions,
    _make_fingerprint,
)

router = APIRouter(tags=["keyword-suggestions"])


class KeywordSuggestionRequest(BaseModel):
    description: str = Field(..., min_length=1, max_length=5000,
                             description="产品/竞品需求描述")
    app_store_region: str = Field(default="cn", description="App Store地区: cn|us|jp")
    force_refresh: bool = Field(default=False, description="强制刷新，跳过缓存")


class KeywordSuggestionResponse(BaseModel):
    success: bool
    suggestion_source: str  # "llm" | "deterministic" | "cache"
    description_fingerprint: str
    interpreted_product_type: str
    core_needs: list[str]
    target_users: list[str]
    usage_scenarios: list[str]
    search_keywords: list[str]
    exclude_keywords: list[str]
    short_explanation: str
    generated_at: str = ""


@router.post("/api/v1/keyword-suggestions", response_model=KeywordSuggestionResponse)
async def suggest_keywords(request: KeywordSuggestionRequest):
    """Generate App Store search keyword suggestions from a product description.

    This is a stateless preview endpoint. No Run is created.
    Use this to preview keywords before confirming and creating a formal task.

    On LLM failure:
    - Falls back to deterministic keyword extraction
    - Returns suggestion_source="deterministic"
    - User can still manually edit keywords

    Cache:
    - Same (description, region, prompt_version) returns cached result
    - Use force_refresh=true to bypass cache
    """
    if not request.description or not request.description.strip():
        return KeywordSuggestionResponse(
            success=False,
            suggestion_source="deterministic",
            description_fingerprint="",
            interpreted_product_type="",
            core_needs=[],
            target_users=[],
            usage_scenarios=[],
            search_keywords=[],
            exclude_keywords=[],
            short_explanation="需求描述不能为空",
            generated_at="",
        )

    if request.app_store_region not in ("cn", "us", "jp"):
        return KeywordSuggestionResponse(
            success=False,
            suggestion_source="deterministic",
            description_fingerprint="",
            interpreted_product_type="",
            core_needs=[],
            target_users=[],
            usage_scenarios=[],
            search_keywords=[],
            exclude_keywords=[],
            short_explanation=f"不支持的地区: {request.app_store_region}，支持: cn, us, jp",
            generated_at="",
        )

    try:
        suggestion = generate_keyword_suggestions(
            description=request.description.strip(),
            app_store_region=request.app_store_region,
            force_refresh=request.force_refresh,
        )
    except Exception as e:
        return KeywordSuggestionResponse(
            success=False,
            suggestion_source="deterministic",
            description_fingerprint="",
            interpreted_product_type="",
            core_needs=[],
            target_users=[],
            usage_scenarios=[],
            search_keywords=[],
            exclude_keywords=[],
            short_explanation=f"关键词生成失败: {str(e)[:200]}",
            generated_at="",
        )

    return KeywordSuggestionResponse(
        success=True,
        suggestion_source=suggestion.suggestion_source,
        description_fingerprint=suggestion.description_fingerprint,
        interpreted_product_type=suggestion.interpreted_product_type,
        core_needs=suggestion.core_needs,
        target_users=suggestion.target_users,
        usage_scenarios=suggestion.usage_scenarios,
        search_keywords=suggestion.search_keywords,
        exclude_keywords=suggestion.exclude_keywords,
        short_explanation=suggestion.short_explanation,
        generated_at=suggestion.generated_at,
    )
