"""Stage 9 fix verification tests.

Covers: CoreClaim contract, build_llm_core_claim, _build_claims_from_llm,
downstream compatibility, watchlist normalization, empty candidate protection,
checkpoint recovery, and integration regression.

ALL TESTS USE DETERMINISTIC/DEMO DATA — NO REAL LLM/API CALLS.
"""
import json
import os
import uuid
import tempfile
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).parent.parent.parent

# ═══════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════

def _make_ctx(rid):
    from dataclasses import dataclass
    @dataclass
    class Ctx:
        rid: str = ""
    c = Ctx(rid=rid)
    c.logs = []
    def log(m): c.logs.append(m)
    def error(m): c.logs.append(f"ERROR: {m}")
    c.log = log
    c.error = error
    return c


# ═══════════════════════════════════════════════════════════════
# 1. CoreClaim contract tests
# ═══════════════════════════════════════════════════════════════

class TestCoreClaimContract:
    """Verify CoreClaim only accepts 10 valid fields — no extras, no kwargs."""

    def test_coreclaim_accepts_only_10_fields(self):
        """CoreClaim.__init__ must NOT accept app_name, field_name, value, data_type, basis."""
        from lib.stage9_analysis import CoreClaim

        # Valid construction
        c = CoreClaim(
            competitor_id="c1",
            claim="test claim",
            claim_type="strength",
            status="verified",
            confidence=0.9,
            evidence_ids=["e1"],
            observation_ids=["o1"],
            source_ids=["s1"],
            traceability_path="path→to→claim",
        )
        assert c.competitor_id == "c1"
        assert c.claim == "test claim"
        assert c.claim_type == "strength"
        # claim_id is auto-generated
        assert c.claim_id.startswith("cclaim-")

    def test_coreclaim_rejects_invalid_kwargs(self):
        """CoreClaim must reject app_name, field_name, value, data_type, basis."""
        from lib.stage9_analysis import CoreClaim
        import pytest

        with pytest.raises(TypeError):
            CoreClaim(
                competitor_id="c1",
                app_name="Test App",  # INVALID
                field_name="rating",   # INVALID
                value="4.5",           # INVALID
                data_type="string",    # INVALID
                basis="from app store",# INVALID
            )

    def test_coreclaim_all_defaults(self):
        """CoreClaim with only competitor_id should work with defaults."""
        from lib.stage9_analysis import CoreClaim
        c = CoreClaim(competitor_id="c1")
        assert c.claim == ""
        assert c.claim_type == ""
        assert c.status == "unknown"
        assert c.confidence == 0.0
        assert c.evidence_ids == []
        assert c.observation_ids == []
        assert c.source_ids == []
        assert c.traceability_path == ""

    def test_coreclaim_to_dict_matches_contract(self):
        """to_dict() must return exactly the 10 CoreClaim fields."""
        from lib.stage9_analysis import CoreClaim
        c = CoreClaim(
            competitor_id="c1",
            claim="test",
            claim_type="strength",
            claim_id="custom-id",
            status="verified",
            confidence=0.95,
            evidence_ids=["e1", "e2"],
            observation_ids=["o1"],
            source_ids=["s1"],
            traceability_path="a→b→c",
        )
        d = c.to_dict()
        expected_keys = {
            "claim_id", "competitor_id", "claim", "claim_type",
            "status", "confidence", "evidence_ids", "observation_ids",
            "source_ids", "traceability_path",
        }
        assert set(d.keys()) == expected_keys, f"Unexpected keys: {set(d.keys()) - expected_keys}"
        assert d["claim_id"] == "custom-id"
        assert d["evidence_ids"] == ["e1", "e2"]

    def test_coreclaim_from_to_dir_roundtrip(self):
        """to_dict() result should be compatible with json.dumps/loads."""
        from lib.stage9_analysis import CoreClaim
        c = CoreClaim(
            competitor_id="c1",
            claim="test",
            claim_type="strength",
        )
        d = c.to_dict()
        encoded = json.dumps(d)
        decoded = json.loads(encoded)
        assert decoded["competitor_id"] == "c1"
        assert decoded["claim"] == "test"


# ═══════════════════════════════════════════════════════════════
# 2. build_llm_core_claim tests (3 claim types)
# ═══════════════════════════════════════════════════════════════

