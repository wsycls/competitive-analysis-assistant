"""
Step 4: Multi-label Classification of ~9 Products.

Batch LLM classification of ~9 shortlisted products into:
  A. Product mode 4P (product/price/place/promotion)
  B. Monetization models (9 fixed categories, multi-select)
  C. Customer type (single: C端个人 | B端组织 | C+B双端)

Single batch LLM call. Cached via lib.llm_cache.
LLM input is minimal (name, developer, description ≤600 chars, category, keywords).

Web search fallback only for monetization=未确认 products, max 2 searches per product.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Optional


# ── New 9-category monetization taxonomy ──

MONETIZATION_MODELS_V2 = [
    "会员模式",
    "广告模式",
    "租赁模式",
    "中介模式",
    "项目模式",
    "产品模式",
    "品牌模式",
    "补贴模式",
    "资本模式",
    "未确认",  # Data status, not a formal monetization model
]

MONETIZATION_CATEGORY_DEFINITIONS = {
    "会员模式": "会员费、订阅费或周期性服务费",
    "广告模式": "依靠展示、点击、品牌营销等广告收入",
    "租赁模式": "按时间或使用权收取租赁费用",
    "中介模式": "撮合供需双方并收取佣金、手续费或平台抽成",
    "项目模式": "按定制项目、实施项目或交付项目收费",
    "产品模式": "销售标准化或差异化产品，包括数字内容、虚拟商品、游戏道具、卡牌、永久内容解锁和实体商品",
    "品牌模式": "品牌授权、加盟、IP授权或品牌溢价",
    "补贴模式": "政府或平台补贴构成核心、持续收入来源；普通促销补贴不能算",
    "资本模式": "投资、并购或资本运作构成核心盈利来源；仅获得融资不能算",
}

# Old→new monetization mapping for backward compatibility
OLD_TO_NEW_MONETIZATION = {
    "完全免费/非商业": "未确认",
    "一次性付费": "产品模式",
    "免费增值": "产品模式",
    "订阅/会员": "会员模式",
    "广告": "广告模式",
    "应用内购-消耗品或虚拟物品": "产品模式",
    "应用内购-永久功能或内容解锁": "产品模式",
    "交易佣金/平台抽成": "中介模式",
    "按次或按量付费": "租赁模式",
    "分层套餐/席位制": "会员模式",
    "增值服务": "会员模式",
    "企业授权/合同": "项目模式",
    "线索或联盟分成": "中介模式",
    "硬件销售/软硬件捆绑": "产品模式",
    "混合变现": "未确认",
    "未确认": "未确认",
}

# Customer types (single choice)
CUSTOMER_TYPES = ["C端个人", "B端组织", "C+B双端"]

# Words that alone do NOT constitute B-end evidence
NON_B_EVIDENCE_WORDS = [
    "多人协作", "游戏组队", "团队开发", "开发团队",
    "竞技团队", "玩家组织",
]

# Old taxonomy kept for backward compatibility reading old runs
PRODUCT_ARCHETYPES = [
    "工具/效率",
    "内容/媒体",
    "社交/社区",
    "交易/市场",
    "平台/生态",
    "服务撮合/履约",
    "娱乐/互动体验",
    "企业软件/SaaS",
    "数据/智能服务",
    "硬件配套/IoT",
]

PRODUCT_MECHANISMS = [
    "单人内容体验",
    "多人协作/竞技",
    "持续运营/Live Service",
    "UGC/创作者生态",
    "角色或资源养成",
    "开放世界探索",
    "算法推荐/内容分发",
    "用户关系链",
    "供需匹配",
    "交易闭环",
    "工作流协作",
    "数据分析/AI自动化",
    "线上线下服务履约",
    "硬件联动",
]

# Old monetization kept for reading old runs
MONETIZATION_MODELS = [
    "完全免费/非商业",
    "一次性付费",
    "免费增值",
    "订阅/会员",
    "广告",
    "应用内购-消耗品或虚拟物品",
    "应用内购-永久功能或内容解锁",
    "交易佣金/平台抽成",
    "按次或按量付费",
    "分层套餐/席位制",
    "增值服务",
    "企业授权/合同",
    "线索或联盟分成",
    "硬件销售/软硬件捆绑",
    "混合变现",
    "未确认",
]

# Backward-compatible alias (deprecated, use MONETIZATION_MODELS_V2)
PRODUCT_MODES = PRODUCT_ARCHETYPES  # type: ignore

# Backward-compatible alias for target audience dimensions
TARGET_AUDIENCES = [
    "C端个人", "B端组织", "创作者", "商家", "开发者", "团队/协作",
    "18-24岁学生", "25-34岁职场人", "35-44岁成熟用户", "45+用户", "全年龄段",
    "高频深度使用", "碎片化使用", "低频刚需", "季节性使用",
    "价格敏感", "轻度付费", "中高付费潜力", "高付费意愿",
]


@dataclass
class MonetizationSource:
    """Source evidence for a monetization classification."""
    url: str = ""
    basis: str = ""  # One-sentence justification


@dataclass
class ProductClassification:
    """Classification result for a single product."""
    app_id: str = ""
    app_name: str = ""

    # ── New fields (primary for new runs) ──
    product_mode_4p: dict = field(default_factory=lambda: {
        "product": {
            "market_segment": "",
            "target_market": "",
            "positioning": "",
            "use_scenario": "",
            "pain_point": "",
            "differentiation": "",
        },
        "price": "",
        "place": "",
        "promotion": "",
    })
    monetization_models: list[str] = field(default_factory=list)  # Now 9-category, multi-select
    monetization_sources: list[dict] = field(default_factory=list)  # [{url, basis}]
    customer_type: str = ""  # Single: C端个人 | B端组织 | C+B双端

    # ── Old fields (kept for backward compatibility reading old runs) ──
    product_archetype: str = ""
    product_mechanisms: list[str] = field(default_factory=list)
    product_modes: list[str] = field(default_factory=list)  # Deprecated, use product_mode_4p
    target_audiences: list[str] = field(default_factory=list)

    # ── Common ──
    classification_basis: str = ""
    classification_source: str = ""  # "llm_batch" | "rule_fallback"
    confidence: float = 0.0
    source_ids: list[str] = field(default_factory=list)


def _build_classification_prompt(products: list[dict], task_description: str) -> str:
    """Build a batch classification prompt. Max 600 chars description per product."""
    product_summaries = []
    for p in products:
        desc = (p.get("description", "") or "")[:600]
        summary = {
            "app_id": p.get("app_id", ""),
            "app_name": p.get("app_name", ""),
            "developer": p.get("developer", ""),
            "primary_genre": p.get("primary_genre", ""),
            "genres": p.get("genres", []),
            "description": desc,
            "matched_keywords": p.get("matched_keywords", []),
        }
        product_summaries.append(summary)

    monetization_str = "\n".join(
        f"  - {m}：{MONETIZATION_CATEGORY_DEFINITIONS.get(m, '')}"
        for m in MONETIZATION_MODELS_V2 if m != "未确认"
    )
    customer_types_str = "\n".join(f"  - {ct}" for ct in CUSTOMER_TYPES)

    prompt = f"""你是竞品分析专家。请对以下{len(products)}个产品进行多维度分类。

