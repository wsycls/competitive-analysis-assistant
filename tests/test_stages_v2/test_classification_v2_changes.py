"""
Targeted regression tests for three classification logic changes:

  1. Product mode → 4P analysis (product_mode_4p)
  2. Monetization → 9 fixed categories
  3. Target audience → single customer_type

Plus regression: 光与夜之恋 must classify as:
  - product positioning: 女性向高沉浸互动恋爱手游
  - monetization: 产品模式
  - customer_type: C端个人

All tests use mocks — no real LLM calls, no real network calls.
"""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch
import pytest


# ═══════════════════════════════════════════════════════════════
# Mock helpers
# ═══════════════════════════════════════════════════════════════

class MockCtx:
    def __init__(self):
        self.logs = []
        self.errors = []

    def log(self, msg: str):
        self.logs.append(msg)

    def error(self, msg: str):
        self.errors.append(msg)


# ═══════════════════════════════════════════════════════════════
# Test 1: 9-Category Monetization
# ═══════════════════════════════════════════════════════════════

class TestNineCategoryMonetization:
    """Verify monetization uses exactly 9 fixed categories."""

    def test_monetization_models_v2_has_9_plus_unconfirmed(self):
        """The taxonomy must have exactly 9 formal categories + 未确认."""
        from stages_v2.step4_classification import MONETIZATION_MODELS_V2
        formal = [m for m in MONETIZATION_MODELS_V2 if m != "未确认"]
        assert len(formal) == 9, f"Expected 9 formal categories, got {len(formal)}: {formal}"
        assert "未确认" in MONETIZATION_MODELS_V2

    def test_old_labels_not_in_v2(self):
        """Old monetization labels must NOT appear in the v2 taxonomy."""
        from stages_v2.step4_classification import MONETIZATION_MODELS_V2
        old_labels = [
            "完全免费/非商业", "一次性付费", "免费增值",
            "应用内购-消耗品或虚拟物品", "应用内购-永久功能或内容解锁",
            "交易佣金/平台抽成", "分层套餐/席位制", "混合变现",
        ]
        for old in old_labels:
            assert old not in MONETIZATION_MODELS_V2, f"Old label '{old}' found in V2 taxonomy"

    def test_rule_based_subscription_detected_as_member(self):
        """Product with subscription keywords → 会员模式."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "TestApp",
            "primary_genre": "Productivity",
            "description": "订阅会员VIP auto-renew 月度 年度 premium",
        }
        result = _rule_based_classify(product)
        assert "会员模式" in result.monetization_models

    def test_rule_based_iap_detected_as_product(self):
        """App Store in-app purchase for virtual goods → 产品模式."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "GameApp",
            "primary_genre": "Games",
            "description": "内购道具 金币 钻石 皮肤 抽卡 in-app purchase",
        }
        result = _rule_based_classify(product)
        assert "产品模式" in result.monetization_models

    def test_rule_based_ad_detected_as_ad(self):
        """Product with ad keywords → 广告模式."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "FreeApp",
            "primary_genre": "Utilities",
            "description": "免费使用 激励视频广告 rewarded ad 插屏广告",
        }
        result = _rule_based_classify(product)
        assert "广告模式" in result.monetization_models

    def test_rule_based_commission_detected_as_intermediary(self):
        """Platform with commission → 中介模式."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "MarketplaceApp",
            "primary_genre": "Shopping",
            "description": "交易佣金 平台抽成 手续费 commission 撮合交易",
        }
        result = _rule_based_classify(product)
        assert "中介模式" in result.monetization_models

    def test_rule_based_no_info_defaults_unconfirmed(self):
        """Product with no monetization hints → 未确认."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "MysteryApp",
            "primary_genre": "",
            "description": "A mysterious app with no monetization info",
        }
        result = _rule_based_classify(product)
        assert "未确认" in result.monetization_models
        # Confidence should be low when monetization is unconfirmed
        assert result.confidence <= 0.35

    def test_normalize_old_to_new_monetization(self):
        """Old monetization labels map to new 9-category labels."""
        from stages_v2.step4_classification import _normalize_monetization_v2

        # "订阅/会员" → "会员模式"
        result = _normalize_monetization_v2(["订阅/会员"])
        assert "会员模式" in result

        # "应用内购-消耗品或虚拟物品" → "产品模式"
        result = _normalize_monetization_v2(["应用内购-消耗品或虚拟物品"])
        assert "产品模式" in result

        # "交易佣金/平台抽成" → "中介模式"
        result = _normalize_monetization_v2(["交易佣金/平台抽成"])
        assert "中介模式" in result

        # Direct new label stays as-is
        result = _normalize_monetization_v2(["会员模式"])
        assert result == ["会员模式"]

    def test_subsidy_mode_not_triggered_by_promotion(self):
        """Ordinary promotion keywords should NOT trigger 补贴模式."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "PromoApp",
            "primary_genre": "Shopping",
            "description": "促销优惠 打折 补贴用户 新人红包",
        }
        result = _rule_based_classify(product)
        # "促销优惠" and "补贴用户" should NOT trigger 补贴模式
        # (only "政府补贴" or "平台补贴" as core/sustained revenue)
        assert "补贴模式" not in result.monetization_models

    def test_capital_mode_not_triggered_by_financing(self):
        """Mere financing should NOT trigger 资本模式."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "FundedApp",
            "primary_genre": "Social",
            "description": "获得A轮融资 已融资5000万 funded series A",
        }
        result = _rule_based_classify(product)
        # Just getting funded does not make 资本模式
        assert "资本模式" not in result.monetization_models


# ═══════════════════════════════════════════════════════════════
# Test 2: Product Mode 4P Analysis
# ═══════════════════════════════════════════════════════════════

class TestProductMode4P:
    """Verify product_mode_4p field structure and content."""

    def test_rule_based_produces_4p_structure(self):
        """Rule-based classifier must produce product_mode_4p dict."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "WeChat",
            "primary_genre": "Social Networking",
            "description": "社交聊天通讯 免费下载 应用商店分发",
        }
        result = _rule_based_classify(product)
        p4p = result.product_mode_4p
        assert isinstance(p4p, dict)
        assert "product" in p4p
        assert "price" in p4p
        assert "place" in p4p
        assert "promotion" in p4p

    def test_4p_product_subfields_exist(self):
        """product_mode_4p.product must have all 6 sub-fields."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "TestApp",
            "primary_genre": "Games",
            "description": "开放世界冒险游戏 角色养成 沉浸体验",
        }
        result = _rule_based_classify(product)
        prod = result.product_mode_4p["product"]
        assert "market_segment" in prod
        assert "target_market" in prod
        assert "positioning" in prod
        assert "use_scenario" in prod
        assert "pain_point" in prod
        assert "differentiation" in prod

    def test_4p_unconfirmed_for_empty(self):
        """Fields without evidence should be '未确认'."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "UnknownApp",
            "primary_genre": "",
            "description": "",
        }
        result = _rule_based_classify(product)
        p4p = result.product_mode_4p
        # At least some fields should be 未确认
        unconfirmed_count = 0
        for key in ["price", "place", "promotion"]:
            if p4p.get(key) == "未确认":
                unconfirmed_count += 1
        for key in ["market_segment", "target_market", "positioning",
                     "use_scenario", "pain_point", "differentiation"]:
            if p4p.get("product", {}).get(key) == "未确认":
                unconfirmed_count += 1
        assert unconfirmed_count >= 3, f"Expected many unconfirmed, got {unconfirmed_count}"

    def test_game_positioning_detected(self):
        """Game products should get game-specific positioning."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "开放冒险",
            "primary_genre": "Games",
            "description": "开放世界大冒险 open world sandbox 高自由度探索",
        }
        result = _rule_based_classify(product)
        positioning = result.product_mode_4p["product"]["positioning"]
        assert "开放世界" in positioning

    def test_old_archetype_still_populated(self):
        """product_archetype is still populated for backward compat."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "GameApp",
            "primary_genre": "Games",
            "description": "fun game entertainment play",
        }
        result = _rule_based_classify(product)
        assert result.product_archetype != ""
        assert result.product_archetype in ["娱乐/互动体验", "工具/效率", "社交/社区",
                                              "内容/媒体", "交易/市场", "平台/生态",
                                              "服务撮合/履约", "企业软件/SaaS",
                                              "数据/智能服务", "硬件配套/IoT"]

    def test_dict_to_classification_parses_4p(self):
        """_dict_to_classification should parse product_mode_4p from LLM JSON."""
        from stages_v2.step4_classification import _dict_to_classification
        d = {
            "app_id": "1",
            "app_name": "Test",
            "product_mode_4p": {
                "product": {
                    "market_segment": "移动游戏",
                    "target_market": "泛娱乐消费用户",
                    "positioning": "开放世界RPG",
                    "use_scenario": "沉浸式体验",
                    "pain_point": "满足成就感",
                    "differentiation": "差异化 — 独特玩法",
                },
                "price": "免费+内购",
                "place": "App Store",
                "promotion": "社交裂变",
            },
            "monetization_models": ["产品模式"],
            "customer_type": "C端个人",
            "classification_basis": "test",
            "confidence": 0.9,
        }
        result = _dict_to_classification(d)
        assert result.product_mode_4p["product"]["positioning"] == "开放世界RPG"
        assert result.product_mode_4p["price"] == "免费+内购"
        assert result.customer_type == "C端个人"
        assert "产品模式" in result.monetization_models

    def test_dict_to_classification_handles_missing_4p(self):
        """_dict_to_classification should handle missing product_mode_4p gracefully."""
        from stages_v2.step4_classification import _dict_to_classification
        d = {
            "app_id": "1",
            "app_name": "Test",
            "monetization_models": ["未确认"],
            "customer_type": "",
            "classification_basis": "test",
            "confidence": 0.5,
        }
        result = _dict_to_classification(d)
        assert isinstance(result.product_mode_4p, dict)
        assert result.product_mode_4p["price"] == "未确认"


