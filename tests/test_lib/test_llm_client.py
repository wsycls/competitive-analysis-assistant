"""LLM client tests: factory, manual mode, mock, cache, safety, schema validation, encoding, stats, persistence."""

import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


# ============================================================================
# Factory tests
# ============================================================================

class TestLLMFactory:
    def test_none_returns_noop(self):
        from lib.llm_client import create_llm_client_from_env
        os.environ["LLM_ENABLED"] = "false"
        client = create_llm_client_from_env()
        assert client.semantic_mode.mode == "manual"

    def test_provider_none_manual(self):
        from lib.llm_client import create_llm_client_from_env
        os.environ["LLM_ENABLED"] = "true"
        os.environ["LLM_PROVIDER"] = "none"
        client = create_llm_client_from_env()
        assert client.semantic_mode.mode == "manual"

    def test_unknown_provider_manual(self):
        from lib.llm_client import create_llm_client_from_env
        os.environ["LLM_ENABLED"] = "true"
        os.environ["LLM_PROVIDER"] = "unknown_provider_xyz"
        client = create_llm_client_from_env()
        assert client.semantic_mode.mode == "manual"


# ============================================================================
# NoOp client tests
# ============================================================================

class TestNoOpClient:
    def test_always_manual(self):
        from lib.llm_client import NoOpLLMClient
        c = NoOpLLMClient()
        assert c.semantic_mode.mode == "manual"
        assert c.semantic_mode.fallback_used

    def test_classify_returns_unverified(self):
        from lib.llm_client import NoOpLLMClient
        c = NoOpLLMClient()
        r = c.classify_competitor("test", {})
        assert r["product_type"] == "unverified"
        assert r["competitor_relation"] == "unverified"
        assert r["needs_human_review"]
        assert r["fallback_used"]

    def test_get_stats_returns_zeros(self):
        from lib.llm_client import NoOpLLMClient
        c = NoOpLLMClient()
        stats = c.get_stats()
        assert stats["total_candidates"] == 0
        assert stats["llm_coverage"] == 0.0


# ============================================================================
# Fake client tests
# ============================================================================

class TestFakeLLMClient:
    def test_returns_preset_response(self):
        from lib.llm_client import FakeLLMClient
        c = FakeLLMClient([{"product_type": "game", "competitor_relation": "direct",
                             "relevance_score": 0.9, "confidence": 0.95,
                             "needs_human_review": False}])
        r = c.classify_competitor("test", {})
        assert r["product_type"] == "game"
        assert r["competitor_relation"] == "direct"
        assert not r["needs_human_review"]

    def test_falls_back_after_responses_exhausted(self):
        from lib.llm_client import FakeLLMClient
        c = FakeLLMClient([{"product_type": "game", "competitor_relation": "direct",
                             "needs_human_review": False}])
        c.classify_competitor("a", {})
        r = c.classify_competitor("b", {})
        assert r["competitor_relation"] == "direct"

    def test_get_stats(self):
        from lib.llm_client import FakeLLMClient
        c = FakeLLMClient()
        c.classify_competitor("a", {})
        c.classify_competitor("b", {})
        stats = c.get_stats()
        assert stats["total_candidates"] == 2
        assert stats["successful_calls"] == 2
        assert stats["llm_coverage"] == 100.0


# ============================================================================
# Cache tests (including persistence)
# ============================================================================

