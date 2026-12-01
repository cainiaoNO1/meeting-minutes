#!/usr/bin/env python3
"""render_minutes.py — 把结构化会议 JSON 渲染为 Markdown 纪要，并做完整性校验。

用法:
    python3 render_minutes.py --input structured.json --output 会议纪要.md
    python3 render_minutes.py --input structured.json --template assets/minutes-template.md
    python3 render_minutes.py --input structured.json --strict

输入 JSON 字段见 assets/structured-minutes.schema.json。

校验规则:
    - title 必填
    - 待办事项缺少事项 → 错误；缺少责任人 / 截止时间 → 警告并写「待确认」
    - 没有核心结论、没有待办、没有议题 → 警告
    - 模板缺少占位符 → 错误

退出码:
    0 成功（可能有警告）
    1 --strict 模式下存在警告
    2 存在错误，未生成纪要

只使用 Python 3 标准库。
"""

import argparse
import json
import re
import sys
from pathlib import Path

DEFAULT_TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "minutes-template.md"

REQUIRED_TOKENS = [
    "{{TITLE}}", "{{DATE}}", "{{TIME}}", "{{LOCATION}}", "{{HOST}}",
    "{{ATTENDEES}}", "{{ABSENTEES}}", "{{CONCLUSIONS}}", "{{ACTIONS_TABLE}}",
    "{{TOPICS}}", "{{RISKS}}", "{{OPEN_ISSUES}}", "{{SOURCE}}",
]


def as_text(value, default=""):
    """把标量或列表转成单行文本。"""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip() or default
    if isinstance(value, (list, tuple, set)):
        items = [str(item).strip() for item in value if str(item).strip()]
        return "、".join(items) if items else default
    return str(value).strip() or default


def as_list(value):
    """把字符串或数组转成去空列表。"""
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value).strip()]


def escape_cell(value):
    """转义 Markdown 表格单元格。"""
    return str(value).replace("|", "\\|").replace("\n", "<br>")


def normalize_action(item, index, errors, warnings):
    """规范化单条待办。"""
    if not isinstance(item, dict):
        warnings.append(f"第 {index} 条待办不是对象，已跳过")
        return None
    task = as_text(
        item.get("task") or item.get("item") or item.get("action") or item.get("content")
    )
    if not task:
        warnings.append(f"第 {index} 条待办缺少事项，已跳过")
        return None
    owner = as_text(item.get("owner") or item.get("assignee") or item.get("responsible"))
    due = as_text(item.get("due") or item.get("deadline") or item.get("due_date"))
    priority = as_text(item.get("priority"), "中")
    status = as_text(item.get("status"), "待开始")
    if owner.lower() in {"", "待确认", "tbd", "未指定"}:
        owner = "待确认"
        warnings.append(f"待办「{task}」缺少责任人")
    if due.lower() in {"", "待确认", "tbd", "未指定"}:
        due = "待确认"
        warnings.append(f"待办「{task}」缺少截止时间")
    return {
        "task": task,
        "owner": owner,
        "due": due,
        "priority": priority,
        "status": status,
    }


def normalize(data):
    """校验并规范化输入，返回 (normalized, errors, warnings)。"""
    errors = []
    warnings = []

    if not isinstance(data, dict):
        return None, ["输入 JSON 顶层必须是对象"], warnings

    title = as_text(data.get("title") or data.get("topic"))
    if not title:
        errors.append("缺少会议主题 title")
        title = "未命名会议"

    date = as_text(data.get("date"))
    if not date:
        warnings.append("缺少会议日期 date")
        date = "待确认"

    attendees = as_list(data.get("attendees"))
    if isinstance(data.get("attendees"), dict):
        attendees = as_list(data["attendees"].get("present"))
        absentees = as_list(data["attendees"].get("absent"))
    else:
        absentees = as_list(data.get("absentees"))

    raw_topics = data.get("topics")
    topics = []
    if raw_topics is not None and not isinstance(raw_topics, list):
        errors.append("topics 必须是数组")
        raw_topics = []
    for position, topic in enumerate(raw_topics or [], start=1):
        if not isinstance(topic, dict):
            warnings.append(f"第 {position} 个议题不是对象，已跳过")
            continue
        name = as_text(topic.get("title") or topic.get("topic"))
        if not name:
            name = f"议题 {position}"
            warnings.append(f"第 {position} 个议题缺少标题，已自动编号")
        topics.append(
            {
                "title": name,
                "summary": as_text(topic.get("summary") or topic.get("overview")),
                "discussion": as_list(
                    topic.get("discussion") or topic.get("points") or topic.get("details")
                ),
                "decisions": as_list(
                    topic.get("decisions") or topic.get("decision") or topic.get("resolutions")
                ),
            }
        )

    conclusions = as_list(
        data.get("conclusions") or data.get("key_points") or data.get("conclusion")
    )
    if not conclusions:
        warnings.append("缺少核心结论")

    raw_actions = (
        data.get("actions") or data.get("action_items") or data.get("task_list") or []
    )
    if not isinstance(raw_actions, list):
        errors.append("actions 必须是数组")
        raw_actions = []
    actions = []
    for position, item in enumerate(raw_actions, start=1):
        action = normalize_action(item, position, errors, warnings)
        if action:
            actions.append(action)
    if not actions:
        warnings.append("没有解析到任何待办事项")

    risks = as_list(data.get("risks") or data.get("risk"))
    open_issues = as_list(
        data.get("open_issues") or data.get("parking_lot") or data.get("follow_ups")
    )
    if not topics:
        warnings.append("没有解析到任何议题")

    normalized = {
        "title": title,
        "date": date,
        "time": as_text(data.get("time"), "待确认"),
        "location": as_text(data.get("location"), "待确认"),
        "host": as_text(data.get("host") or data.get("chair"), "待确认"),
        "attendees": attendees,
        "absentees": absentees,
        "conclusions": conclusions,
        "topics": topics,
        "actions": actions,
        "risks": risks,
        "open_issues": open_issues,
        "source": as_text(
            data.get("source") or data.get("transcript") or data.get("reference"),
            "用户提供的会议材料",
        ),
    }
    return normalized, errors, warnings


