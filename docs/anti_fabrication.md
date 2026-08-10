# 反编造原则与实施规范

## 为什么需要反编造

LLM 具有"幻觉"倾向——在缺乏信息时会编造看似合理但错误的内容。在竞品分析场景中，编造的危害包括：

- 虚构不存在的竞品特征
- 给竞品赋予错误的用户规模、融资数据
- 使用户做出基于错误信息的决策

## 核心规则

### 规则1：SourcedFact 是数据的唯一合法形态

系统内任何事实数据点必须使用 `SourcedFact` 包装。以下写法**不允许**：

```python
# 不允许：裸数据
description: str = "米游社是米哈游旗下的游戏社区"

# 正确：包装后的数据
description: SourcedFact[str] = SourcedFact(
    value="米游社是米哈游旗下的游戏社区",
    source="https://www.miyoushe.com/about",
    collected_at=datetime(2026, 7, 30),
    confidence=Confidence.HIGH,
)
```

### 规则2：value=None 是合法的

`SourcedFact(value=None)` 表示"已查询但未找到此信息"，与"尚未查询"是完全不同的状态。系统必须在报告中体现这种区别。

```python
# "尚未查询" → 不在 EnrichedCompetitor 中
# "已查询但未找到" → SourcedFact(value=None, note="官网未提及定价")
EnrichedCompetitor(
    ...
    pricing=SourcedFact(
        value=None,
        source="https://example.com/pricing",
        collected_at=datetime.now(),
        confidence=Confidence.LOW,
        note="定价页面返回404",
    ),
    ...
)
```

### 规则3：LLM 提示词必须包含反编造约束

每个使用 LLM 的阶段，其 system prompt 必须包含：

```
IMPORTANT: You must adhere to the following rules:
1. Only extract information that is explicitly present in the provided source text.
2. If a piece of information is not found, return null/None for that field.
3. Never invent, infer, or guess data points that are not directly stated.
4. If you are unsure about any information, mark it as unknown.
5. For every extracted value, cite the specific sentence or section from the source.
```

### 规则4：所有数据点可追溯

每个 `SourcedFact` 通过三重信息实现可追溯：

| 字段 | 用途 | 示例 |
|------|------|------|
| `source` | 数据来源 | `"https://www.miyoushe.com/about"` |
| `collected_at` | 采集时间 | `2026-07-30T14:30:00` |
| `confidence` | 可信度 | `HIGH` / `MEDIUM` / `LOW` / `UNVERIFIED` |

### 规则5：报告必须包含数据缺口

报告附录B（"数据缺口说明"）专门列出所有 `value=None` 的字段，格式：

```markdown
## 7. 数据缺口说明

以下数据点在采集过程中未能获取，标注为"未知"：

| 竞品 | 缺失字段 | 查询来源 | 备注 |
|------|---------|---------|------|
| 米游社 | MAU | 官网、App Store | 官方未公开 |
| NGA | 定价 | 官网 | 免费产品，未找到定价页面 |
| ... | ... | ... | ... |

完整度：62% (87/140 个字段有数据)
```

## 实施检查清单

在实现每个阶段时，确保：

- [ ] 阶段1：用户未提及的属性 → `SourcedFact(value=None)`
- [ ] 阶段2：每条搜索词记录 `rationale` 和 `generated_from`
- [ ] 阶段3：每条结果绑定 `source_query` 和 `rank`
- [ ] 阶段4：每个过滤决策可解释（记录 `filter_passed` / `filter_rejected_by`）
- [ ] 阶段5：每个字段绑定来源 URL + 采集时间
- [ ] 阶段6：排名理由显式记录在 `selection_rationale` 中
- [ ] 阶段10：`Report.unknown_fields` 汇总所有数据缺口
