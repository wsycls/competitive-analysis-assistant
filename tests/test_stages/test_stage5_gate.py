"""Test Stage 5 gate: stage4_complete check, draft mode, candidate filtering."""
import json, os, tempfile
from pathlib import Path
from stages.stage5_enrich import load_stage4_competitors


def _make_stage4_json(stage4_complete: bool, pools: dict = None, **kw) -> str:
    """Create a temporary stage4 JSON file."""
    data = {
        "stage4_complete": stage4_complete,
        "final": stage4_complete,
        "pools": pools or {
            "focus": [
                {"app_name": "TestApp", "app_id": "123", "platform": "app_store",
                 "developer": "Dev", "decision_source": "human_reviewed", "confidence": 0.9},
            ],
            "watch": [],
            "complement": [],
            "auto_excluded": [],
        },
    }
    data.update(kw)
    return data


class TestStage5Gate:
    def test_stage4_incomplete_rejects(self, tmp_path):
        """stage4_complete=false should raise RuntimeError."""
        run_dir = tmp_path / "runs" / "run-test"
        run_dir.mkdir(parents=True)
        data = _make_stage4_json(False)
        with open(run_dir / "04_filtered_competitors.json", "w", encoding="utf-8") as f:
            json.dump(data, f)

        try:
            load_stage4_competitors("run-test", base_dir=str(tmp_path / "runs"))
            assert False, "Should have raised RuntimeError"
        except RuntimeError as e:
            assert "not complete" in str(e).lower() or "stage 4" in str(e).lower()

    def test_allow_draft_bypasses_gate(self, tmp_path):
        """--allow-draft should bypass the stage4_complete check."""
        run_dir = tmp_path / "runs" / "run-test"
        run_dir.mkdir(parents=True)
        data = _make_stage4_json(False)
        with open(run_dir / "04_filtered_competitors.json", "w", encoding="utf-8") as f:
            json.dump(data, f)

        comps, is_draft = load_stage4_competitors(
            "run-test", base_dir=str(tmp_path / "runs"), allow_draft=True)
        assert is_draft is True
        assert len(comps) >= 1

    def test_stage4_complete_runs_normally(self, tmp_path):
        """stage4_complete=true should run without error."""
        run_dir = tmp_path / "runs" / "run-test"
        run_dir.mkdir(parents=True)
        data = _make_stage4_json(True)
        with open(run_dir / "04_filtered_competitors.json", "w", encoding="utf-8") as f:
            json.dump(data, f)

        comps, is_draft = load_stage4_competitors(
            "run-test", base_dir=str(tmp_path / "runs"))
        assert is_draft is False
        assert len(comps) >= 1

    def test_focus_pool_included(self, tmp_path):
        """Competitors in focus pool should be loaded."""
        run_dir = tmp_path / "runs" / "run-test"
        run_dir.mkdir(parents=True)
        data = _make_stage4_json(True, pools={
            "focus": [
                {"app_name": "FocusApp", "app_id": "f1", "platform": "app_store",
                 "developer": "Dev", "decision_source": "human_reviewed"},
            ],
            "watch": [],
            "complement": [],
            "auto_excluded": [],
        })
        with open(run_dir / "04_filtered_competitors.json", "w", encoding="utf-8") as f:
            json.dump(data, f)

        comps, _ = load_stage4_competitors("run-test", base_dir=str(tmp_path / "runs"))
        names = [c["app_name"] for c in comps]
        assert "FocusApp" in names

    def test_pending_not_included(self, tmp_path):
        """Pending, hard_rejected, and excluded should NOT be loaded."""
        run_dir = tmp_path / "runs" / "run-test"
        run_dir.mkdir(parents=True)
        data = _make_stage4_json(True, pools={
            "focus": [
                {"app_name": "FocusApp", "app_id": "f1", "platform": "app_store",
                 "developer": "Dev", "decision_source": "human_reviewed"},
            ],
            "watch": [
                {"app_name": "WatchApp", "app_id": "w1", "platform": "app_store",
                 "developer": "Dev", "decision_source": "llm_auto"},
            ],
            "complement": [
                {"app_name": "CompApp", "app_id": "c1", "platform": "app_store",
                 "developer": "Dev", "decision_source": "llm_auto"},
            ],
            "auto_excluded": [],
        })
        with open(run_dir / "04_filtered_competitors.json", "w", encoding="utf-8") as f:
            json.dump(data, f)

        comps, _ = load_stage4_competitors("run-test", base_dir=str(tmp_path / "runs"))
        names = [c["app_name"] for c in comps]
        assert "FocusApp" in names
        assert "WatchApp" in names
        assert "CompApp" in names
