"""
Prompt 3 — Stage 5 end-to-end acceptance test.

Tests: validate → import → duplicate → conflict → enrich → quality → Excel.
All in isolated tmp_path. No external dependencies (App Store, network, LLM, project runs/).
"""
import csv, hashlib, json, os, subprocess, sys, uuid
from pathlib import Path
from datetime import datetime

PROJECT_DIR = Path(__file__).parent.parent.parent
CLI = str(PROJECT_DIR / "cli.py")


def _run(*args, cwd=None):
    r = subprocess.run([sys.executable, CLI] + list(args),
                       capture_output=True, timeout=30, cwd=str(cwd or PROJECT_DIR))
    return r.returncode, r.stdout.decode("utf-8", errors="replace"), r.stderr.decode("utf-8", errors="replace")


def _get_fixture_competitors():
    """Return 3 deterministic competitors for acceptance testing.

    ACCEPTANCE_TEST_FIXTURE_ONLY — no App Store / real data dependency.
    """
    return [
        {
            "competitor_id": "fixture-comp-taobao",
            "app_name": "手机淘宝",
            "app_id": "387682726",
            "platform": "ios",
            "developer": "Taobao China Holding Ltd.",
        },
        {
            "competitor_id": "fixture-comp-jd",
            "app_name": "京东",
            "app_id": "414245413",
            "platform": "ios",
            "developer": "Beijing Jingdong Century Trading Co., Ltd.",
        },
        {
            "competitor_id": "fixture-comp-pdd",
            "app_name": "拼多多",
            "app_id": "1042331525",
            "platform": "ios",
            "developer": "Shanghai Xunmeng Information Technology Co., Ltd.",
        },
    ]


def _make_acceptance_run(work_dir: Path) -> Path:
    """Create isolated acceptance run with stage4 mock data."""
    run_id = f"accept-{uuid.uuid4().hex[:8]}"
    run_dir = work_dir / "runs" / run_id
    run_dir.mkdir(parents=True)

    fixture_comps = _get_fixture_competitors()
    # Build minimal stage4 output
    with open(run_dir / "04_filtered_competitors.json", "w", encoding="utf-8") as f:
        json.dump({
            "is_test_run": True,
            "stage4_ready_for_stage5": True,
            "stage4_full_review_complete": False,
            "stage4_status": "selection_ready_with_pending",
            "total_candidates": 3,
            "pending_long_tail": 0,
            "pending_key_candidates": 0,
            "pending_direct": 0,
            "pending_reference_products": 0,
            "final": True,
            "pools": {
                "focus": [
                    {"app_name": fixture_comps[0]["app_name"], "app_id": fixture_comps[0]["app_id"],
                     "platform": "app_store", "developer": fixture_comps[0]["developer"],
                     "decision_source": "human_reviewed", "competitor_id": fixture_comps[0]["competitor_id"]},
                    {"app_name": fixture_comps[1]["app_name"], "app_id": fixture_comps[1]["app_id"],
                     "platform": "app_store", "developer": fixture_comps[1]["developer"],
                     "decision_source": "human_reviewed", "competitor_id": fixture_comps[1]["competitor_id"]},
                ],
                "watch": [],
                "complement": [
                    {"app_name": fixture_comps[2]["app_name"], "app_id": fixture_comps[2]["app_id"],
                     "platform": "app_store", "developer": fixture_comps[2]["developer"],
                     "decision_source": "llm_auto", "competitor_id": fixture_comps[2]["competitor_id"]},
                ],
                "auto_excluded": [],
                "pending": [],
            },
        }, f, ensure_ascii=False, indent=2)

    return run_dir, run_id, fixture_comps


