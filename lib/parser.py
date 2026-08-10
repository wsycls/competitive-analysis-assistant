"""
规则驱动的产品概念解析器 — ProductBriefParser。

基于中文关键词词典 + "参考产品+产品类型"模式匹配。
覆盖 25+ 行业，输出符合 PRODUCT_BRIEF_SCHEMA 的 ProductBrief。

关键修复（Prompt 2 验收后）：
    - 修复 "类似X的Y" 模式：Y 是产品类型，优先级高于关键词匹配
    - AUX_CATEGORIES 不再将 "游戏" 盲映射到 "游戏社区"
    - 新增乙女游戏、女性向、恋爱模拟等游戏子品类
    - 长关键词匹配权重 > 短关键词（"乙女游戏" > "游戏"）
"""

from __future__ import annotations

import re
from datetime import datetime

from models.brief import ProductBrief, AttributedValue, Attribution


# ============================================================================
# 行业词典 — 25+ 行业
# ============================================================================

INDUSTRY_DICT: dict[str, dict] = {
    # ── 游戏（按品类细分） ──
    "乙女游戏": {
        "category": "乙女游戏",
        "sub_category": "女性向恋爱模拟",
        "keywords": ["乙女", "乙女游戏", "女性向", "恋爱", "恋爱游戏", "恋爱模拟",
                      "互动剧情", "剧情", "角色养成", "攻略角色"],
        "features": ["剧情互动", "角色攻略", "CG收集", "语音剧情", "换装系统"],
        "platforms": ["iOS", "Android"],
        "target_users": ["女性玩家", "恋爱游戏爱好者"],
        "monetization": "内购+抽卡",
    },
    "女性向游戏": {
        "category": "女性向游戏",
        "sub_category": None,
        "keywords": ["女性向", "换装", "养成", "恋爱", "剧情", "声优", "宫廷", "古风"],
        "features": ["剧情体验", "角色养成", "换装", "社交"],
        "platforms": ["iOS", "Android"],
        "target_users": ["女性玩家"],
        "monetization": "内购",
    },
    "游戏社区": {
        "category": "游戏社区",
        "sub_category": None,
        "keywords": ["游戏社区", "攻略", "战绩", "玩家交流", "公会", "战队", "发帖交流"],
        "features": ["攻略浏览", "战绩查询", "社区发帖", "玩家交流", "公会管理"],
        "platforms": ["iOS", "Android"],
        "target_users": ["游戏玩家"],
        "monetization": None,
    },
    "游戏平台": {
        "category": "游戏平台",
        "sub_category": None,
        "keywords": ["游戏下载", "游戏排行", "游戏评测", "礼包", "加速", "游戏分发"],
        "features": ["游戏下载", "排行榜", "游戏评测", "攻略社区"],
        "platforms": ["iOS", "Android"],
        "target_users": ["游戏玩家"],
        "monetization": None,
    },
    "RPG游戏": {
        "category": "RPG",
        "sub_category": "角色扮演",
        "keywords": ["RPG", "角色扮演", "打怪", "升级", "装备", "副本", "技能", "职业"],
        "features": ["角色养成", "战斗系统", "装备系统", "副本挑战"],
        "platforms": ["iOS", "Android"],
        "target_users": ["RPG玩家"],
        "monetization": None,
    },
    "卡牌游戏": {
        "category": "卡牌游戏",
        "sub_category": None,
        "keywords": ["卡牌", "抽卡", "回合制", "对战", "策略", "收集"],
        "features": ["卡牌收集", "回合对战", "策略搭配", "卡池抽卡"],
        "platforms": ["iOS", "Android"],
        "target_users": ["卡牌玩家"],
        "monetization": "抽卡",
    },
    "开放世界游戏": {
        "category": "开放世界游戏",
        "sub_category": "大世界ARPG",
        "keywords": ["开放世界", "大世界", "开放地图", "自由探索", "无缝地图",
                      "探索", "冒险", "动作冒险", "ARPG", "动作角色扮演",
                      "大世界游戏", "开放世界RPG", "箱庭", "沙盒"],
        "features": ["开放世界探索", "角色养成", "战斗系统", "任务系统", "多人联机"],
        "platforms": ["iOS", "Android", "PC"],
        "target_users": ["RPG玩家", "冒险游戏爱好者", "动作游戏玩家"],
        "monetization": "内购+抽卡",
    },

    # ── 社交 ──
    "社交平台": {
        "category": "社交",
        "sub_category": None,
        "keywords": ["社交", "聊天", "交友", "通讯", "社区", "分享", "动态", "好友", "即时通讯"],
        "features": ["即时通讯", "动态分享", "好友管理", "群组聊天"],
        "platforms": ["iOS", "Android"],
        "target_users": ["普通用户"],
        "monetization": None,
    },
    "短视频社交": {
        "category": "短视频",
        "sub_category": "短视频社交",
        "keywords": ["短视频", "视频", "滤镜", "音乐", "拍摄", "发布", "关注", "点赞", "创作者"],
        "features": ["短视频拍摄", "滤镜特效", "BGM配乐", "关注创作者", "点赞评论"],
        "platforms": ["iOS", "Android"],
        "target_users": ["Z世代", "内容创作者"],
        "monetization": None,
    },
    "直播平台": {
        "category": "直播",
        "sub_category": None,
        "keywords": ["直播", "主播", "打赏", "弹幕", "连麦", "房间", "礼物"],
        "features": ["视频直播", "弹幕互动", "礼物打赏", "连麦PK"],
        "platforms": ["iOS", "Android"],
        "target_users": ["观众", "主播"],
        "monetization": "虚拟礼物+打赏",
    },

    # ── 健康 / 健身 ──
    "健身": {
        "category": "健身",
        "sub_category": None,
        "keywords": ["健身", "运动", "训练", "跑步", "瑜伽", "打卡", "课程", "记录", "减肥", "增肌",
                      "居家健身", "家庭健身", "老年人", "康复"],
        "features": ["运动记录", "训练课程", "数据统计", "社区打卡", "饮食管理"],
        "platforms": ["iOS", "Android"],
        "target_users": ["健身爱好者", "运动人群"],
        "monetization": None,
    },
    "健康管理": {
        "category": "健康",
        "sub_category": "健康管理",
        "keywords": ["健康", "睡眠", "饮食", "步数", "心率", "冥想", "体检"],
        "features": ["健康数据记录", "睡眠监测", "饮食管理", "运动追踪"],
        "platforms": ["iOS", "Android"],
        "target_users": ["健康关注者"],
        "monetization": None,
    },

    # ── 教育 ──
    "在线教育": {
        "category": "在线教育",
        "sub_category": None,
        "keywords": ["教育", "学习", "课程", "培训", "练习", "考试", "题库", "直播课", "编程", "英语",
                      "大学生", "学生", "教学"],
        "features": ["视频课程", "在线练习", "学习路径", "考试测评", "直播授课"],
        "platforms": ["iOS", "Android", "Web"],
        "target_users": ["学生", "职场人士"],
        "monetization": None,
    },

    # ── 招聘 ──
    "招聘": {
        "category": "招聘",
        "sub_category": None,
        "keywords": ["招聘", "求职", "简历", "面试", "职位", "薪资", "HR", "猎头", "内推",
                      "实习", "大学生", "校园招聘"],
        "features": ["职位搜索", "简历投递", "在线沟通", "面试管理", "薪资查询"],
        "platforms": ["iOS", "Android"],
        "target_users": ["求职者", "企业HR"],
        "monetization": None,
    },

    # ── 记账 / 理财 ──
    "记账": {
        "category": "记账",
        "sub_category": None,
        "keywords": ["记账", "理财", "预算", "账单", "支出", "收入", "报表", "提醒",
                      "自由职业", "个人", "家庭"],
        "features": ["收支记录", "预算管理", "账单提醒", "报表分析", "多账户管理"],
        "platforms": ["iOS", "Android"],
        "target_users": ["个人用户", "家庭用户", "自由职业者"],
        "monetization": None,
    },
    "理财": {
        "category": "理财",
        "sub_category": None,
        "keywords": ["理财", "投资", "基金", "股票", "收益", "资产", "保险"],
        "features": ["资产概览", "投资管理", "收益统计", "风险评估"],
        "platforms": ["iOS", "Android"],
        "target_users": ["投资者"],
        "monetization": None,
    },

    # ── 电商 ──
    "电商": {
        "category": "电商",
        "sub_category": None,
        "keywords": ["购物", "商城", "商品", "优惠", "秒杀", "物流", "评价"],
        "features": ["商品浏览", "购物车", "在线支付", "订单管理", "物流追踪"],
        "platforms": ["iOS", "Android"],
        "target_users": ["消费者"],
        "monetization": "交易佣金",
    },

    # ── 本地生活 ──
    "本地生活": {
        "category": "本地生活",
        "sub_category": None,
        "keywords": ["外卖", "点评", "团购", "预约", "本地", "餐饮", "娱乐", "服务"],
        "features": ["商家搜索", "在线预约", "优惠团购", "用户评价"],
        "platforms": ["iOS", "Android"],
        "target_users": ["本地居民"],
        "monetization": None,
    },

    # ── 出行 ──
    "出行": {
        "category": "出行",
        "sub_category": None,
        "keywords": ["打车", "地图", "导航", "公交", "共享", "骑行", "约车"],
        "features": ["实时定位", "路线规划", "在线叫车", "支付结算"],
        "platforms": ["iOS", "Android"],
        "target_users": ["出行用户"],
        "monetization": None,
    },

    # ── 内容 / 阅读 ──
    "阅读": {
        "category": "阅读",
        "sub_category": None,
        "keywords": ["阅读", "小说", "漫画", "电子书", "听书", "书架"],
        "features": ["在线阅读", "书架管理", "个性化推荐", "夜间模式"],
        "platforms": ["iOS", "Android"],
        "target_users": ["读者"],
        "monetization": "订阅+付费章节",
    },
    "新闻资讯": {
        "category": "新闻",
        "sub_category": "资讯",
        "keywords": ["新闻", "资讯", "头条", "热点", "推送"],
        "features": ["新闻浏览", "个性化推荐", "评论互动", "推送通知"],
        "platforms": ["iOS", "Android"],
        "target_users": ["普通用户"],
        "monetization": "广告",
    },

    # ── 音乐 ──
    "音乐": {
        "category": "在线音乐",
        "sub_category": "音乐流媒体",
        "keywords": ["音乐", "听歌", "歌单", "电台", "翻唱", "K歌",
                      "音乐播放", "音乐社区", "音乐社交", "音乐评论", "音乐动态",
                      "流媒体", "在线音乐", "数字音乐", "音乐App"],
        "features": ["音乐播放", "歌单管理", "个性化推荐", "歌词显示", "音乐评论", "音乐动态"],
        "platforms": ["iOS", "Android"],
        "target_users": ["音乐爱好者", "年轻人"],
        "monetization": "订阅+广告",
    },

    # ── 企业服务 ──
    "企业协作": {
        "category": "企业协作",
        "sub_category": "SaaS",
        "keywords": ["协作", "文档", "任务", "会议", "审批", "考勤", "IM", "企业"],
        "features": ["即时通讯", "文档协作", "任务管理", "视频会议", "审批流程"],
        "platforms": ["iOS", "Android", "Web"],
        "target_users": ["企业员工"],
        "monetization": "订阅制",
    },
    "智能客服": {
        "category": "智能客服",
        "sub_category": "SaaS",
        "keywords": ["客服", "智能", "机器人", "自动回复", "工单", "售后"],
        "features": ["自动回复", "智能路由", "工单管理", "数据分析"],
        "platforms": ["Web"],
        "target_users": ["企业客服团队"],
        "monetization": "按量计费",
    },

    # ── 效率工具 ──
    "效率工具": {
        "category": "工具",
        "sub_category": "效率",
        "keywords": ["笔记", "待办", "日历", "提醒", "协作", "文档", "文件", "效率"],
        "features": ["笔记管理", "待办清单", "日历同步", "文档协作"],
        "platforms": ["iOS", "Android", "Web"],
        "target_users": ["职场人士", "学生"],
        "monetization": None,
    },
}