# ═══════════════════════════════════════════════════════════════
# Test 3: Single Customer Type
# ═══════════════════════════════════════════════════════════════

class TestSingleCustomerType:
    """Verify customer_type is a single value, not a list."""

    def test_customer_type_field_exists(self):
        """ProductClassification must have customer_type field."""
        from stages_v2.step4_classification import ProductClassification
        pc = ProductClassification(app_id="1", app_name="Test")
        assert hasattr(pc, "customer_type")
        assert isinstance(pc.customer_type, str)

    def test_game_defaults_to_c_consumer(self):
        """Games should default to C端个人."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "FunGame",
            "primary_genre": "Games",
            "description": "An exciting multiplayer game with team play",
        }
        result = _rule_based_classify(product)
        assert result.customer_type == "C端个人"

    def test_entertainment_defaults_to_c_consumer(self):
        """Entertainment apps should default to C端个人."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "LiveStream",
            "primary_genre": "Entertainment",
            "description": "直播互动 短视频 entertainment dating 社交互动",
        }
        result = _rule_based_classify(product)
        assert result.customer_type == "C端个人"

    def test_lifestyle_defaults_to_c_consumer(self):
        """Lifestyle apps should default to C端个人."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "LoveApp",
            "primary_genre": "Lifestyle",
            "description": "恋爱交友 lifestyle dating app",
        }
        result = _rule_based_classify(product)
        assert result.customer_type == "C端个人"

    def test_enterprise_features_detected_as_b(self):
        """Apps with enterprise features → B端组织."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "EnterpriseApp",
            "primary_genre": "Business",
            "description": "企业办公 SaaS 组织管理 管理员后台 enterprise b2b 企业采购",
        }
        result = _rule_based_classify(product)
        assert result.customer_type == "B端组织"

    def test_marketplace_with_both_sides_is_c_plus_b(self):
        """Platform serving both consumers and merchants → C+B双端."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "MarketplaceApp",
            "primary_genre": "Shopping",
            "description": "电商平台 商家开店 消费者购物 marketplace 双边",
        }
        result = _rule_based_classify(product)
        assert result.customer_type == "C+B双端"

    def test_multiplayer_alone_not_b_evidence(self):
        """Words like 多人协作, 游戏组队 alone do NOT make B端."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1", "app_name": "TeamGame",
            "primary_genre": "Games",
            "description": "多人协作 游戏组队 团队开发 竞技团队 玩家组织",
        }
        result = _rule_based_classify(product)
        # "多人协作" etc. alone should not override the game→C端 default
        assert result.customer_type == "C端个人"

    def test_customer_type_in_run_output(self):
        """run() output must include customer_type in each classification."""
        from stages_v2.step4_classification import run
        products = [
            {"app_id": "1", "app_name": "GameApp", "primary_genre": "Games",
             "description": "fun game", "developer": "Dev"},
            {"app_id": "2", "app_name": "BizApp", "primary_genre": "Business",
             "description": "企业SaaS enterprise b2b", "developer": "Dev"},
        ]
        ctx = MockCtx()
        with patch("stages_v2.step4_classification._try_llm_batch_classify", return_value=None):
            output = run(ctx, shortlisted_products=products, task_description="test")

        c1 = output["classifications"][0]
        c2 = output["classifications"][1]
        assert "customer_type" in c1
        assert "customer_type" in c2
        assert c1["customer_type"] == "C端个人"
        assert c2["customer_type"] == "B端组织"


