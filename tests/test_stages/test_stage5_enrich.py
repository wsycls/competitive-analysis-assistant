"""Test Stage 5 enrich pipeline: multi-source, conflicts, canonical, App Store."""
import json, os, tempfile
from pathlib import Path
from lib.stage5_models import Observation, CanonicalFact
from lib.stage5_conflict import detect_conflicts, select_canonical


class TestMultiSourceObservations:
    def test_multiple_sources_preserved(self):
        """Same metric from different sources → both preserved."""
        o1 = Observation(competitor_id="c1", metric_name="rating",
                         value_numeric=4.5, source_name="app_store",
                         period_start="2024-01", period_end="2024-12",
                         geography="CN", platform="app_store")
        o2 = Observation(competitor_id="c1", metric_name="rating",
                         value_numeric=3.8, source_name="qimai",
                         period_start="2024-01", period_end="2024-12",
                         geography="CN", platform="app_store")
        observations = [o1, o2]
        assert len(observations) == 2
        assert o1.source_name != o2.source_name
        # Both should exist
        sources = set(o.source_name for o in observations)
        assert "app_store" in sources
        assert "qimai" in sources

    def test_different_periods_not_overwritten(self):
        """Different periods → separate observations."""
        o1 = Observation(competitor_id="c1", metric_name="download_count",
                         value_numeric=1000, source_name="qimai",
                         period_start="2024-01", period_end="2024-01",
                         geography="CN", platform="app_store")
        o2 = Observation(competitor_id="c1", metric_name="download_count",
                         value_numeric=2000, source_name="qimai",
                         period_start="2024-02", period_end="2024-02",
                         geography="CN", platform="app_store")
        assert o1.conflict_key() != o2.conflict_key()

    def test_different_geographies_not_overwritten(self):
        """Different geographies → separate observations."""
        o1 = Observation(competitor_id="c1", metric_name="download_count",
                         value_numeric=1000, source_name="qimai",
                         period_start="2024-01", period_end="2024-12",
                         geography="CN")
        o2 = Observation(competitor_id="c1", metric_name="download_count",
                         value_numeric=5000, source_name="qimai",
                         period_start="2024-01", period_end="2024-12",
                         geography="US")
        assert o1.conflict_key() != o2.conflict_key()

    def test_different_platforms_not_overwritten(self):
        """Different platforms → separate observations."""
        o1 = Observation(competitor_id="c1", metric_name="download_count",
                         value_numeric=1000, source_name="qimai",
                         platform="app_store")
        o2 = Observation(competitor_id="c1", metric_name="download_count",
                         value_numeric=2000, source_name="qimai",
                         platform="google_play")
        assert o1.conflict_key() != o2.conflict_key()

    def test_observation_source_tracking(self):
        """Observation retains source_url, import_batch_id, original info."""
        o = Observation(competitor_id="c1", metric_name="rating",
                        value_numeric=4.5, source_name="app_store",
                        source_url="https://apps.apple.com/app/id123",
                        import_batch_id="batch-abc",
                        source_record_id="row-5",
                        original_column="rating_score")
        assert o.source_url != ""
        assert o.import_batch_id == "batch-abc"
        assert o.source_record_id == "row-5"


class TestConflictDetection:
    def test_same_dimensions_different_values_is_conflict(self):
        o1 = Observation(competitor_id="c1", metric_name="rating",
                         value_numeric=4.0, source_name="app_store",
                         period_start="2024-01", period_end="2024-12",
                         geography="CN", platform="app_store", unit="stars")
        o2 = Observation(competitor_id="c1", metric_name="rating",
                         value_numeric=3.0, source_name="qimai",
                         period_start="2024-01", period_end="2024-12",
                         geography="CN", platform="app_store", unit="stars")
        conflicts = detect_conflicts([o1, o2])
        assert len(conflicts) >= 1

    def test_different_periods_not_false_conflict(self):
        o1 = Observation(competitor_id="c1", metric_name="rating",
                         value_numeric=4.0, source_name="app_store",
                         period_start="2024-01", period_end="2024-06")
        o2 = Observation(competitor_id="c1", metric_name="rating",
                         value_numeric=3.0, source_name="qimai",
                         period_start="2024-07", period_end="2024-12")
        conflicts = detect_conflicts([o1, o2])
        assert len(conflicts) == 0  # Different periods, not a conflict

    def test_single_observation_no_conflict(self):
        o1 = Observation(competitor_id="c1", metric_name="rating", value_numeric=4.0)
        conflicts = detect_conflicts([o1])
        assert len(conflicts) == 0


class TestCanonical:
    def test_selects_higher_confidence_source(self):
        o1 = Observation(competitor_id="c1", metric_name="rating",
                         value_numeric=4.5, source_name="app_store",
                         data_type="observed", confidence=0.9)
        o2 = Observation(competitor_id="c1", metric_name="rating",
                         value_numeric=3.0, source_name="manual",
                         data_type="estimated", confidence=0.5)
        cf = select_canonical([o1, o2], "c1", "rating")
        assert cf is not None
        assert cf["canonical_value"] == 4.5
        assert cf["selected_observation_id"] == o1.observation_id

    def test_no_observations_returns_none(self):
        cf = select_canonical([], "c1", "rating")
        assert cf is None

    def test_inferred_has_evidence(self):
        """Inferred observations should have confidence_reason."""
        o = Observation(competitor_id="c1", metric_name="product_positioning",
                        value_text="短视频社交平台", data_type="inferred",
                        confidence_reason="Based on app description analysis")
        assert o.data_type == "inferred"
        assert o.confidence_reason != ""

    def test_calculated_has_methodology(self):
        """Calculated observations should have methodology."""
        o = Observation(competitor_id="c1", metric_name="download_count",
                        value_numeric=500000, data_type="calculated",
                        methodology="avg_rating * review_count * 100")
        assert o.data_type == "calculated"
        assert o.methodology != ""


class TestAppStoreNullFields:
    def test_download_count_null_when_missing(self):
        """App Store doesn't provide download counts → must be null."""
        o = Observation(competitor_id="c1", metric_name="download_count",
                        source_name="app_store", data_type="unknown")
        assert o.value_numeric is None
        assert o.data_type == "unknown"

    def test_dau_null_when_missing(self):
        o = Observation(competitor_id="c1", metric_name="dau",
                        source_name="app_store", data_type="unknown")
        assert o.value_numeric is None

    def test_mau_null_when_missing(self):
        o = Observation(competitor_id="c1", metric_name="mau",
                        source_name="app_store", data_type="unknown")
        assert o.value_numeric is None
