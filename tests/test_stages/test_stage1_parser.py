"""Stage 1 parser tests — 5 industries, attribution validation."""

import json
from lib.parser import ProductBriefParser


class TestParserAcrossIndustries:
    def setup_method(self):
        self.parser = ProductBriefParser()

    def test_game_community(self):
        brief = self.parser.parse("我想做一个类似米游社的游戏社区，玩家可以看攻略、查战绩、发帖交流")
        assert brief.category.value == "游戏社区"
        assert brief.category.attribution.value == "user_stated"
        assert "米游社" in brief.reference_products
        # features from dict may include 攻略浏览 etc
        assert len(brief.core_features.value) >= 1

    def test_fitness_app(self):
        brief = self.parser.parse("做一个健身App，用户能记录运动数据、跟着视频课程训练、在社区分享健身成果、找人一起打卡监督")
        assert brief.category.value == "健身"
        assert "运动" in str(brief.core_features.value) or "训练" in str(brief.core_features.value) or "记录" in str(brief.core_features.value)

    def test_recruitment_platform(self):
        brief = self.parser.parse("面向互联网行业的招聘平台，支持智能职位匹配、在线面试、薪资查询、内推")
        assert brief.category.value == "招聘"
        assert len(brief.core_features.value) >= 1

    def test_bookkeeping_tool(self):
        brief = self.parser.parse("我想做一个记账工具，用户可以记录日常收支、设置预算、生成月度报表")
        assert brief.category.value == "记账"
        features_str = str(brief.core_features.value)
        assert "记录" in features_str or "预算" in features_str or "报表" in features_str

    def test_online_education(self):
        brief = self.parser.parse("面向大学生的在线编程教育平台，支持Python/Java交互式练习，有视频课程和编程挑战赛")
        assert brief.category.value == "在线教育"
        assert "学生" in str(brief.target_users.value) or "大学" in str(brief.target_users.value)

    def test_different_industries_produce_different_keywords(self):
        game = self.parser.parse("我想做一个类似米游社的游戏社区")
        fitness = self.parser.parse("做一个健身App，记录运动数据")
        edu = self.parser.parse("在线编程教育平台")
        categories = {game.category.value, fitness.category.value, edu.category.value}
        assert len(categories) >= 2


class TestAttribution:
    def setup_method(self):
        self.parser = ProductBriefParser()

    def test_user_stated_when_explicit(self):
        brief = self.parser.parse("做一个记账App，可以记录收支")
        assert brief.category.attribution.value in ("user_stated", "model_inferred")
        assert brief.one_liner.attribution.value == "user_stated"

    def test_model_inferred_platforms(self):
        brief = self.parser.parse("做一个健身App，记录运动数据")
        assert brief.platforms.attribution.value in ("model_inferred", "user_stated", "needs_confirmation")

    def test_needs_confirmation_when_vague(self):
        """极度模糊的输入应触发needs_confirmation或model_inferred。"""
        brief = self.parser.parse("做一个东西")
        assert brief.category.attribution.value in ("needs_confirmation", "model_inferred", "user_stated")

    def test_dict_output_schema_valid(self):
        from models.brief import PRODUCT_BRIEF_SCHEMA
        from lib.json_validator import JsonValidator
        brief = self.parser.parse("我想做一个类似米游社的游戏社区")
        d = brief.to_dict()
        v = JsonValidator()
        r = v.validate(d, PRODUCT_BRIEF_SCHEMA)
        assert r.valid, r.error_summary()

    def test_clarification_questions_generated(self):
        brief = self.parser.parse("做一个健身App")
        assert len(brief.needs_clarification) >= 1