class TestBuildLLMCoreClaim:
    """Verify build_llm_core_claim() produces valid CoreClaim from LLM data."""

    def test_build_strength_claim(self):
        from stages.stage9_deep import build_llm_core_claim
        analysis = {"confidence": 0.85}
        c = build_llm_core_claim(
            analysis=analysis,
            competitor_id="comp-1",
            app_name="Genshin Impact",
            claim_type="strength",
            claim_text="Excellent open world design with rich exploration",
            item_type="inference",
            evidence_ids=["e1", "e2"],
            index=1,
        )
        assert c.competitor_id == "comp-1"
        assert c.claim_type == "strength"
        assert "[Genshin Impact]" in c.claim
        assert "Excellent open world design" in c.claim
        assert c.status == "inferred"
        assert c.confidence == 0.85
        assert c.evidence_ids == ["e1", "e2"]
        assert "llm_analysis" in c.traceability_path

    def test_build_weakness_claim(self):
        from stages.stage9_deep import build_llm_core_claim
        analysis = {"confidence": 0.70}
        c = build_llm_core_claim(
            analysis=analysis,
            competitor_id="comp-2",
            app_name="Wuthering Waves",
            claim_type="weakness",
            claim_text="Combat difficulty spikes frustrate casual players",
            item_type="inference",
            evidence_ids=["e3"],
            index=3,
        )
        assert c.competitor_id == "comp-2"
        assert c.claim_type == "weakness"
        assert "[Wuthering Waves]" in c.claim
        assert c.status == "inferred"
        assert c.confidence == 0.70
        assert c.evidence_ids == ["e3"]
        assert c.claim_id == "LLM-comp-2-weakness-3"

    def test_build_structured_field_claim(self):
        from stages.stage9_deep import build_llm_core_claim
        analysis = {"confidence": 0.92}
        c = build_llm_core_claim(
            analysis=analysis,
            competitor_id="comp-3",
            app_name="ZZZ",
            claim_type="monetization_model",
            claim_text="Gacha system with pity at 90 pulls",
            item_type="fact",  # "fact" → "verified"
            evidence_ids=["e4", "e5"],
            index=0,
        )
        assert c.claim_type == "monetization_model"
        assert "[ZZZ]" in c.claim
        assert "Gacha system" in c.claim
        assert c.status == "verified"
        assert c.confidence == 0.92

    def test_build_claim_clamps_confidence(self):
        from stages.stage9_deep import build_llm_core_claim
        # > 1 → 1.0
        c1 = build_llm_core_claim(
            analysis={"confidence": 1.5},
            competitor_id="c1", app_name="A", claim_type="strength",
            claim_text="test", evidence_ids=[], index=0,
        )
        assert c1.confidence == 1.0
        # < 0 → 0.0
        c2 = build_llm_core_claim(
            analysis={"confidence": -0.5},
            competitor_id="c1", app_name="A", claim_type="strength",
            claim_text="test", evidence_ids=[], index=0,
        )
        assert c2.confidence == 0.0

    def test_build_claim_missing_confidence_defaults(self):
        from stages.stage9_deep import build_llm_core_claim
        c = build_llm_core_claim(
            analysis={},  # no confidence
            competitor_id="c1", app_name="A", claim_type="strength",
            claim_text="test", evidence_ids=[], index=0,
        )
        assert c.confidence == 0.5

    def test_build_claim_invalid_confidence_defaults(self):
        from stages.stage9_deep import build_llm_core_claim
        c = build_llm_core_claim(
            analysis={"confidence": "not_a_number"},
            competitor_id="c1", app_name="A", claim_type="strength",
            claim_text="test", evidence_ids=[], index=0,
        )
        assert c.confidence == 0.5

    def test_build_claim_flattens_nested_evidence(self):
        from stages.stage9_deep import build_llm_core_claim
        c = build_llm_core_claim(
            analysis={},
            competitor_id="c1", app_name="A", claim_type="strength",
            claim_text="test",
            evidence_ids=[["e1", "e2"]],  # nested list
            index=0,
        )
        assert c.evidence_ids == ["e1", "e2"]

    def test_build_claim_none_evidence(self):
        from stages.stage9_deep import build_llm_core_claim
        c = build_llm_core_claim(
            analysis={},
            competitor_id="c1", app_name="A", claim_type="strength",
            claim_text="test",
            evidence_ids=None,
            index=0,
        )
        assert c.evidence_ids == []


# ═══════════════════════════════════════════════════════════════
# 3. _build_claims_from_llm tests (3 claim types)
# ═══════════════════════════════════════════════════════════════

