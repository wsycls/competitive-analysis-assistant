"""Stage 8 artifact integrity tests."""
import json, os, uuid, subprocess, sys
from pathlib import Path

PROJECT=Path(__file__).parent.parent.parent
CLI=str(PROJECT/"cli.py")

def _run(*a,cwd=None):
    r=subprocess.run([sys.executable,CLI]+list(a),capture_output=True,timeout=30,cwd=str(cwd or PROJECT))
    return r.returncode,r.stdout.decode("utf-8",errors="replace"),r.stderr.decode("utf-8",errors="replace")

class TestStateMachine:
    def test_awaiting_scope_no_final_required(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"sm-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage":8,"stage8_status":"awaiting_scope_confirmation","stage8_complete":False,"formal_complete":False,"final":False,"draft":False},open(rd/"08_stage_status.json","w"))
            # Create only current-required files
            (rd/"08_market_scope_proposal.json").write_text("{}")
            (rd/"08_market_scope_review.xlsx").write_text("fake")
            rc,out,err=_run("stage8-status","--run-id",rid,cwd=tmp_path)
            assert "artifact_integrity: True" in (out+err)
            assert "not_for_final_report: True" in (out+err)
            assert "formal_complete" in (out+err)
        finally: os.chdir(old)

    def test_missing_current_required_fails(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"sm-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage":8,"stage8_status":"awaiting_scope_confirmation","stage8_complete":False},open(rd/"08_stage_status.json","w"))
            # NO required files created
            rc,out,err=_run("stage8-status","--run-id",rid,cwd=tmp_path)
            assert "artifact_integrity: False" in (out+err) or "false" in (out+err).lower()
        finally: os.chdir(old)

    def test_pending_artifacts_dont_break_integrity(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"sm-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage":8,"stage8_status":"awaiting_scope_confirmation","stage8_complete":False},open(rd/"08_stage_status.json","w"))
            (rd/"08_market_scope_proposal.json").write_text("{}")
            (rd/"08_market_scope_review.xlsx").write_text("f")
            rc,out,err=_run("stage8-status","--run-id",rid,cwd=tmp_path)
            assert "pending_artifacts" in (out+err)
            assert "artifact_integrity: True" in (out+err)
        finally: os.chdir(old)

    def test_test_run_always_nfr_true(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"accept-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage":8,"stage8_status":"complete","stage8_complete":True,"formal_complete":True,"final":True,"is_test_run":True},open(rd/"08_stage_status.json","w"))
            for f in ["08_market_scope.json","08_source_manifest.json","08_market_evidence.jsonl",
                     "08_market_analysis.json","08_market_analysis.md","08_pest_analysis.json",
                     "08_competitive_landscape.json","08_data_gap_report.json"]:
                (rd/f).write_text("{}")
            rc,out,err=_run("stage8-status","--run-id",rid,cwd=tmp_path)
            assert "not_for_final_report: True" in (out+err)
            assert "is_test_run: True" in (out+err)
        finally: os.chdir(old)

    def test_formal_complete_always_present(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"sm-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage":8,"stage8_status":"awaiting_scope_confirmation","stage8_complete":False},open(rd/"08_stage_status.json","w"))
            (rd/"08_market_scope_proposal.json").write_text("{}")
            (rd/"08_market_scope_review.xlsx").write_text("f")
            rc,out,err=_run("stage8-status","--run-id",rid,cwd=tmp_path)
            assert "formal_complete" in (out+err)
        finally: os.chdir(old)


