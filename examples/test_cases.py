"""
内置测试案例 — 5 个不同行业的产品描述。

每个案例包含：
    - name:             案例名称
    - input:            用户自然语言输入
    - industry:         所属行业
    - expected_category: 预期解析出的产品大类
    - expected_attribution: 预期的归因分布（user_stated / model_inferred / needs_confirmation 数量）

用途：
    - CLI --list-examples 列出
    - CLI --example <name> 运行
    - 自动化测试
"""

from __future__ import annotations

TEST_CASES: dict[str, dict] = {
    # ── 案例1：游戏社区 ──
    "game_community": {
        "name": "游戏社区（米游社类）",
        "input": "我想做一个类似米游社的游戏社区，玩家可以在上面看攻略、查战绩、发帖子交流",
        "industry": "社交/游戏",
        "expected_category": "游戏社区",
        "expected_sub_category": None,
        "expected_target_users": ["游戏玩家"],
        "expected_features": ["攻略浏览", "战绩查询", "社区发帖"],
        "expected_platforms": ["iOS", "Android"],
        "expected_reference_products": ["米游社"],
        "notes": "用户明确提到参照产品和核心功能，归因应以 user_stated 为主",
    },

    # ── 案例2：短视频社交 ──
    "short_video_social": {
        "name": "Z世代短视频社交平台",
        "input": "一个面向Z世代的短视频社交平台，用户可以发布15-60秒短视频，支持滤镜特效和热门BGM，能关注创作者和私信聊天",
        "industry": "短视频/社交",
        "expected_category": "短视频社交",
        "expected_target_users": ["Z世代"],
        "expected_features": ["短视频发布", "滤镜特效", "BGM配乐", "关注创作者", "私信聊天"],
        "expected_platforms": ["iOS", "Android"],
        "expected_reference_products": [],
        "notes": "功能描述详细但未提参照产品",
    },

    # ── 案例3：在线编程教育 ──
    "online_coding_edu": {
        "name": "在线编程教育平台",
        "input": "面向大学生和初学者的在线编程教育平台，支持Python/Java/JavaScript交互式练习，有视频课程、编程挑战赛、学习路径规划，采用订阅制收费",
        "industry": "在线教育",
        "expected_category": "在线教育",
        "expected_sub_category": "编程教育",
        "expected_target_users": ["大学生", "编程初学者"],
        "expected_features": ["交互式编程练习", "视频课程", "编程挑战赛", "学习路径规划"],
        "expected_platforms": [],  # 未明确提及
        "expected_monetization": "订阅制",
        "expected_reference_products": [],
        "notes": "变现模式明确提到（订阅制），平台未提",
    },

    # ── 案例4：本地生活服务 ──
    "local_life_service": {
        "name": "本地生活服务平台",
        "input": "本地生活服务平台，聚合周边餐饮、娱乐、家政、美发等服务商家，用户可以在线预约和下单，类似美团和大众点评的体验",
        "industry": "本地生活/O2O",
        "expected_category": "本地生活服务",
        "expected_target_users": ["本地居民"],
        "expected_features": ["商家聚合", "在线预约", "在线下单"],
        "expected_platforms": ["iOS", "Android"],
        "expected_reference_products": ["美团", "大众点评"],
        "notes": "有明确参照产品，平台和功能都提到了",
    },

    # ── 案例5：企业协作SaaS ──
    "enterprise_collab_saas": {
        "name": "企业协作SaaS工具",
        "input": "面向中小企业的云端协作工具，集成文档管理、任务跟踪、视频会议功能，有免费版和付费版，类似Notion和飞书的结合体",
        "industry": "企业SaaS",
        "expected_category": "企业协作",
        "expected_target_users": ["中小企业"],
        "expected_features": ["文档管理", "任务跟踪", "视频会议"],
        "expected_platforms": [],  # Web SaaS 通常不特别提平台
        "expected_monetization": "免费增值（freemium）",
        "expected_reference_products": ["Notion", "飞书"],
        "notes": "多个参照产品，变现模式隐含在'免费版和付费版'中",
    },

    # ── 案例6：AI 智能客服 ──
    "ai_customer_service": {
        "name": "AI 智能客服系统",
        "input": "给电商卖家用的AI客服SaaS，自动回复买家常见问题、处理售后、智能路由复杂问题给人工，按对话量收费，类似网易七鱼和智齿客服",
        "industry": "AI/企业服务",
        "expected_category": "智能客服",
        "expected_target_users": ["电商卖家"],
        "expected_features": ["自动回复", "售后处理", "智能路由", "人工转接"],
        "expected_platforms": [],  # SaaS 不提平台
        "expected_monetization": "按量计费",
        "expected_reference_products": ["网易七鱼", "智齿客服"],
        "notes": "目标用户非常明确（电商卖家），定价模式明确",
    },

    # ── 案例7：健身社交App ──
    "fitness_social_app": {
        "name": "健身社交App",
        "input": "做一个健身App，用户能记录运动数据、跟着视频课程训练、在社区分享健身成果、找人一起打卡监督",
        "industry": "健康/社交",
        "expected_category": "健身",
        "expected_sub_category": "健身社交",
        "expected_target_users": ["健身爱好者"],
        "expected_features": ["运动数据记录", "视频课程", "社区分享", "打卡监督", "找健身伙伴"],
        "expected_platforms": ["iOS", "Android"],
        "expected_reference_products": [],
        "notes": "功能描述清晰但无参照产品，平台未提但健身类一般都有App",
    },
}


def get_test_case(key: str) -> dict | None:
    """按名称获取测试案例。"""
    return TEST_CASES.get(key)


def list_test_cases() -> list[dict]:
    """获取所有测试案例的摘要列表。"""
    return [
        {
            "key": key,
            "name": case["name"],
            "industry": case["industry"],
            "input_preview": case["input"][:60] + "...",
        }
        for key, case in TEST_CASES.items()
    ]


def get_test_cases_by_industry() -> dict[str, list[str]]:
    """按行业分组测试案例。"""
    groups: dict[str, list[str]] = {}
    for key, case in TEST_CASES.items():
        industry = case["industry"]
        if industry not in groups:
            groups[industry] = []
        groups[industry].append(key)
    return groups
