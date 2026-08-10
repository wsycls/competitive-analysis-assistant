"""Stage 2 keyword generation tests — industry-agnostic verification."""

from lib.parser import ProductBriefParser
from lib.keyword_engine import KeywordEngine


class TestKeywordGeneration:
    def setup_method(self):
        self.parser = ProductBriefParser()
        self.engine = KeywordEngine()

    def _keywords_for(self, text: str) -> list:
        brief = self.parser.parse(text)
        return self.engine.generate(brief)

    # Keyword count
    def test_generates_keywords(self):
        kws = self._keywords_for("我想做一个类似米游社的游戏社区")
        assert len(kws) >= 5

    def test_generates_keywords_for_fitness(self):
        kws = self._keywords_for("做一个健身App，记录运动数据")
        assert len(kws) >= 4

    # Keyword type coverage
    def test_multiple_keyword_types(self):
        kws = self._keywords_for("在线编程教育平台，支持代码练习和视频课程")
        types = {k.keyword_type for k in kws}
        assert len(types) >= 3, f"Expected >=3 types, got {len(types)}: {types}"

    def test_has_expected_types(self):
        kws = self._keywords_for("我想做一个类似米游社的游戏社区")
        types = {k.keyword_type for k in kws}
        assert "category_query" in types
        assert "feature_query" in types

    # Industry differentiation
    def test_different_industries_produce_different_keywords(self):
        game_kws = self._keywords_for("我想做一个游戏社区")
        fit_kws = self._keywords_for("做一个健身App")
        game_texts = {k.keyword for k in game_kws}
        fit_texts = {k.keyword for k in fit_kws}
        overlap = game_texts & fit_texts
        assert len(overlap) < min(len(game_texts), len(fit_texts)) * 0.5

    def test_bookkeeping_vs_recruitment_keywords_differ(self):
        acc_kws = self._keywords_for("记账工具，记录收支和预算")
        rec_kws = self._keywords_for("招聘平台，职位搜索和简历投递")
        acc_texts = {k.keyword for k in acc_kws}
        rec_texts = {k.keyword for k in rec_kws}
        overlap = acc_texts & rec_texts
        assert len(overlap) <= 3

    # Field completeness
    def test_keyword_fields_complete(self):
        kws = self._keywords_for("我想做一个类似米游社的游戏社区")
        for kw in kws:
            assert kw.keyword, f"Empty keyword: {kw}"
            assert kw.keyword_type, f"Empty type: {kw}"
            assert kw.rationale, f"Empty rationale: {kw}"
            assert kw.generated_from, f"Empty generated_from: {kw}"
            assert kw.confidence in ("high", "medium", "low")
            assert kw.language in ("zh-CN",)

    # Reference product keywords
    def test_reference_product_keywords(self):
        kws = self._keywords_for("类似米游社的游戏社区")
        ref_kws = [k for k in kws if "reference" in k.keyword_type]
        ref_texts = {k.keyword for k in ref_kws}
        assert any("米游社" in t for t in ref_texts), f"No ref keywords found: {ref_texts}"

    # Dedup
    def test_keywords_are_deduplicated(self):
        kws = self._keywords_for("我想做一个类似米游社的游戏社区")
        pairs = [(k.keyword, k.keyword_type) for k in kws]
        assert len(pairs) == len(set(pairs))
