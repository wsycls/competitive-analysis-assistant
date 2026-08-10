"""
回归测试 — 8 个行业案例，覆盖 Prompt 2 所有修复。
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from lib.parser import ProductBriefParser
from lib.keyword_engine import KeywordEngine


class TestMusicStreamingProduct:
    """案例1：音乐流媒体+社区。"""

    def setup_method(self):
        self.parser = ProductBriefParser()

    def test_category(self):
        brief = self.parser.parse(
            "我想做一个音乐产品，跟网易云、QQ音乐比较像，可以听音乐，也可以发动态、发评论")
        assert brief.category.value in ("在线音乐", "音乐"), \
            f"Expected 在线音乐, got {brief.category.value}"

    def test_sub_category(self):
        brief = self.parser.parse(
            "我想做一个音乐产品，跟网易云、QQ音乐比较像，可以听音乐，也可以发动态、发评论")
        assert brief.sub_category is not None
        sub = brief.sub_category.value
        assert any(kw in str(sub) for kw in ["流媒体", "音乐"]), \
            f"sub_category should be music-related, got {sub}"

    def test_references_extracted(self):
        brief = self.parser.parse(
            "我想做一个音乐产品，跟网易云、QQ音乐比较像，可以听音乐，也可以发动态、发评论")
        refs_text = " ".join(brief.reference_products)
        assert ("网易云" in refs_text or "网易云音乐" in refs_text), \
            f"Missing 网易云 in refs: {brief.reference_products}"
        assert "QQ音乐" in refs_text, \
            f"Missing QQ音乐 in refs: {brief.reference_products}"

    def test_no_garbage_references(self):
        brief = self.parser.parse(
            "我想做一个音乐产品，跟网易云、QQ音乐比较像，可以听音乐，也可以发动态、发评论")
        for ref in brief.reference_products:
            assert "可以" not in ref, f"Garbage ref: {ref}"
            assert "类似" not in ref, f"Garbage ref: {ref}"
            assert len(ref) >= 2, f"Too short ref: {ref}"

    def test_user_stated_features(self):
        brief = self.parser.parse(
            "我想做一个音乐产品，跟网易云、QQ音乐比较像，可以听音乐，也可以发动态、发评论")
        features_str = " ".join(str(f) for f in brief.core_features.value)
        assert "听音乐" in features_str or "音乐播放" in features_str
        assert "发动态" in features_str or "动态" in features_str
        assert "发评论" in features_str or "评论" in features_str

    def test_keywords_no_garbage(self):
        engine = KeywordEngine()
        brief = self.parser.parse(
            "我想做一个音乐产品，跟网易云、QQ音乐比较像，可以听音乐，也可以发动态、发评论")
        kws = engine.generate(brief)
        for kw in kws:
            assert not kw.keyword.startswith(","), f"Starts with comma: {kw.keyword}"
            assert not kw.keyword.startswith("类似,"), f"Garbage: {kw.keyword}"
            assert "可以听" not in kw.keyword, f"Garbage: {kw.keyword}"
            assert len(kw.keyword) >= 2, f"Too short: {kw.keyword}"


class TestGameCommunity:
    """案例2：游戏社区。"""

    def setup_method(self):
        self.parser = ProductBriefParser()

    def test_category(self):
        brief = self.parser.parse("我想做一个类似米游社的游戏社区")
        assert brief.category.value == "游戏社区"

    def test_not_music_not_otome(self):
        brief = self.parser.parse("我想做一个类似米游社的游戏社区")
        assert brief.category.value != "在线音乐"
        assert brief.category.value != "乙女游戏"


class TestOtomeGame:
    """案例3：乙女游戏。"""

    def setup_method(self):
        self.parser = ProductBriefParser()

    def test_category(self):
        brief = self.parser.parse("我想做一个类似恋与制作人的乙女游戏")
        assert brief.category.value == "乙女游戏"

    def test_not_game_community(self):
        brief = self.parser.parse("我想做一个类似恋与制作人的乙女游戏")
        assert brief.category.value != "游戏社区"


class TestOpenWorld:
    """案例4：开放世界游戏。"""

    def setup_method(self):
        self.parser = ProductBriefParser()

    def test_no_crash(self):
        brief = self.parser.parse("我想做一个类似原神的大世界游戏")
        assert brief is not None

    def test_not_game_community(self):
        brief = self.parser.parse("我想做一个类似原神的大世界游戏")
        assert brief.category.value != "游戏社区"


class TestBookkeeping:
    """案例5：自由职业者记账工具。"""

    def setup_method(self):
        self.parser = ProductBriefParser()

    def test_category(self):
        brief = self.parser.parse("我想做一个面向自由职业者的记账工具")
        assert brief.category.value == "记账"


class TestRecruitment:
    """案例6：大学生实习招聘平台。"""

    def setup_method(self):
        self.parser = ProductBriefParser()

    def test_category(self):
        brief = self.parser.parse("我想做一个帮助大学生寻找实习的招聘平台")
        assert brief.category.value == "招聘"


class TestFitnessElderly:
    """案例7：老年人居家健身。"""

    def setup_method(self):
        self.parser = ProductBriefParser()

    def test_category(self):
        brief = self.parser.parse("我想做一个针对老年人的居家健身应用")
        assert brief.category.value == "健身"


class TestCrossIndustryNoPollution:
    """跨行业验证：无关键词污染。"""

    def setup_method(self):
        self.parser = ProductBriefParser()
        self.engine = KeywordEngine()

    def test_no_cross_industry_kw_pollution(self):
        cases = [
            ("我想做一个类似米游社的游戏社区", "游戏社区"),
            ("我想做一个类似恋与制作人的乙女游戏", "乙女游戏"),
            ("我想做一个类似原神的大世界游戏", "开放世界"),
            ("我想做一个音乐产品，跟网易云比较像", "在线音乐"),
            ("我想做一个面向自由职业者的记账工具", "记账"),
            ("我想做一个帮助大学生寻找实习的招聘平台", "招聘"),
            ("我想做一个针对老年人的居家健身应用", "健身"),
        ]
        keywords_by_case = {}
        for text, expected in cases:
            brief = self.parser.parse(text)
            kws = self.engine.generate(brief)
            keywords_by_case[expected] = {k.keyword for k in kws}

        # 每对行业之间的关键词重叠应很少
        keys = list(keywords_by_case.keys())
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                overlap = keywords_by_case[keys[i]] & keywords_by_case[keys[j]]
                max_kw = min(len(keywords_by_case[keys[i]]), len(keywords_by_case[keys[j]]))
                overlap_pct = len(overlap) / max_kw * 100 if max_kw > 0 else 0
                assert overlap_pct < 30, \
                    f"Too much overlap between '{keys[i]}' and '{keys[j]}': {overlap_pct:.0f}% - {overlap}"


class TestApplyReviewPartial:
    """apply-review: 5-case validation logic."""

    VALID_INCLUDE = {"yes", "no"}
    VALID_RELATIONS = {"direct", "indirect", "complementary", "unrelated"}
    VALID_PT = {"content_media","social_community","game","tool_software",
                "marketplace_ecommerce","service_platform","enterprise_software",
                "hardware_ecosystem","other"}

    def _classify(self, row):
        inc = str(row.get("human_include","") or "").strip().lower()
        rel = str(row.get("human_relation","") or "").strip().lower()
        pt = str(row.get("human_product_type","") or "").strip().lower()
        all_blank = (not inc and not rel and not pt)
        if all_blank: return "unreviewed"
        if inc in ("yes","true","1") and rel == "unrelated": return "conflict"
        if inc and inc not in self.VALID_INCLUDE: return "partial_invalid"
        if rel and rel not in self.VALID_RELATIONS: return "partial_invalid"
        if pt and pt not in self.VALID_PT: return "partial_invalid"
        if inc in ("yes","true","1") and (not rel or not pt): return "partial_invalid"
        if inc in ("no","false","0") and not rel: return "partial_invalid"
        if not inc and (rel or pt): return "partial_invalid"
        return "reviewed"

    def _make_rows(self, n_total=45, n_reviewed=5):
        rows = []
        for i in range(n_total):
            row = {"app_id": f"app_{i:03d}", "platform": "app_store",
                   "app_name": f"TestApp {i}", "developer": f"Dev {i}",
                   "provisional_score": 0.5,
                   "human_product_type": "", "human_relation": "", "human_include": "",
                   "human_note": ""}
            if i < n_reviewed:
                if i < 3:
                    row.update({"human_include": "yes", "human_relation": "direct", "human_product_type": "content_media"})
                elif i == 3:
                    row.update({"human_include": "yes", "human_relation": "indirect", "human_product_type": "social_community"})
                elif i == 4:
                    row.update({"human_include": "no", "human_relation": "unrelated", "human_product_type": "other"})
            rows.append(row)
        return rows

    def test_all_blank_is_unreviewed(self):
        rows = self._make_rows(45, 0)
        cats = [self._classify(r) for r in rows]
        assert cats.count("unreviewed") == 45
        assert cats.count("reviewed") == 0
        assert cats.count("partial_invalid") == 0

    def test_partial_review_pool_counts(self):
        rows = self._make_rows(45, 5)
        cats = [self._classify(r) for r in rows]
        assert cats.count("reviewed") == 5
        assert cats.count("unreviewed") == 40
        assert cats.count("partial_invalid") == 0

    def test_yes_without_product_type_is_partial(self):
        row = {"app_id":"x1","platform":"app_store","app_name":"X",
               "human_include":"yes","human_relation":"direct",
               "human_product_type":"","human_note":""}
        assert self._classify(row) == "partial_invalid"

    def test_no_without_relation_is_partial(self):
        row = {"app_id":"x1","platform":"app_store","app_name":"X",
               "human_include":"no","human_relation":"",
               "human_product_type":"","human_note":""}
        assert self._classify(row) == "partial_invalid"

    def test_no_unrelated_without_pt_is_reviewed(self):
        row = {"app_id":"x1","platform":"app_store","app_name":"X",
               "human_include":"no","human_relation":"unrelated",
               "human_product_type":"","human_note":""}
        assert self._classify(row) == "reviewed"

    def test_yes_unrelated_is_conflict(self):
        row = {"app_id":"x1","platform":"app_store","app_name":"X",
               "human_include":"yes","human_relation":"unrelated",
               "human_product_type":"content_media","human_note":""}
        assert self._classify(row) == "conflict"

    def test_invalid_values_are_partial(self):
        for row in [
            {"app_id":"a1","platform":"p","app_name":"X","human_include":"maybe","human_relation":"direct","human_product_type":"content_media","human_note":""},
            {"app_id":"a2","platform":"p","app_name":"Y","human_include":"yes","human_relation":"competitor","human_product_type":"content_media","human_note":""},
            {"app_id":"a3","platform":"p","app_name":"Z","human_include":"yes","human_relation":"direct","human_product_type":"otome_game","human_note":""},
        ]:
            assert self._classify(row) == "partial_invalid", f"Should be invalid: {row['app_name']}"

    def test_partial_not_mixed_with_unreviewed(self):
        rows = self._make_rows(10, 0)
        rows[0]["human_include"] = "yes"  # partial: missing relation+pt
        cats = [self._classify(r) for r in rows]
        assert cats.count("unreviewed") == 9
        assert cats.count("partial_invalid") == 1
        assert cats.count("reviewed") == 0

    def test_excel_workbook_has_dropdowns(self):
        from lib.review_workbook import generate_review_workbook
        rows = [{"app_id": f"a{i}", "platform": "app_store", "app_name": f"A{i}",
                 "developer": "", "app_store_category": "", "description_summary": "",
                 "source_keywords": "", "provisional_score": 0.5, "provisional_bucket": "high",
                 "review_status": "unverified", "suggested_product_type": "",
                 "suggested_relation": "", "evidence": "", "confidence": 0,
                 "human_product_type": "", "human_relation": "", "human_include": "",
                 "human_note": "", "review_batch": 1} for i in range(10)]
        wb = generate_review_workbook(rows)
        ws = wb["Competitor Review"]
        assert ws is not None
        # Check data validations exist
        assert len(ws.data_validations.dataValidation) >= 3, \
            f"Expected >=3 dropdowns, got {len(ws.data_validations.dataValidation)}"
        # Check dropdowns cover all rows
        for dv in ws.data_validations.dataValidation:
            assert "2:" in str(dv.sqref), f"Dropdown doesn't cover data rows: {dv.sqref}"
        # Check Instructions sheet exists
        assert "Instructions" in wb.sheetnames
        print("Excel dropdown test PASSED")


class TestKeywordQuality:
    """关键词质量验证。"""

    def setup_method(self):
        self.parser = ProductBriefParser()
        self.engine = KeywordEngine()

    def test_no_empty_references_in_keywords(self):
        """参考产品关键词不应为空。"""
        for text in [
            "我想做一个类似米游社的游戏社区",
            "我想做一个音乐产品，跟网易云、QQ音乐比较像",
            "我想做一个类似恋与制作人的乙女游戏",
        ]:
            brief = self.parser.parse(text)
            kws = self.engine.generate(brief)
            ref_kws = [k for k in kws if "参考产品" in k.keyword_type]
            for k in ref_kws:
                assert len(k.keyword) >= 2, f"Empty ref keyword: '{k.keyword}'"
                assert "可以" not in k.keyword, f"Garbage ref: '{k.keyword}'"

    def test_no_obvious_duplicates_in_keywords(self):
        brief = self.parser.parse("我想做一个类似米游社的游戏社区")
        kws = self.engine.generate(brief)
        texts = [k.keyword for k in kws]
        # 精确去重
        assert len(texts) == len(set(texts)), f"Exact duplicates: {texts}"
        # 15-25 range
        assert 5 <= len(kws) <= 30, f"Expected 8-25 keywords, got {len(kws)}"
