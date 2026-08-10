"""
工具库。

导出：
    source         — SourceTracker 来源跟踪工具。
    confidence     — 可信度评分辅助函数。
    pipeline       — Pipeline 编排器。
    json_validator — JSON Schema 校验器 + 自动重试。
    session        — 会话持久化 + 断点续跑。
"""

from .source import SourceTracker
from .confidence import (
    merge_confidence,
    majority_confidence,
    is_reliable,
    completeness_ratio,
)
from .pipeline import Pipeline
from .json_validator import JsonValidator, ValidationResult, ValidationError
from .session import SessionManager, RunMetadata, STAGE_FILES
from .doctor import run_doctor, DoctorReport
from .parser import ProductBriefParser
from .keyword_engine import KeywordEngine
from .dedup import DedupEngine, FilterResult
from .llm_client import (
    LLMConfig, LLMClient, LLMCache, SemanticMode,
    ClaudeCLIClient, NoOpLLMClient, FakeLLMClient,
    create_llm_client_from_env,
    SCHEMA_VERSION, VALID_COMPETITOR_RELATIONS, VALID_PRODUCT_TYPES,
)

__all__ = [
    # source
    "SourceTracker",
    # confidence
    "merge_confidence",
    "majority_confidence",
    "is_reliable",
    "completeness_ratio",
    # pipeline
    "Pipeline",
    # json_validator
    "JsonValidator",
    "ValidationResult",
    "ValidationError",
    # session
    "SessionManager",
    "RunMetadata",
    "STAGE_FILES",
    # doctor
    "run_doctor",
    "DoctorReport",
    # llm_client
    "LLMConfig", "LLMClient", "LLMCache", "SemanticMode",
    "ClaudeCLIClient", "NoOpLLMClient", "FakeLLMClient",
    "create_llm_client_from_env",
    "SCHEMA_VERSION", "VALID_COMPETITOR_RELATIONS", "VALID_PRODUCT_TYPES",
    # dedup
    "DedupEngine", "FilterResult",
]
