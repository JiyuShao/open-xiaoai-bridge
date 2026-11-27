"""只读分析 Bridge 流式耗时日志；输出白名单指标，不输出原始日志或正文。"""

import argparse
import json
import re
import sys
from pathlib import Path


def analyze(lines):
    turns = {}
    active = {}
    stages = {"input_ready", "queued", "tts_start", "tts_return", "hermes_return", "turn_end"}
    outcomes = {"completed", "fallback", "failed", "cancelled", "unknown"}
    for line in lines:
        line = re.sub(r"\x1b\[[0-9;]*m", "", line)
        match = re.search(r"\[StreamPlayback\] turn=([a-f0-9]{12}) (.*)", line)
        if match:
            turn_id, rest = match.groups()
            fields = dict(re.findall(r"([a-z_]+)=([a-z_]+|[0-9]+(?:\.[0-9]+)?)", rest))
            stage = fields.get("stage")
            if stage not in stages:
                continue
            turn = turns.setdefault(turn_id, {"turn": turn_id, "sentences": {}, "metrics": {}})
            numeric = {key: float(value) for key, value in fields.items()
                       if key.endswith("_ms") and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value)}
            # 只输出合同中的固定字段，忽略日志中可能附带的任意键和值。
            if stage == "input_ready":
                if "capture_window_ms" in numeric:
                    turn["metrics"]["capture_window_ms"] = numeric["capture_window_ms"]
                if "asr_start_ms" in numeric and "asr_end_ms" in numeric:
                    turn["metrics"]["asr_ms"] = numeric["asr_end_ms"] - numeric["asr_start_ms"]
            elif stage == "hermes_return":
                for key in ("first_byte_ms", "first_event_ms", "first_text_ms", "first_sentence_ms",
                            "tool_completion_ms", "fallback_duration_ms", "finish_ms", "request_offset_ms"):
                    if key in numeric:
                        turn["metrics"][key] = numeric[key]
                if fields.get("outcome") in outcomes:
                    turn["outcome"] = fields["outcome"]
            elif stage == "turn_end":
                turn["metrics"]["turn_ms"] = numeric.get("elapsed_ms")
            elif fields.get("sentence", "").isdigit():
                index = int(fields["sentence"])
                item = turn["sentences"].setdefault(index, {"sentence": index})
                if "elapsed_ms" in numeric:
                    item[stage + "_ms"] = numeric["elapsed_ms"]
                if stage == "tts_start" and fields.get("token", "").isdigit():
                    token = int(fields["token"])
                    active[token] = item
                    item["queue_wait_ms"] = numeric.get("queue_wait_ms")
                if stage == "tts_return" and fields.get("token", "").isdigit():
                    active.pop(int(fields["token"]), None)
                    item["tts_ms"] = numeric.get("duration_ms")
            continue

        summary = re.search(r"\[TTS\] Stream summary: token=(\d+), sample_rate=(\d+), format=\w+, "
                            r"first_chunk=(\d+) ms, playback_start=(\d+) ms, total=(\d+) ms, "
                            r"encoded=(\d+) bytes, pcm=(\d+) bytes, remaining=(\d+) ms", line)
        if summary:
            token, rate, chunk, start, total, encoded, pcm, remaining = map(int, summary.groups())
            item = active.get(token)
            if item is not None and rate > 0:
                item.update(tts_first_chunk_ms=chunk, pcm_send_start_ms=item["tts_start_ms"] + start,
                            pcm_audio_ms=round(pcm * 1000 / (rate * 2), 3),
                            synthesis_and_send_ms=total, estimated_drain_wait_ms=remaining)
            continue
        drain = re.search(r"\[TTS\] Drain complete: token=(\d+), elapsed_ms=(\d+), estimated=true, active=(true|false)", line)
        if drain:
            token, elapsed, still_active = drain.groups()
            item = active.get(int(token))
            if item is not None:
                item["estimated_drain_end_ms"] = item["tts_start_ms"] + int(elapsed)
                item["cancelled"] = still_active == "false"

    output = []
    for turn in turns.values():
        sentences = [item for _, item in sorted(turn["sentences"].items())]
        issues = []
        previous_end = None
        for item in sentences:
            start = item.get("pcm_send_start_ms")
            end = item.get("estimated_drain_end_ms")
            if start is not None:
                if previous_end is not None:
                    item["estimated_gap_ms"] = start - previous_end
                    if item["estimated_gap_ms"] < -2:
                        issues.append("overlapping_estimated_playback")
                if end is not None and not item.get("cancelled") and end + 2 < start + item["pcm_audio_ms"]:
                    issues.append("estimated_drain_before_audio_end")
            else:
                issues.append("missing_pcm_timing")
            if end is None:
                issues.append("missing_estimated_drain")
            if "tts_return_ms" not in item:
                issues.append("missing_tts_return")
            if item.get("pcm_audio_ms") == 0:
                issues.append("no_pcm_output")
            previous_end = end
        if "first_byte_ms" not in turn["metrics"]:
            issues.append("missing_first_byte")
        if "turn_ms" not in turn["metrics"]:
            issues.append("missing_turn_end")
        turn["sentences"] = sentences
        turn["issues"] = sorted(set(issues))
        turn["speaker_completion_verified"] = False
        output.append(turn)
    return {"status": "samples" if output else "no_samples", "turns": output}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", nargs="?", help="日志文件；省略时读取 stdin")
    args = parser.parse_args()
    if args.log:
        with Path(args.log).open(errors="replace") as source:
            result = analyze(source)
    else:
        result = analyze(sys.stdin)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
