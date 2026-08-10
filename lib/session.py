"""
会话持久化 — 中间结果保存与断点续跑。

每个 run 在 runs/{run_id}/ 下保存所有阶段的中间结果。
支持从任意断点恢复执行，跳过已完成的阶段。

目录结构：
    runs/{run_id}/
        01_product_brief.json
        02_keywords.json
        03_discoveries.json
        04_filtered_competitors.xlsx
        05_enriched_competitors.xlsx
        06_categories.json
        07_core_competitors.json
        08_market_analysis.json
        09_deep_analysis.json
        10_report.md
        10_report.docx
        metadata.json
        audit_log.jsonl
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional


# ============================================================================
# 阶段 → 文件名映射
# ============================================================================

STAGE_FILES: dict[int, str] = {
    1: "01_product_brief.json",
    2: "02_keywords.json",
    3: "03_discoveries.json",
    4: "04_filtered_competitors.xlsx",
    5: "05_enriched_competitors.xlsx",
    6: "06_categories.json",
    7: "07_core_competitors.json",
    8: "08_market_analysis.json",
    9: "09_deep_analysis.json",
    10: "10_report.md",
}

REPORT_DOCX = "10_report.docx"
METADATA_FILE = "metadata.json"
AUDIT_LOG_FILE = "audit_log.jsonl"


@dataclass
class RunMetadata:
    """运行元数据。

    Attributes:
        run_id:       运行唯一标识。
        created_at:    创建时间。
        updated_at:    最后更新时间。
        user_input:    用户原始输入。
        completed_stages: 已完成的阶段编号列表。
        current_stage: 当前正在执行的阶段（1-10）。
        demo_mode:     是否为演示模式（使用示例数据而非真实数据）。
        errors:        错误记录列表。
    """

    run_id: str
    created_at: str
    updated_at: str
    user_input: str
    completed_stages: list[int] = field(default_factory=list)
    current_stage: int = 0
    demo_mode: bool = False
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "user_input": self.user_input,
            "completed_stages": self.completed_stages,
            "current_stage": self.current_stage,
            "demo_mode": self.demo_mode,
            "errors": self.errors,
        }


class SessionManager:
    """
    会话管理器。

    Usage:
        manager = SessionManager("runs")
        run_id = manager.create("我想做一个...")
        manager.save_stage(run_id, 1, brief_data)
        ...
        manager.load_stage(run_id, 5)  # 断点续跑
    """

    def __init__(self, base_dir: str = "runs"):
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    # ================================================================
    # 生命周期
    # ================================================================

    def create(self, user_input: str, run_id: str | None = None, demo_mode: bool = False) -> str:
        """创建新的运行会话。"""
        import uuid

        if run_id is None:
            run_id = f"run-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"

        run_dir = self._run_dir(run_id)
        run_dir.mkdir(parents=True, exist_ok=True)

        now = datetime.now().isoformat()
        meta = RunMetadata(
            run_id=run_id,
            created_at=now,
            updated_at=now,
            user_input=user_input,
            demo_mode=demo_mode,
        )
        self._write_metadata(run_id, meta)
        return run_id

    def get_stage_status(self, run_id: str) -> dict[int, bool]:
        """返回各阶段的完成状态。"""
        meta = self._read_metadata(run_id)
        if meta is None:
            return {}
        return {i: (i in meta.completed_stages) for i in range(1, 11)}

    def mark_stage_complete(self, run_id: str, stage: int) -> None:
        """标记阶段为已完成。"""
        meta = self._read_metadata(run_id)
        if meta is None:
            return
        if stage not in meta.completed_stages:
            meta.completed_stages.append(stage)
            meta.completed_stages.sort()
        meta.current_stage = stage
        meta.updated_at = datetime.now().isoformat()
        self._write_metadata(run_id, meta)

    def next_pending_stage(self, run_id: str) -> int | None:
        """返回下一个未完成的阶段编号，全部完成返回 None。"""
        status = self.get_stage_status(run_id)
        for stage in range(1, 11):
            if not status.get(stage, False):
                return stage
        return None

    def log_error(self, run_id: str, error: str) -> None:
        """记录错误。"""
        meta = self._read_metadata(run_id)
        if meta is None:
            return
        meta.errors.append(f"[{datetime.now().isoformat()}] {error}")
        meta.updated_at = datetime.now().isoformat()
        self._write_metadata(run_id, meta)

    def log_audit(self, run_id: str, message: str) -> None:
        """追加审计日志。"""
        log_path = self._run_dir(run_id) / AUDIT_LOG_FILE
        entry = json.dumps({
            "timestamp": datetime.now().isoformat(),
            "message": message,
        }, ensure_ascii=False)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(entry + "\n")

    # ================================================================
    # 数据存取
    # ================================================================

    def save_json(self, run_id: str, stage: int, data: Any) -> str:
        """保存阶段数据为 JSON。"""
        if stage not in STAGE_FILES:
            raise ValueError(f"Invalid stage number: {stage}")
        filepath = self._run_dir(run_id) / STAGE_FILES[stage]
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)
        return str(filepath)

    def load_json(self, run_id: str, stage: int) -> dict | None:
        """加载阶段 JSON 数据。"""
        if stage not in STAGE_FILES:
            raise ValueError(f"Invalid stage number: {stage}")
        filepath = self._run_dir(run_id) / STAGE_FILES[stage]
        if not filepath.exists():
            return None
        with open(filepath, "r", encoding="utf-8") as f:
            return json.load(f)

    def save_text(self, run_id: str, filename: str, content: str) -> str:
        """保存文本内容（如 Markdown 报告）。"""
        filepath = self._run_dir(run_id) / filename
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(content)
        return str(filepath)

    def has_stage(self, run_id: str, stage: int) -> bool:
        """检查阶段的输出文件是否存在。"""
        if stage not in STAGE_FILES:
            return False
        return (self._run_dir(run_id) / STAGE_FILES[stage]).exists()

    def list_runs(self) -> list[dict]:
        """列出所有运行会话。"""
        runs = []
        if not self.base_dir.exists():
            return runs
        for run_dir in sorted(self.base_dir.iterdir(), reverse=True):
            if run_dir.is_dir():
                meta = self._read_metadata(run_dir.name)
                if meta:
                    runs.append({
                        "run_id": meta.run_id,
                        "created_at": meta.created_at,
                        "user_input": meta.user_input[:80],
                        "completed": len(meta.completed_stages),
                        "demo_mode": meta.demo_mode,
                    })
        return runs

    # ================================================================
    # 内部
    # ================================================================

    def _run_dir(self, run_id: str) -> Path:
        return self.base_dir / run_id

    def _write_metadata(self, run_id: str, meta: RunMetadata) -> None:
        filepath = self._run_dir(run_id) / METADATA_FILE
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(meta.to_dict(), f, ensure_ascii=False, indent=2)

    def _read_metadata(self, run_id: str) -> RunMetadata | None:
        filepath = self._run_dir(run_id) / METADATA_FILE
        if not filepath.exists():
            return None
        with open(filepath, "r", encoding="utf-8") as f:
            d = json.load(f)
        return RunMetadata(**d)