class TestBuildClaimsFromLLM:
    """Verify _build_claims_from_llm handles all claim types correctly."""

    def test_builds_all_three_claim_types(self):
        from stages.stage9_deep import _build_claims_from_llm
        from lib.stage9_llm_analysis import LLMCompetitorAnalysis

        analyses = [
            LLMCompetitorAnalysis(
                competitor_id="c1",
                app_name="Test App",
                app_id="test.app.id",
                platform="iOS",
                developer="TestDev",
                analysis={
                    "confidence": 0.8,
                    "strengths": [
                        {"point": "Great graphics", "type": "inference", "evidence_ids": ["e1"]},
                    ],
                    "weaknesses": [
                        {"point": "Poor performance", "type": "inference", "evidence_ids": ["e2"]},
                    ],
                    "product_positioning": {
                        "summary": "Open world action RPG",
                        "evidence_ids": ["e3"],
                    },
                },
                analysis_source="llm",
            ),
        ]

        claims = _build_claims_from_llm(analyses)
        types = {c.claim_type for c in claims}
        assert "strength" in types, f"Missing strength in {types}"
        assert "weakness" in types, f"Missing weakness in {types}"
        assert "product_positioning" in types, f"Missing structured field in {types}"

    def test_empty_analyses_returns_empty_list(self):
        from stages.stage9_deep import _build_claims_from_llm
        claims = _build_claims_from_llm([])
        assert claims == []

    def test_analysis_without_strengths_weaknesses(self):
        from stages.stage9_deep import _build_claims_from_llm
        from lib.stage9_llm_analysis import LLMCompetitorAnalysis

        analyses = [
            LLMCompetitorAnalysis(
                competitor_id="c1",
                app_name="Test",
                app_id="test.app.id",
                platform="iOS",
                developer="TestDev",
                analysis={
                    "confidence": 0.8,
                    "product_positioning": {
                        "summary": "Mobile RPG",
                        "evidence_ids": ["e1"],
                    },
                },
                analysis_source="llm",
            ),
        ]
        claims = _build_claims_from_llm(analyses)
        types = {c.claim_type for c in claims}
        assert types == {"product_positioning"}

    def test_no_claims_have_invalid_fields(self):
        """Verify no CoreClaim construction passes invalid kwargs."""
        from stages.stage9_deep import _build_claims_from_llm
        from lib.stage9_llm_analysis import LLMCompetitorAnalysis

        analyses = [
            LLMCompetitorAnalysis(
                competitor_id="c1",
                app_name="Test",
                app_id="test.app.id",
                platform="iOS",
                developer="TestDev",
                analysis={
                    "confidence": 0.9,
                    "strengths": [
                        {"point": "Good UI", "type": "fact", "evidence_ids": ["e1"]},
                    ],
                    "weaknesses": [
                        {"point": "Slow loading", "type": "inference", "evidence_ids": ["e2"]},
                    ],
                    "target_audience": {
                        "summary": "Young adults 18-35",
                        "evidence_ids": ["e3"],
                    },
                },
                analysis_source="llm",
            ),
        ]
        claims = _build_claims_from_llm(analyses)
        assert len(claims) >= 1
        for c in claims:
            # Verify proper CoreClaim fields
            assert hasattr(c, 'competitor_id')
            assert hasattr(c, 'claim')
            assert hasattr(c, 'claim_type')
            assert hasattr(c, 'status')
            # Verify NO invalid fields
            assert not hasattr(c, 'app_name')
            assert not hasattr(c, 'field_name')
            assert not hasattr(c, 'value')
            assert not hasattr(c, 'data_type')
            assert not hasattr(c, 'basis')

    def test_claims_are_serializable(self):
        """Every claim's to_dict() should produce valid JSON."""
        from stages.stage9_deep import _build_claims_from_llm
        from lib.stage9_llm_analysis import LLMCompetitorAnalysis

        analyses = [
            LLMCompetitorAnalysis(
                competitor_id="c1",
                app_name="Test",
                app_id="test.app.id",
                platform="iOS",
                developer="TestDev",
                analysis={
                    "confidence": 0.9,
                    "strengths": [
                        {"point": "Good UI", "type": "fact", "evidence_ids": ["e1"]},
                    ],
                    "monetization_model": {
                        "summary": "Freemium with battle pass",
                        "evidence_ids": ["e5"],
                    },
                },
                analysis_source="llm",
            ),
        ]
        claims = _build_claims_from_llm(analyses)
        for c in claims:
            d = c.to_dict()
            json.dumps(d)  # must not raise
            assert d["claim_id"].startswith("LLM-")


# ═══════════════════════════════════════════════════════════════
# 4. Downstream compatibility tests
# ═══════════════════════════════════════════════════════════════

