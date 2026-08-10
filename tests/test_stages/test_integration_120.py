"""Integration test: 120-candidate scenario with FakeLLMClient."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ['LLM_ENABLED'] = 'true'
os.environ['LLM_PROVIDER'] = 'claude_cli'
os.environ['LLM_MODEL'] = 'sonnet'
os.environ['LLM_MAX_CANDIDATES'] = '10'

from lib.llm_client import FakeLLMClient, LLMConfig
from lib.dedup import DedupEngine
from models.competitor import RawDiscovery
from models.keyword import CategoryKeyword
from datetime import datetime

# Create fake LLM client with diverse responses
fake_responses = [
    {"product_type": "content_media", "competitor_relation": "direct", "evidence": "短视频社交平台", "confidence": 0.95, "needs_human_review": False, "relevance_score": 0.9, "matched_needs": ["短视频发布"], "matched_features": ["滤镜"], "mismatch_reasons": [], "validation_error": "", "fallback_used": False},
    {"product_type": "content_media", "competitor_relation": "direct", "evidence": "短视频社交平台", "confidence": 0.92, "needs_human_review": False, "relevance_score": 0.88, "matched_needs": ["短视频发布"], "matched_features": ["直播"], "mismatch_reasons": [], "validation_error": "", "fallback_used": False},
    {"product_type": "tool_software", "competitor_relation": "complementary", "evidence": "视频剪辑工具", "confidence": 0.90, "needs_human_review": False, "relevance_score": 0.7, "matched_needs": ["视频编辑"], "matched_features": ["剪辑"], "mismatch_reasons": [], "validation_error": "", "fallback_used": False},
    {"product_type": "tool_software", "competitor_relation": "complementary", "evidence": "视频剪辑工具", "confidence": 0.88, "needs_human_review": False, "relevance_score": 0.65, "matched_needs": ["视频编辑"], "matched_features": [], "mismatch_reasons": [], "validation_error": "", "fallback_used": False},
    {"product_type": "tool_software", "competitor_relation": "complementary", "evidence": "提词工具", "confidence": 0.85, "needs_human_review": False, "relevance_score": 0.5, "matched_needs": ["视频拍摄辅助"], "matched_features": ["提词"], "mismatch_reasons": [], "validation_error": "", "fallback_used": False},
    {"product_type": "content_media", "competitor_relation": "indirect", "evidence": "体育直播平台", "confidence": 0.80, "needs_human_review": False, "relevance_score": 0.55, "matched_needs": ["直播"], "matched_features": [], "mismatch_reasons": ["体育垂直"], "validation_error": "", "fallback_used": False},
    {"product_type": "tool_software", "competitor_relation": "unrelated", "evidence": "记账理财工具", "confidence": 0.95, "needs_human_review": False, "relevance_score": 0.1, "matched_needs": [], "matched_features": [], "mismatch_reasons": ["不同品类"], "validation_error": "", "fallback_used": False},
    {"product_type": "content_media", "competitor_relation": "direct", "evidence": "短视频平台", "confidence": 0.88, "needs_human_review": False, "relevance_score": 0.85, "matched_needs": ["短视频"], "matched_features": [], "mismatch_reasons": [], "validation_error": "", "fallback_used": False},
    {"product_type": "social_community", "competitor_relation": "direct", "evidence": "视频社区", "confidence": 0.86, "needs_human_review": False, "relevance_score": 0.82, "matched_needs": ["视频", "社交"], "matched_features": [], "mismatch_reasons": [], "validation_error": "", "fallback_used": False},
    {"product_type": "content_media", "competitor_relation": "direct", "evidence": "短视频娱乐", "confidence": 0.84, "needs_human_review": False, "relevance_score": 0.8, "matched_needs": ["短视频"], "matched_features": [], "mismatch_reasons": [], "validation_error": "", "fallback_used": False},
]

llm = FakeLLMClient(fake_responses, mode='llm')
llm.config = LLMConfig(provider='claude_cli', model='sonnet', max_candidates=10)
llm._check_available = lambda: True

def make_kw(kw='test'):
    return CategoryKeyword(kw, 'test', [], 'app_store', 'zh-CN', '', '', 'high', datetime.now())

def make_disc(name, aid, cat='Entertainment', dev='Dev', snippet='', rank=1):
    return RawDiscovery(name, aid, 'app_store', cat, dev, '', snippet,
                       make_kw(), rank, f'https://apps.apple.com/id/{aid}', datetime.now())

# Create 127 raw records → 120 unique after dedup (7 dups)
# Use diverse names to prevent fuzzy merge
names = ['抖音', '快手', '剪映', '快影', '提词器-拍摄助手', '直播吧', '记账管家']
# 113 diverse names that won't get fuzzy-merged
diverse_names = [
    '美图秀秀', '轻颜相机', '醒图', '小影', '爱剪辑', '乐秀', 'WIDE短视频', '一闪',
    '面包视频', 'VUE Vlog', '大片', '开拍', '秒剪', '清爽视频编辑', '必剪',
    '腾讯视频', '优酷视频', '芒果TV', '哔哩哔哩', 'AcFun', '西瓜视频', '小红书',
    '微博', '陌陌', 'Soul', '积目', 'TT语音', 'Blued', '探探', '伊对',
    '虎牙直播', '斗鱼直播', '映客直播', '花椒直播', 'YY', '酷狗音乐', 'QQ音乐',
    '网易云音乐', '唱吧', '全民K歌', '配音秀', '声昔', '克拉克拉', '荔枝',
    '蜻蜓FM', '喜马拉雅', '得到', '知乎', '豆瓣', '最右', '皮皮虾', '即刻',
    '美拍', '微视', '火山小视频', '波波视频', '趣头条', '今日头条', 'ZAKER',
    'Flipboard', 'Snapchat', 'Instagram', 'Likee', 'Triller', 'Dubsmash',
    'Chingari', 'Moj', 'Josh', 'Roposo', 'Mitron', 'ShareChat', 'Helo',
    'Bigo Live', 'MICO', 'Uplive', 'LiveMe', 'Tango', 'Azar', 'Hago',
    'WePlay', '玩吧', '会玩', '微光', 'Flow', 'Soda', 'Spotify', 'Deezer',
    'Shazam', 'Tidal', 'Pandora', 'iHeartRadio', '喜马拉雅儿童', '凯叔讲故事',
    '樊登读书', '微信读书', '起点', '番茄小说', '七猫小说', '书旗小说',
    '百度贴吧', '天涯社区', '虎扑', 'NGA', '小黑盒', '懂车帝', '汽车之家',
    '易车', '妈妈帮', '宝宝树', 'Keep', '天天跳绳', '薄荷健康', '小睡眠',
]
names += diverse_names[:113]

discs = []
for i, name in enumerate(names):
    discs.append(make_disc(name, str(i), snippet=name, dev=f'Dev{i}'))
    # 7 dups
    if i < 7:
        discs.append(make_disc(name, str(i), snippet=name, dev=f'Dev{i}'))

engine = DedupEngine(llm_client=llm)
result = engine.process(discs, '短视频社交', ['发布视频', '社交互动', '直播'],
                        ['Z世代', '年轻人', '内容创作者'],
                        ['抖音', '快手', 'TikTok'])

print()
print('=== INTEGRATION TEST RESULTS ===')
print(f'raw_total: {result.raw_total}')
print(f'unique_apps: {result.unique_apps}')
print(f'valid_candidates: {result.valid_candidates}')
print(f'selected_for_llm: {result.selected_for_llm}')
print(f'successful_calls: {result.successful_calls}')
print(f'failed_calls: {result.failed_calls}')
print(f'skipped_due_limit: {result.skipped_due_limit}')
print(f'cache_hits: {result.cache_hits}')
print(f'llm_classified_count: {result.llm_classified_count}')
print(f'unverified_pending_count: {result.unverified_pending_count}')
print(f'hard_rejected_count: {result.hard_rejected_count}')
print(f'llm_coverage: {result.llm_coverage:.1f}%')
print()
print(f'llm_direct: {len(result.llm_direct_candidates)}')
print(f'llm_indirect: {len(result.llm_indirect_candidates)}')
print(f'llm_complementary: {len(result.llm_complementary_candidates)}')
print(f'llm_unrelated: {len(result.llm_unrelated_candidates)}')
print(f'unverified_pending (pool items): {len(result.unverified_pending)}')
print()

# Data integrity
total_pools = (len(result.llm_direct_candidates) + len(result.llm_indirect_candidates) +
               len(result.llm_complementary_candidates) + len(result.llm_unrelated_candidates) +
               result.unverified_pending_count + result.hard_rejected_count)
integrity = result.unique_apps == total_pools
print(f'Integrity: {result.unique_apps} == {total_pools}: {"PASS" if integrity else "FAIL"}')

# Review Excel
rows = result.generate_review_rows()
print(f'Review rows: {len(rows)} == valid_candidates({result.valid_candidates}): {"PASS" if len(rows) == result.valid_candidates else "FAIL"}')
print(f'  batch1 (direct): {sum(1 for r in rows if r["review_batch"] == 1)}')
print(f'  batch2 (other): {sum(1 for r in rows if r["review_batch"] == 2)}')
print(f'  batch3 (unverified): {sum(1 for r in rows if r["review_batch"] == 3)}')

# Pool contents
print(f'\nDirect names: {[fc.app_name for fc in result.llm_direct_candidates]}')
print(f'Indirect names: {[fc.app_name for fc in result.llm_indirect_candidates]}')
print(f'Complementary names: {[fc.app_name for fc in result.llm_complementary_candidates]}')
print(f'Unrelated names: {[fc.app_name for fc in result.llm_unrelated_candidates]}')
print(f'Unverified first 3: {[fc.app_name for fc in result.unverified_pending[:3]]}')

# Validate key assertions
assert result.unique_apps == total_pools, f"Integrity FAIL: {result.unique_apps} != {total_pools}"
assert len(rows) == result.valid_candidates, f"Rows FAIL: {len(rows)} != {result.valid_candidates}"
assert result.skipped_due_limit > 0, "skipped_due_limit should be > 0"
assert result.llm_coverage < 100, f"llm_coverage should be < 100, got {result.llm_coverage}"
assert len(result.llm_direct_candidates) >= 4, f"Expected >= 4 direct, got {len(result.llm_direct_candidates)}"
assert len(result.llm_complementary_candidates) >= 2, f"Expected >= 2 complementary"
assert len(result.llm_indirect_candidates) >= 1, f"Expected >= 1 indirect"
assert len(result.llm_unrelated_candidates) >= 1, f"Expected >= 1 unrelated"
# Budget: only 10 LLM calls made
assert result.successful_calls == 10, f"Expected 10 calls, got {result.successful_calls}"

print("\n=== ALL CHECKS PASSED ===")
print(f"\nExpected: 120 = {len(result.llm_direct_candidates)}(direct) + "
      f"{len(result.llm_indirect_candidates)}(indirect) + "
      f"{len(result.llm_complementary_candidates)}(complementary) + "
      f"{len(result.llm_unrelated_candidates)}(unrelated) + "
      f"{result.unverified_pending_count}(unverified) + "
      f"{result.hard_rejected_count}(hard_rejected)")