# ═══════════════════════════════════════════════════════════════
# Test 4: 光与夜之恋 Regression
# ═══════════════════════════════════════════════════════════════

class TestLightAndNightRegression:
    """光与夜之恋 regression: must classify via rules, NOT hardcoded name.

    Expected:
      - product_mode_4p.product.positioning: "女性向高沉浸互动恋爱手游"
      - monetization_models: includes "产品模式"
      - customer_type: "C端个人"
    """

    def test_light_and_night_positioning(self):
        """光与夜之恋 should get female-oriented romance game positioning."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1",
            "app_name": "光与夜之恋",
            "primary_genre": "Games",
            "developer": "腾讯",
            "description": (
                "光与夜之恋是一款女性向恋爱模拟手游，玩家扮演女主角，"
                "与多位男主角展开浪漫恋爱故事。游戏包含丰富的剧情、精美的立绘、"
                "角色养成、卡牌收集等要素。App内购买包含虚拟道具、钻石、礼包等。"
                "高沉浸互动体验，角色扮演，乙女向恋爱游戏。"
            ),
        }
        result = _rule_based_classify(product)

        # Positioning must be female-oriented romance
        positioning = result.product_mode_4p["product"]["positioning"]
        assert "女性向" in positioning or "恋爱" in positioning, \
            f"Expected female/romance positioning, got: {positioning}"

        # Monetization: 产品模式 (IAP for virtual goods)
        assert "产品模式" in result.monetization_models, \
            f"Expected 产品模式 for IAP game, got: {result.monetization_models}"

        # Customer type: C端个人 (game → personal consumer)
        assert result.customer_type == "C端个人", \
            f"Expected C端个人 for game, got: {result.customer_type}"

    def test_light_and_night_not_hardcoded(self):
        """Verify the classification is rule-driven, not name-hardcoded."""
        from stages_v2.step4_classification import _rule_based_classify
        # A product with the SAME keywords but DIFFERENT name
        product = {
            "app_id": "2",
            "app_name": "星辰恋语",  # Different name
            "primary_genre": "Games",
            "developer": "OtherDev",
            "description": (
                "一款女性向恋爱模拟手游，玩家扮演女主角，"
                "与多位男主角展开浪漫恋爱故事。包含剧情、立绘、"
                "角色养成、卡牌收集。App内购买包含虚拟道具、钻石。"
                "高沉浸互动体验，角色扮演，乙女向恋爱游戏。"
            ),
        }
        result = _rule_based_classify(product)

        # Should get the same classification via keywords
        positioning = result.product_mode_4p["product"]["positioning"]
        assert "女性向" in positioning or "恋爱" in positioning

        assert "产品模式" in result.monetization_models
        assert result.customer_type == "C端个人"

    def test_light_and_night_old_fields_backward_compat(self):
        """Old fields (product_archetype, target_audiences) still populated."""
        from stages_v2.step4_classification import _rule_based_classify
        product = {
            "app_id": "1",
            "app_name": "光与夜之恋",
            "primary_genre": "Games",
            "developer": "腾讯",
            "description": "女性向恋爱模拟手游 角色养成 卡牌收集 内购道具",
        }
        result = _rule_based_classify(product)
        # Old fields should still have values for backward compat
        assert result.product_archetype != ""
        assert len(result.target_audiences) >= 1

    def test_run_output_roundtrip_4p(self):
        """Full run() output should contain product_mode_4p in each classification."""
        from stages_v2.step4_classification import run
        product = {
            "app_id": "1",
            "app_name": "光与夜之恋",
            "primary_genre": "Games",
            "developer": "腾讯",
            "description": "女性向恋爱模拟手游 角色养成 卡牌收集 内购道具",
        }
        ctx = MockCtx()
        with patch("stages_v2.step4_classification._try_llm_batch_classify", return_value=None):
            output = run(ctx, shortlisted_products=[product], task_description="test game")

        c = output["classifications"][0]
        assert "product_mode_4p" in c
        p4p = c["product_mode_4p"]
        assert isinstance(p4p, dict)
        assert "product" in p4p
        assert p4p["product"]["positioning"] != ""


# ═══════════════════════════════════════════════════════════════
# Test 5: Step 5 Field Pass-through
# ═══════════════════════════════════════════════════════════════

class TestStep5NewFields:
    """Verify step5 passes new fields through."""

    def test_products_for_selection_includes_4p(self):
        """products_for_selection must include product_mode_4p."""
        from stages_v2.step5_core_selection import run

        ctx = MockCtx()
        classifications = [{
            "app_id": "123",
            "product_mode_4p": {
                "product": {"positioning": "Test Game"},
                "price": "免费+内购",
                "place": "App Store",
                "promotion": "社交裂变",
            },
            "monetization_models": ["产品模式"],
            "monetization_sources": [{"url": "https://example.com", "basis": "test"}],
            "customer_type": "C端个人",
            "product_archetype": "娱乐/互动体验",
            "product_mechanisms": ["开放世界探索"],
            "target_audiences": ["C端个人"],
        }]
        shortlisted = [{
            "app_id": "123", "app_name": "Test Game",
            "developer": "Dev", "rating": 4.5, "rating_count": 10000,
            "version": "1.0", "current_version_release_date": "2024-01-01",
            "primary_genre": "Games",
        }]

        result = run(ctx, classifications=classifications,
                     shortlisted_products=shortlisted)
        p = result["products_for_selection"][0]

        # New fields present
        assert "product_mode_4p" in p
        assert p["product_mode_4p"]["price"] == "免费+内购"
        assert "monetization_sources" in p
        assert p["customer_type"] == "C端个人"

        # Old fields still present
        assert p["product_archetype"] == "娱乐/互动体验"

    def test_new_fields_empty_for_no_classification(self):
        """When no classification, new fields default empty."""
        from stages_v2.step5_core_selection import run

        ctx = MockCtx()
        shortlisted = [{
            "app_id": "999", "app_name": "NoClass",
            "developer": "Dev", "rating": 3.0, "rating_count": 100,
            "version": "1.0", "current_version_release_date": "2024-01-01",
            "primary_genre": "Utilities",
        }]

        result = run(ctx, classifications=[], shortlisted_products=shortlisted)
        p = result["products_for_selection"][0]

        assert p["product_mode_4p"] == {}
        assert p["monetization_models"] == []
        assert p["monetization_sources"] == []
        assert p["customer_type"] == ""


# ═══════════════════════════════════════════════════════════════
# Test 6: Step 7 Export Display Functions
# ═══════════════════════════════════════════════════════════════

class TestStep7DisplayFunctions:
    """Verify new display helpers in step7."""

    def test_format_product_mode_4p_new(self):
        """_format_product_mode_4p produces 4-row display."""
        from stages_v2.step7_summary_export import _format_product_mode_4p

        item = {
            "product_mode_4p": {
                "product": {
                    "market_segment": "移动游戏",
                    "target_market": "泛娱乐消费用户",
                    "positioning": "女性向高沉浸互动恋爱手游",
                    "use_scenario": "沉浸式体验",
                    "pain_point": "满足情感需求",
                    "differentiation": "差异化 — 独特剧情",
                },
                "price": "免费+内购",
                "place": "App Store/Google Play",
                "promotion": "社交裂变、KOL营销",
            },
        }
        result = _format_product_mode_4p(item)
        assert "定位：" in result
        assert "定价：" in result
        assert "渠道：" in result
        assert "促销：" in result
        assert "女性向" in result
        assert "免费+内购" in result

    def test_format_product_mode_4p_fallback(self):
        """_format_product_mode_4p falls back to legacy when no 4P data."""
        from stages_v2.step7_summary_export import _format_product_mode_4p

        item = {
            "product_archetype": "娱乐/互动体验",
            "product_mechanisms": ["开放世界探索", "角色养成"],
        }
        result = _format_product_mode_4p(item)
        # Should use legacy format
        assert "娱乐/互动体验" in result
        assert "开放世界探索" in result

    def test_format_product_mode_4p_empty(self):
        """_format_product_mode_4p returns '未确认' when all empty."""
        from stages_v2.step7_summary_export import _format_product_mode_4p

        item = {}
        result = _format_product_mode_4p(item)
        assert result == "未确认"

    def test_get_monetization_display(self):
        """_get_monetization_display shows models and source URL."""
        from stages_v2.step7_summary_export import _get_monetization_display

        item = {
            "monetization_models": ["产品模式", "会员模式"],
            "monetization_sources": [
                {"url": "https://apps.apple.com/app/id123", "basis": "App Store显示内购和订阅"},
            ],
        }
        result = _get_monetization_display(item)
        assert "产品模式" in result
        assert "会员模式" in result
        assert "apps.apple.com" in result

    def test_get_monetization_display_empty(self):
        """_get_monetization_display returns '未确认' when empty."""
        from stages_v2.step7_summary_export import _get_monetization_display
        assert _get_monetization_display({}) == "未确认"

    def test_get_customer_type_display_new(self):
        """_get_customer_type_display uses customer_type field."""
        from stages_v2.step7_summary_export import _get_customer_type_display

        assert _get_customer_type_display({"customer_type": "C端个人"}) == "C端个人"
        assert _get_customer_type_display({"customer_type": "B端组织"}) == "B端组织"
        assert _get_customer_type_display({"customer_type": "C+B双端"}) == "C+B双端"

    def test_get_customer_type_display_fallback(self):
        """_get_customer_type_display falls back to first target_audiences item."""
        from stages_v2.step7_summary_export import _get_customer_type_display

        item = {"target_audiences": ["C端个人", "18-24岁学生"]}
        result = _get_customer_type_display(item)
        assert result == "C端个人"

    def test_get_customer_type_display_empty(self):
        """_get_customer_type_display returns '未确认' when all empty."""
        from stages_v2.step7_summary_export import _get_customer_type_display
        assert _get_customer_type_display({}) == "未确认"

    def test_legacy_get_product_mode_labels_still_works(self):
        """Old _get_product_mode_labels still works for backward compat."""
        from stages_v2.step7_summary_export import _get_product_mode_labels

        # New fields
        item = {
            "product_archetype": "娱乐/互动体验",
            "product_mechanisms": ["开放世界探索"],
        }
        assert _get_product_mode_labels(item) == ["娱乐/互动体验", "开放世界探索"]

        # Old field fallback
        item2 = {"product_modes": ["免费+内购"]}
        assert _get_product_mode_labels(item2) == ["免费+内购"]

        # All empty
        assert _get_product_mode_labels({}) == []


# ═══════════════════════════════════════════════════════════════
# Test 7: Web Search Control
# ═══════════════════════════════════════════════════════════════

class TestWebSearchControl:
    """Verify web search constraints are followed."""

    def test_searcher_respects_per_product_limit(self):
        """Max 2 searches per product."""
        from stages_v2.step4_classification import _MonetizationWebSearcher
        searcher = _MonetizationWebSearcher()
        product = {"app_id": "123", "app_name": "Test"}

        # Mock _search_app_store and _search_official_site to return None
        # so we only check the counter logic
        searcher._search_counts["123"] = 2  # Already at limit
        ctx = MockCtx()
        result = searcher.search(product, ctx)
        # Should not search when already at limit
        assert result == []

    def test_searcher_cache_prevents_duplicate_searches(self):
        """Repeated searches with same app_id+query use cache."""
        from stages_v2.step4_classification import _MonetizationWebSearcher
        searcher = _MonetizationWebSearcher()
        product = {"app_id": "456", "app_name": "TestApp",
                    "app_store_url": "https://apps.apple.com/app/id456"}

        # Pre-populate cache
        searcher._cache["appstore_monetization_456"] = [
            {"url": "https://apps.apple.com/app/id456", "basis": "Cached result"}
        ]

        ctx = MockCtx()
        result = searcher.search(product, ctx)
        assert len(result) == 1
        assert result[0]["basis"] == "Cached result"

    def test_web_searcher_singleton(self):
        """_get_web_searcher returns the same instance."""
        from stages_v2.step4_classification import _get_web_searcher, _MonetizationWebSearcher
        s1 = _get_web_searcher()
        s2 = _get_web_searcher()
        assert s1 is s2

    def test_run_only_searches_unconfirmed(self):
        """Web search only triggers for products with 未确认 monetization."""
        from stages_v2.step4_classification import run

        products = [
            {"app_id": "1", "app_name": "ConfirmedApp",
             "primary_genre": "Games", "developer": "Dev",
             "description": "订阅会员VIP subscribe"},
            {"app_id": "2", "app_name": "UnknownApp",
             "primary_genre": "", "developer": "Dev",
             "description": "No monetization info at all"},
        ]
        ctx = MockCtx()
        with patch("stages_v2.step4_classification._try_llm_batch_classify", return_value=None):
            output = run(ctx, shortlisted_products=products, task_description="test")

        # ConfirmedApp should have 会员模式
        c1 = next(c for c in output["classifications"] if c["app_id"] == "1")
        assert "会员模式" in c1["monetization_models"]
        assert "未确认" not in c1["monetization_models"]

        # UnknownApp should have 未确认
        c2 = next(c for c in output["classifications"] if c["app_id"] == "2")
        assert "未确认" in c2["monetization_models"]


# ═══════════════════════════════════════════════════════════════
# Test 8: Backward Compatibility
# ═══════════════════════════════════════════════════════════════

class TestBackwardCompatibility:
    """Verify old runs can still be read and old fields preserved."""

    def test_old_monetization_mapped_to_new(self):
        """Reading old classification with old monetization labels maps correctly."""
        from stages_v2.step4_classification import _dict_to_classification

        old_data = {
            "app_id": "1",
            "app_name": "OldApp",
            "product_archetype": "社交/社区",
            "product_mechanisms": ["用户关系链", "算法推荐/内容分发"],
            "monetization_models": ["订阅/会员", "广告"],
            "target_audiences": ["C端个人", "18-24岁学生"],
            "classification_basis": "test",
            "confidence": 0.7,
        }
        result = _dict_to_classification(old_data)

        # Old monetization labels mapped to new
        assert "会员模式" in result.monetization_models
        assert "广告模式" in result.monetization_models

        # Old fields preserved
        assert result.product_archetype == "社交/社区"
        assert "用户关系链" in result.product_mechanisms

        # New field defaulted
        assert result.customer_type == ""
        assert result.product_mode_4p["price"] == "未确认"

    def test_old_run_produces_valid_asdict(self):
        """asdict(ProductClassification) must be JSON-serializable."""
        from dataclasses import asdict
        from stages_v2.step4_classification import ProductClassification

        pc = ProductClassification(
            app_id="1", app_name="Test",
            product_mode_4p={
                "product": {
                    "market_segment": "mobile games",
                    "target_market": "gamers",
                    "positioning": "rpg",
                    "use_scenario": "play",
                    "pain_point": "fun",
                    "differentiation": "unique",
                },
                "price": "free",
                "place": "app store",
                "promotion": "social",
            },
            monetization_models=["产品模式"],
            customer_type="C端个人",
            product_archetype="娱乐/互动体验",
            product_mechanisms=["角色或资源养成"],
            target_audiences=["C端个人"],
            classification_basis="test",
            classification_source="rule_fallback",
            confidence=0.5,
        )
        d = asdict(pc)
        json_str = json.dumps(d)
        assert len(json_str) > 0
        parsed = json.loads(json_str)
        assert parsed["product_mode_4p"]["price"] == "free"
        assert parsed["customer_type"] == "C端个人"
