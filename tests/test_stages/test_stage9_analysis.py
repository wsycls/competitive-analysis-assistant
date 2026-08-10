"""Stage 9 core competitor analysis tests."""
import json, os, uuid, subprocess, sys
from pathlib import Path
from lib.stage9_analysis import analyze_competitor

PROJECT=Path(__file__).parent.parent.parent
CLI=str(PROJECT/"cli.py")
def _run(*a,cwd=None):
    r=subprocess.run([sys.executable,CLI]+list(a),capture_output=True,timeout=30,cwd=str(cwd or PROJECT))
    return r.returncode,r.stdout.decode("utf-8",errors="replace"),r.stderr.decode("utf-8",errors="replace")

def _make_ctx(rid):
    from dataclasses import dataclass
    @dataclass
    class Ctx: rid: str = ""
    c = Ctx(rid=rid)
    c.logs = []
    def log(m): pass
    def error(m): pass
    c.log = log; c.error = error
    return c

class TestGate:
    def test_no_core_competitors_fails(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"g-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[]},open(rd/"07_core_competitors.json","w"))
            from stages.stage9_deep import run
            r=run(_make_ctx(rid),run_id=rid)
            assert r.get("error")
        finally: os.chdir(old)

    def test_less_than_3_fails(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"g-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"c":"c1"},{"c":"c2"}]},open(rd/"07_core_competitors.json","w"))
            from stages.stage9_deep import run
            r=run(_make_ctx(rid),run_id=rid)
            assert r.get("error")
        finally: os.chdir(old)


class TestAnalysis:
    def test_analyzes_competitor(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"a-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"canonical_facts":[{"competitor_id":"c1","metric_name":"rating","canonical_value":4.5,"selected_observation_id":"o1"}]},open(rd/"05_canonical_facts.json","w"))
            json.dump({"classifications":[]},open(rd/"06_competitor_classifications.json","w"))
            from stages.stage9_deep import run
            r=run(_make_ctx(rid),run_id=rid)
            assert r["analyses"]==3
            assert (rd/"09_core_competitor_analysis.json").exists()
            assert (rd/"09_core_traceability.json").exists()
            assert (rd/"09_core_claims.jsonl").exists()
            assert (rd/"09_core_data_gap_report.json").exists()
            assert (rd/"09_stage_status.json").exists()
        finally: os.chdir(old)

    def test_missing_fields_are_unknown(self):
        s5={"canonical_facts":[]}; s6={"classifications":[]}
        a=analyze_competitor({"competitor_id":"c1","app_name":"T"},s5,s6,[])
        for f in ["gender_distribution","age_distribution","region_distribution"]:
            assert a.fields[f].status=="unknown"
            assert a.fields[f].data_gap==True
        assert a.fields["rating"].status=="unknown"

    def test_no_demographics_without_source(self):
        s5={"canonical_facts":[]}; s6={"classifications":[]}
        a=analyze_competitor({"competitor_id":"c1","app_name":"T"},s5,s6,[])
        for f in ["gender_distribution","age_distribution","region_distribution"]:
            assert a.fields[f].status in ("unknown","hypothesis")
            assert a.fields[f].confidence==0.0

    def test_verified_fields_have_observation_ids(self):
        s5={"canonical_facts":[{"competitor_id":"c1","metric_name":"rating","canonical_value":4.5,"selected_observation_id":"obs-1"}]}
        s6={"classifications":[]}
        a=analyze_competitor({"competitor_id":"c1","app_name":"T"},s5,s6,[])
        assert a.fields["rating"].status=="verified"
        assert "obs-1" in a.fields["rating"].observation_ids

    def test_test_run_not_formal(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"accept-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"canonical_facts":[]},open(rd/"05_canonical_facts.json","w"))
            json.dump({"classifications":[]},open(rd/"06_competitor_classifications.json","w"))
            from stages.stage9_deep import run
            run(_make_ctx(rid),run_id=rid)
            ss=json.load(open(rd/"09_stage_status.json","r",encoding="utf-8"))
            assert ss["formal_complete"]==False
            assert ss["final"]==False
            assert ss["not_for_final_report"]==True
            assert ss["is_test_run"]==True
        finally: os.chdir(old)

    def test_pending_artifacts_is_array(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"a-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"canonical_facts":[]},open(rd/"05_canonical_facts.json","w"))
            json.dump({"classifications":[]},open(rd/"06_competitor_classifications.json","w"))
            from stages.stage9_deep import run
            run(_make_ctx(rid),run_id=rid)
            ss=json.load(open(rd/"09_stage_status.json","r",encoding="utf-8"))
            assert isinstance(ss["pending_artifacts"],list)
            assert ss["pending_artifacts"]==[]
        finally: os.chdir(old)

    def test_repeat_idempotent(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"a-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"canonical_facts":[]},open(rd/"05_canonical_facts.json","w"))
            json.dump({"classifications":[]},open(rd/"06_competitor_classifications.json","w"))
            from stages.stage9_deep import run
            run(_make_ctx(rid),run_id=rid)
            claims1=sum(1 for _ in open(rd/"09_core_claims.jsonl","r",encoding="utf-8"))
            run(_make_ctx(rid),run_id=rid)
            claims2=sum(1 for _ in open(rd/"09_core_claims.jsonl","r",encoding="utf-8"))
            assert claims1==claims2
        finally: os.chdir(old)

    def test_help(self): assert _run("analyze-core","--help")[0]==0


class TestStatus:
    def test_stage9_status_not_show_stage8(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"canonical_facts":[]},open(rd/"05_canonical_facts.json","w"))
            json.dump({"classifications":[]},open(rd/"06_competitor_classifications.json","w"))
            from stages.stage9_deep import run
            run(_make_ctx(rid),run_id=rid)
            rc,out,err=_run("stage9-status","--run-id",rid,cwd=tmp_path)
            assert "stage9_status" in (out+err)
            assert "stage8_status" not in (out+err)
        finally: os.chdir(old)

    def test_success_sets_complete(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"canonical_facts":[]},open(rd/"05_canonical_facts.json","w"))
            json.dump({"classifications":[]},open(rd/"06_competitor_classifications.json","w"))
            from stages.stage9_deep import run
            run(_make_ctx(rid),run_id=rid)
            ss=json.load(open(rd/"09_stage_status.json","r",encoding="utf-8"))
            assert ss["stage9_complete"]==True
            assert ss["technical_complete"]==True
        finally: os.chdir(old)

    def test_missing_artifact_incomplete(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"canonical_facts":[]},open(rd/"05_canonical_facts.json","w"))
            json.dump({"classifications":[]},open(rd/"06_competitor_classifications.json","w"))
            from stages.stage9_deep import run
            run(_make_ctx(rid),run_id=rid)
            # Remove one artifact
            (rd/"09_core_traceability.json").unlink()
            rc,out,err=_run("stage9-status","--run-id",rid,cwd=tmp_path)
            assert "artifact_integrity: False" in (out+err)
        finally: os.chdir(old)

    def test_test_run_not_formal_s9(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"accept-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"canonical_facts":[]},open(rd/"05_canonical_facts.json","w"))
            json.dump({"classifications":[]},open(rd/"06_competitor_classifications.json","w"))
            from stages.stage9_deep import run
            run(_make_ctx(rid),run_id=rid)
            rc,out,err=_run("stage9-status","--run-id",rid,cwd=tmp_path)
            assert "formal_complete: False" in (out+err)
            assert "not_for_final_report: True" in (out+err)
        finally: os.chdir(old)

    def test_banner_not_in_competitor_id_column(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"competitor_id":"comp-d2","app_name":"B"},{"competitor_id":"comp-d3","app_name":"C"},{"competitor_id":"comp-d4","app_name":"D"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"canonical_facts":[]},open(rd/"05_canonical_facts.json","w"))
            json.dump({"classifications":[]},open(rd/"06_competitor_classifications.json","w"))
            from stages.stage9_deep import run
            r=run(_make_ctx(rid),run_id=rid)
            import openpyxl
            wb=openpyxl.load_workbook(rd/"09_core_comparison_table.xlsx")
            ws=wb["Core Competitors"]
            for row in range(3,ws.max_row+1):
                v=str(ws.cell(row=row,column=1).value or "")
                assert "TEST" not in v.upper(), f"Banner in competitor_id row {row}: {v}"
                assert "FIXTURE" not in v.upper(), f"Banner in competitor_id row {row}: {v}"
            wb.close()
        finally: os.chdir(old)

    def test_core_competitors_has_3_data_rows(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"competitor_id":"comp-d2","app_name":"B"},{"competitor_id":"comp-d3","app_name":"C"},{"competitor_id":"comp-d4","app_name":"D"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"canonical_facts":[]},open(rd/"05_canonical_facts.json","w"))
            json.dump({"classifications":[]},open(rd/"06_competitor_classifications.json","w"))
            from stages.stage9_deep import run
            run(_make_ctx(rid),run_id=rid)
            import openpyxl; wb=openpyxl.load_workbook(rd/"09_core_comparison_table.xlsx")
            ws=wb["Core Competitors"]; data_rows=0
            for r in range(3,ws.max_row+1):
                if ws.cell(row=r,column=1).value: data_rows+=1
            assert data_rows==3, f"Expected 3 data rows, got {data_rows}"
            wb.close()
        finally: os.chdir(old)

    def test_data_gaps_counts_match(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"competitor_id":"comp-d2","app_name":"B"},{"competitor_id":"comp-d3","app_name":"C"},{"competitor_id":"comp-d4","app_name":"D"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"canonical_facts":[]},open(rd/"05_canonical_facts.json","w"))
            json.dump({"classifications":[]},open(rd/"06_competitor_classifications.json","w"))
            from stages.stage9_deep import run
            run(_make_ctx(rid),run_id=rid)
            g=json.load(open(rd/"09_core_data_gap_report.json","r",encoding="utf-8"))
            import openpyxl; wb=openpyxl.load_workbook(rd/"09_core_comparison_table.xlsx")
            ws=wb["Data Gaps"]; xlsx_gaps=0
            for r in range(3,ws.max_row+1):
                v=ws.cell(row=r,column=1).value
                if v and str(v).strip() and "TEST" not in str(v).upper(): xlsx_gaps+=1
            assert xlsx_gaps==g["gap_instance_count"], f"XLSX gaps {xlsx_gaps} != JSON {g['gap_instance_count']}"
            wb.close()
        finally: os.chdir(old)

    def test_banner_visible_on_all_sheets(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"competitor_id":"comp-d2","app_name":"B"},{"competitor_id":"comp-d3","app_name":"C"},{"competitor_id":"comp-d4","app_name":"D"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"canonical_facts":[]},open(rd/"05_canonical_facts.json","w"))
            json.dump({"classifications":[]},open(rd/"06_competitor_classifications.json","w"))
            from stages.stage9_deep import run
            run(_make_ctx(rid),run_id=rid)
            import openpyxl; wb=openpyxl.load_workbook(rd/"09_core_comparison_table.xlsx")
            for sn in wb.sheetnames:
                if sn=="Instructions": continue
                ws=wb[sn]; r1=str(ws.cell(row=1,column=1).value or "")
                assert "TEST" in r1.upper() or "FIXTURE" in r1.upper(), f"Sheet {sn}: no banner on row 1"
            wb.close()
        finally: os.chdir(old)

    def test_gap_fields_in_status_json(self,tmp_path):
        """unique_gap_field_count and gap_instance_count must be in 09_stage_status.json."""
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"competitor_id":"comp-d2","app_name":"B"},{"competitor_id":"comp-d3","app_name":"C"},{"competitor_id":"comp-d4","app_name":"D"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"canonical_facts":[]},open(rd/"05_canonical_facts.json","w"))
            json.dump({"classifications":[]},open(rd/"06_competitor_classifications.json","w"))
            from stages.stage9_deep import run
            run(_make_ctx(rid),run_id=rid)
            ss=json.load(open(rd/"09_stage_status.json","r",encoding="utf-8"))
            assert "unique_gap_field_count" in ss, "Missing unique_gap_field_count in status JSON"
            assert "gap_instance_count" in ss, "Missing gap_instance_count in status JSON"
            assert ss["unique_gap_field_count"] >= 1
            assert ss["gap_instance_count"] >= ss["unique_gap_field_count"]
            assert ss["data_gap_count"] == ss["unique_gap_field_count"]
        finally: os.chdir(old)

    def test_stage9_status_cli_shows_gap_fields(self,tmp_path):
        """stage9-status CLI must output unique_gap_field_count and gap_instance_count."""
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"competitor_id":"comp-d2","app_name":"B"},{"competitor_id":"comp-d3","app_name":"C"},{"competitor_id":"comp-d4","app_name":"D"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"canonical_facts":[]},open(rd/"05_canonical_facts.json","w"))
            json.dump({"classifications":[]},open(rd/"06_competitor_classifications.json","w"))
            from stages.stage9_deep import run
            run(_make_ctx(rid),run_id=rid)
            rc,out,err=_run("stage9-status","--run-id",rid,cwd=tmp_path)
            assert "unique_gap_field_count" in (out+err), f"CLI output missing unique_gap_field_count: {out[:200]}"
            assert "gap_instance_count" in (out+err), f"CLI output missing gap_instance_count: {out[:200]}"
        finally: os.chdir(old)

    def test_pending_artifacts_array_s9(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
            json.dump({"canonical_facts":[]},open(rd/"05_canonical_facts.json","w"))
            json.dump({"classifications":[]},open(rd/"06_competitor_classifications.json","w"))
            from stages.stage9_deep import run
            run(_make_ctx(rid),run_id=rid)
            ss=json.load(open(rd/"09_stage_status.json","r",encoding="utf-8"))
            assert isinstance(ss["pending_artifacts"],list)
            assert ss["pending_artifacts"]==[]
        finally: os.chdir(old)
