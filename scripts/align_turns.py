#!/usr/bin/env python3
"""Align local ASR to diarization, then apply a relative or confirmed wall clock."""

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import re
import unicodedata
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from local_io import atomic_output, read_json, write_json

UNKNOWN = "发言人待核"
ID = r"[a-z][a-z0-9-]{0,95}"
TURN_MARKER = re.compile(rf"(?m)^<!-- turn:({ID}) -->[ \t]*\n(?:[ \t]*\n)*\*\*([^\n　]+)　")
RECORDING_MARKER = re.compile(
    rf"(?m)^<!-- recording:({ID}) -->[ \t]*\n(?:[ \t]*\n)*## [^\n]+\n"
    r"(?:[ \t]*\n)*<!-- clock -->[ \t]*\n(?:[ \t]*\n)*([^\n]+)"
)
ESCAPED = re.compile(r"([\\`*_{}\[\]<>~^$&#!])")


class SpeakerTimeline:
    """Disjoint intervals make overlap and speaker gaps explicit."""

    def __init__(self, segments):
        events = defaultdict(Counter)
        for segment in segments:
            start, end, speaker = segment["start"], segment["end"], segment["speaker"]
            if end <= start:
                continue
            events[start][speaker] += 1
            events[end][speaker] -= 1
        self.intervals = []
        active = Counter()
        previous = None
        for time, changes in sorted(events.items()):
            if previous is not None and active:
                self.intervals.append((previous, time, next(iter(active)) if len(active) == 1 else None))
            active.update(changes)
            active = +active
            previous = time
        self.ends = [end for _, end, _ in self.intervals]

    def assign(self, start, end):
        if end <= start:
            return None
        support = Counter()
        for index in range(bisect_right(self.ends, start), len(self.intervals)):
            left, right, speaker = self.intervals[index]
            if left >= end:
                break
            support[speaker] += min(end, right) - max(start, left)
        overlap = support.pop(None, 0)
        if overlap >= 0.35 * (end - start) or not support:
            return None
        best, seconds = support.most_common(1)[0]
        return best if seconds >= 0.55 * (end - start) else None


def units_with_offsets(segment):
    """Use model tokens only when they can be mapped to the recognized text losslessly."""
    text = segment["text"]
    char_offsets = [i for i, char in enumerate(text) if not char.isspace()]
    compact = "".join(text[i] for i in char_offsets)
    units = []
    cursor = 0
    for piece in segment.get("pieces", []):
        fragment = "".join(char for char in piece["text"].replace("▁", " ") if not char.isspace())
        if not fragment:
            continue
        if not compact.startswith(fragment, cursor):
            return []
        offset = char_offsets[cursor]
        cursor += len(fragment)
        if all(unicodedata.category(char).startswith("P") for char in fragment):
            continue
        if units and offset:
            # Keep adjacent ASCII letters/digits in one word when SenseVoice timestamps characters.
            previous_char = text[offset - 1]
            if previous_char.isascii() and previous_char.isalnum() and fragment[0].isascii() and fragment[0].isalnum():
                units[-1]["ends_at"] = piece.get("end", float(piece["start"]) + 0.06)
                continue
        units.append({
            "offset": offset,
            "starts_at": float(piece["start"]),
            "ends_at": piece.get("end"),
        })
    if cursor != len(compact):
        return []
    start, end = segment["start"], segment["end"]
    for index, item in enumerate(units):
        at = min(end, max(start, item["starts_at"]))
        if index and at < units[index - 1]["start"]:
            return []
        next_at = units[index + 1]["starts_at"] if index + 1 < len(units) else end
        out = float(item["ends_at"]) if item["ends_at"] is not None else min(at + 0.35, next_at)
        item["start"] = at
        item["end"] = min(end, max(at + 0.06, out))
    return units


def partition(segment, timeline):
    text = segment["text"].strip()
    if not text:
        return
    start, end = segment["start"], segment["end"]
    units = units_with_offsets(segment)
    if len(units) < 2:
        yield 0, start, end, timeline.assign(start, end), text
        return

    groups = []
    for unit in units:
        speaker = timeline.assign(unit["start"], unit["end"])
        if groups and groups[-1]["speaker"] == speaker:
            groups[-1]["end"] = max(groups[-1]["end"], unit["end"])
        else:
            groups.append({
                "offset": unit["offset"], "start": unit["start"], "end": unit["end"], "speaker": speaker,
            })
    # Preserve opening punctuation and give each group all text up to the next group.
    groups[0]["offset"] = 0
    for index, group in enumerate(groups):
        stop = groups[index + 1]["offset"] if index + 1 < len(groups) else len(segment["text"])
        contents = segment["text"][group["offset"]:stop].strip()
        if contents:
            yield group["offset"], group["start"], group["end"], group["speaker"], contents


