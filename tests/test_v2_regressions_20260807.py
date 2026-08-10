"""Focused regressions for the final V2 workflow fixes.

No test in this module makes a real LLM or network request.
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch


def test_otome_requirement_produces_short_search_terms():
    from services.keyword_suggestion_service import _deterministic_keywords

    description = (
        "我想要做一个乙女游戏，可以和男主角谈恋爱，"
        "然后还能进行升级闯关来解锁更多内容与互动"
    )
    result = _deterministic_keywords(description)

    assert result.interpreted_product_type == "乙女恋爱游戏"
    assert len(result.search_keywords) >= 8
    assert "乙女游戏" in result.search_keywords
    assert "恋爱养成" in result.search_keywords
    assert "剧情闯关" in result.search_keywords
    assert all(len(value) <= 18 for value in result.search_keywords)
    assert all("然后" not in value and "可以和" not in value for value in result.search_keywords)


def test_invalid_llm_keywords_fall_back_without_cache(tmp_path, monkeypatch):
    import services.keyword_suggestion_service as service

    monkeypatch.chdir(tmp_path)
    description = "我想要做一个乙女游戏，可以和男主角谈恋爱，然后升级闯关"

    class BadClient:
        def complete(self, prompt: str) -> str:
            return json.dumps({
                "interpreted_product_type": "乙女游戏",
                "search_keywords": [
                    "可以和男主角谈恋爱",
                    "然后还能进行升级闯关解锁更多内容与互动",
                ],
                "exclude_keywords": [],
            }, ensure_ascii=False)

    with patch("lib.llm_client.create_llm_client_from_env", return_value=BadClient()):
        result = service.generate_keyword_suggestions(description, force_refresh=True)

    assert result.suggestion_source == "deterministic"
    assert len(result.search_keywords) >= 8
    assert not service._cache_path(result.description_fingerprint).exists()


def test_stale_two_clause_cache_is_rejected(tmp_path, monkeypatch):
    import services.keyword_suggestion_service as service

    monkeypatch.chdir(tmp_path)
    fingerprint = service._make_fingerprint("乙女游戏需求", "cn")
    path = service._cache_path(fingerprint)
    path.write_text(json.dumps({
        "suggestion_source": "cache",
        "search_keywords": ["可以和男主角谈恋爱", "然后进行升级闯关解锁内容"],
    }, ensure_ascii=False), encoding="utf-8")

    assert service._load_cache(fingerprint) is None
    assert not path.exists()


def test_llm_detection_only_checks_version():
    import lib.llm_detector as detector

    detector.clear_detection_cache()

    class Result:
        returncode = 0
        stdout = b"1.2.3\n"
        stderr = b""

    with patch("lib.llm_detector.subprocess.run", return_value=Result()) as run_mock:
        capability = detector.detect_claude_cli()

    assert capability.available is True
    assert run_mock.call_count == 1
    assert run_mock.call_args.args[0] == ["claude", "--version"]


def test_v2_state_round_trips_run_configuration():
    from services.workflow_orchestrator_v2 import WorkflowStateV2

    original = WorkflowStateV2(
        run_id="run-test",
        max_candidates=77,
        limit_per_keyword=13,
        exclude_keywords=["排除词"],
        review_mode="exception_only",
    )
    restored = WorkflowStateV2.from_dict(original.to_dict())

    assert restored.max_candidates == 77
    assert restored.limit_per_keyword == 13
    assert restored.exclude_keywords == ["排除词"]
    assert restored.review_mode == "exception_only"


def test_step7_rejects_missing_deep_analysis_before_export(tmp_path):
    from stages_v2.step7_summary_export import run

    class Ctx:
        rid = "run-test"
        def log(self, message: str) -> None:
            pass

    selected = [
        {"app_id": "1", "app_name": "A"},
        {"app_id": "2", "app_name": "B"},
        {"app_id": "3", "app_name": "C"},
    ]

    try:
        run(Ctx(), selected_core=selected, analyses=[], cross_comparison={})
    except ValueError as exc:
        assert "one deep analysis" in str(exc)
    else:
        raise AssertionError("Step 7 must reject missing Step 6 analyses")


def test_root_html_is_never_browser_cached():
    from fastapi.testclient import TestClient
    from api.app import app

    with TestClient(app) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert "no-store" in response.headers.get("cache-control", "")
    assert 'meta name="ccstudy-server-instance"' in response.text


def test_core_selection_draft_survives_polling_rerender():
    html = Path("templates/web_ui.html").read_text(encoding="utf-8")

    assert "coreDraft: {}" in html
    assert "S.coreDraft[pid] = draft" in html
    assert "onCoreDraftChange(this, 'selected')" in html
    assert "onCoreDraftChange(this, 'downloads')" in html
    assert "onCoreDraftChange(this, 'note')" in html
    assert 'onchange="onCoreCheckChange()"' not in html


def test_classification_page_has_visible_core_selection_entry():
    html = Path("templates/web_ui.html").read_text(encoding="utf-8")

    assert 'id="btn-enter-core-selection"' in html
    assert 'id="btn-enter-core-selection-bottom"' in html
    assert 'onclick="enterCoreSelection()"' in html
    assert "function enterCoreSelection()" in html
    assert "function setCoreSelectionReady(ready)" in html
    assert 'id="nav-coresel-ready"' in html
    assert ".core-checkbox { width:18px; height:18px;" in html


def test_new_server_instance_clears_only_stale_run_session():
    html = Path("templates/web_ui.html").read_text(encoding="utf-8")

    assert "PREVIOUS_SERVER_INSTANCE_ID !== SERVER_INSTANCE_ID" in html
    assert "sessionStorage.removeItem('ccstudy2_run_id')" in html
    assert "sessionStorage.setItem('ccstudy2_server_instance'" in html


def test_status_exposes_real_step6_llm_stats(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from services.workflow_orchestrator_v2 import WorkflowStateV2
    from api.app import app

    monkeypatch.chdir(tmp_path)
    run_id = "run-status-stats"
    run_dir = Path("runs") / run_id
    run_dir.mkdir(parents=True)
    state = WorkflowStateV2(run_id=run_id, created_at="2026-08-07T10:00:00")
    (run_dir / "workflow_state_v2.json").write_text(
        json.dumps(state.to_dict()), encoding="utf-8"
    )
    (run_dir / "06_core_competitor_analysis.json").write_text(json.dumps({
        "analyses": [{"app_id": "1"}, {"app_id": "2"}, {"app_id": "3"}],
        "stats": {
            "competitors_analyzed": 3,
            "total_llm_calls": 4,
            "cache_hits": 1,
            "estimated_cost_usd": 0.08,
        },
    }), encoding="utf-8")

    with TestClient(app) as client:
        response = client.get(f"/api/v2/agent-runs/{run_id}")

    assert response.status_code == 200
    data = response.json()
    assert data["deep_analysis_count"] == 3
    assert data["llm_call_count"] == 4
    assert data["cache_hits"] == 1
    assert data["estimated_cost_usd"] == 0.08


def test_step6_accepts_core_features_alias_without_extra_llm_call():
    from stages_v2.step6_deep_analysis import (
        _COMPETITOR_FIELD_ALIASES,
        _try_llm_analysis,
    )

    class Ctx:
        def log(self, message: str) -> None:
            pass

    class Client:
        calls = 0

        def complete(self, prompt: str) -> str:
            self.calls += 1
            return json.dumps({"one_liner": "定位", "features": ["好友对战"]}, ensure_ascii=False)

    client = Client()
    cache = type("Cache", (), {
        "get": lambda self, key: None,
        "put": lambda self, key, value: None,
        "save": lambda self: None,
    })()
    usage = {}

    with patch("lib.llm_client.create_llm_client_from_env", return_value=client), \
         patch("lib.llm_cache.get_cache", return_value=cache):
        result = _try_llm_analysis(
            "prompt", "alias-test", Ctx(), label="欢乐麻将",
            required_keys=("one_liner", "core_features"),
            field_aliases=_COMPETITOR_FIELD_ALIASES,
            local_defaults={"core_features": []},
            usage=usage,
        )

    assert result is not None
    assert result["core_features"] == ["好友对战"]
    assert client.calls == 1
    assert usage == {"attempted": 1, "successful": 1}


def test_step6_locally_fills_only_omitted_core_features_and_counts_call():
    from stages_v2.step6_deep_analysis import (
        _COMPETITOR_FIELD_ALIASES,
        _try_llm_analysis,
    )

    messages = []

    class Ctx:
        def log(self, message: str) -> None:
            messages.append(message)

    class Client:
        calls = 0

        def complete(self, prompt: str) -> str:
            self.calls += 1
            return json.dumps({"one_liner": "定位"}, ensure_ascii=False)

    client = Client()
    cache = type("Cache", (), {
        "get": lambda self, key: None,
        "put": lambda self, key, value: None,
        "save": lambda self: None,
    })()
    usage = {}

    with patch("lib.llm_client.create_llm_client_from_env", return_value=client), \
         patch("lib.llm_cache.get_cache", return_value=cache):
        result = _try_llm_analysis(
            "prompt", "missing-core-features", Ctx(), label="欢乐麻将",
            required_keys=("one_liner", "core_features"),
            field_aliases=_COMPETITOR_FIELD_ALIASES,
            local_defaults={"core_features": []},
            usage=usage,
        )

    assert result is not None
    assert result["core_features"] == []
    assert client.calls == 1
    assert usage == {"attempted": 1, "successful": 1}
    assert any("without another LLM call" in message for message in messages)


def test_step6_still_rejects_missing_non_repairable_required_field():
    from stages_v2.step6_deep_analysis import _try_llm_analysis

    class Ctx:
        def log(self, message: str) -> None:
            pass

    class Client:
        def complete(self, prompt: str) -> str:
            return json.dumps({"core_features": ["好友对战"]}, ensure_ascii=False)

    cache = type("Cache", (), {
        "get": lambda self, key: None,
        "put": lambda self, key, value: None,
        "save": lambda self: None,
    })()
    usage = {}

    with patch("lib.llm_client.create_llm_client_from_env", return_value=Client()), \
         patch("lib.llm_cache.get_cache", return_value=cache):
        result = _try_llm_analysis(
            "prompt", "missing-critical", Ctx(),
            required_keys=("one_liner", "core_features"),
            local_defaults={"core_features": []},
            usage=usage,
        )

    assert result is None
    assert usage == {"attempted": 1, "failed": 1}
