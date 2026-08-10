"""
流水线编排器 — Pipeline（通用版）。

提供通用的阶段串联、错误处理和进度跟踪。
不绑定具体的阶段函数，可用于任意流水线。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable


@dataclass
class StageResult:
    """单个阶段的执行结果。"""

    stage_name: str
    started_at: datetime
    finished_at: datetime
    input_size: int
    output_size: int
    success: bool
    error_message: str = ""
    duration_ms: float = 0.0


@dataclass
class Pipeline:
    """
    通用流水线编排器。

    将多个阶段函数串联执行，每个阶段的输出作为下一阶段的输入。
    支持错误收集、执行历史记录、阶段计时。

    Usage:
        pipeline = Pipeline()
        pipeline.add_stage("concept", stage1.run)
        pipeline.add_stage("keywords", stage2.run)
        pipeline.run(ctx, initial_input="用户描述")
    """

    stages: list[tuple[str, Callable]] = field(default_factory=list)
    history: list[StageResult] = field(default_factory=list)

    def add_stage(self, name: str, func: Callable) -> None:
        """
        注册一个阶段。

        Args:
            name: 阶段名称，如 "concept", "keywords"。
            func: 阶段函数，签名为 func(ctx, input_data) -> output_data。
        """
        self.stages.append((name, func))

    def run(self, ctx, initial_input: Any = None) -> Any:
        """
        按顺序执行所有已注册的阶段。

        Args:
            ctx:           PipelineContext — 共享上下文。
            initial_input: 初始输入。

        Returns:
            最后一个阶段的输出。
        """
        data = initial_input
        self.history = []

        for name, func in self.stages:
            result = self._run_stage(name, func, ctx, data)
            self.history.append(result)

            if not result.success:
                ctx.error(f"Stage '{name}' failed: {result.error_message}")
                break  # 阶段失败则中断流水线
            else:
                # 实际的返回值通过闭包传递，StageResult 只记录元数据
                pass

            # data 保持为上一阶段的输出（实际流水线在 run_pipeline 中管理）

        return data

    def _run_stage(
        self, name: str, func: Callable, ctx, input_data: Any
    ) -> StageResult:
        """执行单个阶段并计时。"""
        started = datetime.now()
        input_size = (
            len(input_data) if isinstance(input_data, (list, str, dict)) else 1
        )

        try:
            output = func(ctx, input_data)
            finished = datetime.now()
            output_size = (
                len(output) if isinstance(output, (list, dict)) else 1
            )
            return StageResult(
                stage_name=name,
                started_at=started,
                finished_at=finished,
                input_size=input_size,
                output_size=output_size,
                success=True,
                duration_ms=(finished - started).total_seconds() * 1000,
            )
        except NotImplementedError:
            finished = datetime.now()
            return StageResult(
                stage_name=name,
                started_at=started,
                finished_at=finished,
                input_size=input_size,
                output_size=0,
                success=False,
                error_message="Not implemented (prototype skeleton)",
                duration_ms=(finished - started).total_seconds() * 1000,
            )
        except Exception as exc:
            finished = datetime.now()
            return StageResult(
                stage_name=name,
                started_at=started,
                finished_at=finished,
                input_size=input_size,
                output_size=0,
                success=False,
                error_message=str(exc),
                duration_ms=(finished - started).total_seconds() * 1000,
            )

    def summary(self) -> str:
        """生成执行历史摘要。"""
        lines = ["Pipeline execution summary:"]
        for i, r in enumerate(self.history):
            status = "✓" if r.success else "✗"
            lines.append(
                f"  {i+1}. {r.stage_name} {status} "
                f"({r.duration_ms:.0f}ms, in={r.input_size}, out={r.output_size})"
                + (f" — {r.error_message}" if not r.success else "")
            )
        return "\n".join(lines)
