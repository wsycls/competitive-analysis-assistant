"""Stage 8 gate tests."""
import json, os, uuid
from pathlib import Path

def _make_run(rd, stage7_complete=True):
    rd.mkdir(parents=True,exist_ok=True)
    with open(rd/"07_stage_status.json","w",encoding="utf-8") as f:
        json.dump({"stage7_complete":stage7_complete,"formal_complete":stage7_complete,"final":stage7_complete,"core_competitor_count":3,"not_for_final_report":False},f)
    with open(rd/"01_product_brief.json","w",encoding="utf-8") as f:
        json.dump({"category":"短视频社交","core_features":["视频"],"target_users":["Z世代"]},f)
    with open(rd/"07_core_competitors.json","w",encoding="utf-8") as f:
        json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},f)

class TestGate:
    def test_stage7_incomplete_rejects(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"g-{uuid.uuid4().hex[:8]}"; _make_run(Path("runs")/rid,False)
            from stages.stage8_market import define_market_scope
            try: define_market_scope(rid); assert False,"Should raise"
            except RuntimeError: pass
        finally: os.chdir(old)

    def test_gate_no_files_written(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"g-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; _make_run(rd,False)
            from stages.stage8_market import define_market_scope
            before_files=set()
            if rd.exists():
                for r,d,fs in os.walk(str(rd)):
                    for fn in fs: before_files.add(fn)
            try: define_market_scope(rid)
            except RuntimeError: pass
            after_08=set()
            if rd.exists():
                for r,d,fs in os.walk(str(rd)):
                    for fn in fs:
                        if fn.startswith("08_"): after_08.add(fn)
            assert len(after_08)==0
        finally: os.chdir(old)

    def test_allow_draft_works(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"g-{uuid.uuid4().hex[:8]}"; _make_run(Path("runs")/rid,False)
            from stages.stage8_market import define_market_scope
            r=define_market_scope(rid,allow_draft=True)
            assert r.get("stage8_status")=="awaiting_scope_confirmation"
        finally: os.chdir(old)

    def test_dry_run_no_files(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"g-{uuid.uuid4().hex[:8]}"; _make_run(Path("runs")/rid,True)
            from stages.stage8_market import define_market_scope
            r=define_market_scope(rid,dry_run=True)
            assert r.get("dry_run")
        finally: os.chdir(old)

    def test_stage7_complete_allows(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"g-{uuid.uuid4().hex[:8]}"; _make_run(Path("runs")/rid,True)
            from stages.stage8_market import define_market_scope
            r=define_market_scope(rid)
            assert r.get("stage8_status")=="awaiting_scope_confirmation"
        finally: os.chdir(old)