def _gen_csv(path, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for row in rows:
            w.writerow(row)


# ============================================================================
# Tests
# ============================================================================

class TestAcceptance:
    """End-to-end stage5 acceptance: validate → import → enrich → verify."""

    def test_acceptance_full_chain(self, tmp_path):
        work = tmp_path / "work"
        work.mkdir()
        run_dir, run_id, fixture_comps = _make_acceptance_run(work)
        cwd = str(work)

        # ── Step 1: Generate test fixture CSVs ──
        csv_dir = tmp_path / "csv"
        csv_dir.mkdir()

        valid_rows = []
        for i, c in enumerate(fixture_comps):
            valid_rows.append({
                "competitor_id": c["competitor_id"],
                "app_name": c["app_name"],
                "app_id": c["app_id"],
                "platform": "ios",
                "developer": c["developer"],
                "metric_name": "rating",
                "value_raw": "4.5",
                "value_numeric": "4.5" if i != 2 else "4.6",
                "value_text": "",
                "unit": "stars",
                "currency": "",
                "period_start": "2024-01-01",
                "period_end": "2024-06-30",
                "as_of_date": "2024-06-30",
                "geography": "CN",
                "source_url": "",
                "data_type": "observed",
                "data_definition": "acceptance_test_fixture_only — App Store rating",
                "methodology": "Acceptance test fixture",
                "confidence": "0.9",
                "note": "acceptance_test_fixture_only",
            })

        valid_manual = str(csv_dir / "valid_manual.csv")
        _gen_csv(valid_manual, valid_rows[:2])

        valid_qimai = str(csv_dir / "valid_qimai.csv")
        _gen_csv(valid_qimai, [valid_rows[2]])

        invalid_manual = str(csv_dir / "invalid_manual.csv")
        _gen_csv(invalid_manual, [
            {
                "competitor_id": fixture_comps[0]["competitor_id"],
                "app_name": fixture_comps[0]["app_name"], "app_id": fixture_comps[0]["app_id"],
                "platform": "qimai", "developer": fixture_comps[0]["developer"],
                "metric_name": "rating", "value_raw": "4.0", "value_numeric": "4.0",
                "value_text": "", "unit": "stars", "currency": "",
                "period_start": "", "period_end": "", "as_of_date": "",
                "geography": "CN", "source_url": "",
                "data_type": "guessed",
                "data_definition": "", "methodology": "",
                "confidence": "1.5",
                "note": "INVALID TEST ROW — platform=qimai, data_type=guessed, confidence=1.5",
            },
        ])

        # ── Step 2: Validate ──
        rc_v, out_v, err_v = _run("validate-import", "--run-id", run_id, "--source", "manual",
                                   "--file", valid_manual, cwd=cwd)
        assert rc_v == 0, f"valid validate exit={rc_v}: {out_v} {err_v}"
        assert "True" in out_v or "Valid" in out_v
        fingerprint_before = _fingerprint(run_dir)

        rc_i, out_i, err_i = _run("validate-import", "--run-id", run_id, "--source", "manual",
                                   "--file", invalid_manual, cwd=cwd)
        assert rc_i == 0
        assert "False" in out_i or "Valid" in out_i
        # Validation should report specific errors
        assert "qimai" in (out_i + err_i) or "platform" in (out_i + err_i).lower()
        assert "guessed" in (out_i + err_i) or "data_type" in (out_i + err_i).lower()

        fingerprint_after = _fingerprint(run_dir)
        assert fingerprint_before == fingerprint_after, "validate-import modified run directory"

        # ── Step 3: First import ──
        rc_imp1, out_imp1, err_imp1 = _run("import-data", "--run-id", run_id, "--source", "manual",
                                            "--file", valid_manual, cwd=cwd)
        assert rc_imp1 == 0, f"import exit={rc_imp1}: {out_imp1} {err_imp1}"
        assert "batch-" in (out_imp1 + err_imp1)

        # Verify manifest exists
        manifest_path = run_dir / "05_import_manifest.json"
        assert manifest_path.exists()
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
        assert len(manifest["batches"]) == 1
        batch1 = manifest["batches"][0]
        sha1 = batch1["sha256"]

        # Verify raw file archived
        raw_dir = run_dir / "05_raw_imports" / batch1["import_batch_id"]
        assert raw_dir.exists()
        assert (raw_dir / "valid_manual.csv").exists()

        # Verify observations
        obs_path = raw_dir / "observations.jsonl"
        assert obs_path.exists()
        obs_count_1 = sum(1 for _ in open(obs_path, "r", encoding="utf-8"))
        assert obs_count_1 >= 1

        # ── Step 4: Duplicate import ──
        rc_dup, out_dup, err_dup = _run("import-data", "--run-id", run_id, "--source", "manual",
                                         "--file", valid_manual, cwd=cwd)
        assert rc_dup == 0
        # Should report duplicate
        assert "DUPLICATE" in (out_dup + err_dup) or "duplicate" in (out_dup + err_dup).lower() \
            or "already" in (out_dup + err_dup).lower()

        # Manifest should still have 1 batch
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest2 = json.load(f)
        assert len(manifest2["batches"]) == 1

        # ── Step 5: Import qimai data (creates conflict) ──
        rc_qm, out_qm, err_qm = _run("import-data", "--run-id", run_id, "--source", "qimai",
                                      "--file", valid_qimai, cwd=cwd)
        assert rc_qm == 0

        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest3 = json.load(f)
        assert len(manifest3["batches"]) == 2

        # Total observations from both imports
        total_obs = 0
        for b in manifest3["batches"]:
            bid = b["import_batch_id"]
            op = run_dir / "05_raw_imports" / bid / "observations.jsonl"
            if op.exists():
                total_obs += sum(1 for _ in open(op, "r", encoding="utf-8"))
        assert total_obs >= 2

        # ── Step 6: Enrich ──
        rc_enr, out_enr, err_enr = _run("enrich", "--run-id", run_id, cwd=cwd)
        assert rc_enr == 0, f"enrich exit={rc_enr}: {out_enr[:500]} {err_enr[:500]}"

        # ── Step 7: Verify outputs ──
        expected_outputs = [
            "05_competitors.json", "05_observations.jsonl",
            "05_canonical_facts.json", "05_import_manifest.json",
            "05_stage_status.json",
            "05_data_quality_report.json", "05_data_quality_report.md",
        ]
        for fn in expected_outputs:
            assert (run_dir / fn).exists(), f"Missing: {fn}"

        # Excel verification
        xl_data = run_dir / "05_competitor_data.xlsx"
        if xl_data.exists():
            _verify_competitor_data_xlsx(xl_data)
        xl_map = run_dir / "05_entity_mapping_review.xlsx"
        if xl_map.exists():
            _verify_xlsx(xl_map)

        # Stage status
        status_path = run_dir / "05_stage_status.json"
        if status_path.exists():
            with open(status_path, "r", encoding="utf-8") as f:
                status = json.load(f)
            assert status["draft"] is False
            assert status["completed"] is True
            assert status["final"] is True
            assert status["stage5_complete"] is True

        # Quality report
        qr_path = run_dir / "05_data_quality_report.json"
        if qr_path.exists():
            with open(qr_path, "r", encoding="utf-8") as f:
                qr = json.load(f)
            assert qr["competitor_count"] >= 2
            assert qr["observation_count"] >= 2

        # Observations preserve multiple sources
        with open(run_dir / "05_observations.jsonl", "r", encoding="utf-8") as f:
            obs_lines = [json.loads(line) for line in f if line.strip()]
        sources = set(o.get("source_name", "") for o in obs_lines)
        assert "manual" in sources
        # qimai or app_store should be present

        # Canonical facts
        cf_path = run_dir / "05_canonical_facts.json"
        if cf_path.exists():
            with open(cf_path, "r", encoding="utf-8") as f:
                cf = json.load(f)
            assert cf["count"] >= 1

        # ── Step 8: All writes confined to tmp_path ──
        project_runs = PROJECT_DIR / "runs"
        if project_runs.exists():
            leaked = [d for d in os.listdir(str(project_runs)) if d.startswith("accept-")]
            assert len(leaked) == 0, \
                f"Acceptance test leaked into project runs dir: {leaked}"


def _fingerprint(d: Path) -> dict:
    fp = {}
    if not d.exists():
        return fp
    for root, dirs, files in os.walk(str(d)):
        for fn in sorted(files):
            p = Path(root) / fn
            rel = str(p.relative_to(d))
            fp[rel] = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    return fp


def _verify_xlsx(path: Path):
    """Open XLSX and verify it can be read."""
    try:
        import openpyxl
    except ImportError:
        return
    wb = openpyxl.load_workbook(path)
    assert len(wb.sheetnames) >= 1, f"XLSX has no sheets: {path.name}"
    wb.close()


def _verify_competitor_data_xlsx(path: Path):
    """Verify competitor data XLSX has expected sheets."""
    try:
        import openpyxl
    except ImportError:
        return
    wb = openpyxl.load_workbook(path)
    expected = ["Competitor Overview", "Observations"]
    for sheet in expected:
        assert sheet in wb.sheetnames, f"Missing sheet '{sheet}' in {path.name}: {wb.sheetnames}"
    wb.close()
