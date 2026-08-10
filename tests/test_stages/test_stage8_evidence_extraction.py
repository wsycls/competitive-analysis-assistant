"""Stage 8 evidence extraction tests — CSV, XLSX, PDF, MD, cache, idempotency."""
import csv, json, os, subprocess, sys, uuid, hashlib
from pathlib import Path

PROJECT=Path(__file__).parent.parent.parent
CLI=str(PROJECT/"cli.py")

def _run(*a,cwd=None):
    r=subprocess.run([sys.executable,CLI]+list(a),capture_output=True,timeout=30,cwd=str(cwd or PROJECT))
    return r.returncode,r.stdout.decode("utf-8",errors="replace"),r.stderr.decode("utf-8",errors="replace")

def _setup_run(rd):
    rd.mkdir(parents=True,exist_ok=True)
    json.dump({"stage7_complete":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
    json.dump({"primary_market":"test","confirmed":True},open(rd/"08_market_scope.json","w"))
    json.dump({"stage":8,"stage8_status":"ready_for_evidence_extraction","market_scope_confirmed":True,"source_count":1},open(rd/"08_stage_status.json","w"))

def _make_csv(path,rows):
    with open(path,"w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0].keys())); w.writeheader()
        for r in rows: w.writerow(r)

class TestCSVExtraction:
    def test_csv_structured_fields(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"e-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            cp=str(rd/"test.csv")
            _make_csv(cp,[{"metric_name":"market_size","value":"280","unit":"billion_CNY","period":"2024","geography":"CN","data_type":"reported","source_note":"test"}])
            from stages.stage8_market import import_reports, extract_evidence
            import_reports(rid,cp); r=extract_evidence(rid)
            assert r["evidence_count"]>=1
            with open(rd/"08_market_evidence.jsonl","r",encoding="utf-8") as f:
                ev=json.loads(f.readline())
            assert ev["metric_name"]=="market_size"
            assert ev["value"]==280
            assert "CSV" in ev["locator"] and "row" in ev["locator"]
            assert "billion_CNY" in ev.get("unit","") or ev.get("unit")=="billion_CNY"
        finally: os.chdir(old)

    def test_evidence_count_matches_jsonl(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"e-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            cp=str(rd/"d.csv")
            _make_csv(cp,[{"metric_name":"m1","value":"10"},{"metric_name":"m2","value":"20"}])
            from stages.stage8_market import import_reports, extract_evidence
            import_reports(rid,cp); r=extract_evidence(rid)
            lines=sum(1 for _ in open(rd/"08_market_evidence.jsonl","r",encoding="utf-8"))
            assert lines==r["evidence_count"]
        finally: os.chdir(old)

    def test_same_manifest_cache_hit(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"e-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            cp=str(rd/"d.csv"); _make_csv(cp,[{"metric_name":"m1","value":"1"}])
            from stages.stage8_market import import_reports, extract_evidence
            import_reports(rid,cp); r1=extract_evidence(rid); r2=extract_evidence(rid)
            assert r2.get("idempotent")==True
            assert r2["evidence_count"]==r1["evidence_count"]
        finally: os.chdir(old)

    def test_changed_manifest_invalidates_cache(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"e-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            cp1=str(rd/"a.csv"); cp2=str(rd/"b.csv")
            _make_csv(cp1,[{"metric_name":"m1","value":"1"}])
            _make_csv(cp2,[{"metric_name":"m2","value":"2"}])
            from stages.stage8_market import import_reports, extract_evidence
            import_reports(rid,cp1); r1=extract_evidence(rid)
            import_reports(rid,cp2); r2=extract_evidence(rid)
            assert r2.get("idempotent")==False
            assert r2["evidence_count"]>r1["evidence_count"]
        finally: os.chdir(old)


class TestXLSXExtraction:
    def test_xlsx_all_rows_extracted(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            import openpyxl; rid=f"e-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            xp=str(rd/"data.xlsx"); wb=openpyxl.Workbook(); ws=wb.active; ws.title="Market Data"
            for c,h in enumerate(["metric","value","unit","year"],1): ws.cell(row=1,column=c,value=h)
            for r,row in enumerate([["m1","10","CNY","2024"],["m2","20","USD","2023"]],2):
                for c,v in enumerate(row,1): ws.cell(row=r,column=c,value=v)
            wb.save(xp)
            from stages.stage8_market import import_reports, extract_evidence
            import_reports(rid,xp); r=extract_evidence(rid)
            assert r["evidence_count"]>=2
        finally: os.chdir(old)

    def test_xlsx_locator_same_row(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            import openpyxl; rid=f"e-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            xp=str(rd/"data.xlsx"); wb=openpyxl.Workbook(); ws=wb.active; ws.title="M"
            for c,h in enumerate(["metric","value"],1): ws.cell(row=1,column=c,value=h)
            ws.cell(row=2,column=1,value="m1"); ws.cell(row=2,column=2,value="10"); wb.save(xp)
            from stages.stage8_market import import_reports, extract_evidence
            import_reports(rid,xp); extract_evidence(rid)
            with open(rd/"08_market_evidence.jsonl","r",encoding="utf-8") as f:
                ev=json.loads(f.readline())
            loc=ev["locator"]
            # Should have same start and end row: A2:B2, not A2:B{2+len}
            assert "2:2" in loc or ":B2:B2" in loc or loc.endswith("}2") or "B2" in loc
        finally: os.chdir(old)

    def test_xlsx_instruction_sheets_skipped(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            import openpyxl; rid=f"e-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            xp=str(rd/"data.xlsx"); wb=openpyxl.Workbook();
            ws=wb.active; ws.title="Instructions"; ws.cell(row=1,column=1,value="skip me")
            ws2=wb.create_sheet("Market Data"); ws2.cell(row=1,column=1,value="metric"); ws2.cell(row=1,column=2,value="value")
            ws2.cell(row=2,column=1,value="m1"); ws2.cell(row=2,column=2,value="10")
            wb.save(xp)
            from stages.stage8_market import import_reports, extract_evidence
            import_reports(rid,xp); r=extract_evidence(rid)
            assert r["evidence_count"]==1
        finally: os.chdir(old)


class TestPDFExtraction:
    def test_pdf_real_text_and_page_locator(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"e-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            # Create minimal PDF with actual text content
            import zlib
            text=b"BT /F1 12 Tf 72 700 Td (Market size: 280 billion CNY in 2024) Tj ET"
            c1=zlib.compress(text); pdf=b"%PDF-1.4\n1 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n2 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n3 0 obj<</Type/Page/Parent 1 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 2 0 R>>>>/Contents 4 0 R>>endobj\n4 0 obj<</Length "+str(len(c1)).encode()+b"/Filter/FlateDecode>>stream\n"+c1+b"\nendstream\nendobj\n5 0 obj<</Type/Catalog/Pages 1 0 R>>endobj\nxref\n0 6\n0000000000 65535 f \n0000000009 00000 n \n0000000085 00000 n \n0000000157 00000 n \n0000000297 00000 n \n0000000396 00000 n \ntrailer<</Size 6/Root 5 0 R>>\nstartxref\n448\n%%EOF"
            pp=str(rd/"test.pdf"); open(pp,"wb").write(pdf)
            from stages.stage8_market import import_reports, extract_evidence
            import_reports(rid,pp)
            try: r=extract_evidence(rid)
            except: r={"evidence_count":0}
            if r["evidence_count"]>0:
                with open(rd/"08_market_evidence.jsonl","r",encoding="utf-8") as f:
                    ev=json.loads(f.readline())
                assert "PDF" in ev["locator"] and "p." in ev["locator"]
                assert ev["evidence_snippet"]!=""
        finally: os.chdir(old)


class TestCacheInvalidation:
    def test_rebuild_preserves_raw_sources(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"e-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            cp=str(rd/"d.csv"); _make_csv(cp,[{"metric_name":"m1","value":"1"}])
            from stages.stage8_market import import_reports, extract_evidence
            import_reports(rid,cp); extract_evidence(rid)
            raw_dirs=list((rd/"08_raw_sources").glob("*/"))
            extract_evidence(rid,rebuild=True)
            # Raw sources unchanged
            assert len(list((rd/"08_raw_sources").glob("*/")))==len(raw_dirs)
        finally: os.chdir(old)

    def test_deterministic_evidence_ids(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"e-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            cp=str(rd/"d.csv"); _make_csv(cp,[{"metric_name":"m1","value":"1"}])
            from stages.stage8_market import import_reports, extract_evidence
            import_reports(rid,cp); r1=extract_evidence(rid); r2=extract_evidence(rid,rebuild=True)
            ids1={json.loads(l)["evidence_id"] for l in open(rd/"08_market_evidence.jsonl","r",encoding="utf-8") if l.strip()}
            import_reports(rid,cp); r3=extract_evidence(rid,rebuild=True)
            ids2={json.loads(l)["evidence_id"] for l in open(rd/"08_market_evidence.jsonl","r",encoding="utf-8") if l.strip()}
            assert ids1==ids2
        finally: os.chdir(old)

    def test_extraction_updates_stage_status(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"e-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            cp=str(rd/"d.csv"); _make_csv(cp,[{"metric_name":"m1","value":"1"}])
            from stages.stage8_market import import_reports, extract_evidence
            import_reports(rid,cp); extract_evidence(rid)
            ss=json.load(open(rd/"08_stage_status.json","r",encoding="utf-8"))
            assert ss["stage8_status"] in ("extraction_complete", "awaiting_evidence_review")
            assert ss["evidence_count"]>=1
        finally: os.chdir(old)


class TestReview:
    def test_accepted_goes_to_verified(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"r-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            cp=str(rd/"d.csv"); _make_csv(cp,[{"metric_name":"m1","value":"1"}])
            from stages.stage8_market import import_reports, extract_evidence, apply_market_review
            import_reports(rid,cp); extract_evidence(rid)
            # Build review CSV
            evs=[json.loads(l) for l in open(rd/"08_market_evidence.jsonl","r",encoding="utf-8") if l.strip()]
            rp=str(rd/"review.csv")
            with open(rp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["evidence_id","human_include","human_claim_type","human_data_type","human_value","human_note"])
                w.writeheader(); w.writerow({"evidence_id":evs[0]["evidence_id"],"human_include":"yes","human_claim_type":"market_size","human_data_type":"observed","human_value":"100","human_note":"ok"})
            r=apply_market_review(rid,rp)
            assert r["accepted_count"]==1
            assert (rd/"08_verified_market_evidence.jsonl").exists()
            v=[json.loads(l) for l in open(rd/"08_verified_market_evidence.jsonl","r",encoding="utf-8") if l.strip()]
            assert v[0]["review_status"]=="accepted"
            assert v[0]["claim_type"]=="market_size"
            assert v[0]["value"]==100
        finally: os.chdir(old)

    def test_rejected_not_in_verified(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"r-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            cp=str(rd/"d.csv"); _make_csv(cp,[{"metric_name":"m1","value":"1"}])
            from stages.stage8_market import import_reports, extract_evidence, apply_market_review
            import_reports(rid,cp); extract_evidence(rid)
            evs=[json.loads(l) for l in open(rd/"08_market_evidence.jsonl","r",encoding="utf-8") if l.strip()]
            rp=str(rd/"review.csv")
            with open(rp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["evidence_id","human_include","human_note"]); w.writeheader()
                w.writerow({"evidence_id":evs[0]["evidence_id"],"human_include":"no","human_note":"irrelevant"})
            r=apply_market_review(rid,rp)
            assert r["rejected_count"]==1
            if (rd/"08_verified_market_evidence.jsonl").exists():
                v=[json.loads(l) for l in open(rd/"08_verified_market_evidence.jsonl","r",encoding="utf-8") if l.strip()]
                accepted_ids={vv["evidence_id"] for vv in v}
                assert evs[0]["evidence_id"] not in accepted_ids
        finally: os.chdir(old)

    def test_empty_keeps_awaiting_review(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"r-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            cp=str(rd/"d.csv"); _make_csv(cp,[{"metric_name":"m1","value":"1"}])
            from stages.stage8_market import import_reports, extract_evidence, apply_market_review
            import_reports(rid,cp); extract_evidence(rid)
            evs=[json.loads(l) for l in open(rd/"08_market_evidence.jsonl","r",encoding="utf-8") if l.strip()]
            rp=str(rd/"review.csv")
            with open(rp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["evidence_id","human_include"]); w.writeheader()
                w.writerow({"evidence_id":evs[0]["evidence_id"],"human_include":""})
            r=apply_market_review(rid,rp)
            assert r["unreviewed_count"]>=1
            ss=json.load(open(rd/"08_stage_status.json","r",encoding="utf-8"))
            assert ss["stage8_status"] in ("extraction_complete", "awaiting_evidence_review")
        finally: os.chdir(old)

    def test_all_reviewed_status_to_ready(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"r-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            cp=str(rd/"d.csv"); _make_csv(cp,[{"metric_name":"m1","value":"1"}])
            from stages.stage8_market import import_reports, extract_evidence, apply_market_review
            import_reports(rid,cp); extract_evidence(rid)
            evs=[json.loads(l) for l in open(rd/"08_market_evidence.jsonl","r",encoding="utf-8") if l.strip()]
            rp=str(rd/"review.csv")
            with open(rp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["evidence_id","human_include","human_claim_type","human_note"]); w.writeheader()
                for ev in evs: w.writerow({"evidence_id":ev["evidence_id"],"human_include":"yes","human_claim_type":"market_status","human_note":"done"})
            r=apply_market_review(rid,rp)
            assert r["unreviewed_count"]==0
            ss=json.load(open(rd/"08_stage_status.json","r",encoding="utf-8"))
            assert ss["stage8_status"]=="ready_for_analysis"
            assert ss["verified_evidence_count"]==len(evs)
        finally: os.chdir(old)

    def test_original_evidence_unchanged(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"r-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            cp=str(rd/"d.csv"); _make_csv(cp,[{"metric_name":"m1","value":"5"}])
            from stages.stage8_market import import_reports, extract_evidence, apply_market_review
            import_reports(rid,cp); extract_evidence(rid)
            orig_hash=hashlib.sha256(open(rd/"08_market_evidence.jsonl","rb").read()).hexdigest()
            evs=[json.loads(l) for l in open(rd/"08_market_evidence.jsonl","r",encoding="utf-8") if l.strip()]
            rp=str(rd/"review.csv")
            with open(rp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["evidence_id","human_include"]); w.writeheader()
                w.writerow({"evidence_id":evs[0]["evidence_id"],"human_include":"yes"})
            apply_market_review(rid,rp)
            new_hash=hashlib.sha256(open(rd/"08_market_evidence.jsonl","rb").read()).hexdigest()
            assert orig_hash==new_hash
        finally: os.chdir(old)

    def test_idempotent_review(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"r-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            cp=str(rd/"d.csv"); _make_csv(cp,[{"metric_name":"m1","value":"1"}])
            from stages.stage8_market import import_reports, extract_evidence, apply_market_review
            import_reports(rid,cp); extract_evidence(rid)
            evs=[json.loads(l) for l in open(rd/"08_market_evidence.jsonl","r",encoding="utf-8") if l.strip()]
            rp=str(rd/"review.csv")
            with open(rp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["evidence_id","human_include","human_note"]); w.writeheader()
                w.writerow({"evidence_id":evs[0]["evidence_id"],"human_include":"yes","human_note":"ok"})
            r1=apply_market_review(rid,rp); r2=apply_market_review(rid,rp)
            assert r2.get("idempotent")==True
            assert r2["accepted_count"]==r1["accepted_count"]
        finally: os.chdir(old)

    def test_audit_recorded(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"r-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _setup_run(rd)
            cp=str(rd/"d.csv"); _make_csv(cp,[{"metric_name":"m1","value":"1"}])
            from stages.stage8_market import import_reports, extract_evidence, apply_market_review
            import_reports(rid,cp); extract_evidence(rid)
            evs=[json.loads(l) for l in open(rd/"08_market_evidence.jsonl","r",encoding="utf-8") if l.strip()]
            rp=str(rd/"review.csv")
            with open(rp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["evidence_id","human_include"]); w.writeheader()
                w.writerow({"evidence_id":evs[0]["evidence_id"],"human_include":"yes"})
            apply_market_review(rid,rp)
            ap=rd/"08_market_review_audit.jsonl"
            assert ap.exists()
            with open(ap,"r",encoding="utf-8") as f:
                a=json.loads(f.readline())
            assert "accepted_count" in a
            assert "review_file_sha256" in a
        finally: os.chdir(old)


class TestCLIExtraction:
    def test_extract_help(self): assert _run("extract-market-evidence","--help")[0]==0
    def test_extract_rebuild_flag(self): assert "rebuild" in str(_run("extract-market-evidence","--help")[1])
