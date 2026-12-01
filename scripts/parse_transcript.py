#!/usr/bin/env python3
"""parse_transcript.py — 把会议转写/笔记解析为统一的分段 JSON。

用法:
    python3 parse_transcript.py <input> [-o output.json] [--format auto|txt|srt|vtt|json]
    python3 parse_transcript.py - --format txt -o /tmp/segments.json

输入:
    .txt / .md / .srt / .vtt / .json 文件，或标准输入 "-"。

输出 JSON:
    {
      "source": "会议.srt",
      "format": "srt",
      "stats": {
        "segments": 12,
        "speakers": ["张三"],
        "chars": 800,
        "duration_seconds": 300.0
      },
      "segments": [
        {"index": 0, "speaker": "张三", "start": 1.0, "end": 4.0,
         "start_text": "00:01", "text": "大家好"}
      ]
    }

只使用 Python 3 标准库。
"""

import argparse
import json
import re
import sys
from pathlib import Path

CUE_RE = re.compile(
    r"(?:(?P<index>\d+)\s*\n)?"
    r"(?P<start>\d{1,2}:\d{2}(?::\d{2})?[.,]\d{1,3})\s*-->\s*"
    r"(?P<end>\d{1,2}:\d{2}(?::\d{2})?[.,]\d{1,3})[^\n]*\n"
    r"(?P<body>.*?)(?=\n\s*\n|\Z)",
    re.DOTALL,
)
TAG_RE = re.compile(r"<[^>]+>")
V_SPEAKER_RE = re.compile(r"<v\s+([^>]+)>", re.IGNORECASE)

SPEAKER_BLACKLIST = {
    "会议主题", "会议时间", "会议地点", "会议名称", "参会人", "参会人员",
    "主持人", "记录人", "日期", "时间", "地点", "议程", "主题", "会议",
    "会议日期",
    "参会", "列席", "缺席",
}
NON_SPEAKER_WORDS = {"http", "https", "ftp", "file", "mailto"}
META_VALUE_KEYS = {"主持人", "记录人"}

INLINE_TIME_SPEAKER_RE = re.compile(
    r"^([\u4e00-\u9fa5A-Za-z][\u4e00-\u9fa5A-Za-z0-9_·.\- ]{0,19}?)"
    r"\s*[（(](\d{1,2}:\d{2}(?::\d{2})?)[)）]\s*[:：]?\s*(.*)$"
)
BRACKET_SPEAKER_RES = (
    re.compile(r"^【([^】]{1,20})】\s*[:：]?\s*(.*)$"),
    re.compile(r"^\[([^\]\n]{1,20})\]\s*[:：]?\s*(.*)$"),
)
LEADING_TIME_SPEAKER_RE = re.compile(
    r"^(\d{1,2}:\d{2}(?::\d{2})?)\s+([^\s:：]{1,20})\s+(.+)$"
)
COLON_SPEAKER_RE = re.compile(
    r"^([\u4e00-\u9fa5A-Za-z][\u4e00-\u9fa5A-Za-z0-9_·.\- ]{0,19})"
    r"\s*[:：]\s*(.+)$"
)


