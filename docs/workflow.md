# 工作流说明：10阶段竞品分析流水线

## 总览

```
用户输入 (str)
  │
  ▼
┌─────────────────────────────────────────────────────────┐
│ 阶段1: 产品概念解析                                      │
│ 输入: str                                               │
│ 输出: ProductConcept                                    │
│ 方法: LLM 语义提取 → 结构化属性                          │
└─────────────────────────────────────────────────────────┘
  │
  ▼
┌─────────────────────────────────────────────────────────┐
│ 阶段2: 分类关键词生成                                    │
│ 输入: ProductConcept                                    │
│ 输出: list[CategoryKeyword]                             │
│ 方法: 按应用商店分类体系逐层展开（社交→聊天→通讯→交友…）   │
└─────────────────────────────────────────────────────────┘
  │
  ▼
┌─────────────────────────────────────────────────────────┐
│ 阶段3: 竞品广撒网                                        │
│ 输入: list[CategoryKeyword]                             │
│ 输出: list[RawDiscovery]                                │
│ 方法: App Store API + Google Play，逐词搜索，尽量多罗列  │
└─────────────────────────────────────────────────────────┘
  │
  ▼
┌─────────────────────────────────────────────────────────┐
│ 阶段4: 二次筛选                                          │
│ 输入: list[RawDiscovery]                                │
│ 输出: list[FilteredCompetitor]                          │
│ 方法: app_dedup → category_match → relevance → noise     │
└─────────────────────────────────────────────────────────┘
  │
  ▼
┌─────────────────────────────────────────────────────────┐
│ 阶段5: 基础数据采集                                      │
│ 输入: list[FilteredCompetitor]                          │
│ 输出: list[EnrichedCompetitor]                          │
│ 方法: 七麦/AppGrowing/易观/艾瑞/百度指数 → 汇总大表      │
└─────────────────────────────────────────────────────────┘
  │
  ├──────────────┬──────────────────────┐
  ▼              ▼                      ▼
┌──────────┐ ┌──────────┐ ┌──────────────────────────┐
│ 阶段6     │ │ 阶段8     │ │ 阶段9                     │
│ 分类分析  │ │ 市场环境  │ │ 核心竞品深度分析           │
│          │ │ 分析      │ │                          │
│ → 按产品 │ │ → PEST   │ │ → 定位/人群/需求/slogan   │
│ 模式/盈 │ │ + 市场规 │ │   历程/用户画像/盈利/功能   │
│ 利/人群 │ │ 模+趋势  │ │                          │
│ 分类     │ │          │ │                          │
└──────────┘ └──────────┘ └──────────────────────────┘
  │
  ▼
┌─────────────────────────────────────────────────────────┐
│ 阶段7: 核心竞品选择                                      │
│ 输入: list[CompetitorCategory]                          │
│ 输出: list[CoreCompetitor]                              │
│ 方法: 每类选1个 → 优先下载量大、使用人数多                │
└─────────────────────────────────────────────────────────┘
  │
  ▼
┌─────────────────────────────────────────────────────────┐
│ 阶段10: 报告生成                                         │
│ 输入: 全部上游数据                                       │
│ 输出: Report (4大部分)                                   │
│ 方法: Jinja2 模板渲染                                    │
└─────────────────────────────────────────────────────────┘
```

## 数据在流水线中的形态变换

```
CategoryKeyword       ← 应用商店分类体系展开
    │
RawDiscovery          ← 搜索原始条目（广撒网，不过滤）
    │ (app_dedup + category_match + relevance + noise)
FilteredCompetitor    ← 二次筛选后
    │ (七麦/AppGrowing/易观/艾瑞/百度指数)
EnrichedCompetitor    ← 汇总大表（全字段）
    │ (按产品模式/盈利/人群分类)
CompetitorCategory    ← 三维分类
    │ (每类选1个)
CoreCompetitor        ← 核心竞品
    │ (深度分析)
DeepAnalysis          ← 用户画像/历程/功能详解
    │
Report                ← 4大部分报告
```

## 阶段 I/O 速查表

| 阶段 | 输入 | 输出 | 数据来源 |
|------|------|------|---------|
| 1. 概念解析 | `str` | `ProductConcept` | LLM |
| 2. 关键词 | `ProductConcept` | `list[CategoryKeyword]` | 分类体系 + LLM |
| 3. 广撒网 | `list[CategoryKeyword]` | `list[RawDiscovery]` | App Store, Google Play |
| 4. 筛选 | `list[RawDiscovery]` | `list[FilteredCompetitor]` | 规则引擎 |
| 5. 数据采集 | `list[FilteredCompetitor]` | `list[EnrichedCompetitor]` | 七麦/AppGrowing/易观/艾瑞/百度指数 |
| 6. 分类 | `list[EnrichedCompetitor]` | `list[CompetitorCategory]` | LLM + 规则 |
| 7. 选择 | `list[CompetitorCategory]` | `list[CoreCompetitor]` | 排名算法 |
| 8. 市场 | `ProductConcept` | `MarketAnalysis` | 艾瑞/易观/行业报告 |
| 9. 深度 | `list[CoreCompetitor]` | `list[DeepAnalysis]` | 多平台综合 |
| 10. 报告 | 全部数据 | `Report` | Jinja2 |

## 分类体系（阶段2用）

```
社交
  ├── 聊天
  ├── 通讯
  ├── 交友
  │   ├── 陌生人社交
  │   ├── 恋爱交友
  │   └── 游戏交友
  ├── 社区
  │   ├── 兴趣社区
  │   ├── 游戏社区
  │   └── 内容社区
  ├── 语音社交
  └── 视频社交
```

## 数据平台与字段映射（阶段5用）

| 采集字段 | 主要平台 | 备用平台 |
|---------|---------|---------|
| app_name, version, last_updated | App Store / Google Play | 七麦 |
| downloads | 七麦数据 | Google Play |
| DAU, MAU | 易观千帆 | — |
| funding | Crunchbase / 新闻报道 | — |
| product_positioning | App Store 描述 + LLM | — |
| core_features | App Store 描述 + 官网 | — |
| revenue_model | 官网 + 应用内购买分析 | — |
| baidu_index_trend | 百度指数 | — |
| strengths / weaknesses | LLM 综合分析 | — |
