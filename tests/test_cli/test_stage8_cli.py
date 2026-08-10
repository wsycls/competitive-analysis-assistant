"""Stage 8 CLI tests."""
import subprocess, sys
from pathlib import Path
PROJECT=Path(__file__).parent.parent.parent
CLI=str(PROJECT/"cli.py")
def _run(*a): return subprocess.run([sys.executable,CLI]+list(a),capture_output=True,timeout=10,cwd=str(PROJECT)).returncode

class TestCLI:
    def test_define_market_help(self): assert _run("define-market","--help")==0
    def test_confirm_market_scope_help(self): assert _run("confirm-market-scope","--help")==0
    def test_import_reports_help(self): assert _run("import-reports","--help")==0
    def test_extract_market_evidence_help(self): assert _run("extract-market-evidence","--help")==0
    def test_apply_market_review_help(self): assert _run("apply-market-review","--help")==0
    def test_analyze_market_help(self): assert _run("analyze-market","--help")==0
    def test_stage8_status_help(self): assert _run("stage8-status","--help")==0
    def test_define_market_dry_run(self):
        import json,os,uuid,tempfile
        old=os.getcwd()
        with tempfile.TemporaryDirectory() as td:
            os.chdir(td)
            try:
                rid=f"c-{uuid.uuid4().hex[:8]}"
                rd=Path("runs")/rid; rd.mkdir(parents=True)
                json.dump({"stage7_complete":True,"formal_complete":True,"final":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
                json.dump({"category":"短视频社交"},open(rd/"01_product_brief.json","w"))
                json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
                r=subprocess.run([sys.executable,CLI,"define-market","--run-id",rid,"--dry-run"],capture_output=True,timeout=30,cwd=td)
                assert r.returncode==0
                assert not (rd/"08_market_scope_proposal.json").exists()
            finally: os.chdir(old)