# 辅助分类 — 仅包含精确、无歧义的映射
# 注意：游戏类不在此做盲映射，避免将"乙女游戏""RPG"等误判为"游戏社区"
AUX_CATEGORIES: dict[str, str] = {
    "短视频": "短视频社交",
    "直播": "直播平台",
    "外卖": "本地生活",
    "出行": "出行",
    "打车": "出行",
    "客服": "智能客服",
    "协作": "企业协作",
    "记账": "记账",
    "记账工具": "记账",
    "理财": "理财",
    "招聘": "招聘",
    "求职": "招聘",
    "健身": "健身",
    "运动": "健身",
    "在线教育": "在线教育",
    "编程": "在线教育",
    "音乐": "音乐",
    "购物": "电商",
    "阅读": "阅读",
    "开放世界": "开放世界游戏",
    "大世界": "开放世界游戏",
    "ARPG": "开放世界游戏",
    "乙女": "乙女游戏",
    "女性向": "女性向游戏",
    "恋爱游戏": "乙女游戏",
}

# 平台关键词
PLATFORM_KEYWORDS: dict[str, list[str]] = {
    "iOS": ["ios", "苹果", "app store", "iphone", "ipad"],
    "Android": ["android", "安卓", "google play", "华为", "小米", "oppo", "vivo"],
    "Web": ["web", "网页", "浏览器", "pc", "电脑", "桌面"],
    "小程序": ["小程序", "微信小程序", "支付宝小程序"],
}


