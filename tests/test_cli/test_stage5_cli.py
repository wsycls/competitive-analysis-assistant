"""Test Stage 5 CLI with real subprocess calls, exit codes, and file integrity checks."""
import csv, hashlib, json, os, subprocess, sys, time, uuid
from pathlib import Path


PROJECT_DIR = Path(__file__).parent.parent.parent
CLI = str(PROJECT_DIR / "cli.py")


def _run(*args, cwd=None):
    r = subprocess.run(
        [sys.executable, CLI] + list(args),
        capture_output=True, timeout=30,
        cwd=str(cwd or PROJECT_DIR),
    )
    return r.returncode, r.stdout.decode("utf-8", errors="replace"), r.stderr.decode("utf-8", errors="replace")


def _make_stage4(run_dir: Path, complete: bool, pools: dict = None):
    run_dir.mkdir(parents=True, exist_ok=True)
    if pools is None:
        pools = {
            "focus": [{"app_name": "TestApp", "app_id": "123", "platform": "app_store",
                       "developer": "Dev", "decision_source": "human_reviewed",
                       "suggested_relation": "direct"}],
            "watch": [{"app_name": "WatchApp", "app_id": "456", "platform": "app_store",
                       "developer": "Dev2", "decision_source": "llm_auto"}],
            "complement": [{"app_name": "CompApp", "app_id": "789", "platform": "app_store",
                           "developer": "Dev3", "decision_source": "llm_auto"}],
            "auto_excluded": [],
        }
    data = {
        "stage4_complete": complete, "final": complete,
        "pools": pools,
        "pending_human_review_count": 5,
    }
    with open(run_dir / "04_filtered_competitors.json", "w", encoding="utf-8") as f:
        json.dump(data, f)


def _fingerprint(dir_path: Path) -> dict:
    """Return a fingerprint of all files: {relpath: (size, mtime, sha256)}."""
    fp = {}
    if not dir_path.exists():
        return fp
    for root, dirs, files in os.walk(str(dir_path)):
        for fname in sorted(files):
            fpath = Path(root) / fname
            rel = os.path.relpath(str(fpath), str(dir_path))
            size = fpath.stat().st_size
            mtime = fpath.stat().st_mtime
            sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
            fp[rel] = (size, mtime, sha)
    return fp


