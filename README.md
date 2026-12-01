# 会议纪要整理 Skill（meeting-minutes）

把会议录音转写、聊天记录、速记笔记整理为结构化会议纪要：自动提取核心结论、决策、待办事项、风险与遗留问题，并检查待办是否具备责任人和截止时间。

适用于周会、评审会、项目例会、客户访谈、复盘会等会后整理场景。

- 版本：v1.0.0（2026-11-26 创建于华为云 CodeArts）
- 模型：DeepSeek-V4.1-Flash-1017
- 场景：通用场景 / 效率工具
- 已发布：华为云 Skill 市场（2026-11-26，submit_id 24943）
- 静态检查 FAIL=0，端到端测试 40/40 通过

## 适用输入

- 转写文件：`.txt`、`.md`、`.srt`、`.vtt`、`.json`
- 用户直接粘贴的会议文字
- 已结构化的 `segments` 数组（`speaker` / `text` / `start` / `end`）

技能本身不负责录音与语音转写，输入必须是文字。

## 工作流

### 1. 解析输入（脚本）

```bash
python3 scripts/parse_transcript.py <输入文件> -o /tmp/meeting_segments.json
```

自动识别 `srt` / `vtt` / `json` / 纯文本，清洗时间轴标签、合并重复行、识别说话人，输出统一分段 JSON。粘贴文本可先写入临时文件，或使用 `-` 从标准输入读取。

### 2. 语义整理（模型）

按 `references/extraction-rules.md` 抽取：会议元信息、议题、核心结论、决策、待办事项、风险与遗留问题。

### 3. 产出结构化结果

按 `assets/structured-minutes.schema.json` 组织 JSON，字段映射见 `references/minutes-format.md`。不要在结构化结果中编造原文没有的人名、日期或结论。

### 4. 渲染纪要（脚本）

```bash
python3 scripts/render_minutes.py --input /tmp/meeting_structured.json --output 会议纪要.md
```

使用 `assets/minutes-template.md` 的固定结构渲染，自动检查缺责任人、缺截止时间、缺结论、缺议题标题等问题；有错误时返回非零退出码且不写文件，`--strict` 时警告也视为失败。

### 5. 质量自检与交付

对照 `references/extraction-rules.md` 的自检清单逐项确认，然后输出最终 Markdown。若用户需要，可再补一份「待办清单」纯列表。

## 输出规范

默认输出六段结构：

| 章节 | 内容 |
|------|------|
| 一、会议信息 | 主题、日期、时间、地点、主持人、参会人、缺席人 |
| 二、核心结论 | 3 至 8 条可验证的结论 |
| 三、待办事项 | 表格：序号、事项、责任人、截止时间、优先级、状态 |
| 四、议题讨论 | 每个议题的小结、讨论要点、形成的决策 |
| 五、风险与遗留问题 | 风险、阻塞、需要下次会议继续讨论的问题 |
| 六、会议来源 | 原始材料名称或来源说明 |

## 核心规则

- **不编造**：参会人、结论、日期、金额、责任人必须来自输入材料；缺失写「待确认」，不猜测。
- **结论可追溯**：每条结论对应原文中的明确表述或多人一致意见，不把个人建议写成已定结论。
- **待办四要素**：事项、责任人、截止时间、状态。责任人未明确时写「待确认」，并在纪要中提示需要补充。
- **相对时间换算**：结合会议日期把「下周三」「本月底」换算为绝对日期；无法换算时保留原文并标注「待确认」。
- **区分状态**：明确区分「已决定」「建议」「待定」，不混写。
- **隐私最小化**：不输出与会议主题无关的个人敏感信息、联系方式、账号口令。
- **长会用分段**：超长转写可分议题批次处理，合并时保持议题编号和结论一致。

## 脚本

| 脚本 | 用途 |
|------|------|
| `scripts/parse_transcript.py` | 转写/笔记 → 分段 JSON（`<input>`、`-o`、`--format auto\|txt\|srt\|vtt\|json`） |
| `scripts/render_minutes.py` | 结构化 JSON → Markdown 纪要并校验（`--input`、`--output`、`--template`、`--strict`、`--title`） |

两个脚本只依赖 Python 3 标准库，均可用 `--help` 查看完整参数。

## 文件结构

```
meeting-minutes/
├── SKILL.md                                # Skill 定义与完整工作流
├── README.md                               # 本文件
├── scripts/
│   ├── parse_transcript.py                 # 解析转写为分段 JSON
│   └── render_minutes.py                   # 渲染 Markdown 纪要并校验
├── references/
│   ├── extraction-rules.md                 # 结论/决策/待办/风险的判定与自检清单
│   └── minutes-format.md                   # 章节定义、写法、示例、空值规则
└── assets/
    ├── minutes-template.md                 # 渲染使用的固定结构
    └── structured-minutes.schema.json      # 结构化中间结果字段定义
```

## 边界

- 不负责录音、语音转写、说话人声纹识别；无文字材料时先请用户提供转写稿。
- 不替代正式决议文件；纪要是记录，不是审批件。
- 输入材料相互冲突时保留分歧并标注来源，不做单方面裁定。