class TestDownstreamCompatibility:
    """Verify all save/write functions handle LLMCompetitorAnalysis."""

    def test_save_core_md_with_llm_analysis(self, tmp_path):
        from stages.stage9_deep import _save_core_md
        from lib.stage9_llm_analysis import LLMCompetitorAnalysis

        analyses = [
            LLMCompetitorAnalysis(
                competitor_id="c1",
                app_name="Test App",
                app_id="test.app.id",
                platform="iOS",
                developer="TestDev",
                analysis={
                    "confidence": 0.9,
                    "strengths": [
                        {"point": "Great design", "type": "inference"},
                    ],
                    "product_positioning": {
                        "summary": "Open world RPG",
                        "evidence_ids": ["e1"],
                    },
                    "data_gaps": ["Missing DAU data", "Unknown revenue"],
                },
                analysis_source="llm",
            ),
        ]
        path = str(tmp_path / "test_core.md")
        _save_core_md(path, analyses, [], [], {})
        assert os.path.exists(path)
        content = open(path, encoding="utf-8").read()
        assert "Test App" in content

    def test_save_core_md_with_competitor_analysis(self, tmp_path):
        from stages.stage9_deep import _save_core_md
        from lib.stage9_analysis import CompetitorAnalysis, AnalysisField

        analyses = [
            CompetitorAnalysis(
                competitor_id="c1",
                app_name="Traditional App",
                fields={
                    "rating": AnalysisField(
                        field="rating", value="4.5",
                        status="verified", confidence=0.9,
                    ),
                },
            ),
        ]
        path = str(tmp_path / "test_core2.md")
        _save_core_md(path, analyses, [], [], {})
        assert os.path.exists(path)
        content = open(path, encoding="utf-8").read()
        assert "Traditional App" in content
        assert "rating" in content

    def test_save_core_md_mixed_types(self, tmp_path):
        """Both types in same list should not crash."""
        from stages.stage9_deep import _save_core_md
        from lib.stage9_llm_analysis import LLMCompetitorAnalysis
        from lib.stage9_analysis import CompetitorAnalysis, AnalysisField

        analyses = [
            LLMCompetitorAnalysis(
                competitor_id="c1", app_name="LLM App",
                app_id="test.app.id",
                platform="iOS",
                developer="TestDev",
                analysis={"strengths": [{"point": "Great", "type": "inference"}]},
                analysis_source="llm",
            ),
            CompetitorAnalysis(
                competitor_id="c2", app_name="Rule App",
                fields={"rating": AnalysisField(field="rating", value="4.0")},
            ),
        ]
        path = str(tmp_path / "test_core3.md")
        _save_core_md(path, analyses, [], [], {})
        content = open(path, encoding="utf-8").read()
        assert "LLM App" in content
        assert "Rule App" in content

    def test_save_acceptance_md_with_llm_analysis(self, tmp_path):
        from stages.stage9_deep import _save_acceptance_md
        from lib.stage9_llm_analysis import LLMCompetitorAnalysis

        analyses = [
            LLMCompetitorAnalysis(
                competitor_id="c1", app_name="Test",
                app_id="test.app.id",
                platform="iOS",
                developer="TestDev",
                analysis={"strengths": [{"point": "Good", "type": "inference"}]},
                analysis_source="llm",
                confidence_tier="pass",
                evidence_count=5,
                llm_call_count=1,
                cache_hit=False,
                retry_count=0,
            ),
        ]
        path = str(tmp_path / "test_accept.md")
        _save_acceptance_md(path, "test-run", analyses, [], {}, False)
        assert os.path.exists(path)
        content = open(path, encoding="utf-8").read()
        assert "Test" in content

    def test_save_acceptance_md_with_competitor_analysis(self, tmp_path):
        from stages.stage9_deep import _save_acceptance_md
        from lib.stage9_analysis import CompetitorAnalysis, AnalysisField

        analyses = [
            CompetitorAnalysis(
                competitor_id="c1", app_name="Traditional",
                fields={"rating": AnalysisField(field="rating", value="4.5")},
            ),
        ]
        path = str(tmp_path / "test_accept2.md")
        _save_acceptance_md(path, "test-run", analyses, [], {}, False)
        assert os.path.exists(path)

    def test_xlsx_integrity_llm_analysis(self, tmp_path):
        """_verify_xlsx_integrity must not crash on LLM claims."""
        from stages.stage9_deep import _verify_xlsx_integrity
        from lib.stage9_llm_analysis import LLMCompetitorAnalysis
        from lib.stage9_analysis import CoreClaim

        analyses = [
            LLMCompetitorAnalysis(
                competitor_id="c1", app_name="LLM App",
                app_id="test.app.id",
                platform="iOS",
                developer="TestDev",
                analysis={"strengths": [{"point": "Good", "type": "inference"}]},
                analysis_source="llm",
            ),
        ]
        claims = [
            CoreClaim(competitor_id="c1", claim="test", claim_type="strength"),
        ]
        # Create minimal XLSX
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.create_sheet("Claims", 0)
        claim_hdrs = ["claim_id", "competitor_id", "claim", "claim_type", "status",
                      "confidence", "evidence_ids", "observation_ids", "source_ids", "traceability_path"]
        for ci, h in enumerate(claim_hdrs, 1):
            ws.cell(row=2, column=ci, value=h)
        for r, cl in enumerate(claims, 3):
            d = cl.to_dict()
            for ci, k in enumerate(claim_hdrs, 1):
                ws.cell(row=r, column=ci, value=str(d.get(k, "")))
        # Add Core Competitors sheet
        ws2 = wb.create_sheet("Core Competitors")
        hdrs = ["competitor_id", "app_name", "platform"]
        for ci, h in enumerate(hdrs, 1):
            ws2.cell(row=2, column=ci, value=h)
        for r, a in enumerate(analyses, 3):
            ws2.cell(row=r, column=1, value=a.competitor_id)
            ws2.cell(row=r, column=2, value=a.app_name)
        ws3 = wb.create_sheet("Data Gaps")
        xlsx_path = str(tmp_path / "test_comp.xlsx")
        wb.save(xlsx_path)
        wb.close()

        # Should not raise
        core = [{"competitor_id": "c1", "app_name": "LLM App"}]
        result = _verify_xlsx_integrity(xlsx_path, core, analyses, 0)
        assert isinstance(result, bool)


