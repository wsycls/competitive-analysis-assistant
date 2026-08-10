"""Test Stage 5 data models: Observation, Competitor, CanonicalFact, ConflictGroup, ImportBatch."""
import json
from lib.stage5_models import (
    Competitor, Observation, CanonicalFact, DataQualityReport,
    ImportBatch, ConflictGroup, VALID_METRICS, VALID_DATA_TYPES,
)


class TestObservationBasics:
    def test_create_minimal(self):
        o = Observation(competitor_id="c1", metric_name="rating")
        assert o.observation_id.startswith("obs-")
        assert o.competitor_id == "c1"
        assert o.metric_name == "rating"
        assert o.value_numeric is None
        assert o.data_type == "unknown"

    def test_create_with_values(self):
        o = Observation(competitor_id="c1", metric_name="rating",
                        value_numeric=4.5, value_raw="4.5",
                        source_name="app_store", data_type="observed",
                        period_start="2024-01", period_end="2024-12",
                        geography="CN", platform="app_store")
        assert o.value_numeric == 4.5
        assert o.data_type == "observed"
        assert o.period_start == "2024-01"
        assert o.geography == "CN"

    def test_missing_values_are_none(self):
        o = Observation(competitor_id="c1", metric_name="download_count")
        assert o.value_numeric is None
        assert o.value_text is None
        assert o.value_raw is None
        assert o.value_numeric != 0  # Not zero
        assert o.value_text != ""    # Not empty string

    def test_validate_valid_passes(self):
        o = Observation(competitor_id="c1", metric_name="rating",
                        value_numeric=4.5, source_name="app_store",
                        data_type="observed")
        issues = o.validate()
        assert len(issues) == 0

    def test_validate_invalid_metric(self):
        o = Observation(competitor_id="c1", metric_name="not_a_real_metric",
                        data_type="observed")
        issues = o.validate()
        assert any("invalid metric_name" in i for i in issues)

    def test_validate_invalid_data_type(self):
        o = Observation(competitor_id="c1", metric_name="rating",
                        data_type="completely_fake")
        issues = o.validate()
        assert any("invalid data_type" in i for i in issues)

    def test_validate_calculated_requires_methodology(self):
        o = Observation(competitor_id="c1", metric_name="rating",
                        value_numeric=5.0, data_type="calculated")
        issues = o.validate()
        assert any("methodology" in i for i in issues)

    def test_validate_inferred_requires_reason(self):
        o = Observation(competitor_id="c1", metric_name="rating",
                        value_numeric=5.0, data_type="inferred")
        issues = o.validate()
        assert any("confidence_reason" in i or "evidence" in i.lower() for i in issues)

    def test_validate_download_count_missing_period(self):
        o = Observation(competitor_id="c1", metric_name="download_count",
                        value_numeric=1000, data_type="reported")
        issues = o.validate()
        assert any("period_start" in i for i in issues)

    def test_confidence_out_of_range(self):
        o = Observation(competitor_id="c1", metric_name="rating",
                        confidence=1.5)
        issues = o.validate()
        assert any("confidence" in i for i in issues)

    def test_to_dict_roundtrip(self):
        o = Observation(competitor_id="c1", metric_name="rating",
                        value_numeric=4.5, source_name="app_store",
                        data_type="observed", geography="CN")
        d = o.to_dict()
        o2 = Observation.from_dict(d)
        assert o2.competitor_id == "c1"
        assert o2.metric_name == "rating"
        assert o2.value_numeric == 4.5
        assert o2.geography == "CN"

    def test_conflict_key(self):
        o1 = Observation(competitor_id="c1", metric_name="rating",
                         period_start="2024-01", period_end="2024-12",
                         geography="CN", platform="app_store")
        o2 = Observation(competitor_id="c1", metric_name="rating",
                         period_start="2024-01", period_end="2024-12",
                         geography="CN", platform="app_store")
        assert o1.conflict_key() == o2.conflict_key()

    def test_conflict_key_different_periods(self):
        o1 = Observation(competitor_id="c1", metric_name="rating",
                         period_start="2024-01", period_end="2024-06")
        o2 = Observation(competitor_id="c1", metric_name="rating",
                         period_start="2024-07", period_end="2024-12")
        assert o1.conflict_key() != o2.conflict_key()


class TestCompetitor:
    def test_make_id_stable(self):
        id1 = Competitor.make_id("123", "app_store")
        id2 = Competitor.make_id("123", "app_store")
        assert id1 == id2

    def test_make_id_different(self):
        id1 = Competitor.make_id("123", "app_store")
        id2 = Competitor.make_id("456", "app_store")
        assert id1 != id2


class TestCanonicalFact:
    def test_to_dict(self):
        cf = CanonicalFact(
            competitor_id="c1", metric_name="rating",
            canonical_value=4.5, selected_observation_id="obs-1",
            selection_reason="highest confidence",
            other_observation_ids=["obs-2"],
            conflict_status="none",
        )
        d = cf.to_dict()
        assert d["canonical_value"] == 4.5
        assert "obs-2" in d["other_observation_ids"]


class TestImportBatch:
    def test_auto_generated_id(self):
        b = ImportBatch(
            original_filename="test.csv", stored_filename="test.csv",
            source="manual", imported_at="2024-01-01",
            sha256="abc123",
        )
        assert b.import_batch_id.startswith("batch-")

    def test_to_dict(self):
        b = ImportBatch(
            original_filename="test.csv", stored_filename="test.csv",
            source="manual", imported_at="2024-01-01",
            file_size=100, sha256="abc123", encoding="utf-8",
            row_count=50, observation_count=48, error_count=2,
            status="partial",
        )
        d = b.to_dict()
        assert d["source"] == "manual"
        assert d["row_count"] == 50
        assert d["error_count"] == 2


class TestDataQualityReport:
    def test_defaults(self):
        r = DataQualityReport()
        assert r.competitor_count == 0
        assert r.observation_count == 0
        assert r.generated_at != ""

    def test_to_dict(self):
        r = DataQualityReport(competitor_count=5, observation_count=30)
        d = r.to_dict()
        assert d["competitor_count"] == 5
        assert d["observation_count"] == 30