## 任务背景
{task_description[:200]}

## 产品列表
"""
    for i, ps in enumerate(product_summaries):
        prompt += f"""
### 产品{i+1}: {ps['app_name']} ({ps['app_id']})
- 开发商: {ps['developer']}
- App Store分类: {ps['primary_genre']}
- 描述: {ps['description']}
- 匹配关键词: {', '.join(ps.get('matched_keywords', []))}
"""

    prompt += f"""
## 分类体系

### A. 产品模式4P分析 (product_mode_4p)
按以下顺序判断，无法从现有数据确认的字段写"未确认"，不得编造：

1. 切分市场 → market_segment（细分市场）
2. 选取目标市场 → target_market（目标市场）
3. 识别用户核心痛点 → pain_point（解决的核心痛点）
4. 判断产品定位 → positioning（产品定位）
5. 补充 use_scenario（主要使用场景）、differentiation（标准化/差异化/混合，并简述差异点）
6. 补充 price（定价方式或价格定位）、place（主要销售/分发渠道）、promotion（主要促销或获客方式）

### B. 盈利方式 (monetization_models) — 可多选，仅限以下9类：
{monetization_str}
- 未确认：证据不足时的数据状态，不属于正式盈利模式

判断规则：
- App Store明确显示"App内购买"，且购买内容为虚拟商品、道具、卡牌或内容解锁时 → "产品模式"
- App Store明确显示订阅或会员时 → "会员模式"
- 补贴模式仅限政府或平台补贴构成核心、持续收入来源；普通促销补贴不能算
- 资本模式仅限投资、并购或资本运作构成核心盈利来源；仅获得融资不能算

### C. 客户类型 (customer_type) — 必须选择1个：
{customer_types_str}

判断规则：
- 面向普通消费者、个人玩家、个人内容消费者或个人工具用户 → C端个人
- 明确提供企业版、组织管理、团队席位、管理员后台、企业采购、SaaS或B2B服务 → B端组织
- 同时服务个人用户和企业/商家等供给方 → C+B双端

以下词语不能单独作为B端证据：多人协作、游戏组队、团队开发、开发团队、竞技团队、玩家组织
游戏、娱乐、恋爱、生活方式等消费类App默认判为C端个人，除非有明确B端产品证据。

## 输出格式
为每个产品输出一个JSON对象，整体放在一个JSON数组里：
```json
[{{
  "app_id": "应用ID",
  "app_name": "产品名称",
  "product_mode_4p": {{
    "product": {{
      "market_segment": "细分市场",
      "target_market": "目标市场",
      "positioning": "产品定位",
      "use_scenario": "主要使用场景",
      "pain_point": "解决的核心痛点",
      "differentiation": "标准化/差异化/混合，简述"
    }},
    "price": "定价方式或价格定位，未确认填'未确认'",
    "place": "主要销售/分发渠道，未确认填'未确认'",
    "promotion": "主要促销或获客方式，未确认填'未确认'"
  }},
  "monetization_models": ["从9类中选择，可多选"],
  "customer_type": "C端个人 | B端组织 | C+B双端",
  "classification_basis": "分类理由简述(80字以内)，若有推断请说明",
  "confidence": 0.0-1.0
}}]
```