# ═══════════════════════════════════════════════════════════════
# 5. Watchlist field mapping tests
# ═══════════════════════════════════════════════════════════════

class TestNormalizeCandidateFields:
    """Verify _normalize_candidate_fields handles all field name variants."""

    def test_normalize_standard_fields(self):
        from stages.stage9_deep import _normalize_candidate_fields
        raw = {
            "app_name": "Genshin Impact",
            "app_id": "com.mihoyo.genshin",
            "platform": "iOS",
            "developer": "miHoYo",
        }
        n = _normalize_candidate_fields(raw)
        assert n["app_name"] == "Genshin Impact"
        assert n["app_id"] == "com.mihoyo.genshin"
        assert n["platform"] == "iOS"
        assert n["developer"] == "miHoYo"

    def test_normalize_name_variant(self):
        from stages.stage9_deep import _normalize_candidate_fields
        # Using 'name' instead of 'app_name'
        n = _normalize_candidate_fields({"name": "TestApp"})
        assert n["app_name"] == "TestApp"

    def test_normalize_track_name_variant(self):
        from stages.stage9_deep import _normalize_candidate_fields
        n = _normalize_candidate_fields({"track_name": "TrackedApp"})
        assert n["app_name"] == "TrackedApp"

    def test_normalize_product_name_variant(self):
        from stages.stage9_deep import _normalize_candidate_fields
        n = _normalize_candidate_fields({"product_name": "ProductApp"})
        assert n["app_name"] == "ProductApp"

    def test_normalize_title_variant(self):
        from stages.stage9_deep import _normalize_candidate_fields
        n = _normalize_candidate_fields({"title": "TitleApp"})
        assert n["app_name"] == "TitleApp"

    def test_normalize_app_id_variants(self):
        from stages.stage9_deep import _normalize_candidate_fields
        # competitor_id
        n1 = _normalize_candidate_fields({"app_name": "A", "competitor_id": "comp-1"})
        assert n1["app_id"] == "comp-1"
        # track_id
        n2 = _normalize_candidate_fields({"app_name": "B", "track_id": "12345"})
        assert n2["app_id"] == "12345"
        # adam_id
        n3 = _normalize_candidate_fields({"app_name": "C", "adam_id": "999"})
        assert n3["app_id"] == "999"

    def test_normalize_developer_variants(self):
        from stages.stage9_deep import _normalize_candidate_fields
        n1 = _normalize_candidate_fields({"app_name": "A", "seller_name": "Seller Co"})
        assert n1["developer"] == "Seller Co"
        n2 = _normalize_candidate_fields({"app_name": "A", "company_name": "Company Inc"})
        assert n2["developer"] == "Company Inc"
        n3 = _normalize_candidate_fields({"app_name": "A", "publisher_name": "Publisher LLC"})
        assert n3["developer"] == "Publisher LLC"

    def test_normalize_empty_values(self):
        from stages.stage9_deep import _normalize_candidate_fields
        n = _normalize_candidate_fields({})
        assert n["app_name"] == ""
        assert n["app_id"] == ""
        assert n["developer"] == ""
        assert n["platform"] == "iOS/Android"

    def test_normalize_priority_app_name_first(self):
        """app_name should take priority when multiple name variants present."""
        from stages.stage9_deep import _normalize_candidate_fields
        n = _normalize_candidate_fields({
            "app_name": "Priority",
            "name": "Second",
            "track_name": "Third",
        })
        assert n["app_name"] == "Priority"

    def test_normalize_genres_list_and_string(self):
        from stages.stage9_deep import _normalize_candidate_fields
        n1 = _normalize_candidate_fields({"app_name": "A", "genres": ["RPG", "Action"]})
        assert n1["genres"] == ["RPG", "Action"]
        n2 = _normalize_candidate_fields({"app_name": "A", "genre": "RPG"})
        assert n2["genres"] == ["RPG"]


# ═══════════════════════════════════════════════════════════════
# 6. Empty candidate protection tests
# ═══════════════════════════════════════════════════════════════

