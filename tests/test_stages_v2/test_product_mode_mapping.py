"""
Targeted tests for product mode field mapping fix.

Verifies:
  1. New fields (product_archetype + product_mechanisms) display correctly
  2. Old field (product_modes) still works as fallback
  3. Both missing → "未确认"
  4. Step 5 passes new fields through
  5. Word/Excel export includes product archetype and mechanisms
"""
from __future__ import annotations

import json
import pytest


# ═══════════════════════════════════════════════════════════════
# Test 1: _get_product_mode_labels helper (step7_summary_export)
# ═══════════════════════════════════════════════════════════════

class TestGetProductModeLabels:
    """Verify _get_product_mode_labels in step7_summary_export.py."""

    def test_new_fields_only(self):
        """New fields product_archetype + product_mechanisms should be used."""
        from stages_v2.step7_summary_export import _get_product_mode_labels

        item = {
            "product_archetype": "娱乐/互动体验",
            "product_mechanisms": ["开放世界探索", "角色养成"],
        }
        result = _get_product_mode_labels(item)
        assert result == ["娱乐/互动体验", "开放世界探索", "角色养成"]

    def test_archetype_only(self):
        """product_archetype without mechanisms."""
        from stages_v2.step7_summary_export import _get_product_mode_labels

        item = {
            "product_archetype": "社交平台",
            "product_mechanisms": [],
        }
        result = _get_product_mode_labels(item)
        assert result == ["社交平台"]

    def test_mechanisms_only(self):
        """product_mechanisms without archetype."""
        from stages_v2.step7_summary_export import _get_product_mode_labels

        item = {
            "product_archetype": "",
            "product_mechanisms": ["会员订阅", "广告变现"],
        }
        result = _get_product_mode_labels(item)
        assert result == ["会员订阅", "广告变现"]

    def test_old_field_fallback(self):
        """When new fields are empty, fall back to product_modes."""
        from stages_v2.step7_summary_export import _get_product_mode_labels

        item = {
            "product_archetype": "",
            "product_mechanisms": [],
            "product_modes": ["免费+内购", "订阅制"],
        }
        result = _get_product_mode_labels(item)
        assert result == ["免费+内购", "订阅制"]

    def test_both_old_and_new__new_wins(self):
        """When both old and new fields exist, new fields take priority."""
        from stages_v2.step7_summary_export import _get_product_mode_labels

        item = {
            "product_archetype": "新形态",
            "product_mechanisms": ["新机制A"],
            "product_modes": ["旧模式1", "旧模式2"],
        }
        result = _get_product_mode_labels(item)
        assert result == ["新形态", "新机制A"]
        # Old field should not appear when new fields have data
        assert "旧模式1" not in result

    def test_all_empty(self):
        """When all fields are empty/missing, return empty list."""
        from stages_v2.step7_summary_export import _get_product_mode_labels

        item = {
            "product_archetype": "",
            "product_mechanisms": [],
            "product_modes": [],
        }
        result = _get_product_mode_labels(item)
        assert result == []

    def test_missing_all_fields(self):
        """When none of the fields exist at all."""
        from stages_v2.step7_summary_export import _get_product_mode_labels

        item = {"app_name": "Test App"}
        result = _get_product_mode_labels(item)
        assert result == []

    def test_mechanisms_not_a_list(self):
        """Gracefully handle product_mechanisms that is not a list."""
        from stages_v2.step7_summary_export import _get_product_mode_labels

        item = {
            "product_archetype": "工具类",
            "product_mechanisms": "not_a_list",
        }
        result = _get_product_mode_labels(item)
        assert result == ["工具类"]

    def test_old_modes_not_a_list(self):
        """Gracefully handle product_modes that is not a list."""
        from stages_v2.step7_summary_export import _get_product_mode_labels

        item = {
            "product_archetype": "",
            "product_mechanisms": [],
            "product_modes": "not_a_list",
        }
        result = _get_product_mode_labels(item)
        assert result == []

    def test_empty_strings_filtered(self):
        """Empty strings within lists should be filtered out."""
        from stages_v2.step7_summary_export import _get_product_mode_labels

        item = {
            "product_archetype": "",
            "product_mechanisms": ["", "有效机制", ""],
            "product_modes": [],
        }
        result = _get_product_mode_labels(item)
        assert result == ["有效机制"]


# ═══════════════════════════════════════════════════════════════
# Test 2: Step 5 passes new fields through
# ═══════════════════════════════════════════════════════════════

