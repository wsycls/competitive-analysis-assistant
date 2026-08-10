"""Stage 8 import tests."""
import csv, json, os, uuid
from pathlib import Path

class TestStateTransitions:
    def test_awaiting_sources_when_no_sources(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"st-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage":8,"stage8_status":"awaiting_scope_confirmation","stage8_complete":False},open(rd/"08_stage_status.json","w"))
            json.dump({"primary_market":"test","confirmed":True,"confirmed_at":"2024-01-01T00:00:00"},open(rd/"08_market_scope.json","w"))
            rc,out,err=_run("stage8-status","--run-id",rid,cwd=tmp_path)
            # Should auto-repair to awaiting_sources
            ss=json.load(open(rd/"08_stage_status.json","r",encoding="utf-8"))
            assert ss["stage8_status"]=="awaiting_sources"
        finally: os.chdir(old)

    def test_ready_for_evidence_after_import(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"st-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            json.dump({"primary_market":"test","confirmed":True,"confirmed_at":"2024-01-01T00:00:00"},open(rd/"08_market_scope.json","w"))
            json.dump({"stage":8,"stage8_status":"awaiting_sources","stage8_complete":False,"market_scope_confirmed":True},open(rd/"08_stage_status.json","w"))
            # Import a file
            cp=str(rd/"data.csv")
            with open(cp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["x"]); w.writeheader(); w.writerow({"x":"1"})
            from stages.stage8_market import import_reports
            r=import_reports(rid,cp)
            assert r["total_sources"]>=1
            assert r["stage8_status"]=="ready_for_evidence_extraction"
            ss=json.load(open(rd/"08_stage_status.json","r",encoding="utf-8"))
            assert ss["stage8_status"]=="ready_for_evidence_extraction"
            assert ss["stage8_complete"]==False
        finally: os.chdir(old)

    def test_duplicate_keeps_ready_status(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"st-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            json.dump({"primary_market":"test","confirmed":True},open(rd/"08_market_scope.json","w"))
            json.dump({"stage":8,"stage8_status":"ready_for_evidence_extraction","stage8_complete":False,"market_scope_confirmed":True,"source_count":1},open(rd/"08_stage_status.json","w"))
            cp=str(rd/"data.csv")
            with open(cp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["x"]); w.writeheader(); w.writerow({"x":"1"})
            from stages.stage8_market import import_reports
            r1=import_reports(rid,cp); r2=import_reports(rid,cp)
            assert r2["duplicates"]>=1
            assert r2["stage8_status"]=="ready_for_evidence_extraction"
        finally: os.chdir(old)

    def test_test_run_always_nfr(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"accept-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            json.dump({"primary_market":"test","confirmed":True},open(rd/"08_market_scope.json","w"))
            json.dump({"stage":8,"stage8_status":"awaiting_sources","market_scope_confirmed":True},open(rd/"08_stage_status.json","w"))
            cp=str(rd/"data.csv")
            with open(cp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["x"]); w.writeheader(); w.writerow({"x":"1"})
            from stages.stage8_market import import_reports
            import_reports(rid,cp)
            ss=json.load(open(rd/"08_stage_status.json","r",encoding="utf-8"))
            assert ss["not_for_final_report"]==True
            assert ss["stage8_complete"]==False
        finally: os.chdir(old)

    def test_manifest_fields_present(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"st-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            json.dump({"primary_market":"test","confirmed":True},open(rd/"08_market_scope.json","w"))
            json.dump({"stage":8,"stage8_status":"awaiting_sources","market_scope_confirmed":True},open(rd/"08_stage_status.json","w"))
            cp=str(rd/"data.csv")
            with open(cp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["x"]); w.writeheader(); w.writerow({"x":"1"})
            from stages.stage8_market import import_reports
            import_reports(rid,cp)
            m=json.load(open(rd/"08_source_manifest.json","r",encoding="utf-8"))
            for src in m["sources"]:
                assert "source_id" in src
                assert "original_filename" in src
                assert "sha256" in src
                assert "imported_at" in src
        finally: os.chdir(old)

    def test_audit_has_required_fields(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"st-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            json.dump({"primary_market":"test","confirmed":True},open(rd/"08_market_scope.json","w"))
            json.dump({"stage":8,"stage8_status":"awaiting_sources","market_scope_confirmed":True},open(rd/"08_stage_status.json","w"))
            cp=str(rd/"data.csv")
            with open(cp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["x"]); w.writeheader(); w.writerow({"x":"1"})
            from stages.stage8_market import import_reports
            import_reports(rid,cp)
            ap=rd/"08_import_audit.jsonl"
            assert ap.exists()
            with open(ap,"r",encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        a=json.loads(line)
                        assert "timestamp" in a
                        assert "imported_count" in a
                        assert "status_before" in a
                        assert "status_after" in a
        finally: os.chdir(old)


def _run(*a,cwd=None):
    import subprocess,sys
    PROJECT=Path(__file__).parent.parent.parent; CLI=str(PROJECT/"cli.py")
    r=subprocess.run([sys.executable,CLI]+list(a),capture_output=True,timeout=30,cwd=str(cwd or PROJECT))
    return r.returncode,r.stdout.decode("utf-8",errors="replace"),r.stderr.decode("utf-8",errors="replace")


class TestImport:
    def test_import_csv(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"i-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"formal_complete":True,"final":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            # Create test CSV
            cp=str(rd/"test.csv")
            with open(cp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["metric","value","year"]); w.writeheader()
                w.writerow({"metric":"market_size","value":"1000","year":"2024"})
            from stages.stage8_market import import_reports
            r=import_reports(rid,cp)
            assert r["imported"]==1
            assert (rd/"08_source_manifest.json").exists()
            assert (rd/"08_raw_sources").exists()
        finally: os.chdir(old)

    def test_duplicate_sha_prevented(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"i-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"formal_complete":True,"final":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            cp=str(rd/"test.csv")
            with open(cp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["x"]); w.writeheader(); w.writerow({"x":"1"})
            from stages.stage8_market import import_reports
            r1=import_reports(rid,cp)
            r2=import_reports(rid,cp)
            assert r1["imported"]==1
            assert r2["duplicates"]>=1
        finally: os.chdir(old)

    def test_original_not_modified(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"i-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"formal_complete":True,"final":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            cp=str(rd/"orig.csv")
            content="col1,col2\n1,2\n"
            with open(cp,"w") as f: f.write(content)
            orig_hash=__import__('hashlib').sha256(open(cp,"rb").read()).hexdigest()
            from stages.stage8_market import import_reports
            import_reports(rid,cp)
            new_hash=__import__('hashlib').sha256(open(cp,"rb").read()).hexdigest()
            assert orig_hash==new_hash
        finally: os.chdir(old)

    def test_csv_row_location(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"i-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"formal_complete":True,"final":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            cp=str(rd/"test.csv")
            with open(cp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["metric","value"]); w.writeheader()
                w.writerow({"metric":"m1","value":"100"})
            from stages.stage8_market import import_reports, extract_evidence
            import_reports(rid,cp)
            r=extract_evidence(rid)
            assert r["evidence_count"]>=1
        finally: os.chdir(old)