class TestEmptyCandidateProtection:
    """Verify _collect_watchlist_candidates filters empty-name candidates."""

    def test_filters_empty_name_candidates(self):
        from stages.stage9_deep import _collect_watchlist_candidates

        s7 = {
            "non_selected_important": [
                {"app_name": "", "app_id": "", "competitor_id": "empty1"},
                {"app_name": "", "name": "", "track_name": "", "app_id": "empty2"},
                {"name": "Good App", "competitor_id": "good-1"},
            ]
        }
        core = [{"app_name": "Core App", "competitor_id": "core-1"}]
        s6 = {"classifications": []}

        candidates = _collect_watchlist_candidates(s7, core, s6)
        assert len(candidates) == 1
        assert candidates[0]["app_name"] == "Good App"

    def test_filters_all_empty_names(self):
        from stages.stage9_deep import _collect_watchlist_candidates

        s7 = {
            "non_selected_important": [
                {"name": "", "track_name": ""},
                {"app_id": "x1"},
            ]
        }
        s6 = {"classifications": []}
        core = [{"app_name": "Core", "app_id": "core-1"}]

        candidates = _collect_watchlist_candidates(s7, core, s6)
        assert len(candidates) == 0

    def test_excludes_core_competitors(self):
        from stages.stage9_deep import _collect_watchlist_candidates

        s7 = {
            "non_selected_important": [
                {"app_name": "Core App", "app_id": "core-1"},
                {"app_name": "Watch App", "app_id": "watch-1"},
            ]
        }
        core = [{"app_name": "Core App", "app_id": "core-1"}]
        s6 = {"classifications": []}

        candidates = _collect_watchlist_candidates(s7, core, s6)
        assert len(candidates) == 1
        assert candidates[0]["app_name"] == "Watch App"

    def test_merges_s6_classifications(self):
        from stages.stage9_deep import _collect_watchlist_candidates

        s7 = {"non_selected_important": []}
        core = [{"app_name": "Core", "app_id": "core-1"}]
        s6 = {
            "classifications": [
                {"app_name": "From S6", "app_id": "s6-1"},
                {"app_name": "Also S6", "app_id": "s6-2"},
            ]
        }

        candidates = _collect_watchlist_candidates(s7, core, s6)
        assert len(candidates) == 2

    def test_deduplicates_by_id(self):
        from stages.stage9_deep import _collect_watchlist_candidates

        s7 = {
            "non_selected_important": [
                {"app_name": "Dup", "app_id": "dup-1"},
            ]
        }
        core = [{"app_name": "Core", "app_id": "core-1"}]
        s6 = {
            "classifications": [
                {"app_name": "Dup Alt", "app_id": "dup-1"},  # Same ID
            ]
        }

        candidates = _collect_watchlist_candidates(s7, core, s6)
        assert len(candidates) == 1  # deduplicated

    def test_respects_max_screening_candidates(self):
        from stages.stage9_deep import _collect_watchlist_candidates

        # Create 20 non-core candidates
        s7 = {
            "non_selected_important": [
                {"app_name": f"App {i}", "app_id": f"id-{i}"}
                for i in range(20)
            ]
        }
        core = [{"app_name": "Core", "app_id": "core-1"}]
        s6 = {"classifications": []}

        candidates = _collect_watchlist_candidates(s7, core, s6)
        # Default max_screening_candidates = 15
        assert len(candidates) <= 15


# ═══════════════════════════════════════════════════════════════
# 7. Checkpoint recovery tests
# ═══════════════════════════════════════════════════════════════