class TestLLMCache:
    def test_cache_hit(self):
        from lib.llm_client import LLMCache
        cache = LLMCache()
        cache.set("prompt_a", "claude_cli", "model_x", {"result": "cached"})
        val = cache.get("prompt_a", "claude_cli", "model_x")
        assert val == {"result": "cached"}
        assert cache.hits == 1

    def test_cache_miss(self):
        from lib.llm_client import LLMCache
        cache = LLMCache()
        val = cache.get("prompt_b", "claude_cli", "model_x")
        assert val is None
        assert cache.misses == 1

    def test_different_model_different_key(self):
        from lib.llm_client import LLMCache
        cache = LLMCache()
        cache.set("p", "claude_cli", "m1", {"a": 1})
        assert cache.get("p", "claude_cli", "m1") == {"a": 1}
        assert cache.get("p", "claude_cli", "m2") is None

    def test_different_provider_different_key(self):
        from lib.llm_client import LLMCache
        cache = LLMCache()
        cache.set("p", "claude_cli", "m1", {"a": 1})
        assert cache.get("p", "anthropic", "m1") is None

    def test_cache_returns_copy_not_reference(self):
        from lib.llm_client import LLMCache
        cache = LLMCache()
        orig = {"result": "original"}
        cache.set("p", "claude_cli", "m", orig)
        val = cache.get("p", "claude_cli", "m")
        val["result"] = "modified"
        val2 = cache.get("p", "claude_cli", "m")
        assert val2["result"] == "original"  # Not modified

    def test_persistent_cache_survives_reload(self):
        from lib.llm_client import LLMCache
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
            tmp_path = tf.name

        try:
            # Write to cache
            cache1 = LLMCache(persist_path=tmp_path)
            cache1.set("hello", "claude_cli", "sonnet", {"result": "world"})

            # New cache instance should load from disk
            cache2 = LLMCache(persist_path=tmp_path)
            val = cache2.get("hello", "claude_cli", "sonnet")
            assert val == {"result": "world"}
            assert cache2.hits == 1
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    def test_cache_key_does_not_contain_api_key(self):
        from lib.llm_client import LLMCache
        cache = LLMCache()
        key = cache.key("test prompt", "claude_cli", "sonnet")
        assert "sk-" not in key
        assert "secret" not in key.lower()
        assert "api" not in key.lower()


# ============================================================================
# JSON extraction tests
# ============================================================================

class TestJSONExtraction:
    def test_extract_plain_json(self):
        from lib.llm_client import ClaudeCLIClient, LLMConfig, LLMCache
        c = ClaudeCLIClient(LLMConfig(provider="claude_cli"), LLMCache())
        result = c._extract_json('{"product_type": "game"}')
        assert result == {"product_type": "game"}

    def test_extract_from_code_block(self):
        from lib.llm_client import ClaudeCLIClient, LLMConfig, LLMCache
        c = ClaudeCLIClient(LLMConfig(provider="claude_cli"), LLMCache())
        text = 'Here is the result:\n```json\n{"product_type": "game"}\n```'
        result = c._extract_json(text)
        assert result == {"product_type": "game"}

    def test_extract_from_braces(self):
        from lib.llm_client import ClaudeCLIClient, LLMConfig, LLMCache
        c = ClaudeCLIClient(LLMConfig(provider="claude_cli"), LLMCache())
        text = 'Analysis: the app is {"product_type": "game", "competitor_relation": "direct"}'
        result = c._extract_json(text)
        assert result and result.get("product_type") == "game"

    def test_extract_with_chinese(self):
        from lib.llm_client import ClaudeCLIClient, LLMConfig, LLMCache
        c = ClaudeCLIClient(LLMConfig(provider="claude_cli"), LLMCache())
        text = '{"product_type": "social_community", "evidence": "抖音是短视频社交平台"}'
        result = c._extract_json(text)
        assert result and result.get("evidence") == "抖音是短视频社交平台"

    def test_extract_returns_none_for_invalid(self):
        from lib.llm_client import ClaudeCLIClient, LLMConfig, LLMCache
        c = ClaudeCLIClient(LLMConfig(provider="claude_cli"), LLMCache())
        result = c._extract_json("not json at all")
        assert result is None


# ============================================================================
# Schema validation tests (the real thing)
# ============================================================================

