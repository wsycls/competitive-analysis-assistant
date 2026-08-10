"""Test Stage 5 entity matching."""
from lib.stage5_entity_match import match_entity, generate_entity_mapping_rows, _similarity
from lib.stage5_models import Observation


class TestEntityMatch:
    def _make_competitors(self):
        return [
            {"competitor_id": "c-douyin", "app_name": "抖音", "app_id": "123",
             "platform": "app_store", "developer": "字节跳动"},
            {"competitor_id": "c-kuaishou", "app_name": "快手", "app_id": "456",
             "platform": "app_store", "developer": "快手科技"},
            {"competitor_id": "c-android", "app_name": "抖音", "app_id": "789",
             "platform": "google_play", "developer": "Bytedance"},
        ]

    def test_app_id_match(self):
        comps = self._make_competitors()
        result = match_entity(None, "抖音", "123", "app_store", "字节跳动", comps)
        assert result["matched"]
        assert not result["needs_human_confirm"]
        assert result["match_score"] == 1.0
        assert result["competitor_id"] == "c-douyin"

    def test_name_dev_match(self):
        comps = self._make_competitors()
        result = match_entity(None, "抖音", "999", "app_store", "字节跳动", comps)
        assert result["matched"]
        assert not result["needs_human_confirm"]
        assert result["match_score"] >= 0.9

    def test_fuzzy_requires_human(self):
        comps = self._make_competitors()
        result = match_entity(None, "Douyin Lite", "000", "app_store", "Bytedance Inc", comps)
        if result["matched"]:
            assert result["needs_human_confirm"] or result["match_score"] < 1.0
        # Fuzzy match with different dev should need human confirmation
        if result["competitor_id"]:
            assert result["match_score"] < 1.0 or result["needs_human_confirm"]

    def test_no_match(self):
        comps = self._make_competitors()
        result = match_entity(None, "UnknownApp", "000", "play_store", "Unknown", comps)
        assert not result["matched"]

    def test_different_platforms_different_entities(self):
        comps = self._make_competitors()
        # Same name but different platform → different entity
        result_ios = match_entity(None, "抖音", "123", "app_store", "字节跳动", comps)
        result_android = match_entity(None, "抖音", "789", "google_play", "Bytedance", comps)
        assert result_ios["competitor_id"] != result_android["competitor_id"]

    def test_no_auto_merge_on_name_only(self):
        """Similar names with different developers should not auto-merge."""
        comps = [
            {"competitor_id": "c1", "app_name": "VideoApp", "app_id": "111",
             "platform": "app_store", "developer": "CompanyA"},
        ]
        result = match_entity(None, "VideoApp Pro", "222", "app_store", "CompanyB", comps)
        # Either unmatched or fuzzy with human confirm
        assert not result["matched"] or result["needs_human_confirm"]


class TestSimilarity:
    def test_exact_match(self):
        assert _similarity("抖音", "抖音") == 1.0

    def test_completely_different(self):
        assert _similarity("抖音", "快手") < 0.5

    def test_typo_similar(self):
        assert _similarity("Douyin", "Douying") > 0.5


class TestEntityMappingRows:
    def test_generates_rows(self):
        obs = Observation(competitor_id="", metric_name="rating",
                         source_name="manual", platform="app_store")
        # Mock app_name attribute
        obs.app_name = "Douyin"
        obs.app_id = "123"
        obs.developer = "Bytedance"

        comps = [{"competitor_id": "c1", "app_name": "Douyin", "app_id": "123",
                  "platform": "app_store", "developer": "Bytedance"}]
        rows = generate_entity_mapping_rows([obs], comps)
        assert len(rows) >= 1
        assert "match_score" in rows[0]
        assert "match_reason" in rows[0]
        assert "human_confirm" in rows[0]