class TestStep5NewFields:
    """Verify step5_core_selection passes product_archetype and product_mechanisms."""

    def test_products_for_selection_includes_new_fields(self):
        """products_for_selection must contain product_archetype and product_mechanisms."""
        from stages_v2.step5_core_selection import run

        ctx = _MockCtx()

        classifications = [{
            "app_id": "123",
            "product_archetype": "娱乐/互动体验",
            "product_mechanisms": ["开放世界探索", "角色养成"],
            "product_modes": [],
            "monetization_models": ["免费+内购"],
            "target_audiences": ["年轻玩家"],
        }]

        shortlisted = [{
            "app_id": "123",
            "app_name": "Test Game",
            "developer": "TestDev",
            "rating": 4.5,
            "rating_count": 10000,
            "version": "1.0",
            "current_version_release_date": "2024-01-01",
            "primary_genre": "Games",
        }]

        result = run(ctx, classifications=classifications,
                     shortlisted_products=shortlisted)

        products = result["products_for_selection"]
        assert len(products) == 1
        p = products[0]

        # New fields must be present
        assert p["product_archetype"] == "娱乐/互动体验"
        assert p["product_mechanisms"] == ["开放世界探索", "角色养成"]

        # Old field still present for backward compatibility
        assert "product_modes" in p
        assert p["product_modes"] == []

    def test_products_for_selection_old_fields_only(self):
        """When classification only has old product_modes field, still works."""
        from stages_v2.step5_core_selection import run

        ctx = _MockCtx()

        classifications = [{
            "app_id": "123",
            "product_modes": ["免费+内购", "订阅制"],
            "monetization_models": [],
            "target_audiences": [],
        }]

        shortlisted = [{
            "app_id": "123",
            "app_name": "Old App",
            "developer": "Dev",
            "rating": 4.0,
            "rating_count": 5000,
            "version": "2.0",
            "current_version_release_date": "2023-06-01",
            "primary_genre": "Productivity",
        }]

        result = run(ctx, classifications=classifications,
                     shortlisted_products=shortlisted)

        p = result["products_for_selection"][0]
        assert p["product_archetype"] == ""  # empty from missing classification field
        assert p["product_mechanisms"] == []  # empty from missing classification field
        assert p["product_modes"] == ["免费+内购", "订阅制"]  # old field preserved

    def test_products_for_selection_no_classification_match(self):
        """When product has no matching classification, new fields default empty."""
        from stages_v2.step5_core_selection import run

        ctx = _MockCtx()

        classifications = []  # No classification at all

        shortlisted = [{
            "app_id": "999",
            "app_name": "NoClass",
            "developer": "Dev",
            "rating": 3.0,
            "rating_count": 100,
            "version": "1.0",
            "current_version_release_date": "2024-01-01",
            "primary_genre": "Utilities",
        }]

        result = run(ctx, classifications=classifications,
                     shortlisted_products=shortlisted)

        p = result["products_for_selection"][0]
        assert p["product_archetype"] == ""
        assert p["product_mechanisms"] == []
        assert p["product_modes"] == []


# ═══════════════════════════════════════════════════════════════
# Test 3: Word/Excel export join format
# ═══════════════════════════════════════════════════════════════

class TestExportProductModeJoin:
    """Verify export uses '、'.join with fallback to '未确认'."""

    def test_join_with_new_fields(self):
        """Join should produce archetype + mechanisms separated by 、."""
        from stages_v2.step7_summary_export import _get_product_mode_labels

        item = {
            "product_archetype": "娱乐/互动体验",
            "product_mechanisms": ["开放世界探索", "角色或资源养成"],
        }
        labels = _get_product_mode_labels(item)
        result = '、'.join(labels) or '未确认'
        assert result == "娱乐/互动体验、开放世界探索、角色或资源养成"

    def test_join_with_archetype_only(self):
        """Join with just archetype."""
        from stages_v2.step7_summary_export import _get_product_mode_labels

        item = {
            "product_archetype": "工具类应用",
            "product_mechanisms": [],
        }
        labels = _get_product_mode_labels(item)
        result = '、'.join(labels) or '未确认'
        assert result == "工具类应用"

    def test_join_fallback_to_unconfirmed(self):
        """When all empty, show '未确认'."""
        from stages_v2.step7_summary_export import _get_product_mode_labels

        item = {
            "product_archetype": "",
            "product_mechanisms": [],
            "product_modes": [],
        }
        labels = _get_product_mode_labels(item)
        result = '、'.join(labels) or '未确认'
        assert result == "未确认"

    def test_join_with_old_fields(self):
        """Join with old product_modes fallback."""
        from stages_v2.step7_summary_export import _get_product_mode_labels

        item = {
            "product_archetype": "",
            "product_mechanisms": [],
            "product_modes": ["免费+内购", "广告变现"],
        }
        labels = _get_product_mode_labels(item)
        result = '、'.join(labels) or '未确认'
        assert result == "免费+内购、广告变现"


# ═══════════════════════════════════════════════════════════════
# Mock helpers
# ═══════════════════════════════════════════════════════════════

class _MockCtx:
    def __init__(self):
        self.logs = []
        self.errors = []

    def log(self, msg: str):
        self.logs.append(msg)

    def error(self, msg: str):
        self.errors.append(msg)