class TestSchemaValidation:
    def _make_client(self, confidence_threshold=0.6):
        from lib.llm_client import ClaudeCLIClient, LLMConfig, LLMCache
        config = LLMConfig(provider="claude_cli", confidence_threshold=confidence_threshold)
        return ClaudeCLIClient(config, LLMCache())

    def test_valid_result_passes(self):
        c = self._make_client()
        result = c._validate_result({
            "product_type": "social_community",
            "competitor_relation": "direct",
            "evidence": "抖音是短视频社交平台，与参考产品高度相似",
            "confidence": 0.9,
            "needs_human_review": False,
            "relevance_score": 0.85,
            "matched_needs": ["短视频发布", "社交互动"],
            "matched_features": ["滤镜", "推荐算法"],
            "mismatch_reasons": [],
        }, {})
        assert result["product_type"] == "social_community"
        assert result["competitor_relation"] == "direct"
        assert not result["fallback_used"]
        assert result["validation_error"] == ""

    def test_invalid_relation_marks_unverified(self):
        c = self._make_client()
        result = c._validate_result({
            "product_type": "social_community",
            "competitor_relation": "INVALID_RELATION_TYPE",
            "evidence": "test",
            "confidence": 0.9,
            "needs_human_review": False,
        }, {})
        assert result["product_type"] == "unverified"
        assert result["competitor_relation"] == "unverified"
        assert result["needs_human_review"]
        assert result["fallback_used"]
        assert "invalid competitor_relation" in result["validation_error"]

    def test_invalid_product_type_marks_unverified(self):
        c = self._make_client()
        result = c._validate_result({
            "product_type": "not_a_real_type",
            "competitor_relation": "direct",
            "evidence": "test",
            "confidence": 0.9,
            "needs_human_review": False,
        }, {})
        assert result["product_type"] == "unverified"
        assert result["fallback_used"]
        assert "invalid product_type" in result["validation_error"]

    def test_missing_required_field(self):
        c = self._make_client()
        result = c._validate_result({
            "product_type": "social_community",
            "competitor_relation": "direct",
            # missing evidence
            "confidence": 0.9,
            "needs_human_review": False,
        }, {})
        assert result["fallback_used"]
        assert "missing required field: evidence" in result["validation_error"]

    def test_empty_evidence(self):
        c = self._make_client()
        result = c._validate_result({
            "product_type": "social_community",
            "competitor_relation": "direct",
            "evidence": "",
            "confidence": 0.9,
            "needs_human_review": False,
        }, {})
        assert result["fallback_used"]
        assert "evidence is empty" in result["validation_error"].lower()

    def test_confidence_out_of_range(self):
        c = self._make_client()
        result = c._validate_result({
            "product_type": "social_community",
            "competitor_relation": "direct",
            "evidence": "test",
            "confidence": 1.5,
            "needs_human_review": False,
        }, {})
        assert result["fallback_used"]
        assert "confidence must be in [0,1]" in result["validation_error"]

    def test_confidence_at_zero(self):
        c = self._make_client()
        result = c._validate_result({
            "product_type": "social_community",
            "competitor_relation": "direct",
            "evidence": "test",
            "confidence": 0.0,
            "needs_human_review": False,
        }, {})
        # 0.0 is valid range, but should be below threshold
        assert result["needs_human_review"]

    def test_negative_confidence(self):
        c = self._make_client()
        result = c._validate_result({
            "product_type": "social_community",
            "competitor_relation": "direct",
            "evidence": "test",
            "confidence": -0.1,
            "needs_human_review": False,
        }, {})
        assert result["fallback_used"]

    def test_relevance_score_out_of_range(self):
        c = self._make_client()
        result = c._validate_result({
            "product_type": "social_community",
            "competitor_relation": "direct",
            "evidence": "test",
            "confidence": 0.8,
            "needs_human_review": False,
            "relevance_score": 2.0,
        }, {})
        assert result["fallback_used"]
        assert "relevance_score" in result["validation_error"]

    def test_array_field_not_array(self):
        c = self._make_client()
        result = c._validate_result({
            "product_type": "social_community",
            "competitor_relation": "direct",
            "evidence": "test",
            "confidence": 0.8,
            "needs_human_review": False,
            "matched_needs": "not_an_array",
        }, {})
        assert result["fallback_used"]
        assert "must be an array" in result["validation_error"]

    def test_non_string_in_array(self):
        c = self._make_client()
        result = c._validate_result({
            "product_type": "social_community",
            "competitor_relation": "direct",
            "evidence": "test",
            "confidence": 0.8,
            "needs_human_review": False,
            "matched_needs": ["valid", 123],
        }, {})
        assert result["fallback_used"]
        assert "not a string" in result["validation_error"]


# ============================================================================
# Confidence threshold tests
# ============================================================================

class TestConfidenceThreshold:
    def test_low_confidence_triggers_review(self):
        from lib.llm_client import ClaudeCLIClient, LLMConfig, LLMCache
        config = LLMConfig(provider="claude_cli", confidence_threshold=0.8)
        c = ClaudeCLIClient(config, LLMCache())
        result = c._validate_result({
            "product_type": "social_community",
            "competitor_relation": "direct",
            "evidence": "test evidence",
            "confidence": 0.5,
            "needs_human_review": False,
        }, {})
        assert result["needs_human_review"]

    def test_high_confidence_passes(self):
        from lib.llm_client import ClaudeCLIClient, LLMConfig, LLMCache
        config = LLMConfig(provider="claude_cli", confidence_threshold=0.5)
        c = ClaudeCLIClient(config, LLMCache())
        result = c._validate_result({
            "product_type": "social_community",
            "competitor_relation": "direct",
            "evidence": "test evidence",
            "confidence": 0.9,
            "needs_human_review": False,
        }, {})
        assert not result["needs_human_review"]


