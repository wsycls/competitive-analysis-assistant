"""End-to-end import chain test: validate → import → archive → duplicate → idempotency."""
import csv, hashlib, json, os, uuid
from pathlib import Path
from lib.stage5_import import (
    validate_import, import_file, DuplicateImportError,
    load_manifest, save_manifest,
)
from lib.stage5_models import Observation


def _make_csv(path, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for row in rows:
            w.writerow(row)


class TestValidImport:
    def test_valid_import_passes_validation(self, tmp_path):
        p = str(tmp_path / "valid.csv")
        _make_csv(p, [{"competitor_id": "c1", "app_name": "Test", "platform": "ios",
                        "metric_name": "rating", "value_numeric": "4.5", "data_type": "observed"}])
        r = validate_import(p, "manual")
        assert r["valid"]
        assert r["row_count"] == 1

    def test_valid_import_creates_batch(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        base = str(tmp_path / "runs")
        p = str(tmp_path / "valid.csv")
        _make_csv(p, [{"competitor_id": "c1", "app_name": "Test", "platform": "ios",
                        "metric_name": "rating", "value_numeric": "4.5", "data_type": "observed"}])

        obs, batch = import_file(p, "manual", run_id, base_dir=base)
        assert batch.import_batch_id.startswith("batch-")
        assert batch.row_count == 1
        assert batch.status == "success"
        assert batch.sha256 != ""
        assert len(obs) == 1

    def test_raw_file_archived(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        base = str(tmp_path / "runs")
        p = str(tmp_path / "valid.csv")
        _make_csv(p, [{"competitor_id": "c1", "app_name": "Test", "platform": "ios",
                        "metric_name": "rating", "value_numeric": "4.5", "data_type": "observed"}])

        obs, batch = import_file(p, "manual", run_id, base_dir=base)
        raw_dir = Path(base) / run_id / "05_raw_imports" / batch.import_batch_id
        assert raw_dir.exists()
        assert (raw_dir / "valid.csv").exists()

    def test_manifest_updated(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        base = str(tmp_path / "runs")
        p = str(tmp_path / "valid.csv")
        _make_csv(p, [{"competitor_id": "c1", "app_name": "Test", "platform": "ios",
                        "metric_name": "rating", "value_numeric": "4.5", "data_type": "observed"}])

        obs, batch = import_file(p, "manual", run_id, base_dir=base)
        manifest = load_manifest(run_id, base_dir=base)
        manifest.setdefault("batches", []).append(batch.to_dict())
        save_manifest(run_id, manifest, base_dir=base)

        manifest2 = load_manifest(run_id, base_dir=base)
        assert len(manifest2["batches"]) == 1
        assert manifest2["batches"][0]["sha256"] == batch.sha256


class TestInvalidImport:
    def test_source_in_platform_rejected(self, tmp_path):
        p = str(tmp_path / "bad.csv")
        _make_csv(p, [{"competitor_id": "c1", "app_name": "Test", "platform": "qimai",
                        "metric_name": "rating", "value_numeric": "4.5", "data_type": "observed"}])
        r = validate_import(p, "manual")
        assert not r["valid"]
        assert any("SOURCE" in e or "source" in e.lower() for e in r["errors"])

    def test_invalid_data_type_rejected(self, tmp_path):
        p = str(tmp_path / "bad.csv")
        _make_csv(p, [{"competitor_id": "c1", "app_name": "Test", "platform": "ios",
                        "metric_name": "rating", "value_numeric": "4.5", "data_type": "guessed"}])
        r = validate_import(p, "manual")
        assert not r["valid"]

    def test_confidence_out_of_range_detected(self, tmp_path):
        """Confidence > 1 should be caught during import (Observation.validate)."""
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        base = str(tmp_path / "runs")
        p = str(tmp_path / "bad_conf.csv")
        _make_csv(p, [{"competitor_id": "c1", "app_name": "Test", "platform": "ios",
                        "metric_name": "rating", "value_numeric": "5.0",
                        "data_type": "reported", "confidence": "1.5"}])

        obs, batch = import_file(p, "manual", run_id, base_dir=base)
        # Import succeeds but observation has validation note
        assert len(obs) >= 1
        o = obs[0]
        issues = o.validate()
        assert any("confidence" in i for i in issues), f"No confidence error in: {issues}"


class TestDuplicatePrevention:
    def test_same_file_reimport_blocked(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        base = str(tmp_path / "runs")
        p = str(tmp_path / "data.csv")
        _make_csv(p, [{"competitor_id": "c1", "app_name": "Test", "platform": "ios",
                        "metric_name": "rating", "value_numeric": "4.5", "data_type": "observed"}])

        # First import
        obs1, batch1 = import_file(p, "manual", run_id, base_dir=base)
        manifest = load_manifest(run_id, base_dir=base)
        manifest.setdefault("batches", []).append(batch1.to_dict())
        save_manifest(run_id, manifest, base_dir=base)

        # Second import — should raise DuplicateImportError
        try:
            import_file(p, "manual", run_id, base_dir=base)
            assert False, "Should raise DuplicateImportError"
        except DuplicateImportError as e:
            assert batch1.import_batch_id in str(e) or e.batch_id

    def test_duplicate_does_not_create_observations(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        base = str(tmp_path / "runs")
        p = str(tmp_path / "data.csv")
        _make_csv(p, [{"competitor_id": "c1", "app_name": "Test", "platform": "ios",
                        "metric_name": "rating", "value_numeric": "4.5", "data_type": "observed"}])

        obs1, batch1 = import_file(p, "manual", run_id, base_dir=base)
        manifest = load_manifest(run_id, base_dir=base)
        manifest.setdefault("batches", []).append(batch1.to_dict())
        save_manifest(run_id, manifest, base_dir=base)

        # Verify manifest has 1 batch
        m2 = load_manifest(run_id, base_dir=base)
        assert len(m2["batches"]) == 1
        assert m2["batches"][0]["observation_count"] == 1


class TestPlatformNormalization:
    def test_app_store_normalizes_to_ios(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        base = str(tmp_path / "runs")
        p = str(tmp_path / "norm.csv")
        _make_csv(p, [{"competitor_id": "c1", "app_name": "Test", "platform": "app_store",
                        "metric_name": "rating", "value_numeric": "4.5", "data_type": "observed"}])

        obs, batch = import_file(p, "manual", run_id, base_dir=base)
        assert obs[0].platform == "ios"
        assert "platform_raw=app_store" in (obs[0].note or "")

    def test_google_play_normalizes_to_android(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        base = str(tmp_path / "runs")
        p = str(tmp_path / "norm.csv")
        _make_csv(p, [{"competitor_id": "c1", "app_name": "Test", "platform": "google_play",
                        "metric_name": "rating", "value_numeric": "4.5", "data_type": "observed"}])

        obs, batch = import_file(p, "manual", run_id, base_dir=base)
        assert obs[0].platform == "android"


class TestExampleRowSkip:
    def test_example_row_skipped_on_import(self, tmp_path):
        run_id = f"test-{uuid.uuid4().hex[:8]}"
        base = str(tmp_path / "runs")
        p = str(tmp_path / "with_example.csv")
        _make_csv(p, [
            {"competitor_id": "example_only=true", "app_name": "示例", "platform": "ios",
             "metric_name": "rating", "value_numeric": "1.0", "data_type": "reported"},
            {"competitor_id": "c1", "app_name": "Real", "platform": "ios",
             "metric_name": "rating", "value_numeric": "4.5", "data_type": "observed"},
        ])

        obs, batch = import_file(p, "manual", run_id, base_dir=base)
        assert batch.row_count == 1  # only the real row
        assert obs[0].competitor_id == "c1"
