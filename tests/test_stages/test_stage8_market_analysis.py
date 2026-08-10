"""Stage 8 market analysis tests."""
import json, os, uuid
from pathlib import Path
from lib.stage8_market import MarketEvidence, MarketClaim, PESTEntry, calc_cagr

class TestCAGR:
    def test_cagr_normal(self):
        r=calc_cagr(100,150,2020,2023)
        assert r["result"] is not None; assert r["result"]>0
        assert r["number_of_years"]==3

    def test_cagr_single_year_returns_none(self):
        r=calc_cagr(100,150,2023,2023)
        assert r["result"] is None

    def test_cagr_negative_input(self):
        r=calc_cagr(-10,150,2020,2023)
        assert r["result"] is None

    def test_cagr_formula_preserved(self):
        r=calc_cagr(100,200,2020,2025)
        assert "formula" in r; assert "^" in r["formula"]

class TestMarketClaim:
    def test_no_evidence_ids_cannot_be_verified_fact(self):
        c=MarketClaim(claim="test",claim_type="market_size",evidence_ids=[],source_ids=[])
        assert c.fact_or_inference!="verified_fact"

    def test_with_evidence_can_be_verified(self):
        c=MarketClaim(claim="test",claim_type="market_size",evidence_ids=["e1"],source_ids=["s1"],fact_or_inference="verified_fact")
        assert c.fact_or_inference=="verified_fact"

class TestPEST:
    def test_all_four_dimensions(self):
        entries=[PESTEntry(dimension=d) for d in ["political","economic","social","technological"]]
        dims={e.dimension for e in entries}
        assert dims=={"political","economic","social","technological"}

    def test_facts_separate_from_analysis(self):
        e=PESTEntry(dimension="economic",verified_facts=["政策X于2024年发布"],analysis="基于政策X的分析",assumptions=["假设A"])
        assert e.verified_facts[0]!=e.analysis
        assert len(e.unknowns)>=0

class TestEvidence:
    def test_missing_value_is_none(self):
        e=MarketEvidence(source_id="s1",claim_type="market_size",metric_name="download_count")
        assert e.value is None

    def test_comparability_key(self):
        e1=MarketEvidence(metric_name="market_size",unit="CNY",geography="CN",platform="ios")
        e2=MarketEvidence(metric_name="market_size",unit="CNY",geography="CN",platform="ios")
        assert e1.comparability_key()==e2.comparability_key()

    def test_different_units_not_comparable(self):
        e1=MarketEvidence(metric_name="market_size",unit="CNY")
        e2=MarketEvidence(metric_name="market_size",unit="USD")
        assert e1.comparability_key()!=e2.comparability_key()

class TestAnalyzeMarket:
    def test_blocks_when_scope_not_confirmed(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"am-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"formal_complete":True,"final":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            from stages.stage8_market import analyze_market
            r=analyze_market(rid)
            assert r.get("error")=="market_scope_not_confirmed"
        finally: os.chdir(old)

    def test_analyze_with_confirmed_scope(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"am-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"formal_complete":True,"final":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            json.dump({"category":"短视频社交"},open(rd/"01_product_brief.json","w"))
            json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"primary_market":"短视频社交市场","geography":"CN","confirmed":True},open(rd/"08_market_scope.json","w"))
            # Create verified evidence
            with open(rd/"08_verified_market_evidence.jsonl","w",encoding="utf-8") as f:
                json.dump({"evidence_id":"e1","claim_type":"market_size","value":100,"unit":"billion_CNY","geography":"CN","source_id":"s1","confidence":0.8,"evidence_snippet":"Market size 100B CNY","review_status":"accepted"},f)
                f.write("\n")
                json.dump({"evidence_id":"e2","claim_type":"user_scale","value":500,"unit":"million_MAU","geography":"CN","source_id":"s1","confidence":0.7,"evidence_snippet":"User scale 500M MAU","review_status":"accepted"},f)
                f.write("\n")
            json.dump({"stage":8,"stage8_status":"ready_for_analysis","evidence_count":2,"verified_evidence_count":2,"market_scope_confirmed":True,"source_count":1},open(rd/"08_stage_status.json","w"))
            from stages.stage8_market import analyze_market
            r=analyze_market(rid)
            assert "error" not in r
            assert (rd/"08_market_analysis.json").exists()
            assert (rd/"08_pest_analysis.json").exists()
            assert (rd/"08_competitive_landscape.json").exists()
            assert (rd/"08_market_data_table.xlsx").exists()
            assert (rd/"08_data_gap_report.md").exists()
        finally: os.chdir(old)