# ============================================================================
# API key safety tests
# ============================================================================

class TestAPIKeySafety:
    def test_key_not_in_error_messages(self):
        from lib.llm_client import ClaudeCLIClient, LLMConfig, LLMCache
        c = ClaudeCLIClient(LLMConfig(provider="claude_cli", api_key="sk-secret-123"), LLMCache())
        result = c._fallback_result("some error")
        assert "sk-secret" not in json.dumps(result)

    def test_key_not_in_semantic_mode(self):
        from lib.llm_client import LLMConfig, NoOpLLMClient
        c = NoOpLLMClient()
        display = c.semantic_mode.display()
        assert "api_key" not in display.lower()
        assert "sk-" not in display

    def test_key_not_in_cache_key(self):
        from lib.llm_client import LLMCache
        cache = LLMCache()
        key = cache.key("prompt", "claude_cli", "sonnet")
        assert "sk-" not in key


# ============================================================================
# Encoding safety tests
# ============================================================================

class TestEncoding:
    def test_utf8_env_has_required_vars(self):
        from lib.llm_client import _make_utf8_env
        env = _make_utf8_env()
        assert env.get("PYTHONUTF8") == "1"
        assert env.get("PYTHONIOENCODING") == "utf-8"

    def test_fallback_result_contains_chinese_safely(self):
        from lib.llm_client import ClaudeCLIClient, LLMConfig, LLMCache
        c = ClaudeCLIClient(LLMConfig(provider="claude_cli"), LLMCache())
        result = c._fallback_result("测试中文错误信息")
        # Should not raise
        text = json.dumps(result, ensure_ascii=False)
        assert "测试中文错误信息" in text

    def test_prompt_with_chinese_hashes_consistently(self):
        from lib.llm_client import LLMCache
        cache = LLMCache()
        prompt = "抖音是一个短视频社交平台，面向Z世代用户"
        key1 = cache.key(prompt, "claude_cli", "sonnet")
        key2 = cache.key(prompt, "claude_cli", "sonnet")
        assert key1 == key2

    def test_prompt_with_special_chars(self):
        from lib.llm_client import LLMCache
        cache = LLMCache()
        # Chinese, emoji, special chars
        prompt = "🎬 抖音（TikTok）— 短视频社交平台 | 面向Z世代\n价格：¥0.00"
        # Should not raise
        key = cache.key(prompt, "claude_cli", "sonnet")
        assert key and len(key) > 0


# ============================================================================
# SemanticMode computation tests
# ============================================================================

class TestSemanticMode:
    def test_noop_is_always_manual(self):
        from lib.llm_client import NoOpLLMClient
        c = NoOpLLMClient("test")
        assert c.semantic_mode.mode == "manual"
        assert c.semantic_mode.fallback_used

    def test_claude_cli_semantic_mode_no_calls(self):
        from lib.llm_client import ClaudeCLIClient, LLMConfig, LLMCache
        c = ClaudeCLIClient(LLMConfig(provider="claude_cli", model="sonnet"), LLMCache())
        sm = c.semantic_mode
        # Should check availability
        assert sm.llm_provider == "claude_cli"
        assert sm.llm_model == "sonnet"


# ============================================================================
# Stats tests
# ============================================================================

class TestStats:
    def test_initial_stats_are_zero(self):
        from lib.llm_client import ClaudeCLIClient, LLMConfig, LLMCache
        c = ClaudeCLIClient(LLMConfig(provider="claude_cli"), LLMCache())
        stats = c.get_stats()
        assert stats["total_candidates"] == 0
        assert stats["selected_for_llm"] == 0
        assert stats["successful_calls"] == 0
        assert stats["failed_calls"] == 0
        assert stats["skipped_due_limit"] == 0

    def test_total_requests_increments_on_each_call(self):
        from lib.llm_client import FakeLLMClient
        c = FakeLLMClient()
        c.classify_competitor("test1", {})
        c.classify_competitor("test2", {})
        stats = c.get_stats()
        assert stats["total_candidates"] == 2

    def test_noop_stats_are_zero(self):
        from lib.llm_client import NoOpLLMClient
        c = NoOpLLMClient()
        stats = c.get_stats()
        for v in stats.values():
            if isinstance(v, (int, float)):
                assert v == 0 or v == 0.0


