"""Stage 8 market scope tests."""
import csv, json, os, uuid
from pathlib import Path
from lib.stage8_market import propose_market_scope, MarketScope

class TestScopeProposal:
    def test_generates_scope(self):
        brief={"category":"短视频社交","core_features":["发布视频","直播"],"target_users":["Z世代"]}
        scope=propose_market_scope(brief,[],{})
        assert scope.primary_market!=""
        assert scope.geography=="CN"
        assert len(scope.inclusion_criteria)>=1
        assert len(scope.exclusion_criteria)>=1
        assert scope.tam_definition!=""

    def test_different_industries(self):
        s1=propose_market_scope({"category":"短视频社交"},[],{})
        s2=propose_market_scope({"category":"在线音乐流媒体"},[],{})
        assert s1.primary_market!=s2.primary_market

    def test_adjacent_markets(self):
        scope=propose_market_scope({"category":"短视频社交","core_features":["视频"]},[],{})
        assert len(scope.adjacent_markets)>=1

class TestScopeReview:
    def test_define_market_creates_files(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"formal_complete":True,"final":True,"core_competitor_count":3,"not_for_final_report":False},open(rd/"07_stage_status.json","w"))
            json.dump({"category":"短视频社交"},open(rd/"01_product_brief.json","w"))
            json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
            from stages.stage8_market import define_market_scope
            r=define_market_scope(rid)
            assert (rd/"08_market_scope_proposal.json").exists()
            assert (rd/"08_market_scope_review.xlsx").exists()
        finally: os.chdir(old)

    def test_confirm_scope(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            # Create scope first
            json.dump({"stage7_complete":True,"formal_complete":True,"final":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            json.dump({"category":"短视频社交"},open(rd/"01_product_brief.json","w"))
            json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
            from stages.stage8_market import define_market_scope, confirm_market_scope
            define_market_scope(rid)
            # Create CSV confirm file
            cp=str(rd/"confirm.csv")
            with open(cp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["scope_field","human_value","human_confirm"])
                w.writeheader(); w.writerow({"scope_field":"primary_market","human_value":"短视频社交市场","human_confirm":"yes"})
            r=confirm_market_scope(rid,cp)
            assert (rd/"08_market_scope.json").exists()
            assert r.get("market_scope_confirmed")
        finally: os.chdir(old)

    def test_confirm_updates_stage_status(self,tmp_path):
        """confirm_market_scope must update 08_stage_status.json."""
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"formal_complete":True,"final":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            json.dump({"category":"短视频社交"},open(rd/"01_product_brief.json","w"))
            json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
            from stages.stage8_market import define_market_scope, confirm_market_scope
            define_market_scope(rid)
            cp=str(rd/"confirm.csv")
            with open(cp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["scope_field","proposed_value","human_value","human_confirm","human_note"])
                w.writeheader()
                w.writerow({"scope_field":"primary_market","proposed_value":"短视频社交市场","human_value":"","human_confirm":"yes","human_note":""})
            r=confirm_market_scope(rid,cp)
            assert r.get("market_scope_confirmed")
            assert (rd/"08_market_scope.json").exists()
            s=json.load(open(rd/"08_market_scope.json","r",encoding="utf-8"))
            assert s.get("confirmed")==True
            ss=json.load(open(rd/"08_stage_status.json","r",encoding="utf-8"))
            assert ss.get("market_scope_confirmed")==True
            assert ss.get("stage8_status")=="awaiting_sources"
            assert ss.get("stage8_complete")==False
        finally: os.chdir(old)

    def test_yes_accepts_proposed_when_human_value_empty(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            from stages.stage8_market import define_market_scope, confirm_market_scope
            # Need 01_product_brief too
            json.dump({"category":"短视频社交"},open(rd/"01_product_brief.json","w"))
            json.dump({"core_competitors":[{"c":"c1"},{"c":"c2"},{"c":"c3"}]},open(rd/"07_core_competitors.json","w"))
            define_market_scope(rid)
            cp=str(rd/"c.csv")
            with open(cp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["scope_field","proposed_value","human_value","human_confirm"])
                w.writeheader()
                w.writerow({"scope_field":"primary_market","proposed_value":"测试市场","human_value":"","human_confirm":"yes"})
            r=confirm_market_scope(rid,cp)
            assert r.get("market_scope_confirmed")
            s=json.load(open(rd/"08_market_scope.json","r",encoding="utf-8"))
            assert s.get("primary_market")=="测试市场"  # used proposed_value
        finally: os.chdir(old)

    def test_revise_without_human_value_fails(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            json.dump({"category":"短视频社交"},open(rd/"01_product_brief.json","w"))
            json.dump({"core_competitors":[{"c":"c1"},{"c":"c2"},{"c":"c3"}]},open(rd/"07_core_competitors.json","w"))
            from stages.stage8_market import define_market_scope, confirm_market_scope
            define_market_scope(rid)
            cp=str(rd/"c.csv")
            with open(cp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["scope_field","human_confirm","human_value"])
                w.writeheader()
                w.writerow({"scope_field":"primary_market","human_confirm":"revise","human_value":""})
            r=confirm_market_scope(rid,cp)
            assert r.get("error")
            assert "revise" in str(r.get("error","")).lower()
        finally: os.chdir(old)

    def test_system_fields_not_in_confirmed(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            json.dump({"category":"短视频社交"},open(rd/"01_product_brief.json","w"))
            json.dump({"core_competitors":[{"c":"c1"},{"c":"c2"},{"c":"c3"}]},open(rd/"07_core_competitors.json","w"))
            from stages.stage8_market import define_market_scope, confirm_market_scope
            define_market_scope(rid)
            cp=str(rd/"c.csv")
            with open(cp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["scope_field","proposed_value","human_confirm","human_value"])
                w.writeheader()
                w.writerow({"scope_field":"primary_market","proposed_value":"测试","human_confirm":"yes","human_value":""})
                w.writerow({"scope_field":"confirmed","proposed_value":"","human_confirm":"","human_value":""})
            r=confirm_market_scope(rid,cp)
            assert r.get("market_scope_confirmed")
            # Audit shouldn't list "confirmed" as an accepted field
            audit_path=rd/"08_market_scope_audit.jsonl"
            assert audit_path.exists()
            with open(audit_path,"r",encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        a=json.loads(line)
                        if a.get("action")=="confirm_market_scope":
                            assert "confirmed" not in a.get("accepted_fields",[])
                            assert "confirmed_at" not in a.get("accepted_fields",[])
        finally: os.chdir(old)

    def test_idempotent_confirm(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            json.dump({"category":"短视频社交"},open(rd/"01_product_brief.json","w"))
            json.dump({"core_competitors":[{"c":"c1"},{"c":"c2"},{"c":"c3"}]},open(rd/"07_core_competitors.json","w"))
            from stages.stage8_market import define_market_scope, confirm_market_scope
            define_market_scope(rid)
            cp=str(rd/"c.csv")
            with open(cp,"w",encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["scope_field","proposed_value","human_confirm","human_value"])
                w.writeheader()
                w.writerow({"scope_field":"primary_market","proposed_value":"测试","human_confirm":"yes","human_value":""})
            r1=confirm_market_scope(rid,cp)
            r2=confirm_market_scope(rid,cp)
            assert r1.get("market_scope_confirmed")
            assert r2.get("idempotent") or r2.get("skipped")
        finally: os.chdir(old)

    def test_market_scope_not_confirmed_blocks_analysis(self,tmp_path):
        old=os.getcwd(); os.chdir(tmp_path)
        try:
            rid=f"s-{uuid.uuid4().hex[:8]}"; rd=Path("runs")/rid; rd.mkdir(parents=True)
            json.dump({"stage7_complete":True,"formal_complete":True,"final":True,"core_competitor_count":3},open(rd/"07_stage_status.json","w"))
            json.dump({"category":"短视频社交"},open(rd/"01_product_brief.json","w"))
            json.dump({"core_competitors":[{"competitor_id":"c1","app_name":"A"},{"competitor_id":"c2","app_name":"B"},{"competitor_id":"c3","app_name":"C"}]},open(rd/"07_core_competitors.json","w"))
            from stages.stage8_market import analyze_market
            r=analyze_market(rid)
            assert r.get("error")=="market_scope_not_confirmed"
        finally: os.chdir(old)