def keyed_options(values, count, name):
    parsed = {}
    for value in values:
        number, equal, setting = value.partition("=")
        if not (equal and number.isascii() and number.isdigit() and 1 <= int(number) <= count and setting.strip()):
            raise ValueError(f"{name} 需要“录音序号=值”，序号范围为 1 到 {count}。")
        index = int(number)
        if index in parsed:
            raise ValueError(f"{name} 重复指定了第 {index} 段录音。")
        parsed[index] = setting.strip()
    return parsed


def parse_time(text, zone):
    stamp = datetime.fromisoformat(text)
    if "T" not in text and " " not in text:
        raise ValueError("请填写带时分秒的 ISO 8601 时间。")
    if stamp.tzinfo is not None:
        return stamp.astimezone(zone) if zone else stamp
    if zone is None:
        raise ValueError("实际时间需要 UTC 偏移，或用 --timezone 指定 IANA 时区。")
    valid = []
    for fold in (0, 1):
        local = stamp.replace(tzinfo=zone, fold=fold)
        round_trip = local.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)
        if round_trip == stamp and all(local.utcoffset() != other.utcoffset() for other in valid):
            valid.append(local)
    if len(valid) != 1:
        raise ValueError("该本地时刻缺失或有歧义，请直接填写已确认的 UTC 偏移。")
    return valid[0]


def add_seconds(stamp, seconds):
    return (stamp.astimezone(timezone.utc) + timedelta(seconds=seconds)).astimezone(stamp.tzinfo)


def relative(seconds):
    whole, millis = divmod(round(seconds * 1000), 1000)
    minutes, second = divmod(whole, 60)
    hours, minute = divmod(minutes, 60)
    return f"{hours:02}:{minute:02}:{second:02}.{millis:03}"


def display_range(start, end, clock, full_date, show_offset):
    if clock is None:
        return relative(start), relative(end)
    first, last = add_seconds(clock, start), add_seconds(clock, end)
    changed_offset = last.utcoffset() != first.utcoffset()
    show_offset = show_offset or first.utcoffset() != clock.utcoffset() or changed_offset
    full_date = full_date or first.date() != last.date()

    def render(stamp, date_prefix, offset_suffix):
        if not offset_suffix:
            stamp = stamp.replace(tzinfo=None)
        timestamp = stamp.isoformat(sep=" ", timespec="milliseconds")
        return timestamp if date_prefix else timestamp[11:]

    return (
        render(first, full_date, show_offset),
        render(last, last.date() != first.date(), changed_offset),
    )


def clock_line(recording):
    if not recording["origin"]:
        return "时间以录音开头为起点。"
    source = "由已确认的结束时刻减去录音时长计算" if recording["origin_kind"] == "end" else "采用已确认的起录时刻"
    return f"起录时刻 {recording['origin']}（{source}）。"


def assemble(recordings, starts, ends, names, zone, require_absolute):
    out = []
    seen = set()
    for index, raw in enumerate(recordings, 1):
        recording_id = raw["id"]
        if not re.fullmatch(ID, recording_id) or recording_id in seen:
            raise ValueError("录音 ID 无效或重复。")
        seen.add(recording_id)
        duration = float(raw["duration"])
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("录音时长必须是有限正数。")
        clock, origin = None, None
        if index in starts:
            clock, origin = parse_time(starts[index], zone), "start"
        elif index in ends:
            clock, origin = add_seconds(parse_time(ends[index], zone), -duration), "end"
        elif require_absolute:
            raise ValueError(f"请确认第 {index} 段录音的起录时刻和时区，或填写已确认的结束时刻。")
        full_date, show_offset = False, False
        if clock:
            last = add_seconds(clock, duration)
            full_date = last.date() != clock.date()
            show_offset = last.utcoffset() != clock.utcoffset()

        timeline = SpeakerTimeline(raw["speakers"])
        numbers, turns = {}, []
        for part, segment in enumerate(raw["segments"], 1):
            if not (0 <= segment["start"] < segment["end"] <= duration + 0.001):
                raise ValueError(f"第 {index} 段录音识别区间超出有效范围。")
            for char, start, end, label, text in partition(segment, timeline):
                if label is not None:
                    numbers.setdefault(label, len(numbers) + 1)
                first_time, last_time = display_range(start, end, clock, full_date, show_offset)
                turns.append({
                    "id": f"t-{recording_id}-{part}-{char}",
                    "start_seconds": round(start, 6), "end_seconds": round(end, 6),
                    "time_start": first_time, "time_end": last_time,
                    "speaker": UNKNOWN if label is None else f"发言人{numbers[label]}",
                    "text": text,
                })
        out.append({
            "id": recording_id, "name": names.get(index, raw["name"]), "duration": duration,
            "origin": clock.isoformat(timespec="milliseconds") if clock else None,
            "origin_kind": origin,
            "turns": turns,
        })
    return out