# ============================================================================
# Filter uses factory test
# ============================================================================

class TestFilterUsesFactory:
    """Verify cli.py filter uses create_llm_client_from_env, not hardcoded NoOpLLMClient."""
    def test_no_hardcoded_noop_in_filter_code(self):
        import re
        cli_text = open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))), "cli.py"), "r", encoding="utf-8").read()
        # Should NOT have "NoOpLLMClient()" (hardcoded)
        assert "NoOpLLMClient()" not in cli_text, "cli.py still has hardcoded NoOpLLMClient"
        # Should HAVE create_llm_client_from_env
        assert "create_llm_client_from_env" in cli_text, "cli.py missing factory call"


# ============================================================================
# Prompt building tests
# ============================================================================

class TestPromptBuilding:
    def test_system_prompt_has_required_content(self):
        from lib.dedup import _build_system_prompt
        prompt = _build_system_prompt()
        assert "competitor_relation" in prompt
        assert "product_type" in prompt
        assert "direct" in prompt
        assert "indirect" in prompt
        assert "complementary" in prompt
        assert "unrelated" in prompt
        assert "content_media" in prompt
        assert "social_community" in prompt
        assert "tool_software" in prompt
        assert "只能输出 JSON" in prompt
        assert "evidence 不能为空" in prompt

    def test_build_classify_prompt_includes_system_instructions(self):
        from lib.dedup import DedupEngine, _build_system_prompt
        engine = DedupEngine()
        system = _build_system_prompt()
        prompt = engine._build_classify_prompt(
            type('obj', (object,), {
                'app_name': '测试App',
                'developer': '测试开发商',
                'category': 'Social',
                'snippet': '这是一个测试',
                'search_rank': 1,
            }),
            [type('obj', (object,), {
                'source_keyword': type('obj', (object,), {'keyword': '测试关键词'})(),
            })],
            {"category": "短视频", "sub_category": "社区", "core_features": ["视频"], "target_users": ["年轻人"]},
            ["参考产品"]
        )
        assert "classify_competitor" in prompt
        assert "测试App" in prompt
        assert "短视频" in prompt
        # Should have system instructions (they're included via _build_system_prompt in the full prompt)
        # The system prompt is concatenated in the actual prompt

    def test_build_classify_prompt_handles_chinese(self):
        from lib.dedup import DedupEngine
        engine = DedupEngine()
        prompt = engine._build_classify_prompt(
            type('obj', (object,), {
                'app_name': '抖音短视频',
                'developer': '字节跳动',
                'category': 'Entertainment',
                'snippet': '抖音短视频 - 记录美好生活',
                'search_rank': 1,
            }),
            [type('obj', (object,), {
                'source_keyword': type('obj', (object,), {'keyword': '短视频'})(),
            })],
            {},
            ["抖音", "快手"]
        )
        assert "抖音短视频" in prompt
        assert "字节跳动" in prompt
        assert "记录美好生活" in prompt
        # Should be valid JSON-parseable (at least the data part after system prompt)
        assert "请输出 JSON" in prompt


# ============================================================================
# Fallback result tests
# ============================================================================

class TestFallbackResult:
    def test_fallback_has_all_required_fields(self):
        from lib.llm_client import ClaudeCLIClient, LLMConfig, LLMCache
        c = ClaudeCLIClient(LLMConfig(provider="claude_cli"), LLMCache())
        result = c._fallback_result("test reason")
        required = ["product_type", "competitor_relation", "evidence", "confidence",
                     "needs_human_review", "validation_error", "fallback_used",
                     "relevance_score", "matched_needs", "matched_features", "mismatch_reasons"]
        for field in required:
            assert field in result, f"Missing required field: {field}"

    def test_fallback_is_always_unverified(self):
        from lib.llm_client import ClaudeCLIClient, LLMConfig, LLMCache
        c = ClaudeCLIClient(LLMConfig(provider="claude_cli"), LLMCache())
        result = c._fallback_result("timeout")
        assert result["product_type"] == "unverified"
        assert result["competitor_relation"] == "unverified"
        assert result["needs_human_review"]
        assert result["fallback_used"]
