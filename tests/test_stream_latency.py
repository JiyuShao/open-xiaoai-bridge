"""逐句耗时分析使用合成日志，不读取服务、密钥、音频或设备。"""

import json
import unittest

from scripts.analyze_stream_latency import analyze


class StreamLatencyTest(unittest.TestCase):
    def trace(self, end=3481):
        return [
            "[StreamPlayback] turn=abcdef123456 stage=input_ready asr_start_ms=0 asr_end_ms=80",
            "[StreamPlayback] turn=abcdef123456 sentence=1 stage=queued elapsed_ms=100",
            "[StreamPlayback] turn=abcdef123456 sentence=1 stage=tts_start token=7 elapsed_ms=100 queue_wait_ms=0",
            "[StreamPlayback] turn=abcdef123456 stage=hermes_return request_offset_ms=80 first_byte_ms=5 first_event_ms=10 first_text_ms=15 first_sentence_ms=20 finish_ms=30 outcome=completed",
            "[TTS] Stream summary: token=7, sample_rate=24000, format=pcm, first_chunk=479 ms, playback_start=479 ms, total=1983 ms, encoded=144054 bytes, pcm=144054 bytes, remaining=1498 ms",
            f"[TTS] Drain complete: token=7, elapsed_ms={end}, estimated=true, active=true",
            f"[StreamPlayback] turn=abcdef123456 sentence=1 stage=tts_return token=7 elapsed_ms={100 + end} duration_ms={end}",
            "[StreamPlayback] turn=abcdef123456 sentence=2 stage=tts_start token=7 elapsed_ms=3600 queue_wait_ms=3400",
            "[TTS] Stream summary: token=7, sample_rate=24000, format=pcm, first_chunk=400 ms, playback_start=400 ms, total=1000 ms, encoded=48000 bytes, pcm=48000 bytes, remaining=400 ms",
            "[TTS] Drain complete: token=7, elapsed_ms=1400, estimated=true, active=true",
            "[StreamPlayback] turn=abcdef123456 sentence=2 stage=tts_return token=7 elapsed_ms=5000 duration_ms=1400",
            "[StreamPlayback] turn=abcdef123456 stage=turn_end elapsed_ms=5001 sentences=2",
        ]

    def test_recovers_stages_and_estimated_gap_without_claiming_speaker_confirmation(self):
        turn = analyze(self.trace())["turns"][0]
        self.assertEqual(turn["metrics"]["asr_ms"], 80)
        self.assertEqual(turn["metrics"]["first_byte_ms"], 5)
        self.assertEqual(turn["sentences"][1]["estimated_gap_ms"], 419)
        self.assertEqual(turn["issues"], [])
        self.assertFalse(turn["speaker_completion_verified"])

    def test_detects_original_tail_cut_in_recorded_timing_pattern(self):
        turn = analyze(self.trace(end=3001))["turns"][0]
        self.assertIn("estimated_drain_before_audio_end", turn["issues"])

    def test_missing_telemetry_is_unknown_and_raw_logs_are_not_echoed(self):
        result = analyze(["private text SECRET_TOKEN", "[StreamPlayback] turn=abcdef123456 stage=input_ready sensitive=SECRET_TOKEN"])
        self.assertNotIn("SECRET_TOKEN", json.dumps(result))
        self.assertIn("missing_first_byte", result["turns"][0]["issues"])
        self.assertEqual(analyze(["private text"])["status"], "no_samples")


if __name__ == "__main__":
    unittest.main()
