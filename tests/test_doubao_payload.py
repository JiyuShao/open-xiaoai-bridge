import json
import unittest
import uuid

from core.services.tts.doubao import DoubaoTTS


class DoubaoPayloadTest(unittest.TestCase):
    def test_api_key_headers_and_unique_request_ids(self):
        tts = DoubaoTTS(api_key="test-only-secret")
        first, second = tts.request_headers(), tts.request_headers()
        self.assertEqual("test-only-secret", first["X-Api-Key"])
        self.assertEqual(tts.resource_id, first["X-Api-Resource-Id"])
        self.assertEqual(4, uuid.UUID(first["X-Api-Request-Id"]).version)
        self.assertNotEqual(first["X-Api-Request-Id"], second["X-Api-Request-Id"])
        self.assertNotIn("X-Api-App-Id", first)
        self.assertNotIn("X-Api-Access-Key", first)

    def test_payload_uses_official_speed_and_language_fields(self):
        tts = DoubaoTTS(api_key="test-only-secret")
        for speed, expected in ((0.5, -50), (1.0, 0), (1.2, 20), (2.0, 100)):
            params = tts._build_payload("测试", speed=speed)["req_params"]
            self.assertEqual(expected, params["audio_params"]["speech_rate"])
            self.assertNotIn("speed", params["audio_params"])
            self.assertEqual("zh-cn", json.loads(params["additions"])["explicit_language"])
            self.assertNotIn("test-only-secret", json.dumps(params))

    def test_payload_forwards_explicit_language_and_dialect(self):
        tts = DoubaoTTS(
            api_key="key",
            speaker="zh_female_vv_uranus_bigtts",
            resource_id="seed-tts-2.0",
        )
        payload = tts._build_payload(
            "你好",
            context_texts=["请用自然、温柔的语气回答"],
            explicit_language="en",
            explicit_dialect="sichuan",
        )
        additions = json.loads(payload["req_params"]["additions"])
        self.assertEqual("en", additions["explicit_language"])
        self.assertEqual("sichuan", additions["explicit_dialect"])
        self.assertEqual(
            ["请用自然、温柔的语气回答"], additions["context_texts"]
        )
        self.assertNotIn("context_texts", payload["req_params"])

    def test_vivi_emotion_alone_becomes_an_instruction_in_additions(self):
        tts = DoubaoTTS(api_key="key", speaker="zh_female_vv_uranus_bigtts")
        params = tts._build_payload("很高兴见到你", emotion="happy")["req_params"]
        contexts = json.loads(params["additions"])["context_texts"]
        self.assertIn("happy", contexts[0])
        self.assertNotIn("emotion", params["audio_params"])

    def test_explicit_context_takes_priority_over_emotion_label(self):
        tts = DoubaoTTS(api_key="key", speaker="zh_female_vv_uranus_bigtts")
        params = tts._build_payload("你好", emotion="happy", context_texts=["请平静地说"])["req_params"]
        self.assertEqual(["请平静地说"], json.loads(params["additions"])["context_texts"])

    def test_legacy_emotional_voice_keeps_its_emotion_field(self):
        tts = DoubaoTTS(api_key="key", speaker="zh_male_lengkugege_emo_v2_mars_bigtts")
        params = tts._build_payload("你好", emotion="happy")["req_params"]
        self.assertEqual("happy", params["audio_params"]["emotion"])
        self.assertNotIn("context_texts", json.loads(params["additions"]))

    def test_zh_alias_maps_to_official_zh_cn_and_keeps_henan(self):
        tts = DoubaoTTS(
            api_key="key",
            speaker="zh_female_vv_uranus_bigtts",
            resource_id="seed-tts-2.0",
        )
        payload = tts._build_payload(
            "中原话",
            explicit_language="zh",
            explicit_dialect="henan",
        )
        additions = json.loads(payload["req_params"]["additions"])
        self.assertEqual("zh-cn", additions["explicit_language"])
        self.assertEqual("henan", additions["explicit_dialect"])


if __name__ == "__main__":
    unittest.main()
