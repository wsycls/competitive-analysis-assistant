"""
流水线编排器 — PipelineContext 和 run_pipeline。

支持会话持久化：每个阶段结果保存到 runs/{run_id}/。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .stage1_concept import run as stage1
from .stage2_keywords import run as stage2
from .stage3_discovery import run as stage3
from .stage4_filter import run as stage4
from .stage5_enrich import run as stage5
from .stage6_classify import run as stage6
from .stage7_select import run as stage7
from .stage8_market import run as stage8
from .stage9_deep import run as stage9
from .stage10_report import run as stage10

from models import ProductConcept
from models.report import Report


@dataclass
class PipelineContext:
    run_id: str
    started_at: datetime
    user_input: str
    audit_log: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    session_manager: object | None = None

    def log(self, message: str) -> None:
        ts = datetime.now().isoformat()
        entry = f"[{ts}] {message}"
        self.audit_log.append(entry)
        print(f"  {message}")

    def error(self, message: str) -> None:
        ts = datetime.now().isoformat()
        entry = f"[{ts}] ERROR: {message}"
        self.errors.append(entry)
        print(f"  ! {message}")

    def save_stage(self, stage_num: int, data, as_type: str = "json") -> str | None:
        """持久化阶段输出。"""
        if self.session_manager is None:
            return None
        if as_type == "json":
            return self.session_manager.save_json(self.run_id, stage_num, data)
        return None


def run_pipeline(user_input: str, run_id: str | None = None,
                 session_manager=None) -> Report:
    """执行完整 10 阶段流水线。"""
    import uuid

    if run_id is None:
        run_id = f"run-{uuid.uuid4().hex[:12]}"

    ctx = PipelineContext(
        run_id=run_id,
        started_at=datetime.now(),
        user_input=user_input,
        session_manager=session_manager,
    )

    print(f"\n{'='*60}")
    print(f"Pipeline: {run_id}")
    print(f"Input: {user_input[:100]}")
    print(f"{'='*60}\n")

    ctx.log("Stage 1/10: Concept parsing")
    concept = stage1(ctx, user_input)

    ctx.log("Stage 2/10: Keyword generation")
    keywords = stage2(ctx, concept)

    ctx.log(f"Stage 3/10: Discovery ({len(keywords) if keywords else 0} keywords)")
    raw = stage3(ctx, keywords)

    ctx.log(f"Stage 4/10: Filter ({len(raw) if raw else 0} raw)")
    passed, rejected, summary = stage4(ctx, raw, concept.category.value or "")

    ctx.log(f"Stage 5-10: Not yet implemented, stopping at stage 4")

    print(f"\n{'='*60}")
    print(f"Pipeline paused at stage 4")
    print(f"  {len(passed) if passed else 0} competitors passed filter")
    print(f"{'='*60}\n")

    # Placeholder Report
    return Report(
        title=f"竞品分析：{user_input[:50]}",
        generated_at=datetime.now(),
        concept=concept,
        market_analysis=None,
        categories=[],
        core_competitors=[],
        deep_analyses=[],
        all_competitors=[],
        enriched_competitors=[],
    )
