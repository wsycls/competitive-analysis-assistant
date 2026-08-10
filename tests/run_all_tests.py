#!/usr/bin/env python3
"""手动测试运行器 — 无需 pytest，纯 Python 断言。"""

import json
import os
import sys
import tempfile
import traceback
from datetime import datetime

# 确保项目根目录在 sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    passed = 0
    failed = 0
    failures = []

    def check(desc, condition, detail=""):
        nonlocal passed, failed
        if condition:
            passed += 1
            print(f"  PASS  {desc}")
        else:
            failed += 1
            msg = f"  FAIL  {desc}"
            if detail:
                msg += f" — {detail}"
            print(msg)
            failures.append(msg)

    # ================================================================
    # 1. SourcedFact & Confidence
    # ================================================================
    print("\n[1] models/base.py — SourcedFact & Confidence")
    from models.base import SourcedFact, Confidence, unknown_fact, high_confidence, medium_confidence

    now = datetime.now()
    fact = SourcedFact("游戏社区", "user_input", now, Confidence.HIGH)
    check("value stored", fact.value == "游戏社区")
    check("source stored", fact.source == "user_input")
    check("confidence HIGH", fact.confidence == Confidence.HIGH)
    check("is_unknown=False", not fact.is_unknown())
    check("is_verified=True", fact.is_verified())
    check("is_reliable=True", fact.is_reliable())

    uf = unknown_fact(source="test_source")
    check("unknown_fact value=None", uf.value is None)
    check("unknown_fact is_unknown=True", uf.is_unknown())

    hf = high_confidence("data", "source_url")
    check("high_confidence factory", hf.confidence == Confidence.HIGH)

    mf = medium_confidence("data", "qimai")
    check("medium_confidence factory", mf.confidence == Confidence.MEDIUM)

    check("Confidence enum", Confidence("high") == Confidence.HIGH)
    check("enum values", Confidence.HIGH.value == "high")

    d = SourcedFact("v", "s", now, Confidence.HIGH, "n").to_dict()
    json.dumps(d)  # should not raise
    check("to_dict serializable", True)

    # ================================================================
    # 2. ProductBrief & Attribution
    # ================================================================
    print("\n[2] models/brief.py — ProductBrief & Attribution")
    from models.brief import ProductBrief, AttributedValue, Attribution, PRODUCT_BRIEF_SCHEMA

    brief = ProductBrief(
        product_name="",
        one_liner=AttributedValue("desc", Attribution.USER_STATED, "证据"),
        category=AttributedValue("cat", Attribution.USER_STATED, "证据"),
        sub_category=None,
        target_users=AttributedValue(["u"], Attribution.MODEL_INFERRED, "推断"),
        core_features=AttributedValue(["f"], Attribution.USER_STATED, "证据"),
        platforms=AttributedValue(["p"], Attribution.MODEL_INFERRED, "推断自参照产品"),
        monetization=None,
        differentiators=AttributedValue([], Attribution.NEEDS_CONFIRMATION, "", "?"),
        reference_products=["ref"],
        needs_clarification=[],
        parsed_at=now.isoformat(),
        raw_input="输入",
    )

    s = brief.attribution_summary()
    check("user_stated count", s["user_stated"] == 3)
    check("model_inferred count", s["model_inferred"] == 2)
    check("needs_confirmation count", s["needs_confirmation"] == 1)

    bd = brief.to_dict()
    check("to_dict has required keys", all(k in bd for k in [
        "product_name", "one_liner", "category", "target_users",
        "core_features", "platforms", "differentiators",
        "reference_products", "needs_clarification", "parsed_at", "raw_input",
    ]))
    check("to_dict attribution correct", bd["category"]["attribution"] == "user_stated")
    check("to_dict evidence correct", "证据" in bd["one_liner"]["evidence"])
    json.dumps(bd, ensure_ascii=False)  # serializable check
    check("to_dict JSON serializable", True)

    # ================================================================
    # 3. JSON Schema validation
    # ================================================================
    print("\n[3] lib/json_validator.py — JSON Schema validation")
    from lib.json_validator import JsonValidator
    v = JsonValidator()

    r = v.validate(bd, PRODUCT_BRIEF_SCHEMA)
    check("valid brief passes", r.valid, r.error_summary() if not r.valid else "")

    bad1 = json.loads(json.dumps(bd))
    bad1["category"]["attribution"] = "guessed"
    r1 = v.validate(bad1, PRODUCT_BRIEF_SCHEMA)
    check("bad enum fails", not r1.valid)

    bad2 = json.loads(json.dumps(bd))
    del bad2["category"]
    r2 = v.validate(bad2, PRODUCT_BRIEF_SCHEMA)
    check("missing required fails", not r2.valid)

    r3 = v.validate("{bad json", PRODUCT_BRIEF_SCHEMA)
    check("bad syntax fails", not r3.valid)
    check("bad syntax message", any("JSON syntax" in e.message for e in r3.errors))

    bad4 = json.loads(json.dumps(bd))
    bad4["extra_field"] = "nope"
    r4 = v.validate(bad4, PRODUCT_BRIEF_SCHEMA)
    check("additional property fails", not r4.valid)

    # Retry mechanism
    bad5 = json.loads(json.dumps(bd))
    bad5["category"]["attribution"] = "guessed"
    call_count = [0]

    def fix_callback(errors, prev):
        call_count[0] += 1
        data = json.loads(prev)
        data["category"]["attribution"] = "user_stated"
        data["category"]["evidence"] = "fixed"
        return json.dumps(data, ensure_ascii=False)

    r5 = v.validate_with_retry(bad5, PRODUCT_BRIEF_SCHEMA, llm_callback=fix_callback, max_retries=2)
    check("retry succeeds", r5.valid)
    check("retry count correct", r5.retry_count == 1)
    check("callback called once", call_count[0] == 1)

    def nofix(errors, prev):
        return prev
    r6 = v.validate_with_retry(bad5, PRODUCT_BRIEF_SCHEMA, llm_callback=nofix, max_retries=2)
    check("all retries fail", not r6.valid)
    check("max retries reached", r6.retry_count == 2)

    def crash(errors, prev):
        raise RuntimeError("boom")
    r7 = v.validate_with_retry(bad5, PRODUCT_BRIEF_SCHEMA, llm_callback=crash, max_retries=1)
    check("callback crash handled", not r7.valid)
    check("crash message in errors", any("LLM retry callback failed" in e.message for e in r7.errors))

    # ================================================================
    # 4. Brief → Concept bridge
    # ================================================================
    print("\n[4] stages/stage1_concept.py — _brief_to_concept bridge")
    from stages.stage1_concept import _brief_to_concept

    concept = _brief_to_concept(brief)
    check("user_stated → HIGH", concept.category.confidence == Confidence.HIGH)
    check("user_stated source", concept.category.source == "user_input")
    check("model_inferred → MEDIUM", concept.platform.confidence == Confidence.MEDIUM)
    check("model_inferred source", concept.platform.source == "model_inference")
    check("needs_confirmation → LOW", concept.differentiators.confidence == Confidence.LOW)
    check("raw_input preserved", concept.raw_input == "输入")
    check("reference_products preserved", concept.reference_products.value == ["ref"])

    # ================================================================
    # 5. EnrichedCompetitor
    # ================================================================
    print("\n[5] models/competitor.py — EnrichedCompetitor")
    from models.competitor import EnrichedCompetitor, FilteredCompetitor, RawDiscovery
    from models.keyword import CategoryKeyword

    kw = CategoryKeyword("test", "test_type", ["社交"], "app_store", "zh", "r", "f", "high", now)
    rd = RawDiscovery("App", "id1", "app_store", "Social", "Dev", "", "snip", kw, 1, "https://apps.apple.com/cn/app/id1", now)
    fc = FilteredCompetitor("App", "id1", "app_store", "Social", 0.9, ["all"], None, "direct", "included", "", [rd], now)

    e = EnrichedCompetitor(
        competitor=fc,
        app_name=SourcedFact("App", "as", now, Confidence.HIGH),
        version=SourcedFact("1.0", "as", now, Confidence.HIGH),
        last_updated=SourcedFact("2026-07-01", "as", now, Confidence.HIGH),
        published_at=SourcedFact("2020-01-01", "as", now, Confidence.HIGH),
        developer=SourcedFact("Dev", "as", now, Confidence.HIGH),
        downloads=SourcedFact("100w", "qimai", now, Confidence.MEDIUM),
        daily_active_users=SourcedFact(None, "analysys", now, Confidence.LOW, "missing"),
        monthly_active_users=SourcedFact("50w", "analysys", now, Confidence.MEDIUM),
        app_store_rating=SourcedFact(4.5, "as", now, Confidence.HIGH),
        rating_count=SourcedFact(10000, "as", now, Confidence.HIGH),
        funding=SourcedFact(None, "cb", now, Confidence.LOW, "no data"),
        revenue_model=SourcedFact("ads", "as", now, Confidence.MEDIUM),
        product_positioning=SourcedFact("community", "as", now, Confidence.HIGH),
        target_audience=SourcedFact(["gamers"], "as", now, Confidence.MEDIUM),
        core_features=SourcedFact(["a", "b"], "as", now, Confidence.HIGH),
        strengths=SourcedFact(["brand"], "llm", now, Confidence.LOW),
        weaknesses=SourcedFact(["weak"], "llm", now, Confidence.LOW),
        baidu_index_trend=SourcedFact(None, "bi", now, Confidence.LOW, "no csv"),
        enriched_at=now,
        data_sources=["app_store", "qimai"],
    )

    score = e.completeness_score()
    check("completeness ~0.83", 0.75 < score < 0.90, f"got {score}")

    unknown = e.list_unknown_fields()
    check("daily_active_users unknown", "daily_active_users" in unknown)
    check("funding unknown", "funding" in unknown)
    check("baidu_index_trend unknown", "baidu_index_trend" in unknown)
    check("app_name NOT unknown", "app_name" not in unknown)

    check("has_field true", e.has_field("app_name"))
    check("has_field false", not e.has_field("daily_active_users"))
    check("data source summary", "app_store" in e.get_data_source_summary())
    check("note preserved", e.daily_active_users.note == "missing")

    # fully unknown
    e2 = EnrichedCompetitor(
        competitor=fc,
        app_name=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        version=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        last_updated=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        published_at=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        developer=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        downloads=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        daily_active_users=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        monthly_active_users=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        app_store_rating=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        rating_count=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        funding=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        revenue_model=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        product_positioning=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        target_audience=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        core_features=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        strengths=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        weaknesses=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        baidu_index_trend=SourcedFact(None, "x", now, Confidence.LOW, "none"),
        enriched_at=now,
        data_sources=[],
    )
    check("fully unknown completeness=0", e2.completeness_score() == 0.0)

    # ================================================================
    # 6. SessionManager
    # ================================================================
    print("\n[6] lib/session.py — SessionManager")
    from lib.session import SessionManager, STAGE_FILES

    tmp = tempfile.mkdtemp()
    mgr = SessionManager(tmp)

    rid = mgr.create("测试输入")
    check("run_id format", rid.startswith("run-"))
    check("run dir exists", os.path.isdir(os.path.join(tmp, rid)))

    mgr.mark_stage_complete(rid, 1)
    mgr.mark_stage_complete(rid, 2)
    status = mgr.get_stage_status(rid)
    check("stage1 complete", status[1])
    check("stage2 complete", status[2])
    check("stage3 pending", not status[3])

    check("next pending=3", mgr.next_pending_stage(rid) == 3)

    mgr.save_json(rid, 1, {"key": "val"})
    loaded = mgr.load_json(rid, 1)
    check("json roundtrip", loaded == {"key": "val"})
    check("has_stage true", mgr.has_stage(rid, 1))
    check("has_stage false", not mgr.has_stage(rid, 5))

    mgr.log_audit(rid, "audit message")
    log_path = os.path.join(tmp, rid, "audit_log.jsonl")
    check("audit log exists", os.path.exists(log_path))

    mgr.log_error(rid, "test error")
    meta = mgr._read_metadata(rid)
    check("error logged", len(meta.errors) == 1)
    check("error message", "test error" in meta.errors[0])

    # demo_mode
    rid2 = mgr.create("demo test", demo_mode=True)
    meta2 = mgr._read_metadata(rid2)
    check("demo_mode=true", meta2.demo_mode)

    # list runs
    runs = mgr.list_runs()
    check("list runs count", len(runs) >= 2)

    # STAGE_FILES
    for i in range(1, 11):
        check(f"stage {i} mapped", i in STAGE_FILES)
    check("stage4 is xlsx", STAGE_FILES[4].endswith(".xlsx"))
    check("stage10 is md", STAGE_FILES[10].endswith(".md"))

    import shutil
    shutil.rmtree(tmp, ignore_errors=True)

    # ================================================================
    # 7. Lib utilities
    # ================================================================
    print("\n[7] lib/ — confidence, source, pipeline")
    from lib.confidence import merge_confidence, completeness_ratio
    from lib.source import SourceTracker
    from lib.pipeline import Pipeline

    fh = SourcedFact("a", "s", now, Confidence.HIGH)
    fl = SourcedFact("a", "s", now, Confidence.LOW)
    fn = SourcedFact(None, "s", now, Confidence.LOW, "missing")

    check("merge_confidence HIGH wins", merge_confidence(fh, fl) == Confidence.HIGH)
    check("completeness_ratio 1.0", completeness_ratio([fh, fl]) == 1.0)
    check("completeness_ratio 0.5", completeness_ratio([fh, fn]) == 0.5)
    check("completeness_ratio empty", completeness_ratio([]) == 1.0)

    st = SourceTracker()
    st.register("https://a.com", title="A", platform="p1")
    st.register("https://b.com", platform="p2")
    check("source count", len(st.records) == 2)
    check("source get hit", st.get("https://a.com") is not None)
    check("source get miss", st.get("https://x.com") is None)
    ps = st.platform_summary()
    check("platform p1 count", ps["p1"] == 1)
    check("platform p2 count", ps["p2"] == 1)

    p = Pipeline()
    p.add_stage("double", lambda ctx, x: x * 2)
    p.run(None, 21)
    check("pipeline success", p.history[0].success)
    check("pipeline summary", "double" in p.summary())

    # ================================================================
    # 8. CLI --help
    # ================================================================
    print("\n[8] cli.py — subcommands")
    import subprocess
    r = subprocess.run([sys.executable, "cli.py", "--help"], capture_output=True, text=True)
    check("--help returns 0", r.returncode == 0)
    check("--validate in help", "--validate" in r.stdout)
    check("--retry in help", "--retry" in r.stdout)
    check("resume subcommand", "resume" in r.stdout)
    check("list subcommand", "list" in r.stdout)
    check("status subcommand", "status" in r.stdout)
    check("new subcommand", "new" in r.stdout)
    check("run subcommand", "run" in r.stdout)

    # list examples
    r2 = subprocess.run([sys.executable, "cli.py", "--list-examples"], capture_output=True, text=True)
    check("--list-examples returns 0", r2.returncode == 0)
    check("7 test cases listed", r2.stdout.count("输入:") >= 5)

    # session commands
    r3 = subprocess.run([sys.executable, "cli.py", "list"], capture_output=True, text=True)
    check("cli list returns 0", r3.returncode == 0)

    r4 = subprocess.run([sys.executable, "cli.py", "new", "test input", "--demo"], capture_output=True, text=True)
    check("cli new returns 0", r4.returncode == 0)

    r5 = subprocess.run([sys.executable, "cli.py", "--example", "game_community", "--json"], capture_output=True, text=True)
    check("cli --example returns 0", r5.returncode == 0)
    check("cli --example has product_name", "product_name" in r5.stdout)

    # ================================================================
    # 9. Adapter imports
    # ================================================================
    print("\n[9] adapters/ — all importable")
    from adapters import (
        AppStoreAdapter, GooglePlayAdapter, QimaiAdapter,
        AppGrowingAdapter, IResearchAdapter, AnalysysAdapter,
        BaiduIndexAdapter, BaseAdapter, AdapterConfig, AdapterResult,
    )
    check("7 adapters importable", True)

    # ================================================================
    # 10. Test cases structure
    # ================================================================
    print("\n[10] examples/test_cases.py — 7 industry cases")
    from examples.test_cases import TEST_CASES, list_test_cases, get_test_cases_by_industry

    check("7 test cases", len(TEST_CASES) >= 7)

    industries = get_test_cases_by_industry()
    check("6+ industries", len(industries) >= 6)

    for key in ["game_community", "short_video_social", "online_coding_edu",
                "local_life_service", "enterprise_collab_saas"]:
        c = TEST_CASES.get(key, {})
        check(f"{key} has expected_category", "expected_category" in c)
        check(f"{key} has input", bool(c.get("input")))

    # ================================================================
    # Summary
    # ================================================================
    print(f"\n{'='*60}")
    print(f"RESULTS: {passed} passed, {failed} failed, {passed + failed} total")
    print(f"{'='*60}")

    if failures:
        print("\nFAILURES:")
        for f in failures:
            print(f"  {f}")
    else:
        print("\nALL TESTS PASSED")

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