def safe_text(text):
    return ESCAPED.sub(r"\\\1", " ".join(text.split()))


def markdown(recordings, title, summary):
    lines = [
        "---", "title: " + json.dumps(title, ensure_ascii=False), "lang: zh-Hans", "---", "",
        "<!-- summary -->", "", "# 录音摘要", "", summary.strip(), "",
        "<!-- transcript -->", "", "# 转录文本", "",
    ]
    for recording in recordings:
        lines.extend([
            f"<!-- recording:{recording['id']} -->", "", f"## {safe_text(recording['name'])}", "",
            "<!-- clock -->", "", clock_line(recording), "",
        ])
        if not recording["turns"]:
            lines.extend(["这段录音未识别到可转录内容。", ""])
        for turn in recording["turns"]:
            lines.extend([
                f"<!-- turn:{turn['id']} -->", "",
                f"**{turn['time_start']}–{turn['time_end']}　{turn['speaker']}**　{safe_text(turn['text'])}", "",
            ])
    return "\n".join(lines)


def update_markdown(text, recordings):
    clocks = {rec["id"]: clock_line(rec) for rec in recordings}
    times = {turn["id"]: f"{turn['time_start']}–{turn['time_end']}" for rec in recordings for turn in rec["turns"]}
    present_recordings = [match.group(1) for match in RECORDING_MARKER.finditer(text)]
    present_turns = [match.group(1) for match in TURN_MARKER.finditer(text)]
    if sorted(present_recordings) != sorted(clocks) or sorted(present_turns) != sorted(times):
        raise ValueError("定稿的录音或记录 ID 与缓存结果不一致。请核对定稿、输入录音与缓存。")
    text = RECORDING_MARKER.sub(
        lambda match: match.group(0)[:match.start(2) - match.start()] + clocks[match.group(1)], text
    )
    return TURN_MARKER.sub(
        lambda match: match.group(0)[:match.start(2) - match.start()] + times[match.group(1)] + "　", text
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path, help="transcribe_local.py 生成的 JSON")
    parser.add_argument("--out", type=Path, default=Path("turns.json"))
    parser.add_argument("--markdown", type=Path, help="生成转录 Markdown 草稿")
    parser.add_argument("--title", default="录音摘要和转录文本")
    parser.add_argument("--summary-file", type=Path, help="将已审订摘要放进新生成的 Markdown")
    parser.add_argument("--start", action="append", default=[], metavar="序号=ISO时间")
    parser.add_argument("--end", action="append", default=[], metavar="序号=ISO时间")
    parser.add_argument("--name", action="append", default=[], metavar="序号=显示名称")
    parser.add_argument("--timezone", help="IANA 时区，例如 Asia/Shanghai")
    parser.add_argument("--absolute", action="store_true", help="每段录音都需要已确认的实际时刻")
    parser.add_argument("--update-times", action="store_true", help="只更新现有定稿中的时间，保留编辑过的文本")
    args = parser.parse_args()
    paths = [path.resolve() for path in (args.raw, args.out, args.markdown, args.summary_file) if path is not None]
    if len(set(paths)) != len(paths):
        parser.error("输入、输出与摘要文件需要使用不同路径。")
    if args.update_times and (not args.markdown or not args.markdown.is_file() or args.summary_file):
        parser.error("--update-times 需要已有 --markdown 文件。")
    if not args.update_times and args.markdown and args.markdown.exists():
        parser.error("Markdown 目标已存在。请选择新路径，或用 --update-times 更新时间。")
    try:
        raw = read_json(args.raw)
        if raw["schema"] != 1 or not raw["recordings"]:
            raise ValueError("无法识别原始转写清单。")
        count = len(raw["recordings"])
        starts = keyed_options(args.start, count, "--start")
        ends = keyed_options(args.end, count, "--end")
        names = keyed_options(args.name, count, "--name")
        if set(starts) & set(ends):
            raise ValueError("同一录音只能选择起录时刻或结束时刻。")
        zone = ZoneInfo(args.timezone) if args.timezone else None
        recordings = assemble(raw["recordings"], starts, ends, names, zone, args.absolute)
        if args.markdown:
            if args.update_times:
                body = update_markdown(args.markdown.read_text(encoding="utf-8"), recordings)
            else:
                summary = args.summary_file.read_text(encoding="utf-8") if args.summary_file else "（依据转录全文整理摘要。）"
                body = markdown(recordings, args.title, summary)
            with atomic_output(args.markdown) as target:
                target.write_text(body, encoding="utf-8")
        write_json(args.out, {"schema": 1, "recordings": recordings})
        print(args.out.resolve())
    except (OSError, ValueError, OverflowError, TypeError, KeyError, ZoneInfoNotFoundError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
