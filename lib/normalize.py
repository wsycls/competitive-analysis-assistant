"""
App/product name normalization for competitor matching.

Handles:
- Version/activity suffix stripping
- Cloud version prefix normalization
- Chinese/English punctuation unification
- Marketing subtitle removal
- Series/alias matching

Used by rule_classifier and dedup engine for identity resolution.
"""
from __future__ import annotations

import re
from typing import Optional


# ── Patterns to strip from app names ──

# Marketing/event suffixes (Chinese + English)
_MARKETING_SUFFIXES = [
    r"[-—–·\s]+周年庆.*$",
    r"[-—–·\s]+新版本.*$",
    r"[-—–·\s]+前往.*$",
    r"[-—–·\s]+全新.*$",
    r"[-—–·\s]+限时.*$",
    r"[-—–·\s]+夏日.*$",
    r"[-—–·\s]+新春.*$",
    r"[-—–·\s]+国庆.*$",
    r"[-—–·\s]+公测.*$",
    r"[-—–·\s]+内测.*$",
    r"[-—–·\s]+上线.*$",
    r"[-—–·\s]+来袭.*$",
    r"[-—–·\s]+开启.*$",
    r"[-—–·\s]+回归.*$",
    r"[-—–·\s]+重制.*$",
    r"[-—–·\s]+remaster.*$",
    r"[-—–·\s]+season.*$",
    r"[-—–·\s]+event.*$",
    r"[-—–·\s]+edition.*$",
    r"[-—–·\s]+（.*?）$",  # trailing parentheses content
    r"[-—–·\s]+\(.*?\)$",
]

# Cloud/game prefix patterns
_CLOUD_PREFIXES = [
    r"^云[·‧•・\s]*",
    r"^云游戏[·‧•・\s]*",
    r"^cloud[·‧•・\s]*",
]

# Version suffixes to strip
_VERSION_PATTERNS = [
    r"[\s·‧•・]*lite$",
    r"[\s·‧•・]*pro$",
    r"[\s·‧•・]*hd$",
    r"[\s·‧•・]*极速版$",
    r"[\s·‧•・]*国际版$",
    r"[\s·‧•・]*海外版$",
    r"[\s·‧•・]*火山版$",
    r"[\s·‧•・]*专业版$",
    r"[\s·‧•・]*免费版$",
    r"[\s·‧•・]*正式版$",
    r"[\s·‧•・]*beta$",
    r"[\s·‧•・]*alpha$",
]

# Special suffix: "·空月之歌", "·周年庆" etc — dot-separated event/variant names
_EVENT_DOT_SUFFIX = re.compile(r"[·‧•・](?:空月之歌|周年庆|新春|夏日|公测|内测|限时|联动|合作).*$")

# Numbered version: "3", "2", "III", "II" etc.
_NUMBER_SUFFIX = re.compile(r"[\s·‧•・]*\d+$")


def normalize_app_name(name: str) -> str:
    """Normalize an app name for matching purposes.

    Steps:
    1. Strip leading/trailing whitespace
    2. Unify Chinese/English punctuation
    3. Remove cloud prefix (but note it)
    4. Remove marketing/event suffixes
    5. Remove version suffixes
    6. Return the core product name

    Examples:
        '原神·空月之歌' → '原神'
        '云·绝区零 - 周年庆' → '绝区零'
        '鸣潮 - 前往玄方地界' → '鸣潮'
        '崩坏：星穹铁道' → '崩坏：星穹铁道' (not stripped)
        '崩坏3' → '崩坏3' (numbered version kept)
    """
    if not name:
        return ""

    name = name.strip()

    # Step 1: Unify separators (fullwidth colon → regular colon, etc.)
    name = name.replace("：", ":")  # fullwidth colon → regular
    name = name.replace("，", ",")
    name = name.replace("。", ".")
    name = name.replace("！", "!")
    name = name.replace("？", "?")
    name = name.replace("（", "(")
    name = name.replace("）", ")")
    name = name.replace("【", "[")
    name = name.replace("】", "]")

    # Unify middle dots and dashes for pattern matching
    name = re.sub(r"[·‧•・]", "·", name)

    # Step 2: Remove cloud prefix first (so "云·原神" → "原神")
    for pattern in _CLOUD_PREFIXES:
        name = re.sub(pattern, "", name, count=1)

    # Step 3: Remove event dot suffixes (e.g., "·空月之歌")
    name = _EVENT_DOT_SUFFIX.sub("", name)

    # Step 4: Remove marketing/event suffixes
    for pattern in _MARKETING_SUFFIXES:
        name = re.sub(pattern, "", name)

    # Step 5: Remove version suffixes
    for pattern in _VERSION_PATTERNS:
        name = re.sub(pattern, "", name, flags=re.IGNORECASE)

    # Step 6: Final cleanup
    name = name.strip()
    # Remove trailing dashes/separators left after stripping
    name = re.sub(r"[\s\-—–·]+$", "", name)

    return name