def clean_text(value):
    """去掉字幕标签、HTML 实体并收敛空白。"""
    if value is None:
        return ""
    text = TAG_RE.sub(" ", value)
    replacements = {
        "&nbsp;": " ",
        "&amp;": "&",
        "&lt;": "<",
        "&gt;": ">",
        "&quot;": '"',
        "&#39;": "'",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return re.sub(r"\s+", " ", text).strip()


def parse_timestamp(value):
    """把 00:01:02.500 / 01:02,500 转成秒；无法解析返回 None。"""
    if not value:
        return None
    normalized = str(value).strip().replace(",", ".")
    parts = normalized.split(":")
    try:
        numbers = [float(p) for p in parts]
    except ValueError:
        return None
    if len(numbers) == 3:
        hours, minutes, seconds = numbers
    elif len(numbers) == 2:
        hours, minutes, seconds = 0.0, numbers[0], numbers[1]
    else:
        return None
    return round(hours * 3600 + minutes * 60 + seconds, 3)


def format_timestamp(seconds):
    """秒 → HH:MM:SS 或 MM:SS。"""
    if seconds is None:
        return ""
    total = int(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def looks_like_meta_value(value):
    """判断冒号后的内容是否像元信息值（短名称，且不含句读）。"""
    value = (value or "").strip()
    if not value or len(value) > 12:
        return False
    return re.search(r"[，。！？,.!?；;、]", value) is None


def is_meta_label(name, content):
    """区分元信息字段与真实的说话人标签。

    「主持人」「记录人」既可能是元信息字段，也可能是说话人。冒号后是
    短名称时按元信息处理，是一句话时按说话人处理。
    """
    name = (name or "").strip()
    if name not in SPEAKER_BLACKLIST:
        return False
    if name in META_VALUE_KEYS:
        return looks_like_meta_value(content)
    return True


def split_speaker(line):
    """从一行文本中拆出 (speaker, text, timestamp)。

    speaker 为 None 表示该行没有可靠说话人标签，text 保持整行内容。
    """
    match = INLINE_TIME_SPEAKER_RE.match(line)
    if match:
        name = match.group(1).strip()
        content = match.group(3).strip()
        if not is_meta_label(name, content):
            return name, content, match.group(2)

    for pattern in BRACKET_SPEAKER_RES:
        match = pattern.match(line)
        if match:
            name = match.group(1).strip()
            content = match.group(2).strip()
            if name and not is_meta_label(name, content):
                return name, content, None

    match = LEADING_TIME_SPEAKER_RE.match(line)
    if match:
        name = match.group(2)
        content = match.group(3).strip()
        if not is_meta_label(name, content):
            return name, content, match.group(1)

    match = COLON_SPEAKER_RE.match(line)
    if match:
        name = match.group(1).strip()
        content = match.group(2).strip()
        if (
            name
            and not is_meta_label(name, content)
            and name.lower() not in NON_SPEAKER_WORDS
            and "//" not in name
        ):
            return name, content, None

    return None, line, None


def make_segment(speaker, text, start=None, end=None):
    """统一构造分段记录。"""
    return {
        "index": 0,
        "speaker": speaker or "未标注",
        "start": start,
        "end": end,
        "start_text": format_timestamp(start),
        "text": text,
    }


def parse_plain(text):
    """逐行解析纯文本 / Markdown 笔记。"""
    segments = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.upper() == "WEBVTT":
            continue
        speaker, content, timestamp = split_speaker(line)
        if not content:
            content = line
        start = parse_timestamp(timestamp) if timestamp else None
        segments.append(make_segment(speaker, clean_text(content), start, None))
    return segments


def parse_cues(text):
    """解析 SRT / VTT 字幕块。"""
    matches = list(CUE_RE.finditer(text))
    if not matches:
        return parse_plain(text)

    segments = []
    for match in matches:
        start = parse_timestamp(match.group("start"))
        end = parse_timestamp(match.group("end"))
        body = match.group("body") or ""

        speaker = None
        voice = V_SPEAKER_RE.search(body)
        if voice:
            candidate = clean_text(voice.group(1))
            if candidate and ":" not in candidate:
                speaker = candidate

        content = clean_text(TAG_RE.sub(" ", body))
        if not content:
            continue

        inline_speaker, inline_content, inline_time = split_speaker(content)
        if inline_speaker:
            speaker = inline_speaker
        if inline_content:
            content = inline_content
        if inline_time and start is None:
            start = parse_timestamp(inline_time)

        segments.append(make_segment(speaker, content, start, end))
    return segments


def parse_json(text):
    """解析已结构化的 JSON 数组或对象。"""
    data = json.loads(text)
    if isinstance(data, dict):
        raw = data.get("segments")
        if raw is None:
            raw = data.get("items")
        if raw is None:
            raw = data.get("data")
        if isinstance(raw, dict):
            raw = raw.get("segments")
    elif isinstance(data, list):
        raw = data
    else:
        raise ValueError("JSON 顶层必须是对象或数组")

    if not isinstance(raw, list):
        raise ValueError("JSON 中未找到 segments 数组")

    segments = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        speaker = item.get("speaker") or item.get("name") or item.get("role")
        content = (
            item.get("text")
            or item.get("content")
            or item.get("utterance")
            or item.get("message")
        )
        if not content:
            continue
        start = item.get("start", item.get("start_time", item.get("timestamp")))
        end = item.get("end", item.get("end_time"))
        if isinstance(start, str):
            start = parse_timestamp(start)
        if isinstance(end, str):
            end = parse_timestamp(end)
        if not isinstance(start, (int, float)):
            start = None
        if not isinstance(end, (int, float)):
            end = None
        segments.append(
            make_segment(str(speaker).strip() if speaker else None, clean_text(str(content)), start, end)
        )
    return segments


def dedupe_segments(segments):
    """去掉相邻的完全重复行，并重新编号。"""
    result = []
    for segment in segments:
        if (
            result
            and segment["text"] == result[-1]["text"]
            and segment["speaker"] == result[-1]["speaker"]
        ):
            if segment["end"] is not None and result[-1]["end"] is None:
                result[-1]["end"] = segment["end"]
            continue
        result.append(segment)
    for index, segment in enumerate(result):
        segment["index"] = index
    return result


def build_stats(segments):
    """统计分段数、说话人、字数和跨度。"""
    speakers = []
    for segment in segments:
        name = segment.get("speaker")
        if name and name != "未标注" and name not in speakers:
            speakers.append(name)
    starts = [s["start"] for s in segments if isinstance(s.get("start"), (int, float))]
    ends = [s["end"] for s in segments if isinstance(s.get("end"), (int, float))]
    duration = 0.0
    if starts and ends:
        duration = max(ends) - min(starts)
    return {
        "segments": len(segments),
        "speakers": speakers,
        "chars": sum(len(s["text"]) for s in segments),
        "duration_seconds": round(max(duration, 0.0), 3),
    }


def detect_format(path, text):
    """根据扩展名和内容判断格式。"""
    suffix = Path(path).suffix.lower().lstrip(".") if path else ""
    if suffix in {"srt", "vtt", "json"}:
        return suffix
    if text.lstrip().upper().startswith("WEBVTT"):
        return "vtt"
    if "-->" in text:
        return "srt"
    stripped = text.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            json.loads(text)
            return "json"
        except (ValueError, TypeError):
            pass
    return "txt"


def read_input(path):
    """读取文件或标准输入。"""
    if path == "-":
        return sys.stdin.read(), "<stdin>"
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"输入文件不存在: {path}")
    return source.read_text(encoding="utf-8-sig"), str(source)


def main():
    parser = argparse.ArgumentParser(
        description="把会议转写或笔记解析为统一的分段 JSON"
    )
    parser.add_argument("input", help="输入文件路径；使用 - 表示标准输入")
    parser.add_argument("-o", "--output", help="输出 JSON 文件路径；缺省输出到标准输出")
    parser.add_argument(
        "--format",
        choices=["auto", "txt", "srt", "vtt", "json"],
        default="auto",
        help="输入格式，默认自动识别",
    )
    parser.add_argument("--indent", type=int, default=2, help="JSON 缩进，默认 2")
    args = parser.parse_args()

    try:
        text, source = read_input(args.input)
    except (FileNotFoundError, OSError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2

    if not text.strip():
        print("错误: 输入内容为空", file=sys.stderr)
        return 2

    fmt = args.format
    if fmt == "auto":
        fmt = detect_format(source, text)

    try:
        if fmt in {"srt", "vtt"}:
            segments = parse_cues(text)
        elif fmt == "json":
            segments = parse_json(text)
        else:
            segments = parse_plain(text)
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        print(f"错误: 解析 {fmt} 失败: {exc}", file=sys.stderr)
        return 2

    segments = dedupe_segments(segments)
    if not segments:
        print("错误: 未解析到任何有效内容", file=sys.stderr)
        return 2

    payload = {
        "source": source,
        "format": fmt,
        "stats": build_stats(segments),
        "segments": segments,
    }
    output = json.dumps(payload, ensure_ascii=False, indent=args.indent)

    if args.output:
        try:
            Path(args.output).write_text(output + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"错误: 写入输出文件失败: {exc}", file=sys.stderr)
            return 2
        print(
            f"已解析 {len(segments)} 段，说话人 {len(payload['stats']['speakers'])} 个 → {args.output}",
            file=sys.stderr,
        )
    else:
        print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())