def render_conclusions(items):
    if not items:
        return "- 本次会议未形成明确结论。"
    return "\n".join(f"{index}. {item}" for index, item in enumerate(items, start=1))


def render_actions_table(actions):
    if not actions:
        return "| - | 本次会议未记录待办事项。 | - | - | - | - |"
    lines = [
        "| 序号 | 待办事项 | 责任人 | 截止时间 | 优先级 | 状态 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for index, action in enumerate(actions, start=1):
        lines.append(
            "| {index} | {task} | {owner} | {due} | {priority} | {status} |".format(
                index=index,
                task=escape_cell(action["task"]),
                owner=escape_cell(action["owner"]),
                due=escape_cell(action["due"]),
                priority=escape_cell(action["priority"]),
                status=escape_cell(action["status"]),
            )
        )
    return "\n".join(lines)


def render_topics(topics):
    if not topics:
        return "本次会议未记录议题讨论内容。"
    blocks = []
    for index, topic in enumerate(topics, start=1):
        lines = [f"### 4.{index} {topic['title']}"]
        if topic["summary"]:
            lines.append("")
            lines.append(topic["summary"])
        if topic["discussion"]:
            lines.append("")
            lines.append("**讨论要点**")
            lines.extend(f"- {point}" for point in topic["discussion"])
        if topic["decisions"]:
            lines.append("")
            lines.append("**形成决策**")
            lines.extend(f"- {decision}" for decision in topic["decisions"])
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def render_bullets(items, empty_text):
    if not items:
        return f"- {empty_text}"
    return "\n".join(f"- {item}" for item in items)


def render(template_text, normalized):
    """替换模板占位符。"""
    replacements = {
        "{{TITLE}}": normalized["title"],
        "{{DATE}}": normalized["date"],
        "{{TIME}}": normalized["time"],
        "{{LOCATION}}": normalized["location"],
        "{{HOST}}": normalized["host"],
        "{{ATTENDEES}}": as_text(normalized["attendees"], "待确认"),
        "{{ABSENTEES}}": as_text(normalized["absentees"], "无"),
        "{{CONCLUSIONS}}": render_conclusions(normalized["conclusions"]),
        "{{ACTIONS_TABLE}}": render_actions_table(normalized["actions"]),
        "{{TOPICS}}": render_topics(normalized["topics"]),
        "{{RISKS}}": render_bullets(normalized["risks"], "暂无已知风险。"),
        "{{OPEN_ISSUES}}": render_bullets(
            normalized["open_issues"], "暂无遗留问题。"
        ),
        "{{SOURCE}}": normalized["source"],
    }
    result = template_text
    for token, value in replacements.items():
        result = result.replace(token, value)
    return result.rstrip() + "\n"


def main():
    parser = argparse.ArgumentParser(description="把结构化会议 JSON 渲染为 Markdown 纪要")
    parser.add_argument("--input", "-i", required=True, help="结构化会议 JSON 路径")
    parser.add_argument("--output", "-o", help="输出 Markdown 路径；缺省输出到标准输出")
    parser.add_argument(
        "--template",
        default=str(DEFAULT_TEMPLATE),
        help="Markdown 模板路径，默认使用 assets/minutes-template.md",
    )
    parser.add_argument("--title", help="覆盖 JSON 中的会议主题")
    parser.add_argument(
        "--strict", action="store_true", help="存在警告时也返回失败（退出码 1）"
    )
    args = parser.parse_args()

    input_path = Path(args.input)
    if not input_path.is_file():
        print(f"错误: 输入文件不存在: {args.input}", file=sys.stderr)
        return 2
    try:
        data = json.loads(input_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"错误: 读取 JSON 失败: {exc}", file=sys.stderr)
        return 2

    if args.title:
        if not isinstance(data, dict):
            print("错误: 使用 --title 时 JSON 顶层必须是对象", file=sys.stderr)
            return 2
        data["title"] = args.title

    normalized, errors, warnings = normalize(data)

    template_path = Path(args.template)
    if not template_path.is_file():
        print(f"错误: 模板文件不存在: {template_path}", file=sys.stderr)
        return 2
    template_text = template_path.read_text(encoding="utf-8")
    missing = [p for p in REQUIRED_TOKENS if p not in template_text]
    if missing:
        errors.append("模板缺少占位符: " + "、".join(missing))

    for warning in warnings:
        print(f"[WARN] {warning}", file=sys.stderr)
    for error in errors:
        print(f"[ERROR] {error}", file=sys.stderr)

    if errors:
        print("未生成纪要：请修正上述错误后重试。", file=sys.stderr)
        return 2
    if args.strict and warnings:
        print("--strict 模式下存在警告，未生成纪要。", file=sys.stderr)
        return 1

    markdown = render(template_text, normalized)

    if args.output:
        try:
            Path(args.output).write_text(markdown, encoding="utf-8")
        except OSError as exc:
            print(f"错误: 写入纪要失败: {exc}", file=sys.stderr)
            return 2
        print(
            f"已生成纪要 → {args.output}（待办 {len(normalized['actions'])} 条，"
            f"警告 {len(warnings)} 条）",
            file=sys.stderr,
        )
    else:
        print(markdown, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())