def normalize_app_identity(app_name: str, developer: str = "",
                           app_id: str = "", platform: str = "") -> dict:
    """Create a normalized identity record for dedup/matching.

    Returns dict with:
        original_name, normalized_name, is_cloud_variant,
        developer, app_id, platform, product_family_key
    """
    original = app_name.strip() if app_name else ""
    normalized = normalize_app_name(original)

    # Detect cloud variant
    is_cloud = bool(re.match(r"^云[·‧•・\s]", original)) or "云游戏" in original[:3]

    # Build product family key
    dev_norm = re.sub(r"[^\w]", "", (developer or "").lower())
    name_norm = re.sub(r"[^\w]", "", normalized.lower())
    family_key = f"{name_norm}:{dev_norm[:20]}" if dev_norm else name_norm

    return {
        "original_name": original,
        "normalized_name": normalized,
        "is_cloud_variant": is_cloud,
        "developer": developer or "",
        "app_id": app_id or "",
        "platform": platform or "",
        "product_family_key": family_key,
    }


# ── Reference product alias/series mapping ──

# Known game series — maps individual titles to their series/family name
GAME_SERIES_MAP: dict[str, str] = {
    # miHoYo/HoYoverse
    "原神": "原神",
    "genshin": "原神",
    "genshin impact": "原神",
    "崩坏3": "崩坏系列",
    "崩坏3rd": "崩坏系列",
    "honkai impact": "崩坏系列",
    "honkai impact 3rd": "崩坏系列",
    "崩坏学园2": "崩坏系列",
    "崩坏:星穹铁道": "崩坏系列",
    "崩坏星穹铁道": "崩坏系列",
    "honkai star rail": "崩坏系列",
    "绝区零": "绝区零",
    "zenless zone zero": "绝区零",
    "zzz": "绝区零",
    # Kuro Games
    "鸣潮": "鸣潮",
    "wuthering waves": "鸣潮",
    # NetEase
    "燕云十六声": "燕云十六声",
    "七日世界": "七日世界",
    "once human": "七日世界",
    # Tencent
    "王者荣耀": "王者荣耀",
    "honor of kings": "王者荣耀",
    "和平精英": "和平精英",
    "pubg mobile": "和平精英",
    # Hypergryph
    "明日方舟": "明日方舟",
    "arknights": "明日方舟",
    "明日方舟：终末地": "明日方舟",
    "终末地": "明日方舟",
    # Perfect World
    "幻塔": "幻塔",
    "tower of fantasy": "幻塔",
    # Others
    "异环": "异环",
    "二重螺旋": "二重螺旋",
    "无限暖暖": "无限暖暖",
    "infinity nikki": "无限暖暖",
}

# Developer name normalization
_DEV_NORM_CACHE: dict[str, str] = {}

