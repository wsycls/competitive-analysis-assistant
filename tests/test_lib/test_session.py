"""
测试 lib/session.py — 会话持久化 & 断点续跑。
"""

import json
import tempfile
import os
from pathlib import Path

import pytest

from lib.session import SessionManager, RunMetadata, STAGE_FILES


class TestSessionManager:
    def setup_method(self):
        self.tmpdir = tempfile.mkdtemp()
        self.manager = SessionManager(self.tmpdir)

    def teardown_method(self):
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_create_session(self):
        run_id = self.manager.create("我想做一个游戏社区")
        assert run_id.startswith("run-")
        assert os.path.isdir(os.path.join(self.tmpdir, run_id))

        meta_path = os.path.join(self.tmpdir, run_id, "metadata.json")
        assert os.path.exists(meta_path)

    def test_create_session_with_custom_id(self):
        run_id = self.manager.create("测试", run_id="custom-id-001")
        assert run_id == "custom-id-001"

    def test_create_session_demo_mode(self):
        run_id = self.manager.create("测试", demo_mode=True)
        meta = self.manager._read_metadata(run_id)
        assert meta.demo_mode is True

    def test_save_and_load_json(self):
        run_id = self.manager.create("测试输入")
        data = {"key": "value", "nested": {"a": 1}}
        path = self.manager.save_json(run_id, 1, data)
        assert os.path.exists(path)

        loaded = self.manager.load_json(run_id, 1)
        assert loaded == data

    def test_save_text(self):
        run_id = self.manager.create("测试")
        path = self.manager.save_text(run_id, "10_report.md", "# Report\nContent")
        assert os.path.exists(path)
        with open(path, "r", encoding="utf-8") as f:
            assert f.read() == "# Report\nContent"

    def test_stage_status_tracking(self):
        run_id = self.manager.create("测试")
        # 初始：全部未完成
        status = self.manager.get_stage_status(run_id)
        assert status[1] is False
        assert status[5] is False
        assert status[10] is False

        # 标记阶段1完成
        self.manager.mark_stage_complete(run_id, 1)
        status = self.manager.get_stage_status(run_id)
        assert status[1] is True
        assert status[2] is False

        # 标记多个阶段
        self.manager.mark_stage_complete(run_id, 2)
        self.manager.mark_stage_complete(run_id, 3)
        status = self.manager.get_stage_status(run_id)
        assert status[1] is True
        assert status[2] is True
        assert status[3] is True

    def test_next_pending_stage(self):
        run_id = self.manager.create("测试")
        assert self.manager.next_pending_stage(run_id) == 1

        self.manager.mark_stage_complete(run_id, 1)
        self.manager.mark_stage_complete(run_id, 2)
        assert self.manager.next_pending_stage(run_id) == 3

        # 全部完成
        for i in range(3, 11):
            self.manager.mark_stage_complete(run_id, i)
        assert self.manager.next_pending_stage(run_id) is None

    def test_has_stage(self):
        run_id = self.manager.create("测试")
        assert self.manager.has_stage(run_id, 1) is False

        self.manager.save_json(run_id, 1, {"data": "test"})
        assert self.manager.has_stage(run_id, 1) is True

    def test_list_runs(self):
        self.manager.create("输入A")
        self.manager.create("输入B", run_id="run-b")
        runs = self.manager.list_runs()
        assert len(runs) >= 2
        inputs = [r["user_input"] for r in runs]
        assert "输入A" in inputs
        assert "输入B" in inputs

    def test_log_audit(self):
        run_id = self.manager.create("测试")
        self.manager.log_audit(run_id, "阶段1开始")
        self.manager.log_audit(run_id, "阶段1完成")

        log_path = os.path.join(self.tmpdir, run_id, "audit_log.jsonl")
        assert os.path.exists(log_path)
        with open(log_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        assert len(lines) == 2
        assert "阶段1开始" in lines[0]

    def test_log_error(self):
        run_id = self.manager.create("测试")
        self.manager.log_error(run_id, "网络超时")
        meta = self.manager._read_metadata(run_id)
        assert len(meta.errors) == 1
        assert "网络超时" in meta.errors[0]

    def test_invalid_stage_number(self):
        run_id = self.manager.create("测试")
        with pytest.raises(ValueError):
            self.manager.save_json(run_id, 0, {})
        with pytest.raises(ValueError):
            self.manager.save_json(run_id, 11, {})


class TestRunMetadata:
    def test_to_dict(self):
        meta = RunMetadata(
            run_id="run-001",
            created_at="2026-07-30T10:00:00",
            updated_at="2026-07-30T10:05:00",
            user_input="测试输入",
            completed_stages=[1, 2],
            current_stage=3,
            demo_mode=True,
            errors=["测试错误"],
        )
        d = meta.to_dict()
        assert d["run_id"] == "run-001"
        assert d["completed_stages"] == [1, 2]
        assert d["demo_mode"] is True


class TestStageFilesMapping:
    def test_all_10_stages_mapped(self):
        for i in range(1, 11):
            assert i in STAGE_FILES, f"Stage {i} missing from STAGE_FILES"
            assert STAGE_FILES[i].startswith(f"{i:02d}_"), \
                f"Stage {i} file should start with {i:02d}_"

    def test_file_extensions(self):
        """JSON stages use .json, Excel stages use .xlsx, report uses .md."""
        assert STAGE_FILES[1].endswith(".json")
        assert STAGE_FILES[4].endswith(".xlsx")
        assert STAGE_FILES[5].endswith(".xlsx")
        assert STAGE_FILES[10].endswith(".md")
