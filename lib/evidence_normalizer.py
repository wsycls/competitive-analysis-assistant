"""
Evidence Normalizer: Clean, deduplicate, and filter market evidence
before it enters analysis and report-writing stages.

Operations:
1. Remove web navigation text and page chrome
2. Fix abnormal Chinese character spacing
3. Discard/degrade: TOC, headers/footers, fragments, truncations, duplicates
4. Topic relevance scoring against target market
5. Score and assign to report sections

Each evidence item receives:
- relevance_score (0.0-1.0)
- relevance_reason
- section_assignment
- cleaned_text
- rejected_reason (if rejected)
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Optional


# ============================================================================
# Target topic vocabulary for relevance scoring
# ============================================================================

# Primary market topics (high relevance keywords)
PRIMARY_TOPICS = {
    "chinese_mobile_gaming": {
        "keywords": [
            "中国", "手游", "移动游戏", "手机游戏", "国产游戏",
            "国内游戏", "本土游戏",
        ],
        "weight": 1.0,
    },
    "open_world": {
        "keywords": [
            "开放世界", "大世界", "无缝地图", "开放地图",
            "open world", "sandbox", "自由探索",
        ],
        "weight": 0.9,
    },
    "arpg": {
        "keywords": [
            "动作角色扮演", "ARPG", "动作RPG", "即时战斗",
            "动作游戏", "战斗系统", "元素反应",
        ],
        "weight": 0.85,
    },
    "target_games": {
        "keywords": [
            "原神", "Genshin", "鸣潮", "Wuthering", "绝区零",
            "Zenless", "miHoYo", "米哈游", "HoYoverse",
            "Kuro Games", "库洛",
        ],
        "weight": 1.0,
    },
    "gaming_market": {
        "keywords": [
            "游戏市场", "游戏产业", "游戏行业", "游戏收入",
            "游戏用户", "玩家", "gaming market", "game industry",
            "game revenue", "mobile game", "二次元游戏", "动漫游戏",
        ],
        "weight": 0.8,
    },
    "monetization_gacha": {
        "keywords": [
            "抽卡", "gacha", "付费", "氪金", "内购", "月卡",
            "战令", "battle pass", "monetization", "流水", "ARPU",
            "ARPPU", "LTV", "付费率",
        ],
        "weight": 0.7,
    },
    "user_demographics": {
        "keywords": [
            "用户画像", "玩家画像", "年龄分布", "性别比例",
            "地域分布", "00后", "Z世代", "年轻用户",
            "二次元用户", "核心玩家",
        ],
        "weight": 0.7,
    },
}

# Irrelevant topics (should NOT enter gaming market conclusions)
IRRELEVANT_TOPICS = {
    "travel_tax_refund": {
        "keywords": ["旅游退税", "出境旅游", "免税购物", "离岛免税"],
        "action": "reject",
    },
    "general_infrastructure": {
        "keywords": ["5G基站", "光纤", "宽带", "数据中心建设", "电信基础设施"],
        "action": "reject",
    },
    "unrelated_industries": {
        "keywords": ["房地产", "汽车制造", "石油", "化工", "钢铁",
                     "水泥", "农业种植", "畜牧业"],
        "action": "reject",
    },
    "general_education": {
        "keywords": ["K12教育", "课外辅导", "职业教育", "考研"],
        "action": "reject_unless_gaming_context",
    },
}

# Navigation / page chrome patterns (to be removed)
NAVIGATION_PATTERNS = [
    r'^(登录|注册|登录/注册|请输入|搜索|首页|菜单|导航|返回|上一页|下一页)\s*$',
    r'^(Login|Register|Sign\s*In|Sign\s*Up|Search|Home|Menu|Back|Next)\s*$',
    r'^[\s]*版权所有[\s\w©]*$',
    r'^[\s]*Copyright[\s\w©]*$',
    r'^[\s]*第\s*\d+\s*页[\s，共\s*\d+\s*页]*\s*$',
    r'^[\s]*Page\s*\d+\s*(of\s*\d+)?\s*$',
    r'^\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日\s*$',
    r'^[\s]*\d+\s*$',  # bare page number
]

# TOC patterns
TOC_PATTERNS = [
    r'^[\s]*((第[一二三四五六七八九十\d]+章)|(第[一二三四五六七八九十\d]+节))\s',
    r'\.{5,}',  # dot leaders
    r'\.{4,}\s*\d+$',  # dot leaders ending with page number
    r'^[\s]*目录\s*$',
    r'^[\s]*Table\s+of\s+Contents\s*$',
    r'^[\s]*图表目录\s*$',
    r'^[\s]*参考文献\s*$',
    r'^[\s]*附\s*录\s*$',
]

# Truncation patterns
TRUNCATION_PATTERNS = [
    r'[，,、]\s*$',  # ends with comma-like punctuation
    r'[和与及或而但]\s*$',  # ends with conjunction
    r'[\d.]+\s*$',  # ends with bare number
    r'[a-zA-Z]{1,3}\s*$',  # ends with 1-3 bare English letters (truncated word)
]


@dataclass
class NormalizedEvidence:
    """A normalized evidence item with relevance and quality metadata."""
    evidence_id: str = ""
    source_id: str = ""
    original_text: str = ""
    cleaned_text: str = ""
    relevance_score: float = 0.0
    relevance_reason: str = ""
    section_assignment: str = ""  # market_size, user_scale, pest_political, etc.
    page_number: str = ""
    exact_quote: str = ""
    rejected: bool = False
    rejected_reason: str = ""
    quality_flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "evidence_id": self.evidence_id,
            "source_id": self.source_id,
            "original_text": self.original_text[:300],
            "cleaned_text": self.cleaned_text[:500],
            "relevance_score": self.relevance_score,
            "relevance_reason": self.relevance_reason[:200],
            "section_assignment": self.section_assignment,
            "page_number": self.page_number,
            "exact_quote": self.exact_quote[:500],
            "rejected": self.rejected,
            "rejected_reason": self.rejected_reason[:200],
            "quality_flags": self.quality_flags,
        }


# ============================================================================
# Evidence normalizer
# ============================================================================

class EvidenceNormalizer:
    """Normalize and filter evidence items for report-quality input."""

    def __init__(self, primary_market: str = ""):
        self.primary_market = primary_market
        self.stats = {
            "total_input": 0,
            "passed": 0,
            "rejected_navigation_only": 0,
            "rejected_toc_only": 0,
            "rejected_fragment": 0,
            "rejected_truncated": 0,
            "rejected_irrelevant": 0,
            "rejected_duplicate": 0,
            "spaces_fixed": 0,
        }

    def normalize(self, evidence_list: list[dict]) -> list[NormalizedEvidence]:
        """Normalize a list of evidence dicts. Returns sorted by relevance descending."""
        self._reset_stats()
        self.stats["total_input"] = len(evidence_list)

        normalized = []
        seen_texts = set()

        for ev in evidence_list:
            result = self._normalize_one(ev)

            if result.rejected:
                self.stats[f"rejected_{result.rejected_reason.split(':')[0]}"] += 1
                continue

            # Dedup check
            text_key = hashlib.sha256(
                result.cleaned_text[:200].encode("utf-8", errors="replace")
            ).hexdigest()[:16]
            if text_key in seen_texts:
                self.stats["rejected_duplicate"] += 1
                continue
            seen_texts.add(text_key)

            normalized.append(result)
            self.stats["passed"] += 1

        # Sort by relevance descending
        normalized.sort(key=lambda x: x.relevance_score, reverse=True)
        return normalized

    def _normalize_one(self, ev: dict) -> NormalizedEvidence:
        """Normalize a single evidence item."""
        eid = str(ev.get("evidence_id", ""))
        sid = str(ev.get("source_id", ""))
        page = str(ev.get("page_number", ev.get("page", "")))
        exact_quote = str(ev.get("exact_quote", ev.get("evidence_snippet", "")))
        original = str(ev.get("evidence_snippet", ev.get("value_text", ev.get("claim_text", ""))))

        result = NormalizedEvidence(
            evidence_id=eid,
            source_id=sid,
            original_text=original,
            page_number=page,
            exact_quote=exact_quote,
        )

        # Step 1: Remove web navigation and page chrome
        cleaned = self._remove_navigation(original)
        if cleaned != original:
            result.quality_flags.append("navigation_removed")

        # Step 2: Remove TOC and boilerplate
        cleaned = self._remove_toc(cleaned)

        # Step 3: Fix abnormal Chinese spacing
        cleaned, spaces_fixed = self._fix_chinese_spacing(cleaned)
        if spaces_fixed > 0:
            result.quality_flags.append(f"spaces_fixed:{spaces_fixed}")
            self.stats["spaces_fixed"] += spaces_fixed

        # Step 4: Check for navigation-only text
        if self._is_navigation_only(cleaned):
            result.rejected = True
            result.rejected_reason = "navigation_only:text_is_page_chrome"
            self.stats["rejected_navigation_only"] += 1
            return result

        # Step 5: Check for TOC-only
        if self._is_toc_only(cleaned):
            result.rejected = True
            result.rejected_reason = "toc_only:table_of_contents"
            self.stats["rejected_toc_only"] += 1
            return result

        # Step 6: Check fragment quality
        fragment_check = self._check_fragment_quality(cleaned)
        if fragment_check:
            result.rejected = True
            result.rejected_reason = fragment_check
            self.stats["rejected_fragment"] += 1
            return result

        # Step 7: Check truncation
        if self._is_truncated(cleaned):
            result.rejected = True
            result.rejected_reason = "truncated:sentence_incomplete"
            self.stats["rejected_truncated"] += 1
            return result

        result.cleaned_text = cleaned.strip()

        # Step 8: Topic relevance scoring
        score, reason, section = self._score_relevance(result.cleaned_text)
        result.relevance_score = score
        result.relevance_reason = reason
        result.section_assignment = section

        # Step 9: Reject if irrelevant
        if score < 0.15:
            result.rejected = True
            result.rejected_reason = f"irrelevant:score={score:.2f}:{reason[:80]}"
            self.stats["rejected_irrelevant"] += 1
            return result

        return result

    # ── Cleaning methods ──

    def _remove_navigation(self, text: str) -> str:
        """Remove web navigation text and page chrome from text."""
        lines = text.split("\n")
        cleaned_lines = []
        for line in lines:
            stripped = line.strip()
            is_nav = False
            for pat in NAVIGATION_PATTERNS:
                if re.match(pat, stripped):
                    is_nav = True
                    break
            if not is_nav:
                cleaned_lines.append(line)
        return "\n".join(cleaned_lines)

    def _remove_toc(self, text: str) -> str:
        """Remove table of contents entries."""
        lines = text.split("\n")
        cleaned_lines = []
        for line in lines:
            stripped = line.strip()
            is_toc = False
            for pat in TOC_PATTERNS:
                if re.match(pat, stripped):
                    is_toc = True
                    break
            if not is_toc:
                cleaned_lines.append(line)
        return "\n".join(cleaned_lines)

    def _fix_chinese_spacing(self, text: str) -> tuple[str, int]:
        """Fix abnormal spaces between Chinese characters.

        "研 发 移 动 游 戏" → "研发移动游戏"
        "市 场 竞 争 环 境" → "市场竞争环境"
        """
        count = 0
        # Pattern: single Chinese char followed by space followed by single Chinese char
        pattern = re.compile(r'([一-鿿㐀-䶿])\s+([一-鿿㐀-䶿])')

        while True:
            new_text, n = pattern.subn(r'\1\2', text)
            if n == 0:
                break
            text = new_text
            count += n

        return text, count

    # ── Detection methods ──

    def _is_navigation_only(self, text: str) -> bool:
        """Check if text is ONLY navigation/chrome content."""
        if not text or not text.strip():
            return True
        lines = [l.strip() for l in text.split("\n") if l.strip()]
        if not lines:
            return True

        nav_count = 0
        for line in lines:
            for pat in NAVIGATION_PATTERNS:
                if re.match(pat, line):
                    nav_count += 1
                    break

        # If >50% lines are navigation, treat as navigation-only
        return len(lines) > 0 and nav_count / len(lines) > 0.5

    def _is_toc_only(self, text: str) -> bool:
        """Check if text is primarily table of contents."""
        lines = [l.strip() for l in text.split("\n") if l.strip()]
        if not lines:
            return False

        toc_count = 0
        for line in lines:
            for pat in TOC_PATTERNS:
                if re.match(pat, line):
                    toc_count += 1
                    break

        return len(lines) < 20 and toc_count / len(lines) > 0.4

    def _check_fragment_quality(self, text: str) -> str:
        """Check if text is a low-quality fragment. Returns rejection reason or empty string."""
        cleaned = text.strip()

        # Too short
        if len(cleaned) < 15:
            return "fragment:too_short"

        # No Chinese characters, very short English
        chinese_chars = len(re.findall(r'[一-鿿㐀-䶿]', cleaned))
        total_chars = len(cleaned.replace(' ', ''))
        if total_chars > 20 and chinese_chars < 3:
            return "fragment:no_chinese_content"

        # Only numbers and punctuation
        if re.match(r'^[\d\s.,;:()（）、，。；：％%]+$', cleaned):
            return "fragment:numbers_only"

        # No subject-predicate structure (just noun phrases without verbs)
        # Heuristic: no verb-like characters in Chinese text
        verb_patterns = ['是', '为', '有', '增长', '达到', '占', '包括',
                        '显示', '表明', '指出', '认为', '报告', '发布']
        if chinese_chars > 10 and not any(v in cleaned for v in verb_patterns):
            # Might be a fragment — check if it has meaningful structure
            if len(cleaned) < 40 and not re.search(r'[，。；！？]', cleaned):
                return "fragment:no_sentence_structure"

        return ""

    def _is_truncated(self, text: str) -> bool:
        """Check if text appears to be truncated mid-sentence."""
        cleaned = text.strip()
        if len(cleaned) < 30:
            return False  # Too short to determine

        # Ends abruptly
        for pat in TRUNCATION_PATTERNS:
            if re.search(pat, cleaned):
                # Also check: is the last "sentence" very short?
                sentences = re.split(r'[。！？\n]', cleaned)
                if sentences and len(sentences[-1].strip()) < 15:
                    return True

        return False

    # ── Relevance scoring ──

    def _score_relevance(self, text: str) -> tuple[float, str, str]:
        """Score text relevance to the target market.

        Returns (score, reason, section_assignment).
        """
        text_lower = text.lower()

        # Check irrelevant topics first
        for topic_name, topic_info in IRRELEVANT_TOPICS.items():
            match_count = sum(1 for kw in topic_info["keywords"] if kw.lower() in text_lower)
            if match_count >= 2:
                action = topic_info.get("action", "reject")
                if action == "reject":
                    return 0.0, f"irrelevant:{topic_name}", ""
                elif action == "reject_unless_gaming_context":
                    # Check if gaming context also exists
                    gaming_keywords = ["游戏", "game", "gaming", "玩家", "电竞"]
                    if not any(gk.lower() in text_lower for gk in gaming_keywords):
                        return 0.05, f"irrelevant:{topic_name}_without_gaming_context", ""

        # Score primary topics
        total_score = 0.0
        matched_topics = []
        best_section = "market_status"

        for topic_name, topic_info in PRIMARY_TOPICS.items():
            match_count = sum(1 for kw in topic_info["keywords"] if kw.lower() in text_lower)
            if match_count > 0:
                weight = topic_info["weight"]
                topic_score = min(match_count * weight * 0.2, weight)
                total_score += topic_score
                matched_topics.append(topic_name)

                # Assign section based on topic
                if topic_name in ("target_games", "open_world", "arpg"):
                    best_section = "competitor_analysis"
                elif topic_name == "gaming_market":
                    best_section = "market_size"
                elif topic_name == "user_demographics":
                    best_section = "user_scale"
                elif topic_name == "monetization_gacha":
                    best_section = "competitive_landscape"

        # Cap at 1.0
        total_score = min(total_score, 1.0)

        # Section assignment from claim_type as fallback
        if not matched_topics:
            total_score = 0.1  # Low baseline — generic text
            best_section = "market_status"

        reason = f"matched:{','.join(matched_topics[:3])}" if matched_topics else "low_relevance"
        return total_score, reason, best_section

    def _reset_stats(self):
        """Reset statistics for a new normalization run."""
        for key in self.stats:
            self.stats[key] = 0


def normalize_evidence(
    evidence_list: list[dict],
    primary_market: str = "中国移动游戏",
    max_items: int = 200,
) -> list[NormalizedEvidence]:
    """Entry point: normalize a list of evidence dicts.

    Args:
        evidence_list: Raw evidence from stage 8.
        primary_market: Target market for relevance scoring.
        max_items: Maximum items to return (top-K by relevance).

    Returns:
        Sorted list of NormalizedEvidence, most relevant first.
    """
    normalizer = EvidenceNormalizer(primary_market=primary_market)
    normalized = normalizer.normalize(evidence_list)
    return normalized[:max_items]


def get_top_k_for_competitor(
    normalized: list[NormalizedEvidence],
    competitor_keywords: list[str],
    k: int = 30,
) -> list[NormalizedEvidence]:
    """Get top-K evidence relevant to a specific competitor.

    Scores each evidence by keyword match against competitor name/terms.
    """
    scored = []
    for ev in normalized:
        text_lower = ev.cleaned_text.lower()
        score = ev.relevance_score
        # Bonus for direct competitor mention
        for kw in competitor_keywords:
            if kw.lower() in text_lower:
                score += 0.3
        scored.append((score, ev))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [ev for _, ev in scored[:k]]


# ═══════════════════════════════════════════════════════════════
# Smart Top-K selection (v2) — multi-dimensional scoring with
# source diversity, dedup, and quality constraints.
# ═══════════════════════════════════════════════════════════════

# Dimension weights for evidence scoring
DIMENSION_WEIGHTS = {
    "competitor_name": 1.0,       # Direct competitor mention
    "developer": 0.7,             # Developer mention
    "gameplay": 0.6,              # Gameplay keywords
    "monetization": 0.5,          # Monetization keywords
    "user_performance": 0.5,      # User/performance metrics
    "content_update": 0.4,        # Content/update info
    "source_quality": 0.3,        # Source reliability bonus
    "freshness": 0.2,             # Temporal freshness
}

# Gameplay-related keywords
GAMEPLAY_KEYWORDS = [
    "开放世界", "战斗系统", "角色扮演", "ARPG", "动作", "探索",
    "副本", "boss", "PVE", "PVP", "养成", "抽卡", "装备",
    "技能", "元素反应", "QTE", "连招", "打击感", "操作手感",
]

# Monetization keywords
MONETIZATION_KEYWORDS = [
    "付费", "氪金", "月卡", "战令", "battle pass", "抽卡",
    "gacha", "内购", "流水", "ARPU", "ARPPU", "LTV", "收入",
    "营收", "商业化", "定价", "礼包", "首充",
]

# User/performance keywords
USER_PERFORMANCE_KEYWORDS = [
    "下载量", "DAU", "MAU", "活跃用户", "留存", "用户数",
    "评分", "榜单", "排名", "收入榜", "畅销",
]

# Content update keywords
CONTENT_UPDATE_KEYWORDS = [
    "版本更新", "资料片", "新角色", "新地图", "活动",
    "周年庆", "联动", "限时", "赛季",
]


def select_top_k_smart(
    normalized: list[NormalizedEvidence],
    competitor_name: str,
    app_id: str = "",
    developer: str = "",
    aliases: list[str] | None = None,
    k: int = 12,
    max_per_source: int = 3,
    log_fn=None,
) -> tuple[list[NormalizedEvidence], dict]:
    """Smart Top-K evidence selection with multi-dimensional scoring.

    Scoring dimensions:
    - Competitor name match (including aliases)
    - Developer match
    - App ID match
    - Gameplay relevance
    - Monetization relevance
    - User & market performance
    - Content update relevance
    - Source reliability (weighted by source type)
    - Source diversity (enforced as constraint, not score)
    - Temporal freshness

    Constraints:
    - Max `max_per_source` items per source
    - Duplicate facts: keep highest quality only
    - Navigation/TOC/truncation: already filtered by normalizer

    Returns (selected_evidence, selection_diagnostics).
    """
    diagnostics = {
        "total_available": len(normalized),
        "selected": 0,
        "sources_represented": 0,
        "rejected_duplicates": 0,
        "rejected_source_limit": 0,
        "rejected_irrelevant": 0,
        "per_dimension_counts": {},
    }

    if not normalized:
        return [], diagnostics

    all_keywords = [competitor_name.lower()]
    if app_id:
        all_keywords.append(app_id.lower())
    if developer:
        all_keywords.append(developer.lower())
    if aliases:
        all_keywords.extend(a.lower() for a in aliases)

    # Phase 1: Score each evidence item across dimensions
    scored = []
    for ev in normalized:
        text_lower = ev.cleaned_text.lower()
        score = ev.relevance_score  # Base relevance from normalizer

        dim_scores = {}

        # Competitor name match
        name_match = sum(1 for kw in all_keywords if kw in text_lower)
        if name_match > 0:
            bonus = min(name_match * 0.2, DIMENSION_WEIGHTS["competitor_name"])
            score += bonus
            dim_scores["competitor_name"] = bonus

        # Gameplay relevance
        gp_hits = sum(1 for kw in GAMEPLAY_KEYWORDS if kw in text_lower)
        if gp_hits > 0:
            bonus = min(gp_hits * 0.1, DIMENSION_WEIGHTS["gameplay"])
            score += bonus
            dim_scores["gameplay"] = bonus

        # Monetization relevance
        mon_hits = sum(1 for kw in MONETIZATION_KEYWORDS if kw in text_lower)
        if mon_hits > 0:
            bonus = min(mon_hits * 0.1, DIMENSION_WEIGHTS["monetization"])
            score += bonus
            dim_scores["monetization"] = bonus

        # User performance
        up_hits = sum(1 for kw in USER_PERFORMANCE_KEYWORDS if kw in text_lower)
        if up_hits > 0:
            bonus = min(up_hits * 0.1, DIMENSION_WEIGHTS["user_performance"])
            score += bonus
            dim_scores["user_performance"] = bonus

        # Content update
        cu_hits = sum(1 for kw in CONTENT_UPDATE_KEYWORDS if kw in text_lower)
        if cu_hits > 0:
            bonus = min(cu_hits * 0.1, DIMENSION_WEIGHTS["content_update"])
            score += bonus
            dim_scores["content_update"] = bonus

        scored.append((score, ev, dim_scores))

    # Sort by score descending
    scored.sort(key=lambda x: x[0], reverse=True)

    # Phase 2: Select with diversity and dedup constraints
    selected = []
    seen_facts = {}  # (metric, value_hash) → (score, ev)
    source_counts = {}  # source_id → count
    used_ids = set()

    for score, ev, dim_scores in scored:
        eid = ev.evidence_id or str(hash(ev.cleaned_text[:100]))
        if eid in used_ids:
            continue

        # Source diversity check
        sid = ev.source_id or "unknown"
        if source_counts.get(sid, 0) >= max_per_source:
            diagnostics["rejected_source_limit"] += 1
            continue

        # Duplicate fact check
        metric = ev.section_assignment or "general"
        val_sig = hashlib.sha256(ev.cleaned_text[:200].encode()).hexdigest()[:12]
        fact_key = f"{metric}|{val_sig}"
        if fact_key in seen_facts:
            prev_score, _ = seen_facts[fact_key]
            if score <= prev_score:
                diagnostics["rejected_duplicates"] += 1
                continue
            # else: replace the lower-scored duplicate
            selected = [s for s in selected if
                       hashlib.sha256(s.cleaned_text[:200].encode()).hexdigest()[:12] != val_sig]
            diagnostics["rejected_duplicates"] += 1

        seen_facts[fact_key] = (score, ev)
        selected.append(ev)
        used_ids.add(eid)
        source_counts[sid] = source_counts.get(sid, 0) + 1

        # Count per dimension
        for dim in dim_scores:
            diagnostics["per_dimension_counts"][dim] = \
                diagnostics["per_dimension_counts"].get(dim, 0) + 1

        if len(selected) >= k:
            break

    diagnostics["selected"] = len(selected)
    diagnostics["sources_represented"] = len(source_counts)

    return selected, diagnostics


def format_evidence_selection_log(
    competitor_name: str,
    diagnostics: dict,
    estimated_tokens: int = 0,
) -> str:
    """Format a log message for evidence selection diagnostics."""
    parts = [
        f"Evidence selected: {diagnostics['selected']}",
        f"Sources represented: {diagnostics['sources_represented']}",
    ]
    if estimated_tokens:
        parts.append(f"Estimated input tokens: {estimated_tokens}")
    parts.append(f"Rejected duplicates: {diagnostics['rejected_duplicates']}")
    parts.append(f"Rejected source limit: {diagnostics['rejected_source_limit']}")
    dims = diagnostics.get("per_dimension_counts", {})
    if dims:
        dim_str = ", ".join(f"{k}:{v}" for k, v in sorted(dims.items()))
        parts.append(f"Dimension coverage: {dim_str}")
    return f"Competitor: {competitor_name} | " + " | ".join(parts)
