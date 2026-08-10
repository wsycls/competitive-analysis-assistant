"""
Query planner: generates search queries for market analysis topics.

Transforms high-level analysis needs into specific retrievable queries.
"""
from __future__ import annotations


# Standard market analysis topics and their search queries
MARKET_TOPICS = {
    "market_size": {
        "label": "市场规模",
        "queries": [
            "市场规模 营收 收入 规模",
            "市场总量 行业规模 年收入",
            "TAM SAM SOM 市场规模",
        ],
    },
    "growth_rate": {
        "label": "增长率/CAGR",
        "queries": [
            "增长率 CAGR 同比增长",
            "年增长率 复合增长率 增速",
        ],
    },
    "user_scale": {
        "label": "用户规模和活跃度",
        "queries": [
            "用户规模 MAU DAU 月活跃用户",
            "日活跃用户 注册用户 渗透率",
            "用户增长 新增用户 留存率",
        ],
    },
    "user_profile": {
        "label": "用户画像",
        "queries": [
            "用户画像 年龄 性别 地域 收入",
            "用户特征 消费习惯 使用场景",
            "用户行为 偏好 兴趣",
        ],
    },
    "market_trends": {
        "label": "市场趋势",
        "queries": [
            "市场趋势 发展方向 未来趋势",
            "行业趋势 技术趋势 消费趋势",
            "新兴市场 增长点 机遇",
        ],
    },
    "policy_regulation": {
        "label": "政策监管",
        "queries": [
            "政策 监管 法规 合规",
            "行业政策 政府监管 管理条例",
            "政策环境 法律框架 准入条件",
        ],
    },
    "economic_environment": {
        "label": "经济环境",
        "queries": [
            "经济环境 宏观经济 GDP",
            "消费支出 人均收入 经济指标",
        ],
    },
    "social_environment": {
        "label": "社会环境",
        "queries": [
            "社会环境 人口 文化 教育 消费观念",
            "社会趋势 生活方式 价值观",
        ],
    },
    "technology_trends": {
        "label": "技术趋势",
        "queries": [
            "技术趋势 AI 人工智能 5G 云计算",
            "技术创新 技术发展 数字化转型",
        ],
    },
    "competitive_landscape": {
        "label": "竞争格局",
        "queries": [
            "竞争格局 市场份额 竞争分析",
            "头部企业 龙头企业 主要玩家",
            "市场集中度 CR5 CR10 竞争态势",
        ],
    },
}

COMPETITOR_TOPICS = [
    ("positioning", "产品定位", ["产品定位 市场定位 目标用户"]),
    ("features", "核心功能", ["核心功能 主要功能 产品功能"]),
    ("business_model", "商业模式", ["商业模式 盈利模式 收入来源 付费模式"]),
    ("strengths", "竞争优势", ["竞争优势 核心优势 差异化 壁垒"]),
    ("risks", "风险分析", ["风险 挑战 劣势 威胁 竞争压力"]),
]


def plan_queries(primary_market: str = "", competitor_names: list[str] | None = None) -> dict:
    """Generate a query plan for market analysis.

    Args:
        primary_market: The primary market being analyzed (e.g., "移动游戏市场").
        competitor_names: List of core competitor names.

    Returns:
        {
            "market_queries": {topic_key: {"label": str, "queries": [str]}},
            "competitor_queries": {name: {topic_key: [str]}},
            "all_queries": [str],  # flat list for batch retrieval
        }
    """
    plan = {"market_queries": {}, "competitor_queries": {}, "all_queries": []}

    # Market queries
    for key, info in MARKET_TOPICS.items():
        queries = list(info["queries"])
        if primary_market:
            queries = [f"{primary_market} {q}" for q in queries]
        plan["market_queries"][key] = {
            "label": info["label"],
            "queries": queries,
        }
        plan["all_queries"].extend(queries)

    # Competitor queries
    if competitor_names:
        for name in competitor_names:
            comp_queries = {}
            for key, label, queries in COMPETITOR_TOPICS:
                comp_qs = [f"{name} {q}" for q in queries]
                comp_queries[key] = comp_qs
                plan["all_queries"].extend(comp_qs)
            plan["competitor_queries"][name] = comp_queries

    return plan


def get_market_query_topics() -> list[str]:
    """Get flat list of market query topics for retrieval."""
    queries = []
    for info in MARKET_TOPICS.values():
        queries.extend(info["queries"])
    return queries