def normalize_developer(dev: str) -> str:
    """Normalize developer name for matching."""
    if not dev:
        return ""
    if dev in _DEV_NORM_CACHE:
        return _DEV_NORM_CACHE[dev]

    d = dev.lower().strip()
    # Remove common suffixes
    d = re.sub(r"\s*(co\.,?\s*ltd\.?|inc\.?|corp\.?|limited|llc|technology)\s*$", "", d, flags=re.IGNORECASE)
    d = re.sub(r"[^\w\s]", "", d)
    d = re.sub(r"\s+", " ", d).strip()

    # Known developer mappings
    DEV_MAP = {
        "shanghai mihoyo yingtie technology": "mihoyo",
        "shanghai mihoyo jimihua technology": "mihoyo",
        "cognosphere": "mihoyo",
        "guangzhou kuro binaria technology": "kuro",
        "hangzhou netease leihuo technology": "netease",
        "shenzhen tencent tianyou technology": "tencent",
        "tencent": "tencent",
        "shanghai hypergryph talos network technology": "hypergryph",
        "beijing perfect world": "perfect_world",
        "hottagames": "hottagames",
        "shanghai hero entertainment network technology": "hero_entertainment",
    }

    for key, mapped in DEV_MAP.items():
        if key in d:
            _DEV_NORM_CACHE[dev] = mapped
            return mapped

    _DEV_NORM_CACHE[dev] = d[:40]
    return d[:40]


def get_series_family(normalized_name: str) -> Optional[str]:
    """Get the series/family name for a normalized app name.

    Returns None if no series mapping exists.

    Examples:
        '崩坏：星穹铁道' → '崩坏系列'
        '崩坏3' → '崩坏系列'
        '原神' → None (returns None — it's the reference itself)
    """
    norm_lower = normalized_name.lower().strip()
    if norm_lower in GAME_SERIES_MAP:
        return GAME_SERIES_MAP[norm_lower]
    return None


def match_reference_product(normalized_name: str, developer: str,
                            reference_products: list[str]) -> tuple[bool, str, float]:
    """Check if a candidate matches a user-specified reference product.

    Priority:
    1. Normalized name exact match
    2. Normalized name contains reference (or vice versa)
    3. Series/family match
    4. Developer + name prefix match
    5. Fuzzy match

    Returns:
        (is_match, matched_reference, confidence)
    """
    if not reference_products or not normalized_name:
        return (False, "", 0.0)

    name_lower = normalized_name.lower()
    dev_norm = normalize_developer(developer)
    name_tokens = set(re.findall(r"[\w一-鿿]+", name_lower))

    # Clean reference products (they may have prefix/suffix garbage from brief parsing)
    clean_refs = []
    for ref in reference_products:
        if not ref:
            continue
        ref = ref.strip()
        # Strip common garbage from brief parsing
        ref = re.sub(r"^(的?(产品|竞品|游戏|软件|应用)[有是]?)", "", ref)
        ref = re.sub(r"(等等|等|之类|这些|那些)$", "", ref)
        ref = ref.strip()
        if ref and len(ref) >= 2:
            clean_refs.append(ref)

    best_match = ""
    best_conf = 0.0

    for ref in clean_refs:
        ref_lower = ref.lower()
        ref_norm = normalize_app_name(ref_lower)  # normalize reference too
        ref_tokens = set(re.findall(r"[\w一-鿿]+", ref_norm.lower()))

        conf = 0.0
        is_match = False

        # Level 1: exact normalized name match
        if ref_norm.lower() == name_lower:
            is_match = True
            conf = 0.95
        # Level 2: contained match
        elif len(ref_norm) >= 2 and (ref_norm.lower() in name_lower or name_lower in ref_norm.lower()):
            is_match = True
            conf = 0.85
            # Lower confidence if there's extra content in the name
            if len(name_lower) > len(ref_norm) + 3:
                conf = 0.70
        # Level 3: token overlap
        elif ref_tokens and name_tokens:
            overlap = ref_tokens & name_tokens
            jaccard = len(overlap) / max(len(ref_tokens | name_tokens), 1)
            if jaccard >= 0.5 and len(overlap) >= 2:
                is_match = True
                conf = 0.60 * jaccard
        # Level 4: series family
        elif get_series_family(name_lower):
            family = get_series_family(name_lower)
            if family and ref_norm.lower() in family.lower():
                is_match = True
                conf = 0.75
        # Level 5: same developer + name prefix
        elif dev_norm and len(ref_norm) >= 2:
            ref_norm_clean = re.sub(r"[^\w]", "", ref_norm.lower())
            name_clean = re.sub(r"[^\w]", "", name_lower)
            if ref_norm_clean[:2] == name_clean[:2]:
                is_match = True
                conf = 0.50

        if is_match and conf > best_conf:
            best_conf = conf
            best_match = ref

    return (best_conf >= 0.5, best_match, best_conf)


