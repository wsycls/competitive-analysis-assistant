"""Test Stage 5 quality reporting."""
from lib.stage5_models import Observation, DataQualityReport
from lib.stage5_quality import compute_quality_report, generate_quality_report_md, save_quality_report


class TestQualityReport:
    def _make_observations(self):
        return [
            Observation(competitor_id="c1", metric_name="rating",
                        value_numeric=4.5, source_name="app_store",
                        data_type="observed", confidence=0.9,
                        data_definition="average user rating on App Store",
                        as_of_date="2024-06-01"),
            Observation(competitor_id="c1", metric_name="download_count",
                        value_numeric=10000, source_name="qimai",
                        data_type="estimated", confidence=0.6,
                        period_start="2024-01", period_end="2024-06",
                        geography="CN"),
            Observation(competitor_id="c2", metric_name="rating",
                        value_numeric=3.5, source_name="manual",
                        data_type="reported", confidence=0.7,
                        data_definition=""),
        ]

    def test_compute_basic_stats(self):
        obs = self._make_observations()
        comps = [{"competitor_id": "c1", "app_name": "A"},
                 {"competitor_id": "c2", "app_name": "B"}]
        report = compute_quality_report(obs, ["c1", "c2"], comps)
        assert report.observation_count == 3
        assert report.competitor_count == 2

    def test_source_counts(self):
        obs = self._make_observations()
        comps = [{"competitor_id": "c1"}, {"competitor_id": "c2"}]
        report = compute_quality_report(obs, ["c1", "c2"], comps)
        assert "app_store" in report.sources
        assert "qimai" in report.sources
        assert "manual" in report.sources

    def test_data_type_counts(self):
        obs = self._make_observations()
        comps = [{"competitor_id": "c1"}, {"competitor_id": "c2"}]
        report = compute_quality_report(obs, ["c1", "c2"], comps)
        assert report.estimated_count >= 1
        assert report.unknown_count >= 0  # some may be unknown
        # DataQualityReport tracks estimated, inferred, unknown counts
        assert hasattr(report, 'estimated_count')
        assert hasattr(report, 'inferred_count')
        assert hasattr(report, 'unknown_count')

    def test_unknown_count(self):
        obs = [Observation(competitor_id="c1", metric_name="rating",
                          value_numeric=4.0, data_type="unknown")]
        comps = [{"competitor_id": "c1"}]
        report = compute_quality_report(obs, ["c1"], comps)
        assert report.unknown_count == 1

    def test_low_confidence_count(self):
        obs = [Observation(competitor_id="c1", metric_name="rating",
                          value_numeric=4.0, confidence=0.3)]
        comps = [{"competitor_id": "c1"}]
        report = compute_quality_report(obs, ["c1"], comps)
        assert report.low_confidence_count == 1

    def test_key_missing_fields(self):
        comps = [{"competitor_id": "c1"}]
        report = compute_quality_report([], ["c1"], comps)
        for field in ["download_count", "dau", "mau", "funding_status",
                       "product_positioning", "target_audience",
                       "core_features", "monetization_model"]:
            assert field in report.key_missing_fields

    def test_metric_coverage(self):
        obs = [
            Observation(competitor_id="c1", metric_name="rating", value_numeric=4.0,
                       source_name="app_store"),
            Observation(competitor_id="c1", metric_name="download_count",
                       value_numeric=10000, source_name="qimai"),
        ]
        comps = [{"competitor_id": "c1"}]
        report = compute_quality_report(obs, ["c1"], comps)
        assert report.metric_coverage.get("rating") == 1
        assert report.metric_coverage.get("download_count") == 1

    def test_field_missing_rate(self):
        comps = [{"competitor_id": "c1", "app_name": "Test"}]
        report = compute_quality_report([], ["c1"], comps)
        assert "c1" in report.field_missing_rate
        assert report.field_missing_rate["c1"] > 50  # Most fields missing

    def test_markdown_report_generated(self):
        report = DataQualityReport(competitor_count=5, observation_count=30,
                                   unknown_count=2, estimated_count=3)
        md = generate_quality_report_md(report)
        assert "Stage 5" in md
        assert "5" in md
        assert "30" in md
        # Should mention missing fields
        assert "Missing" in md or "missing" in md

    def test_save_quality_report(self, tmp_path):
        obs = self._make_observations()
        comps = [{"competitor_id": "c1"}, {"competitor_id": "c2"}]
        report = compute_quality_report(obs, ["c1", "c2"], comps)
        save_quality_report(report, "test-run", base_dir=str(tmp_path / "runs"))

        json_path = tmp_path / "runs" / "test-run" / "05_data_quality_report.json"
        md_path = tmp_path / "runs" / "test-run" / "05_data_quality_report.md"
        assert json_path.exists()
        assert md_path.exists()

        with open(json_path, "r") as f:
            data = json.loads(f.read())
        assert data["observation_count"] == 3

    def test_stale_data_count(self):
        """Data older than 1 year should be counted as stale."""
        old_obs = Observation(competitor_id="c1", metric_name="rating",
                             value_numeric=4.0, as_of_date="2020-01-01")
        comps = [{"competitor_id": "c1"}]
        report = compute_quality_report([old_obs], ["c1"], comps)
        assert report.stale_data_count == 1


import json