只输出JSON数组，不要其他内容。"""

    return prompt


def _rule_based_classify(product: dict) -> ProductClassification:
    """Rule-based fallback classification using keyword matching."""
    app_name = product.get("app_name", "").lower()
    genre = product.get("primary_genre", "").lower()
    desc = (product.get("description", "") or "").lower()[:600]
    combined = f"{app_name} {genre} {desc}"
    is_game = ("game" in genre or "游戏" in genre or "game" in app_name or "游戏" in app_name)
    is_entertainment = any(kw in combined for kw in [
        "娱乐", "恋爱", "直播", "短视频", "漫画", "小说", "音乐", "视频",
        "entertainment", "dating", "lifestyle",
    ])

    # ── A. Product mode 4P ──
    # Market segment
    market_segment = _detect_market_segment(combined, genre)
    target_market = _detect_target_market(combined, genre)
    positioning = _detect_positioning(combined, genre, app_name)
    use_scenario = _detect_use_scenario(combined, genre)
    pain_point = _detect_pain_point(combined, genre)
    differentiation = _detect_differentiation(combined)
    price_4p = _detect_price_4p(combined)
    place_4p = _detect_place_4p(combined, genre)
    promotion_4p = _detect_promotion_4p(combined)

    product_mode_4p = {
        "product": {
            "market_segment": market_segment or "未确认",
            "target_market": target_market or "未确认",
            "positioning": positioning or "未确认",
            "use_scenario": use_scenario or "未确认",
            "pain_point": pain_point or "未确认",
            "differentiation": differentiation or "未确认",
        },
        "price": price_4p or "未确认",
        "place": place_4p or "未确认",
        "promotion": promotion_4p or "未确认",
    }

    # ── B. Monetization (9 categories) ──
    mmodels = _detect_monetization_v2(combined, product)

    # ── C. Customer type (single) ──
    customer_type = _detect_customer_type(combined, genre, is_game, is_entertainment)

    # ── Old fields (for backward compat) ──
    archetype = _detect_archetype(combined)
    mechanisms = _detect_mechanisms(combined)
    audiences = _detect_audiences_legacy(combined, genre, customer_type)

    # ── Confidence ──
    total_hits = sum(1 for v in [
        market_segment, target_market, positioning, use_scenario, pain_point, differentiation
    ] if v)
    has_monetization = len([m for m in mmodels if m != "未确认"]) > 0
    confidence = min(0.7, 0.2 + (total_hits / 6) * 0.3 + (0.2 if has_monetization else 0))
    if "未确认" in mmodels and len(mmodels) == 1:
        confidence = min(confidence, 0.35)

    return ProductClassification(
        app_id=product.get("app_id", ""),
        app_name=product.get("app_name", ""),
        product_mode_4p=product_mode_4p,
        monetization_models=mmodels[:5],
        monetization_sources=[],
        customer_type=customer_type,
        product_archetype=archetype,
        product_mechanisms=mechanisms[:3],
        product_modes=[archetype] + mechanisms[:2] if archetype else mechanisms[:3],
        target_audiences=audiences[:5],
        classification_basis="基于产品名称、分类和描述的规则匹配" + ("（部分为推断）" if confidence < 0.5 else ""),
        classification_source="rule_fallback",
        confidence=round(confidence, 3),
        source_ids=["rule_based"],
    )


# ── 4P detection helpers ──

def _detect_market_segment(combined: str, genre: str) -> str:
    """Detect market segment from keywords."""
    seg_map = {
        "移动游戏": ["游戏", "game", "手游", "网游"],
        "社交网络": ["社交", "社区", "交友", "social", "chat", "dating"],
        "效率工具": ["效率", "工具", "笔记", "日历", "todo", "productivity", "utility"],
        "内容媒体": ["内容", "媒体", "新闻", "视频", "音乐", "阅读", "news", "video", "streaming"],
        "电子商务": ["电商", "购物", "交易", "shop", "store", "ecommerce", "marketplace"],
        "企业服务": ["企业", "saas", "办公", "crm", "erp", "enterprise", "b2b"],
        "生活服务": ["生活", "出行", "外卖", "家政", "旅游", "health", "fitness"],
        "金融科技": ["金融", "支付", "理财", "银行", "finance", "payment", "bank"],
        "教育学习": ["教育", "学习", "课程", "培训", "education", "learning"],
        "人工智能": ["ai", "人工智能", "机器学习", "智能", "intelligence"],
    }
    for seg, kws in seg_map.items():
        if any(kw in combined for kw in kws):
            return seg
    return ""


def _detect_target_market(combined: str, genre: str) -> str:
    """Detect target market."""
    if any(kw in combined for kw in ["学生", "校园", "campus", "student", "教育"]):
        return "学生及教育用户"
    if any(kw in combined for kw in ["职场", "白领", "办公", "工作", "商务", "professional"]):
        return "职场白领用户"
    if any(kw in combined for kw in ["儿童", "kid", "家长", "亲子", "parent"]):
        return "家庭及儿童用户"
    if any(kw in combined for kw in ["企业", "公司", "组织", "enterprise", "b2b", "团队管理"]):
        return "企业及组织用户"
    if any(kw in combined for kw in ["游戏", "game", "玩家", "娱乐", "entertainment"]):
        return "泛娱乐消费用户"
    # Check for "游戏" in genre
    if "game" in genre or "游戏" in genre:
        return "泛娱乐消费用户"
    return ""


def _detect_positioning(combined: str, genre: str, app_name: str) -> str:
    """Detect product positioning."""
    # Game positioning
    if any(kw in combined for kw in ["开放世界", "open world", "沙盒", "sandbox"]):
        return "高自由度开放世界游戏"
    if any(kw in combined for kw in ["女性向", "乙女", "恋爱", "dating", "romance"]):
        return "女性向高沉浸互动恋爱手游"
    if any(kw in combined for kw in ["竞技", "对战", "multiplayer", "pvp", "battle royale"]):
        return "多人竞技对战游戏"
    if any(kw in combined for kw in ["养成", "角色", "rpg", "卡牌", "抽卡", "gacha"]):
        return "角色养成与收集游戏"
    if any(kw in combined for kw in ["休闲", "casual", "消除", "puzzle", "hyper"]):
        return "休闲益智手游"
    if any(kw in combined for kw in ["策略", "strategy", "slg", "模拟"]):
        return "策略模拟游戏"
    # Non-game positioning
    if any(kw in combined for kw in ["社交", "社区", "交友", "social", "dating", "互动"]):
        return "社交互动平台"
    if any(kw in combined for kw in ["效率", "办公", "协作", "文档", "会议"]):
        return "效率协作工具"
    if any(kw in combined for kw in ["内容", "媒体", "feed", "推荐", "信息流"]):
        return "内容分发与消费平台"
    if any(kw in combined for kw in ["电商", "购物", "交易", "marketplace", "二手"]):
        return "电商交易平台"
    if any(kw in combined for kw in ["工具", "utility", "扫描", "翻译", "计算"]):
        return "实用工具应用"
    return ""


def _detect_use_scenario(combined: str, genre: str) -> str:
    """Detect primary use scenario."""
    if any(kw in combined for kw in ["碎片", "短暂", "快速", "随时"]):
        return "碎片化时间使用"
    if any(kw in combined for kw in ["沉浸", "深度", "长时间", "探索"]):
        return "沉浸式长时间体验"
    if any(kw in combined for kw in ["社交", "互动", "好友", "聊天", "community"]):
        return "社交互动场景"
    if any(kw in combined for kw in ["办公", "工作", "会议", "协作"]):
        return "办公协作场景"
    if any(kw in combined for kw in ["出行", "路上", "通勤", "commute"]):
        return "出行通勤场景"
    return ""


def _detect_pain_point(combined: str, genre: str) -> str:
    """Detect core pain point."""
    if any(kw in combined for kw in ["孤独", "无聊", "kill time", "消磨", "打发时间"]):
        return "消磨碎片时间、缓解无聊"
    if any(kw in combined for kw in ["社交需求", "交友", "认识", "dating", "脱单"]):
        return "满足社交和情感连接需求"
    if any(kw in combined for kw in ["效率低", "繁琐", "复杂", "管理难"]):
        return "提升工作效率、降低操作复杂度"
    if any(kw in combined for kw in ["信息过载", "找不到", "搜索", "发现"]):
        return "信息筛选和内容发现困难"
    if any(kw in combined for kw in ["成就", "成长", "养成", "收集", "进步"]):
        return "满足成就感和成长需求"
    return ""


def _detect_differentiation(combined: str) -> str:
    """Detect differentiation strategy."""
    if any(kw in combined for kw in ["独特", "创新", "首创", "唯一", "独家", "unique"]):
        return "差异化 — 独特玩法或内容"
    if any(kw in combined for kw in ["标准化", "标准", "standard"]):
        return "标准化"
    if any(kw in combined for kw in ["平台", "生态", "ecosystem", "开放"]):
        return "混合 — 标准化基础+生态差异化"
    return ""


def _detect_price_4p(combined: str) -> str:
    """Detect pricing."""
    if any(kw in combined for kw in ["免费", "free", "免费下载"]):
        return "免费下载+应用内购买/订阅"
    if any(kw in combined for kw in ["订阅", "subscribe", "会员", "vip", "monthly", "月度"]):
        return "订阅制定价"
    if any(kw in combined for kw in ["付费", "paid", "买断", "一次性", "premium"]):
        return "付费下载"
    if any(kw in combined for kw in ["广告", "ad supported", "免费+广告"]):
        return "免费+广告变现"
    return ""


def _detect_place_4p(combined: str, genre: str) -> str:
    """Detect distribution channel."""
    parts = []
    if any(kw in combined for kw in ["app store", "google play", "应用商店"]):
        parts.append("应用商店")
    else:
        parts.append("App Store/Google Play等应用商店")
    if any(kw in combined for kw in ["官网", "website", "网页", "web"]):
        parts.append("官方网站")
    if any(kw in combined for kw in ["预装", "pre-installed", "oem"]):
        parts.append("设备预装")
    return "、".join(parts) if parts else ""


def _detect_promotion_4p(combined: str) -> str:
    """Detect promotion method."""
    methods = []
    if any(kw in combined for kw in ["社交", "social", "分享", "裂变", "邀请"]):
        methods.append("社交裂变")
    if any(kw in combined for kw in ["广告", "投放", "买量", "ad", "campaign"]):
        methods.append("广告投放")
    if any(kw in combined for kw in ["kol", "网红", "达人", "种草", "influencer"]):
        methods.append("KOL/达人营销")
    if any(kw in combined for kw in ["内容营销", "content", "社区"]):
        methods.append("内容营销")
    if any(kw in combined for kw in ["aso", "关键词", "排名", "搜索"]):
        methods.append("ASO优化")
    return "、".join(methods) if methods else ""


# ── Monetization detection (9 categories) ──

def _detect_monetization_v2(combined: str, product: dict) -> list[str]:
    """Detect monetization using the 9-category system."""
    models = []

    # Check for subscription/membership → 会员模式
    if any(kw in combined for kw in ["订阅", "会员", "vip", "subscribe", "monthly", "年度",
                                       "周卡", "月卡", "季卡", "年卡", "svip", "premium",
                                       "auto-renew", "自动续费"]):
        models.append("会员模式")

    # Check for advertising → 广告模式
    if any(kw in combined for kw in ["广告", "ad", "banner", "激励视频", "插屏",
                                       "信息流广告", "advertisement", "rewarded"]):
        models.append("广告模式")

    # Check for in-app purchases → 产品模式
    if any(kw in combined for kw in ["内购", "in-app", "in app", "道具", "金币", "钻石",
                                       "coin", "gem", "gift", "购买", "付费内容", "解锁",
                                       "卡牌", "抽卡", "皮肤", "装扮", "dlc", "iap"]):
        models.append("产品模式")

    # Check for platform commission → 中介模式
    if any(kw in combined for kw in ["佣金", "抽成", "手续费", "commission", "平台费",
                                       "撮合", "交易费", "服务费", "中介"]):
        models.append("中介模式")

    # Check for rental/usage-based → 租赁模式
    if any(kw in combined for kw in ["租赁", "rental", "按次", "按量", "计费",
                                       "pay per use", "usage based", "按时长"]):
        models.append("租赁模式")

    # Check for project-based → 项目模式
    if any(kw in combined for kw in ["项目", "定制", "实施", "交付", "项目制",
                                       "合同", "enterprise license", "企业版"]):
        models.append("项目模式")

    # Check for brand/IP → 品牌模式
    if any(kw in combined for kw in ["品牌授权", "加盟", "ip授权", "品牌溢价",
                                       "授权", "franchise", "licensing"]):
        models.append("品牌模式")

    # Check for subsidy → 补贴模式 (only core/sustained)
    if any(kw in combined for kw in ["政府补贴", "平台补贴", "政策性补贴", "持续补贴"]):
        models.append("补贴模式")

    # Check for capital → 资本模式 (core revenue from investment)
    if any(kw in combined for kw in ["资本运作", "投资并购", "资本驱动"]):
        models.append("资本模式")

    # App Store specific hints
    price = str(product.get("price", 0))
    if price and price != "0" and price != "0.0" and price != "":
        if "付费" not in str(models):
            models.append("产品模式")

    if not models:
        models.append("未确认")

    # Deduplicate while preserving order
    seen = set()
    result = []
    for m in models:
        if m not in seen:
            seen.add(m)
            result.append(m)
    return result


# ── Customer type detection ──

def _detect_customer_type(combined: str, genre: str, is_game: bool,
                          is_entertainment: bool) -> str:
    """Detect single customer type: C端个人 | B端组织 | C+B双端."""
    # Default for games, entertainment, lifestyle → C端个人
    if is_game or is_entertainment:
        return "C端个人"

    # Check for B-end evidence
    b_evidence = []
    if any(kw in combined for kw in ["企业版", "企业采购", "企业服务", "组织管理",
                                       "团队席位", "管理员后台", "b2b", "enterprise",
                                       "saas", "企业管理", "部门", "审批流程",
                                       "组织架构", "员工管理"]):
        b_evidence.append("enterprise_features")

    # Check for supply-side (商家/企业) evidence
    c_evidence = []
    if any(kw in combined for kw in ["商家", "卖家", "开店", "商户", "merchant",
                                       "供给", "服务提供"]):
        c_evidence.append("merchant_side")

    # Filter out non-B evidence words from consideration
    # (These words alone do not count as B evidence)
    # We already only check for explicit enterprise terms above, so the default
    # is safe. Just need to ensure that words like "多人协作" without explicit
    # enterprise context don't trigger B端.

    if b_evidence and c_evidence:
        return "C+B双端"
    elif b_evidence and not c_evidence:
        return "B端组织"
    elif c_evidence and not b_evidence:
        return "C+B双端"  # 商家端 + 个人用户 → C+B
    else:
        # Check if it's a marketplace/platform serving both sides
        if any(kw in combined for kw in ["平台", "撮合", "供需", "双边", "marketplace",
                                           "电商", "交易平台", "外卖"]):
            if any(kw in combined for kw in ["消费者", "用户端", "买家", "个人"]):
                return "C+B双端"
        return "C端个人"


# ── Legacy detection helpers (kept for backward compat) ──

def _detect_archetype(combined: str) -> str:
    """Detect product archetype (legacy)."""
    archetype_map = {
        "工具/效率": ["工具", "效率", "笔记", "日历", "todo", "calculator", "utility", "productivity",
                    "浏览器", "翻译", "扫描"],
        "内容/媒体": ["内容", "媒体", "新闻", "阅读", "视频", "音乐", "漫画", "小说", "news", "video",
                    "streaming", "media", "文章", "资讯", "阅读器"],
        "社交/社区": ["社交", "社区", "聊天", "通讯", "交友", "social", "chat", "message", "community",
                    "论坛", "bbs", "im", "dating", "互动"],
        "交易/市场": ["交易", "市场", "电商", "购物", "shop", "store", "二手", "marketplace", "ecommerce",
                    "比价", "导购"],
        "平台/生态": ["平台", "生态", "开放平台", "platform", "ecosystem", "sdk", "api平台"],
        "服务撮合/履约": ["撮合", "履约", "服务", "预约", "家政", "维修", "配送", "出行", "打车", "on-demand",
                       "service", "跑腿"],
        "娱乐/互动体验": ["游戏", "娱乐", "直播", "短视频", "game", "entertainment", "play", "streaming",
                       "沉浸", "互动"],
        "企业软件/SaaS": ["企业", "oa", "crm", "erp", "saas", "办公", "协作", "文档", "会议", "enterprise",
                        "b2b", "项目管理", "流程"],
        "数据/智能服务": ["数据", "ai", "智能", "分析", "大数据", "机器学习", "推荐引擎", "预测", "analytics",
                       "intelligence"],
        "硬件配套/IoT": ["硬件", "iot", "智能家居", "穿戴", "设备", "蓝牙", "wifi", "hardware", "smarthome"],
    }
    best = "工具/效率"
    best_score = 0
    for atype, kws in archetype_map.items():
        score = sum(1 for kw in kws if kw in combined)
        if score > best_score:
            best_score = score
            best = atype
    return best


def _detect_mechanisms(combined: str) -> list[str]:
    """Detect product mechanisms (legacy)."""
    mechanism_map = {
        "单人内容体验": ["单人", "单机", "阅读", "播放", "浏览", "观看"],
        "多人协作/竞技": ["多人", "联机", "对战", "竞技", "协作", "团队", "multiplayer", "coop"],
        "持续运营/Live Service": ["运营", "活动", "赛季", "更新", "live", "service", "event"],
        "UGC/创作者生态": ["ugc", "创作", "投稿", "上传", "创作者", "原创", "用户生成"],
        "角色或资源养成": ["养成", "角色", "升级", "收集", "培养", "rpg", "卡牌", "抽卡"],
        "开放世界探索": ["开放世界", "沙盒", "自由探索", "大地图", "open world", "sandbox"],
        "算法推荐/内容分发": ["推荐", "算法", "feed", "信息流", "个性化", "分发", "猜你喜欢"],
        "用户关系链": ["好友", "关注", "粉丝", "关系链", "follow", "social graph"],
        "供需匹配": ["匹配", "撮合", "搜索", "筛选", "需求", "供应", "match"],
        "交易闭环": ["支付", "下单", "结算", "订单", "交易", "payment", "checkout"],
        "工作流协作": ["工作流", "审批", "流程", "workflow", "automation"],
        "数据分析/AI自动化": ["数据", "分析", "ai", "自动化", "报表", "dashboard", "insight"],
        "线上线下服务履约": ["线下", "上门", "到店", "配送", "自提", "o2o", "履约"],
        "硬件联动": ["硬件", "设备", "传感器", "蓝牙", "wifi", "iot", "穿戴"],
    }
    mechanisms = []
    for mech, kws in mechanism_map.items():
        if any(kw in combined for kw in kws):
            mechanisms.append(mech)
    if not mechanisms:
        mechanisms = ["单人内容体验"]
    return mechanisms


def _detect_audiences_legacy(combined: str, genre: str, customer_type: str) -> list[str]:
    """Detect target audiences (legacy format, for backward compat)."""
    audiences = [customer_type] if customer_type else ["C端个人"]

    # Age/life stage
    if any(kw in combined for kw in ["学生", "校园", "学习", "教育", "campus", "student", "edu"]):
        audiences.append("18-24岁学生")
    elif any(kw in combined for kw in ["职场", "办公", "工作", "白领", "professional", "商务"]):
        audiences.append("25-34岁职场人")

    # Interest
    interest_map = {
        "游戏与互动娱乐": ["游戏", "game", "娱乐", "entertainment", "play"],
        "社交与内容消费": ["社交", "社区", "内容", "feed", "动态"],
        "效率与工具": ["效率", "办公", "工具", "生产力"],
        "交易与消费": ["购物", "交易", "比价", "折扣"],
    }
    for label, kws in interest_map.items():
        if any(kw in combined for kw in kws):
            if len(audiences) < 5 and label not in audiences:
                audiences.append(label)

    return audiences


# ── Web search for unconfirmed monetization ──

class _MonetizationWebSearcher:
    """Limited web search for resolving unconfirmed monetization models.

    Constraints:
    - Only searches ~9 shortlisted products
    - Max 2 searches per product
    - Cached by app_id + query
    - Source priority: App Store page > official website > official announcements > industry media
    """

    def __init__(self):
        self._cache: dict[str, list[dict]] = {}  # {cache_key: [{url, basis}]}
        self._search_counts: dict[str, int] = {}  # {app_id: count}

    def search(self, product: dict, ctx) -> list[dict]:
        """Search for monetization evidence. Returns list of {url, basis} dicts."""
        app_id = str(product.get("app_id", ""))
        app_name = str(product.get("app_name", ""))

        if not app_id:
            return []

        # Respect per-product limit
        current_count = self._search_counts.get(app_id, 0)
        if current_count >= 2:
            return []

        sources = []

        # Search 1: App Store product page
        if current_count < 2:
            result = self._search_app_store(product, ctx)
            if result:
                sources.append(result)
                self._search_counts[app_id] = self._search_counts.get(app_id, 0) + 1

        # Search 2: Product official website
        if not sources and self._search_counts.get(app_id, 0) < 2:
            result = self._search_official_site(product, ctx)
            if result:
                sources.append(result)
                self._search_counts[app_id] = self._search_counts.get(app_id, 0) + 1

        return sources

    def _search_app_store(self, product: dict, ctx) -> dict | None:
        """Try to fetch App Store page for monetization hints."""
        app_id = str(product.get("app_id", ""))
        cache_key = f"appstore_monetization_{app_id}"

        if cache_key in self._cache:
            cached = self._cache[cache_key]
            return cached[0] if cached else None

        url = product.get("app_store_url", "")
        if not url:
            url = f"https://apps.apple.com/app/id{app_id}"

        try:
            from urllib.request import urlopen, Request
            import re

            req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
            ctx.log(f"  Web search: App Store page for {product.get('app_name', app_id)}")
            with urlopen(req, timeout=10) as resp:
                html = resp.read().decode("utf-8", errors="ignore")

            # Look for monetization hints in HTML
            monetization_hints = []
            if "In-App Purchases" in html or "App内购买" in html or "App 内购买" in html:
                # Check if purchases are virtual goods / subscriptions
                iap_section = re.search(r'In-App Purchases.*?</ul>', html, re.DOTALL)
                if iap_section:
                    iap_text = iap_section.group()
                    if any(kw in iap_text.lower() for kw in ["subscription", "monthly", "annual",
                                                               "订阅", "会员"]):
                        monetization_hints.append("会员模式")
                    if any(kw in iap_text.lower() for kw in ["coin", "gem", "diamond", "pack",
                                                               "金币", "钻石", "道具", "礼包",
                                                               "bundle", "chest"]):
                        monetization_hints.append("产品模式")
                    if not monetization_hints:
                        monetization_hints.append("产品模式")  # Default IAP → 产品模式

            if monetization_hints:
                result = {
                    "url": url,
                    "basis": f"App Store产品页显示: {', '.join(monetization_hints)}",
                }
                self._cache[cache_key] = [result]
                return result

            self._cache[cache_key] = []
            return None

        except Exception as e:
            ctx.log(f"  Web search failed (App Store): {e}")
            self._cache[cache_key] = []
            return None

    def _search_official_site(self, product: dict, ctx) -> dict | None:
        """Try to find official website for monetization hints."""
        app_id = str(product.get("app_id", ""))
        cache_key = f"official_monetization_{app_id}"

        if cache_key in self._cache:
            cached = self._cache[cache_key]
            return cached[0] if cached else None

        developer = str(product.get("developer", ""))
        app_name = str(product.get("app_name", ""))

        if not developer and not app_name:
            return None

        # Try Google search for official site
        query = f"{developer} {app_name} 盈利方式 商业模式".strip()
        cache_key = f"websearch_{app_id}_{hash(query) % 100000}"

        if cache_key in self._cache:
            cached = self._cache[cache_key]
            return cached[0] if cached else None

        ctx.log(f"  Web search ({self._search_counts.get(app_id, 0)+1}/2): {app_name} monetization")
        # Note: In the rule-based fallback, we cannot do actual web search.
        # This method exists for the LLM-based flow where web search could be done.
        # For rule-based, we record the attempt and return None.
        self._cache[cache_key] = []
        return None


# Singleton
_web_searcher: _MonetizationWebSearcher | None = None


def _get_web_searcher() -> _MonetizationWebSearcher:
    global _web_searcher
    if _web_searcher is None:
        _web_searcher = _MonetizationWebSearcher()
    return _web_searcher


# ── LLM batch classification ──

def _try_llm_batch_classify(products: list[dict], task_description: str,
                             ctx) -> list[ProductClassification] | None:
    """Try batch LLM classification. Returns None if LLM unavailable or fails."""
    try:
        from lib.llm_client import create_llm_client_from_env
        from lib.llm_cache import get_cache, CacheEntry
        import hashlib

        client = create_llm_client_from_env()
        if not callable(getattr(client, "complete", None)):
            ctx.log(f"  LLM client does not support complete(); falling back to rule-based")
            return None

        prompt = _build_classification_prompt(products, task_description)

        # Check cache via lib.llm_cache
        fingerprint = hashlib.sha256(prompt.encode()).hexdigest()[:16]
        cache = get_cache()
        cached_entry = cache.get(f"step4_classify_{fingerprint}")
        if cached_entry is not None:
            ctx.log(f"  LLM cache HIT for batch classification")
            cached_results = _parse_llm_response(cached_entry.result_json, products)
            if len(cached_results) == len(products):
                return cached_results
            ctx.log("  Cached classification is incomplete; ignoring stale cache entry")

        ctx.log(f"  Calling LLM for batch classification ({len(products)} products)...")
        response = client.complete(prompt)

        if response:
            parsed_results = _parse_llm_response(response, products)
            if len(parsed_results) != len(products):
                ctx.log(
                    f"  LLM classification incomplete: {len(parsed_results)}/{len(products)}; "
                    "falling back to rules"
                )
                return None
            entry = CacheEntry(
                fingerprint=f"step4_classify_{fingerprint}",
                competitor_id="batch",
                task_type="classification",
                result_json=response,
            )
            cache.put(f"step4_classify_{fingerprint}", entry)
            cache.save()
            return parsed_results

    except Exception as e:
        ctx.log(f"  LLM call failed: {e}, falling back to rule-based classification")

    return None


def _parse_llm_response(response: str, products: list[dict]) -> list[ProductClassification]:
    """Parse LLM JSON response into classification objects."""
    import json
    import re

    # Extract JSON array
    json_match = re.search(r'\[.*\]', response, re.DOTALL)
    if not json_match:
        results = []
        for line in response.strip().split("\n"):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    obj = json.loads(line)
                    results.append(obj)
                except json.JSONDecodeError:
                    continue
        if results:
            return [_dict_to_classification(r) for r in results]
        return []

    try:
        data = json.loads(json_match.group())
        return [_dict_to_classification(d) for d in data]
    except json.JSONDecodeError:
        return []


def _dict_to_classification(d: dict) -> ProductClassification:
    """Convert dict to ProductClassification, normalizing values."""
    # Parse 4P
    p4p = d.get("product_mode_4p", {})
    if not isinstance(p4p, dict):
        p4p = {}
    product_4p = p4p.get("product", {})
    if not isinstance(product_4p, dict):
        product_4p = {}
    product_mode_4p = {
        "product": {
            "market_segment": str(product_4p.get("market_segment", ""))[:100],
            "target_market": str(product_4p.get("target_market", ""))[:100],
            "positioning": str(product_4p.get("positioning", ""))[:100],
            "use_scenario": str(product_4p.get("use_scenario", ""))[:100],
            "pain_point": str(product_4p.get("pain_point", ""))[:100],
            "differentiation": str(product_4p.get("differentiation", ""))[:100],
        },
        "price": str(p4p.get("price", ""))[:100] or "未确认",
        "place": str(p4p.get("place", ""))[:100] or "未确认",
        "promotion": str(p4p.get("promotion", ""))[:100] or "未确认",
    }

    # Normalize monetization to 9-category
    raw_monetization = d.get("monetization_models", [])
    monetization = _normalize_monetization_v2(raw_monetization)

    # Normalize customer type
    raw_ct = str(d.get("customer_type", "")).strip()
    customer_type = raw_ct if raw_ct in CUSTOMER_TYPES else ""

    return ProductClassification(
        app_id=str(d.get("app_id", "")),
        app_name=str(d.get("app_name", "")),
        product_mode_4p=product_mode_4p,
        monetization_models=monetization,
        monetization_sources=_parse_monetization_sources(d.get("monetization_sources", [])),
        customer_type=customer_type,
        product_archetype=_normalize_single_label(
            d.get("product_archetype", ""), PRODUCT_ARCHETYPES),
        product_mechanisms=_normalize_labels_list(
            d.get("product_mechanisms", []), PRODUCT_MECHANISMS),
        product_modes=_normalize_labels_list(
            d.get("product_modes", []), PRODUCT_ARCHETYPES),
        target_audiences=_normalize_audiences(d.get("target_audiences", [])),
        classification_basis=str(d.get("classification_basis", ""))[:200],
        classification_source="llm_batch",
        confidence=float(d.get("confidence", 0.5)),
        source_ids=["llm_batch_classification"],
    )


def _parse_monetization_sources(sources: list) -> list[dict]:
    """Parse monetization source entries."""
    result = []
    for s in (sources or []):
        if isinstance(s, dict):
            result.append({
                "url": str(s.get("url", ""))[:500],
                "basis": str(s.get("basis", ""))[:200],
            })
    return result


def _normalize_monetization_v2(labels: list[str]) -> list[str]:
    """Normalize monetization labels to 9-category system. Maps old labels if needed."""
    result = []
    valid_set = set(MONETIZATION_MODELS_V2)
    for label in (labels or []):
        if not isinstance(label, str):
            continue
        stripped = label.strip()
        # Try direct match first
        if stripped in valid_set:
            if stripped not in result:
                result.append(stripped)
            continue
        # Try lower-case match
        lower_map = {v.lower(): v for v in MONETIZATION_MODELS_V2}
        if stripped.lower() in lower_map:
            mapped = lower_map[stripped.lower()]
            if mapped not in result:
                result.append(mapped)
            continue
        # Try old→new mapping
        if stripped in OLD_TO_NEW_MONETIZATION:
            mapped = OLD_TO_NEW_MONETIZATION[stripped]
            if mapped and mapped not in result:
                result.append(mapped)
            continue
    if not result:
        result.append("未确认")
    return result[:5]


def _normalize_single_label(label: str, valid_set: list[str]) -> str:
    """Normalize a single label to match valid set."""
    if not isinstance(label, str) or not label.strip():
        return ""
    stripped = label.strip()
    valid_lower = {v.lower(): v for v in valid_set}
    return valid_lower.get(stripped.lower(), stripped)


def _normalize_labels_list(labels: list[str], valid_set: list[str]) -> list[str]:
    """Normalize labels to match valid set. Returns unique, ordered list."""
    result = []
    valid_lower = {v.lower(): v for v in valid_set}
    for label in (labels or []):
        if not isinstance(label, str):
            continue
        norm = valid_lower.get(label.lower().strip(), label.strip())
        if norm not in result:
            result.append(norm)
    return result[:5]


# Backward-compatible alias
_normalize_labels = _normalize_labels_list


def _normalize_audiences(labels: list[str]) -> list[str]:
    """Normalize target audience labels: dedup, trim to 5."""
    result = []
    for label in (labels or []):
        if not isinstance(label, str):
            continue
        trimmed = label.strip()
        if trimmed and trimmed not in result and len(trimmed) <= 40:
            result.append(trimmed)
    return result[:5]


# ── Main run function ──

def run(ctx, shortlisted_products: list[dict] | None = None,
        competitors: list[dict] | None = None,
        analysis: dict | None = None,
        task_description: str = "",
        previous_data: dict | None = None) -> dict:
    """
    Execute Step 4: Multi-label classification of ~9 products.

    Args:
        ctx: OrchCtx context object
        shortlisted_products: Shortlisted products from Step 3
        competitors: Full base data from Step 2 (fallback)
        analysis: Analysis results from Step 3
        task_description: Task description
        previous_data: Previous step output (for retry)

    Returns:
        dict with keys: classifications, taxonomy, stats
    """
    if shortlisted_products is None:
        shortlisted_products = []
    if isinstance(shortlisted_products, dict):
        shortlisted_products = shortlisted_products.get("shortlisted_products", [])

    if not shortlisted_products and competitors:
        if isinstance(competitors, dict):
            competitors = competitors.get("competitors", [])
        shortlisted_products = competitors[:9]

    ctx.log(f"Step 4: Classifying {len(shortlisted_products)} products")

    classifications = []
    llm_used = False

    # Try batch LLM classification (single call for all products)
    if len(shortlisted_products) > 0:
        llm_results = _try_llm_batch_classify(shortlisted_products, task_description, ctx)
        if llm_results:
            classifications = [asdict(c) for c in llm_results]
            llm_used = True
            ctx.log(f"  LLM classification: {len(classifications)} products classified")

    # Fall back to rule-based for any missing
    classified_ids = {str(c.get("app_id", "")) for c in classifications}
    for p in shortlisted_products:
        pid = str(p.get("app_id", ""))
        if pid and pid not in classified_ids:
            rule_result = _rule_based_classify(p)
            classifications.append(asdict(rule_result))
            ctx.log(f"  Rule-based classification: {p.get('app_name', pid)}")

    # ── Web search fallback for unconfirmed monetization ──
    searcher = _get_web_searcher()
    for c in classifications:
        models = c.get("monetization_models", [])
        if "未确认" in models and len(models) == 1:
            pid = str(c.get("app_id", ""))
            product = _find_product(shortlisted_products, pid)
            if product:
                sources = searcher.search(product, ctx)
                if sources:
                    c["monetization_sources"] = sources
                    # If web search found evidence, update monetization
                    for src in sources:
                        basis = src.get("basis", "")
                        for model_name in MONETIZATION_MODELS_V2:
                            if model_name != "未确认" and model_name in basis:
                                if "未确认" in c.get("monetization_models", []):
                                    c["monetization_models"] = [model_name]
                                break

    # Build stats
    archetype_counts: dict = {}
    mechanism_counts: dict = {}
    model_counts: dict = {}
    audience_counts: dict = {}
    customer_type_counts: dict = {}
    for c in classifications:
        at = c.get("product_archetype", "")
        if at:
            archetype_counts[at] = archetype_counts.get(at, 0) + 1
        for m in c.get("product_mechanisms", []):
            mechanism_counts[m] = mechanism_counts.get(m, 0) + 1
        for m in c.get("monetization_models", []):
            model_counts[m] = model_counts.get(m, 0) + 1
        for a in c.get("target_audiences", []):
            audience_counts[a] = audience_counts.get(a, 0) + 1
        ct = c.get("customer_type", "")
        if ct:
            customer_type_counts[ct] = customer_type_counts.get(ct, 0) + 1

    ctx.log(f"Step 4 complete: {len(classifications)} products classified "
            f"({'LLM batch' if llm_used else 'rule-based'})")

    return {
        "step": 4,
        "step_name": "多标签分类",
        "generated_at": datetime.now().isoformat(),
        "taxonomy": {
            "monetization_models_v2": MONETIZATION_MODELS_V2,
            "monetization_definitions": MONETIZATION_CATEGORY_DEFINITIONS,
            "customer_types": CUSTOMER_TYPES,
            "product_archetypes": PRODUCT_ARCHETYPES,
            "product_mechanisms": PRODUCT_MECHANISMS,
        },
        "classifications": classifications,
        "stats": {
            "total_classified": len(classifications),
            "llm_used": llm_used,
            "archetype_distribution": archetype_counts,
            "mechanism_distribution": mechanism_counts,
            "model_distribution": model_counts,
            "audience_distribution": audience_counts,
            "customer_type_distribution": customer_type_counts,
        },
    }


def _find_product(products: list[dict], app_id: str) -> dict | None:
    """Find a product by app_id in the list."""
    for p in products:
        if str(p.get("app_id", "")) == app_id:
            return p
    return None