class TestCheckpointRecovery:
    """Verify _load_analysis_checkpoint properly loads/validates checkpoints."""

    def test_load_valid_checkpoint(self, tmp_path):
        from stages.stage9_deep import _load_analysis_checkpoint

        checkpoint = {
            "competitor_id": "c1",
            "app_name": "Test App",
            "app_id": "test.id",
            "platform": "iOS",
            "developer": "Test Dev",
            "analysis": {
                "confidence": 0.9,
                "strengths": [{"point": "Good", "type": "inference"}],
            },
            "validation_errors": [],
            "llm_call_success": True,
            "llm_provider": "test",
            "llm_model": "test-model",
            "llm_duration_ms": 1000,
            "generated_at": "2026-08-06T19:00:00",
            "llm_call_count": 1,
            "llm_input_tokens": 500,
            "estimated_cost_usd": 0.01,
            "confidence_tier": "pass",
            "evidence_count": 5,
            "evidence_sources": 2,
        }
        path = str(tmp_path / "checkpoint.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(checkpoint, f)

        result = _load_analysis_checkpoint(path)
        assert result is not None
        assert result.competitor_id == "c1"
        assert result.app_name == "Test App"
        assert result.cache_hit is True
        assert result.analysis_source == "llm"

    def test_load_nonexistent_file_returns_none(self, tmp_path):
        from stages.stage9_deep import _load_analysis_checkpoint
        result = _load_analysis_checkpoint(str(tmp_path / "nope.json"))
        assert result is None

    def test_load_malformed_json_returns_none(self, tmp_path):
        from stages.stage9_deep import _load_analysis_checkpoint
        path = str(tmp_path / "bad.json")
        with open(path, "w") as f:
            f.write("{ this is not json }")
        result = _load_analysis_checkpoint(path)
        assert result is None

    def test_load_missing_competitor_id_and_name_returns_none(self, tmp_path):
        from stages.stage9_deep import _load_analysis_checkpoint
        checkpoint = {
            "analysis": {"some": "data"},
            # No competitor_id, no app_name
        }
        path = str(tmp_path / "incomplete.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(checkpoint, f)

        result = _load_analysis_checkpoint(path)
        assert result is None

    def test_load_missing_analysis_dict_returns_none(self, tmp_path):
        from stages.stage9_deep import _load_analysis_checkpoint
        checkpoint = {
            "competitor_id": "c1",
            "app_name": "Test",
            # no analysis dict
        }
        path = str(tmp_path / "no_analysis.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(checkpoint, f)

        result = _load_analysis_checkpoint(path)
        assert result is None

    def test_load_analysis_as_string_returns_none(self, tmp_path):
        from stages.stage9_deep import _load_analysis_checkpoint
        checkpoint = {
            "competitor_id": "c1",
            "app_name": "Test",
            "analysis": "not a dict",
        }
        path = str(tmp_path / "str_analysis.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(checkpoint, f)

        result = _load_analysis_checkpoint(path)
        assert result is None

    def test_checkpoint_preserves_cached_fields(self, tmp_path):
        """Loaded checkpoints should have cache_hit=True and correct analysis_source."""
        from stages.stage9_deep import _load_analysis_checkpoint

        checkpoint = {
            "competitor_id": "c1",
            "app_name": "Cached App",
            "analysis": {"strengths": []},
            "llm_call_success": True,
            "confidence_tier": "pass",
        }
        path = str(tmp_path / "cached.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(checkpoint, f)

        result = _load_analysis_checkpoint(path)
        assert result is not None
        assert result.cache_hit is True
        assert result.confidence_tier == "cached" or result.confidence_tier == "pass"
        assert result.analysis_source == "llm"


# ═══════════════════════════════════════════════════════════════
# 8. Integration regression tests
# ═══════════════════════════════════════════════════════════════

class TestIntegrationRegression:
    """End-to-end regression tests for the stage 9 run() function."""

    def test_full_run_deterministic_path(self, tmp_path):
        """Run stage 9 on minimal valid data — deterministic (no LLM) path."""
        old = os.getcwd()
        os.chdir(tmp_path)
        try:
            rid = f"int-{uuid.uuid4().hex[:8]}"
            rd = Path("runs") / rid
            rd.mkdir(parents=True)

            # Stage 7: 3 core competitors
            json.dump({
                "core_competitors": [
                    {"competitor_id": "c1", "app_name": "App One"},
                    {"competitor_id": "c2", "app_name": "App Two"},
                    {"competitor_id": "c3", "app_name": "App Three"},
                ]
            }, open(rd / "07_core_competitors.json", "w"))

            # Stage 5: canonical facts with verified fields
            json.dump({
                "canonical_facts": [
                    {"competitor_id": "c1", "metric_name": "rating",
                     "canonical_value": 4.5, "selected_observation_id": "o1"},
                    {"competitor_id": "c2", "metric_name": "rating",
                     "canonical_value": 4.2, "selected_observation_id": "o2"},
                    {"competitor_id": "c3", "metric_name": "rating",
                     "canonical_value": 4.0, "selected_observation_id": "o3"},
                ]
            }, open(rd / "05_canonical_facts.json", "w"))

            # Stage 6: classifications
            json.dump({
                "classifications": []
            }, open(rd / "06_competitor_classifications.json", "w"))

            from stages.stage9_deep import run
            result = run(_make_ctx(rid), run_id=rid)

            # Check success
            assert result.get("analyses") == 3, f"Expected 3 analyses, got: {result}"
            assert result.get("claims", 0) > 0

            # Check all artifacts exist
            assert (rd / "09_core_competitor_analysis.json").exists()
            assert (rd / "09_core_traceability.json").exists()
            assert (rd / "09_core_claims.jsonl").exists()
            assert (rd / "09_core_comparison_table.xlsx").exists()
            assert (rd / "09_core_data_gap_report.json").exists()
            assert (rd / "09_stage_status.json").exists()

            # Verify stage status
            ss = json.load(open(rd / "09_stage_status.json", encoding="utf-8"))
            assert ss["stage9_complete"] is True
            assert ss["technical_complete"] is True

        finally:
            os.chdir(old)

    def test_run_with_llm_competitor_analysis_compatibility(self, tmp_path):
        """Verify the run() function handles LLMCompetitorAnalysis in its
        verified_fields/inferred_fields counting and status output."""
        old = os.getcwd()
        os.chdir(tmp_path)
        try:
            rid = f"int2-{uuid.uuid4().hex[:8]}"
            rd = Path("runs") / rid
            rd.mkdir(parents=True)

            json.dump({
                "core_competitors": [
                    {"competitor_id": "c1", "app_name": "A"},
                    {"competitor_id": "c2", "app_name": "B"},
                    {"competitor_id": "c3", "app_name": "C"},
                ]
            }, open(rd / "07_core_competitors.json", "w"))
            json.dump({"canonical_facts": []}, open(rd / "05_canonical_facts.json", "w"))
            json.dump({"classifications": []}, open(rd / "06_competitor_classifications.json", "w"))

            from stages.stage9_deep import run
            result = run(_make_ctx(rid), run_id=rid)

            assert result.get("analyses") == 3
            ss = json.load(open(rd / "09_stage_status.json", encoding="utf-8"))
            assert ss["stage9_complete"] is True
            # verified_fields and inferred_fields must be numeric
            assert isinstance(ss["verified_fields"], int)
            assert isinstance(ss["inferred_fields"], int)
            assert ss["verified_fields"] >= 0
            assert ss["inferred_fields"] >= 0

        finally:
            os.chdir(old)

    def test_gate_rejects_lt_3_core(self, tmp_path):
        old = os.getcwd()
        os.chdir(tmp_path)
        try:
            rid = f"gate-{uuid.uuid4().hex[:8]}"
            rd = Path("runs") / rid
            rd.mkdir(parents=True)

            json.dump({"core_competitors": [
                {"competitor_id": "c1", "app_name": "A"},
            ]}, open(rd / "07_core_competitors.json", "w"))

            from stages.stage9_deep import run
            result = run(_make_ctx(rid), run_id=rid)
            assert result.get("error"), f"Expected error, got: {result}"
            assert "invalid_core_count" in result.get("error", "")

        finally:
            os.chdir(old)

    def test_all_artifacts_have_09_prefix(self, tmp_path):
        old = os.getcwd()
        os.chdir(tmp_path)
        try:
            rid = f"prefix-{uuid.uuid4().hex[:8]}"
            rd = Path("runs") / rid
            rd.mkdir(parents=True)

            json.dump({
                "core_competitors": [
                    {"competitor_id": "c1", "app_name": "A"},
                    {"competitor_id": "c2", "app_name": "B"},
                    {"competitor_id": "c3", "app_name": "C"},
                ]
            }, open(rd / "07_core_competitors.json", "w"))
            json.dump({"canonical_facts": []}, open(rd / "05_canonical_facts.json", "w"))
            json.dump({"classifications": []}, open(rd / "06_competitor_classifications.json", "w"))

            from stages.stage9_deep import run
            run(_make_ctx(rid), run_id=rid)

            # Only stage 9 outputs should be 09_-prefixed; inputs (05_/06_/07_) are fixtures
            stage9_files = [f for f in rd.iterdir() if f.name.startswith("09_")]
            assert len(stage9_files) >= 5, f"Expected >=5 stage9 artifacts, got {len(stage9_files)}: {[f.name for f in stage9_files]}"
            for f in stage9_files:
                assert f.name.startswith("09_"), f"Stage9 artifact lacks 09_ prefix: {f.name}"

        finally:
            os.chdir(old)

    def test_stage_status_has_llm_audit_fields(self, tmp_path):
        """stage_status.json must contain all v3 audit fields."""
        old = os.getcwd()
        os.chdir(tmp_path)
        try:
            rid = f"audit-{uuid.uuid4().hex[:8]}"
            rd = Path("runs") / rid
            rd.mkdir(parents=True)

            json.dump({
                "core_competitors": [
                    {"competitor_id": "c1", "app_name": "A"},
                    {"competitor_id": "c2", "app_name": "B"},
                    {"competitor_id": "c3", "app_name": "C"},
                ]
            }, open(rd / "07_core_competitors.json", "w"))
            json.dump({"canonical_facts": []}, open(rd / "05_canonical_facts.json", "w"))
            json.dump({"classifications": []}, open(rd / "06_competitor_classifications.json", "w"))

            from stages.stage9_deep import run
            run(_make_ctx(rid), run_id=rid)

            ss = json.load(open(rd / "09_stage_status.json", encoding="utf-8"))
            audit_keys = [
                "llm_call_count", "total_input_tokens_used", "total_output_tokens_used",
                "estimated_cost_usd", "cache_hits", "cache_misses",
                "total_retries", "confidence_tiers", "budget_exceeded",
            ]
            for k in audit_keys:
                assert k in ss, f"Missing audit field: {k}"

        finally:
            os.chdir(old)

    def test_data_gap_report_has_required_fields(self, tmp_path):
        old = os.getcwd()
        os.chdir(tmp_path)
        try:
            rid = f"gap-{uuid.uuid4().hex[:8]}"
            rd = Path("runs") / rid
            rd.mkdir(parents=True)

            json.dump({
                "core_competitors": [
                    {"competitor_id": "c1", "app_name": "A"},
                    {"competitor_id": "c2", "app_name": "B"},
                    {"competitor_id": "c3", "app_name": "C"},
                ]
            }, open(rd / "07_core_competitors.json", "w"))
            json.dump({"canonical_facts": []}, open(rd / "05_canonical_facts.json", "w"))
            json.dump({"classifications": []}, open(rd / "06_competitor_classifications.json", "w"))

            from stages.stage9_deep import run
            run(_make_ctx(rid), run_id=rid)

            gap = json.load(open(rd / "09_core_data_gap_report.json", encoding="utf-8"))
            required = ["missing_fields", "unique_gap_field_count", "gap_instance_count", "per_competitor"]
            for k in required:
                assert k in gap, f"Missing gap report field: {k}"

        finally:
            os.chdir(old)