# ============================================================================
# Parser
# ============================================================================

class ProductBriefParser:

    def __init__(self):
        self._now = datetime.now().isoformat()

    # ================================================================
    # 公共 API
    # ================================================================

    def parse(self, user_input: str) -> ProductBrief:
        text = user_input.strip()

        # ── 关键修复：先解析 "类似X的Y" 模式 ──
        # Y 是用户明确的产品类型，优先级最高
        explicit_type = self._extract_explicit_type(text)

        # ── 行业匹配 ──
        industry = self._match_industry(text, explicit_type)
        industry_info = INDUSTRY_DICT.get(industry, {}) if industry else {}

        # ── 产品名称 ──
        product_name = self._extract_product_name(text)

        # ── 分类 ──
        # cat_value 在所有路径上都必须有定义
        cat_value: str | None = None

        if industry:
            cat_value = industry_info.get("category", industry)
            # 判定归因：用户明确说了产品类型 或 关键词在文字中 → user_stated
            if explicit_type or self._user_mentioned_category(text, industry_info):
                category = self._av(cat_value, Attribution.USER_STATED,
                                    f"用户明确描述了产品类型" if explicit_type else "用户描述中含品类关键词")
            else:
                category = self._av(cat_value, Attribution.MODEL_INFERRED,
                                    f"匹配行业词典：{industry}")
        elif explicit_type:
            # 有明确产品类型但未匹配到词典 → 用 explicit_type 作为分类
            cat_value = explicit_type
            category = self._av(explicit_type, Attribution.USER_STATED,
                                f"用户明确描述了产品类型：{explicit_type}")
        else:
            category = self._av("待确认", Attribution.NEEDS_CONFIRMATION, "",
                                "无法从输入中确定产品行业")

        # ── 子分类 ──
        sub = industry_info.get("sub_category") if industry else None
        if sub:
            sub_category = self._av(sub, Attribution.MODEL_INFERRED,
                                    f"行业 {industry} 的常见子类")
        elif explicit_type and cat_value and explicit_type != cat_value:
            # 仅当 explicit_type 与 category 不同时才作为子分类
            sub_category = self._av(explicit_type, Attribution.USER_STATED,
                                    "用户明确描述了产品子类型")
        else:
            sub_category = None

        # ── 一句话描述 ──
        one_liner = self._av(text, Attribution.USER_STATED, "用户原话")

        # ── 功能 ──
        features, feat_attr = self._extract_features(text, industry_info)
        core_features = self._av(features, feat_attr, self._evidence(feat_attr, text, "功能"))

        # ── 平台 ──
        platforms, plat_attr = self._extract_platforms(text, industry_info)
        platforms_av = self._av(platforms, plat_attr, self._evidence(plat_attr, text, "平台"))

        # ── 目标用户 ──
        users, user_attr = self._extract_users(text, industry_info)
        target_users = self._av(users, user_attr, self._evidence(user_attr, text, "目标用户"))

        # ── 变现模式 ──
        monetization_val = industry_info.get("monetization")
        if monetization_val and industry:
            monetization = self._av(monetization_val, Attribution.MODEL_INFERRED,
                                    f"行业 {industry} 常见变现模式")
        elif self._has_monetization_hint(text):
            monetization = self._av(self._extract_monetization(text), Attribution.USER_STATED,
                                    "用户提及变现方式")
        else:
            monetization = None

        # ── 差异化 ──
        diff = self._extract_differentiators(text)
        differentiators = self._av(diff, Attribution.USER_STATED, "用户提及差异化特点") if diff \
            else self._av([], Attribution.NEEDS_CONFIRMATION, "", "用户未提及差异化特点")

        # ── 参照产品 ──
        refs = self._extract_references(text)

        # ── 待确认问题 ──
        questions = self._generate_questions(industry, features, platforms, monetization_val)

        # ── 是否需要用户确认 ──
        needs_confirm = category.attribution == Attribution.NEEDS_CONFIRMATION
        if needs_confirm:
            questions.insert(0, "⚠ 产品分类未能确定，建议人工确认行业和品类")

        return ProductBrief(
            product_name=product_name,
            one_liner=one_liner,
            category=category,
            sub_category=sub_category,
            target_users=target_users,
            core_features=core_features,
            platforms=platforms_av,
            monetization=monetization,
            differentiators=differentiators,
            reference_products=refs,
            needs_clarification=questions,
            parsed_at=self._now,
            raw_input=user_input,
        )

    # ================================================================
    # 关键修复：提取 "类似X的Y" 中的 Y（产品类型）
    # ================================================================

    def _extract_explicit_type(self, text: str) -> str | None:
        """提取用户明确表述的产品类型。"""
        candidates = []
        # "做一个XXX"、"做一个XXX的YYY"
        for m in re.finditer(r"(?:做|开发|搭建|创建)(?:一个|一款|个)?(.{2,20}?)(?:。|，|,|$|\s)", text):
            c = m.group(1).strip()
            if c:
                candidates.append(c)
        # "类似X的YYY" — YYY是更具体的类型
        for m in re.finditer(r"类似.{1,15}?的(.{1,15}?)(?:。|，|,|$|\s)", text):
            c = m.group(1).strip()
            if c:
                candidates.append(c)

        for c in candidates:
            # 清洗
            c = c.strip("，,。.、！!")
            # 去掉明显不是类型的后缀
            for suffix in ["产品", "软件", "平台", "应用", "App"]:
                if c.endswith(suffix) and len(c) > len(suffix) + 1:
                    c = c[:-len(suffix)]
            c = c.strip()
            # 过滤纯泛词
            if c in {"一个", "一款", "这个", "那个", ""}:
                continue
            if len(c) < 2:
                continue
            return c
        return None

    def _user_mentioned_category(self, text: str, info: dict) -> bool:
        """检查用户是否明确提到了分类关键词。"""
        keywords = info.get("keywords", [])
        # 仅当长关键词（>=3字）匹配时才视为 user_stated
        for kw in keywords:
            if len(kw) >= 3 and kw in text:
                return True
        return False

    # ================================================================
    # 行业匹配（修复：优先长关键词，处理 explicit_type）
    # ================================================================

    def _match_industry(self, text: str, explicit_type: str | None = None) -> str | None:
        """根据输入文本匹配最可能的行业。"""
        scores: dict[str, int] = {}

        # 优先：用户明确说的产品类型（Y in "类似X的Y"）
        if explicit_type:
            for industry, info in INDUSTRY_DICT.items():
                keywords = info.get("keywords", [])
                for kw in keywords:
                    if kw in explicit_type or explicit_type in kw:
                        scores[industry] = scores.get(industry, 0) + len(kw) * 2  # 加权
                # category 值匹配
                cat = info.get("category", "")
                if cat in explicit_type or explicit_type in cat:
                    scores[industry] = scores.get(industry, 0) + 10

        # 标准关键词匹配（长关键词权重更高）
        for industry, info in INDUSTRY_DICT.items():
            keywords = info.get("keywords", [])
            for kw in keywords:
                if kw in text:
                    # 关键词越长，匹配越精确，权重越高
                    scores[industry] = scores.get(industry, 0) + len(kw) * len(kw)

        # AUX_CATEGORIES 辅助
        for kw, ind in AUX_CATEGORIES.items():
            if kw in text and ind not in scores:
                scores[ind] = scores.get(ind, 0) + len(kw)

        if not scores:
            return None

        return max(scores, key=scores.get)

    # ================================================================
    # 特征提取
    # ================================================================

    def _extract_product_name(self, text: str) -> str:
        patterns = [
            r"(?:做|开发|搭建|创建)(?:一个|一款|个)?(.{1,20}?)(?:的|。|，|$)",
            r"类似(.{1,20}?)(?:的|。|，|$)",
            r"(?:叫|命名|起名)(?:为|是)?(.{1,15}?)(?:。|，|$)",
        ]
        for pat in patterns:
            m = re.search(pat, text)
            if m:
                name = m.group(1).strip()
                if len(name) <= 15 and name:
                    return name
        return ""

    def _extract_features(self, text: str, info: dict) -> tuple[list[str], Attribution]:
        found = []
        dict_features = info.get("features", [])
        for feat in dict_features:
            feat_keywords = self._feature_keywords(feat)
            if any(kw in text for kw in feat_keywords):
                found.append(feat)
        direct = self._extract_direct_features(text)
        for df in direct:
            if df not in found:
                found.append(df)
        if direct:
            return found, Attribution.USER_STATED
        if found:
            return found, Attribution.MODEL_INFERRED
        return info.get("features", [])[:3], Attribution.MODEL_INFERRED

    def _feature_keywords(self, feature_name: str) -> list[str]:
        parts = list(feature_name)
        keywords = [feature_name]
        if len(feature_name) >= 2:
            keywords.append(feature_name[:2])
        return keywords

    def _extract_direct_features(self, text: str) -> list[str]:
        patterns = [r"(?:可以|能够|支持|提供)(.{2,15}?)(?:。|，|、|和|以及|还|也|$)"]
        features = []
        for pat in patterns:
            for m in re.findall(pat, text):
                m = m.strip()
                if 2 <= len(m) <= 20:
                    features.append(m)
        return features[:5]

    def _extract_platforms(self, text: str, info: dict) -> tuple[list[str], Attribution]:
        text_lower = text.lower()
        found = [p for p, kws in PLATFORM_KEYWORDS.items() if any(kw in text_lower for kw in kws)]
        if found:
            return found, Attribution.USER_STATED
        default = info.get("platforms", [])
        if default:
            return default, Attribution.MODEL_INFERRED
        return ["iOS", "Android"], Attribution.NEEDS_CONFIRMATION

    def _extract_users(self, text: str, info: dict) -> tuple[list[str], Attribution]:
        # 用户明确提到的人群
        user_markers = {
            "老年人": ["老年人", "老人", "退休", "长辈"],
            "大学生": ["大学生", "学生", "校园", "高校"],
            "自由职业": ["自由职业", "自由职业者", "灵活就业"],
            "女性": ["女性", "女生", "女性向"],
            "Z世代": ["Z世代", "年轻人", "00后"],
            "儿童": ["儿童", "小孩", "亲子", "宝宝"],
            "职场": ["职场", "上班族", "白领", "企业"],
            "游戏玩家": ["玩家", "游戏玩家"],
        }
        found = []
        explicit = False
        for group, keywords in user_markers.items():
            if any(kw in text for kw in keywords):
                found.append(group)
                explicit = True
        if found:
            return found, Attribution.USER_STATED
        default = info.get("target_users", [])
        if default:
            return default, Attribution.MODEL_INFERRED
        return [], Attribution.NEEDS_CONFIRMATION

    def _has_monetization_hint(self, text: str) -> bool:
        return any(h in text for h in ["收费", "付费", "订阅", "广告", "内购", "会员", "佣金", "抽成", "免费"])

    def _extract_monetization(self, text: str) -> str | None:
        if "订阅" in text:
            return "订阅制"
        if "广告" in text:
            return "广告变现"
        if "内购" in text or "付费" in text:
            return "内购+付费"
        if "会员" in text:
            return "会员制"
        return None

    def _extract_differentiators(self, text: str) -> list[str]:
        markers = ["不同于", "独特", "差异化", "创新", "优势", "特色", "亮点", "不一样"]
        diffs = []
        for marker in markers:
            if marker in text:
                idx = text.find(marker)
                diffs.append(text[idx:idx + 50].strip())
        return diffs[:3]

    def _extract_references(self, text: str) -> list[str]:
        """提取参照产品名称。支持中文并列表达。"""
        refs = []

        # 模式1: 跟A、B比较像 / 跟A比较像
        for m in re.finditer(r"跟(.{1,40}?)(?:比较像|差不多|很像|挺像|类似)", text):
            candidates = m.group(1)
            refs.extend(self._split_candidates(candidates))

        # 模式2: 像A和B一样 / 像A、B那样
        for m in re.finditer(r"像(.{1,40}?)(?:和|与|、|跟)(.{1,15}?)(?:一样|那样|似的)", text):
            refs.extend(self._split_candidates(m.group(1)))
            refs.extend(self._split_candidates(m.group(2)))

        # 模式3: 类似A的Y / 类似A
        for m in re.finditer(r"类似(.{1,20}?)(?:的|。|，|\s|$)", text):
            candidates = m.group(1)
            refs.extend(self._split_candidates(candidates))

        # 模式4: 参考A、B / 对标A、B
        for m in re.finditer(r"(?:参考|对标)(.{1,40}?)(?:。|，|$|\s)", text):
            candidates = m.group(1)
            refs.extend(self._split_candidates(candidates))

        # 模式5: A同类产品 / A竞品
        for m in re.finditer(r"(.{1,15}?)(?:同类产品|竞品|类似产品)", text):
            refs.extend(self._split_candidates(m.group(1)))

        # 清洗：去标点、空格、过滤垃圾
        cleaned = []
        for r in refs:
            r = self._clean_product_name(r)
            if r and r not in cleaned:
                cleaned.append(r)
        return cleaned[:10]

    def _split_candidates(self, text: str) -> list[str]:
        """分割中文并列表达：A、B、C → [A, B, C]；A和B → [A, B]；A以及B → [A, B]；A/B → [A, B]。"""
        # First split by common delimiters
        parts = re.split(r"[、,，]", text)
        # Further split parts that contain "和", "以及", "/"
        result = []
        for p in parts:
            p = p.strip()
            if not p:
                continue
            # Split by "以及" first (longer), then "和", then "/"
            subparts = re.split(r"以及", p)
            expanded = []
            for sp in subparts:
                sp = sp.strip()
                if not sp:
                    continue
                # Further split by "和"
                sp2 = re.split(r"和", sp)
                expanded2 = []
                for s2 in sp2:
                    s2 = s2.strip()
                    if not s2:
                        continue
                    # Split by "/"
                    expanded2.extend(re.split(r"/", s2))
                expanded.extend(expanded2)
            result.extend(expanded)
        return [r.strip() for r in result if r.strip()]

    def _clean_product_name(self, name: str) -> str:
        """清洗产品名称：去标点、去通用词、验证合法性。"""
        # 去首尾空白和标点
        name = name.strip().strip("，,。.、！!？?\"'\"''""''""''\"'\"''\"")
        name = name.strip()
        # 去掉"的"字结尾
        if name.endswith("的"):
            name = name[:-1]
        # Remove trailing suffixes that aren't part of the product name
        for suffix in ["的产品", "的App", "的应用", "的软件", "的平台", "的竞品"]:
            if name.endswith(suffix) and len(name) > len(suffix) + 1:
                name = name[:-len(suffix)]
        # 过滤掉明显不是产品名的内容
        garbage_patterns = [
            r"^[，,。.、\s]+$",           # 纯标点
            r"^可以.{0,20}$",             # "可以听音乐" 不是产品名
            r"^能够.{0,20}$",
            r"^一个$",                    # 太短或通用词
            r"^这个$", r"^那个$",
            r"^产品$", r"^应用$", r"^软件$", r"^平台$", r"^App$",
        ]
        for gp in garbage_patterns:
            if re.match(gp, name):
                return ""
        # 长度合法性：2-25字
        if len(name) < 2 or len(name) > 25:
            return ""
        return name

    def _generate_questions(self, industry, features, platforms, monetization):
        questions = []
        if not industry:
            questions.append("请明确产品所属的具体行业和品类")
        if not features:
            questions.append("请列举3-5个核心功能")
        if not platforms or platforms == ["iOS", "Android"]:
            questions.append("是否需要Web端或小程序？")
        if not monetization:
            questions.append("请问主要变现方式是什么？（广告/订阅/内购/免费增值）")
        if not questions:
            questions.append("请描述与竞品的主要差异点")
        return questions

    # ================================================================
    # Helpers
    # ================================================================

    def _av(self, value, attribution, evidence="", note=""):
        return AttributedValue(value=value, attribution=attribution, evidence=evidence, note=note)

    def _evidence(self, attr, text, field):
        if attr == Attribution.USER_STATED:
            return f"用户在输入中描述了{field}"
        elif attr == Attribution.MODEL_INFERRED:
            return f"基于行业特征推断{field}"
        return ""