# ── Game genre / feature detection ──

OPEN_WORLD_KEYWORDS = [
    "开放世界", "大世界", "open world", "沙盒", "sandbox",
    "自由探索", "无缝地图", "无缝大世界",
]

ARPG_KEYWORDS = [
    "动作", "arpg", "action rpg", "战斗", "打击感", "连招",
    "act", "角色扮演", "动作角色扮演",
]

GACHA_KEYWORDS = [
    "抽卡", "gacha", "卡池", "祈愿", "招募", "召唤", "扭蛋",
    "十连", "保底", "限定",
]

ANIME_KEYWORDS = [
    "二次元", "动漫", "anime", "卡通", "日系", "韩系", "国风",
    "卡通渲染", "cel shade",
]

CHARACTER_SWITCH_KEYWORDS = [
    "多角色", "切换角色", "角色切换", "队伍", "配队", "编队",
    "元素反应", "属性克制", "多人", "切换",
]

MULTIPLAYER_KEYWORDS = [
    "多人", "联机", "multiplayer", "coop", "co-op", "合作",
    "公会", "帮派", "pvp", "pve",
]

RACING_KEYWORDS = [
    "赛车", "racing", "驾驶", "飙车", "漂移", "车辆", "摩托",
    "car", "race",
]

CRIME_MAFIA_KEYWORDS = [
    "黑帮", "mafia", "犯罪", "gangster", "罪恶", "黑手党",
    "帮派战争", "crime city",
]

SOCIAL_PLATFORM_KEYWORDS = [
    "社区", "论坛", "讨论", "帖子", "广场", "动态",
    "交友", "聊天", "约会",
]

def detect_game_features(name: str, description: str = "",
                         category: str = "") -> dict:
    """Detect game genre features from name, description, and category."""
    text = f"{name} {description} {category}".lower()

    features = {}
    features["is_open_world"] = any(kw in text for kw in OPEN_WORLD_KEYWORDS)
    features["is_arpg"] = any(kw in text for kw in ARPG_KEYWORDS)
    features["has_gacha"] = any(kw in text for kw in GACHA_KEYWORDS)
    features["is_anime_style"] = any(kw in text for kw in ANIME_KEYWORDS)
    features["has_character_switch"] = any(kw in text for kw in CHARACTER_SWITCH_KEYWORDS)
    features["has_multiplayer"] = any(kw in text for kw in MULTIPLAYER_KEYWORDS)
    features["is_racing"] = any(kw in text for kw in RACING_KEYWORDS)
    features["is_crime_mafia"] = any(kw in text for kw in CRIME_MAFIA_KEYWORDS)
    features["is_social_platform"] = any(kw in text for kw in SOCIAL_PLATFORM_KEYWORDS)
    features["is_game"] = "game" in text or "游戏" in text or category.lower() == "games"

    return features


def get_open_world_arpg_score(features: dict) -> float:
    """Score how much this game resembles an open-world ARPG (like Genshin)."""
    score = 0.0
    if features.get("is_game"):
        score += 0.20
    if features.get("is_open_world"):
        score += 0.25
    if features.get("is_arpg"):
        score += 0.20
    if features.get("has_gacha"):
        score += 0.10
    if features.get("is_anime_style"):
        score += 0.10
    if features.get("has_character_switch"):
        score += 0.10
    if features.get("has_multiplayer"):
        score += 0.05
    # Negative signals
    if features.get("is_racing"):
        score -= 0.20
    if features.get("is_crime_mafia"):
        score -= 0.15
    if features.get("is_social_platform"):
        score -= 0.10
    return max(0.0, min(1.0, score))