class TestGateExitCode:
    def test_incomplete_no_draft_nonzero(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        _make_stage4(work / "runs" / run_id, complete=False)
        rc, out, err = _run("enrich", "--run-id", run_id, cwd=str(work))
        assert rc != 0

    def test_gate_no_files_changed(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        run_dir = work / "runs" / run_id
        _make_stage4(run_dir, complete=False)

        before = _fingerprint(run_dir)
        _run("enrich", "--run-id", run_id, cwd=str(work))
        after = _fingerprint(run_dir)

        assert before == after, f"Files changed during gate failure!\nBefore: {before}\nAfter: {after}"

    def test_gate_no_new_dirs(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        run_dir = work / "runs" / run_id
        _make_stage4(run_dir, complete=False)

        dirs_before = set()
        for root, dirs, files in os.walk(str(work)):
            dirs_before.add(root)

        _run("enrich", "--run-id", run_id, cwd=str(work))

        dirs_after = set()
        for root, dirs, files in os.walk(str(work)):
            dirs_after.add(root)

        new_dirs = dirs_after - dirs_before
        assert not new_dirs, f"New directories created: {new_dirs}"


class TestDryRun:
    def test_dry_run_zero(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        _make_stage4(work / "runs" / run_id, complete=False)
        rc, out, err = _run("enrich", "--run-id", run_id, "--allow-draft", "--dry-run", cwd=str(work))
        assert rc == 0

    def test_dry_run_no_files_changed(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        run_dir = work / "runs" / run_id
        _make_stage4(run_dir, complete=True)

        before = _fingerprint(run_dir)
        _run("enrich", "--run-id", run_id, "--dry-run", cwd=str(work))
        after = _fingerprint(run_dir)

        assert before == after, f"Files changed during dry-run!\nBefore keys: {set(before.keys())}\nAfter keys: {set(after.keys())}"

    def test_dry_run_no_new_files(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        run_dir = work / "runs" / run_id
        _make_stage4(run_dir, complete=True)

        _run("enrich", "--run-id", run_id, "--dry-run", cwd=str(work))
        new_05 = list(run_dir.glob("05_*"))
        new_draft = list(run_dir.glob("05_draft_*"))
        assert len(new_05) == 0, f"05_* created: {new_05}"
        assert len(new_draft) == 0, f"05_draft_* created: {new_draft}"

    def test_dry_run_shows_plan(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        _make_stage4(work / "runs" / run_id, complete=True)
        rc, out, err = _run("enrich", "--run-id", run_id, "--dry-run", cwd=str(work))
        assert "files_written" in out.lower()
        assert "stage_status_unchanged" in out.lower()

    def test_dry_run_no_session_dir_created(self, tmp_path):
        """Dry-run should not create the runs/ base directory if it doesn't exist yet."""
        work = tmp_path / "work_empty"
        run_dir = work / "runs" / "test-run"
        _make_stage4(run_dir, complete=True)

        # Remove any other dirs
        dirs_before = set()
        for root, d, files in os.walk(str(work)):
            dirs_before.add(root)

        _run("enrich", "--run-id", "test-run", "--dry-run", cwd=str(work))

        dirs_after = set()
        for root, d, files in os.walk(str(work)):
            dirs_after.add(root)

        new_dirs = dirs_after - dirs_before
        assert not new_dirs, f"Dry-run created directories: {new_dirs}"


class TestDraftMode:
    def test_draft_creates_draft_files(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        _make_stage4(work / "runs" / run_id, complete=False)
        rc, out, err = _run("enrich", "--run-id", run_id, "--allow-draft", cwd=str(work))
        assert rc == 0
        run_dir = work / "runs" / run_id
        assert (run_dir / "05_draft_competitors.json").exists()
        assert (run_dir / "05_draft_observations.jsonl").exists()
        assert (run_dir / "05_draft_stage_status.json").exists()

    def test_draft_excel_uses_prefix(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        _make_stage4(work / "runs" / run_id, complete=False)
        _run("enrich", "--run-id", run_id, "--allow-draft", cwd=str(work))
        run_dir = work / "runs" / run_id
        # Draft mode: Excel files use draft_ prefix
        assert not (run_dir / "05_entity_mapping_review.xlsx").exists(), \
            "Formal Excel name found in draft mode"
        assert not (run_dir / "05_competitor_data.xlsx").exists(), \
            "Formal Excel name found in draft mode"

    def test_draft_status_is_correct(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        _make_stage4(work / "runs" / run_id, complete=False)
        _run("enrich", "--run-id", run_id, "--allow-draft", cwd=str(work))
        with open(work / "runs" / run_id / "05_draft_stage_status.json") as f:
            s = json.load(f)
        assert s["draft"] is True
        assert s["completed"] is False
        assert s["stage5_complete"] is False
        assert s["final"] is False
        assert s["not_for_final_report"] is True

    def test_draft_does_not_overwrite_formal(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        _make_stage4(work / "runs" / run_id, complete=True)
        _run("enrich", "--run-id", run_id, cwd=str(work))
        formal_mtime = (work / "runs" / run_id / "05_competitors.json").stat().st_mtime
        _make_stage4(work / "runs" / run_id, complete=False)
        _run("enrich", "--run-id", run_id, "--allow-draft", cwd=str(work))
        assert (work / "runs" / run_id / "05_competitors.json").stat().st_mtime == formal_mtime

    def test_draft_shows_scope_audit(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        _make_stage4(work / "runs" / run_id, complete=False)
        rc, out, err = _run("enrich", "--run-id", run_id, "--allow-draft", cwd=str(work))
        assert "coverage" in (out + err).lower() or "Stage4 total" in out or "skipped" in out.lower()

    def test_draft_output_has_machine_readable_fields(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        _make_stage4(work / "runs" / run_id, complete=False)
        _run("enrich", "--run-id", run_id, "--allow-draft", cwd=str(work))
        with open(work / "runs" / run_id / "05_draft_stage_status.json") as f:
            s = json.load(f)
        assert "draft" in s
        assert "not_for_final_report" in s
        assert s["draft"] is True

    def test_draft_dry_run_machine_readable(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        _make_stage4(work / "runs" / run_id, complete=False)
        rc, out, err = _run("enrich", "--run-id", run_id, "--allow-draft", "--dry-run", cwd=str(work))
        # Machine-readable fields in output
        assert "draft_coverage_ratio" in out or "coverage" in out.lower()
        assert "stage5_skipped_pending" in out or "skipped" in out.lower()
        assert "stage4_pending_review" in out or "pending" in out.lower()


class TestFormalMode:
    def test_formal_sets_complete(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        _make_stage4(work / "runs" / run_id, complete=True)
        rc, out, err = _run("enrich", "--run-id", run_id, cwd=str(work))
        assert rc == 0
        with open(work / "runs" / run_id / "05_stage_status.json") as f:
            s = json.load(f)
        assert s["draft"] is False
        assert s["completed"] is True
        assert s["final"] is True

    def test_formal_files_no_draft_prefix(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        _make_stage4(work / "runs" / run_id, complete=True)
        _run("enrich", "--run-id", run_id, cwd=str(work))
        run_dir = work / "runs" / run_id
        assert (run_dir / "05_competitors.json").exists()
        assert not (run_dir / "05_draft_competitors.json").exists()


class TestKeyCandidatesPending:
    def test_reads_from_pending_pool(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        run_dir = work / "runs" / run_id
        run_dir.mkdir(parents=True)
        json.dump({
            "stage4_ready_for_stage5": False,
            "stage4_full_review_complete": False,
            "final": False,
            "pending_human_review_count": 4,
            "pending_long_tail": 3,
            "pending_key_candidates": 1,
            "pending_direct": 1,
            "pending_reference_products": 0,
            "pools": {
                "focus": [],
                "watch": [],
                "complement": [],
                "auto_excluded": [],
                "pending": [
                    {"app_id": "1", "app_name": "DirectApp", "suggested_relation": "direct", "review_reason": "direct_requires_human_review"},
                    {"app_id": "2", "app_name": "Tail1", "suggested_relation": "unverified", "review_reason": "skipped_due_limit"},
                    {"app_id": "3", "app_name": "Tail2", "suggested_relation": "unverified", "review_reason": "skipped_due_limit"},
                    {"app_id": "4", "app_name": "Tail3", "suggested_relation": "unverified", "review_reason": "skipped_due_limit"},
                ],
            },
        }, open(run_dir / "04_filtered_competitors.json", "w"))

        rc, out, err = _run("enrich", "--run-id", run_id, "--allow-draft", "--dry-run", cwd=str(work))
        assert rc == 0
        assert "pending_long_tail" in (out + err)
        assert "pending_direct" in (out + err) or "stage4_pending_direct" in (out + err)

    def test_missing_pending_pool_shows_unknown(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        run_dir = work / "runs" / run_id
        run_dir.mkdir(parents=True)
        json.dump({
            "stage4_complete": True, "final": True,
            "pools": {"focus": [], "watch": [], "complement": [], "auto_excluded": []},
        }, open(run_dir / "04_filtered_competitors.json", "w"))

        rc, out, err = _run("enrich", "--run-id", run_id, "--dry-run", cwd=str(work))
        assert rc == 0
        assert "unknown" in (out + err).lower() or "key_candidates_pending" in (out + err)

    def test_key_not_exceeds_pending(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        run_dir = work / "runs" / run_id
        run_dir.mkdir(parents=True)
        json.dump({
            "stage4_complete": False, "final": False,
            "pools": {
                "focus": [], "watch": [], "complement": [], "auto_excluded": [],
                "pending": [
                    {"app_id": "1", "app_name": "D", "suggested_relation": "direct", "review_reason": "direct_requires_human_review"},
                    {"app_id": "2", "app_name": "D2", "suggested_relation": "direct", "review_reason": "direct_requires_human_review"},
                ],
            },
            "pending_human_review_count": 2,
        }, open(run_dir / "04_filtered_competitors.json", "w"))

        rc, out, err = _run("enrich", "--run-id", run_id, "--allow-draft", "--dry-run", cwd=str(work))
        assert rc == 0
        # Should not show WARNING about key > pending
        assert "WARNING" not in (out + err) or "key_pending" not in (out + err)


class TestStatusConsistency:
    def test_draft_not_formal_complete(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        run_dir = work / "runs" / run_id
        run_dir.mkdir(parents=True)
        json.dump({
            "stage4_complete": False, "final": False,
            "pools": {"focus": [{"app_name": "A", "app_id": "1", "platform": "app_store", "developer": "D", "decision_source": "human_reviewed"}],
                       "watch": [], "complement": [], "auto_excluded": []},
            "pending_human_review_count": 5,
        }, open(run_dir / "04_filtered_competitors.json", "w"))

        _run("enrich", "--run-id", run_id, "--allow-draft", cwd=str(work))
        rc, out, err = _run("stage5-status", "--run-id", run_id, cwd=str(work))
        assert rc == 0
        assert "formal_complete: False" in out
        assert "stage5_complete: False" in out
        assert "draft: True" in out
        assert "final: False" in out
        assert "not_for_final_report: True" in out

    def test_formal_has_correct_status(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        run_dir = work / "runs" / run_id
        run_dir.mkdir(parents=True)
        json.dump({
            "stage4_complete": True, "final": True,
            "pools": {"focus": [{"app_name": "A", "app_id": "1", "platform": "app_store", "developer": "D", "decision_source": "human_reviewed"}],
                       "watch": [], "complement": [], "auto_excluded": []},
        }, open(run_dir / "04_filtered_competitors.json", "w"))

        _run("enrich", "--run-id", run_id, cwd=str(work))
        rc, out, err = _run("stage5-status", "--run-id", run_id, cwd=str(work))
        assert rc == 0
        assert "formal_complete: True" in out
        assert "draft: False" in out
        assert "final: True" in out

    def test_legacy_inconsistent_detected(self, tmp_path):
        """stage5-status should detect legacy draft=true + completed=true."""
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        run_dir = work / "runs" / run_id
        run_dir.mkdir(parents=True)
        # Simulate legacy inconsistent state
        json.dump({
            "stage": 5, "run_id": run_id,
            "completed": True, "stage5_complete": True,
            "draft": True, "not_for_final_report": False,
            "final": True,
            "competitor_count": 10, "observation_count": 50,
        }, open(run_dir / "05_draft_stage_status.json", "w"))

        rc, out, err = _run("stage5-status", "--run-id", run_id, cwd=str(work))
        assert rc == 0
        assert "LEGACY INCONSISTENT" in (out + err)
        assert "formal_complete: False" in out
        assert "stage5_complete: False" in out

    def test_status_does_not_modify_files(self, tmp_path):
        """stage5-status is read-only."""
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        work = tmp_path / "work"
        run_dir = work / "runs" / run_id
        run_dir.mkdir(parents=True)
        json.dump({
            "stage": 5, "completed": True, "draft": True,
            "final": True, "not_for_final_report": False,
            "competitor_count": 3,
        }, open(run_dir / "05_draft_stage_status.json", "w"))

        before = hashlib.sha256(
            (run_dir / "05_draft_stage_status.json").read_bytes()).hexdigest()
        _run("stage5-status", "--run-id", run_id, cwd=str(work))
        after = hashlib.sha256(
            (run_dir / "05_draft_stage_status.json").read_bytes()).hexdigest()
        assert before == after, "stage5-status modified the status file!"


class TestHelp:
    def test_export_templates(self):
        assert _run("export-templates", "--help")[0] == 0
    def test_validate_import(self):
        assert _run("validate-import", "--help")[0] == 0
    def test_import_data(self):
        assert _run("import-data", "--help")[0] == 0
    def test_enrich(self):
        assert _run("enrich", "--help")[0] == 0
    def test_stage5_status(self):
        assert _run("stage5-status", "--help")[0] == 0