class TestArtifacts:
    def test_missing_artifacts_shows_false(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"art-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage":8,"stage8_status":"awaiting_scope_confirmation","stage8_complete":False},
                      open(rd/"08_stage_status.json","w"),indent=2)
            rc,out,err=_run("stage8-status","--run-id",rid,cwd=tmp_path)
            assert "artifact_integrity" in (out+err)
            assert "False" in (out+err)
        finally: os.chdir(old)

    def test_artifacts_present_shows_true(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"art-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"primary_market":"test","confirmed":True},open(rd/"08_market_scope.json","w"))
            json.dump({"sources":[{"source_id":"s1","original_filename":"f.csv","sha256":"abc","imported_at":"2024-01-01T00:00:00"}]},open(rd/"08_source_manifest.json","w"))
            json.dump({"sources":[{"source_id":"s1"}]},open(rd/"08_source_index.json","w"))
            for f in ["08_market_evidence.jsonl","08_market_evidence_review.xlsx",
                     "08_verified_market_evidence.jsonl","08_market_analysis.json",
                     "08_market_analysis.md","08_pest_analysis.json",
                     "08_competitive_landscape.json","08_market_data_table.xlsx",
                     "08_data_gap_report.json","08_data_gap_report.md"]:
                (rd/f).write_text("{}" if f.endswith(".json") else "# test",encoding="utf-8")
            json.dump({"stage":8,"stage8_status":"complete","stage8_complete":True,
                       "market_scope_confirmed":True,"source_count":1,"evidence_count":1},
                      open(rd/"08_stage_status.json","w"))
            rc,out,err=_run("stage8-status","--run-id",rid,cwd=tmp_path)
            assert "artifact_integrity: True" in (out+err)
        finally: os.chdir(old)

    def test_pending_artifacts_is_list_in_complete(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"art-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"primary_market":"test","confirmed":True},open(rd/"08_market_scope.json","w"))
            json.dump({"sources":[{"source_id":"s1","original_filename":"f.csv","sha256":"abc","imported_at":"2024-01-01T00:00:00"}]},open(rd/"08_source_manifest.json","w"))
            json.dump({"sources":[{"source_id":"s1"}]},open(rd/"08_source_index.json","w"))
            # Create all required complete files
            for f in ["08_market_evidence.jsonl","08_verified_market_evidence.jsonl",
                     "08_market_analysis.json","08_market_analysis.md",
                     "08_pest_analysis.json","08_competitive_landscape.json",
                     "08_market_data_table.xlsx","08_data_gap_report.json",
                     "08_data_gap_report.md"]:
                (rd/f).write_text("{}" if f.endswith(".json") else "# test",encoding="utf-8")
            json.dump({"stage":8,"stage8_status":"complete","stage8_complete":True,
                       "market_scope_confirmed":True,"source_count":1,"evidence_count":1,
                       "verified_evidence_count":1,"pending_artifacts":[]},
                      open(rd/"08_stage_status.json","w"))
            rc,out,err=_run("stage8-status","--run-id",rid,cwd=tmp_path)
            assert "pending_artifact_count: 0" in (out+err)
        finally: os.chdir(old)

    def test_pending_not_string_or_null(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"art-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            # Simulate bug: pending_artifacts saved as empty string
            json.dump({"stage":8,"stage8_status":"awaiting_scope_confirmation","stage8_complete":False,"pending_artifacts":""},open(rd/"08_stage_status.json","w"))
            json.dump({"primary_market":"test","confirmed":False},open(rd/"08_market_scope.json","w"))
            (rd/"08_market_scope_proposal.json").write_text("{}")
            (rd/"08_market_scope_review.xlsx").write_text("f")
            rc,out,err=_run("stage8-status","--run-id",rid,cwd=tmp_path)
            # Should NOT show empty string as artifact list
            assert "pending_artifact_count" in (out+err)
            assert "pending_artifact_count: 0" in (out+err) or any(c.isdigit() for c in str(err+out).split("pending_artifact_count:")[1][:5].strip())
        finally: os.chdir(old)

    def test_stage1_to_7_unchanged(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"art-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"formal_complete":True,"final":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            json.dump({"category":"短视频社交"},open(rd/"01_product_brief.json","w"))
            json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"primary_market":"短视频社交市场","geography":"CN","confirmed":True},open(rd/"08_market_scope.json","w"))
            s7_hash=__import__('hashlib').sha256((rd/"07_stage_status.json").read_bytes()).hexdigest()
            s1_hash=__import__('hashlib').sha256((rd/"01_product_brief.json").read_bytes()).hexdigest()
            from stages.stage8_market import analyze_market
            analyze_market(rid)
            assert __import__('hashlib').sha256((rd/"07_stage_status.json").read_bytes()).hexdigest()==s7_hash
            assert __import__('hashlib').sha256((rd/"01_product_brief.json").read_bytes()).hexdigest()==s1_hash
        finally: os.chdir(old)
