import unittest

from core.services.tts.voice import VoiceDirective


class VoiceDirectiveTest(unittest.TestCase):
    def test_emotion_only_produces_a_natural_language_instruction(self):
        directive = VoiceDirective.from_mapping({'emotion': 'sad'})
        self.assertIn('sad', directive.context_texts()[0])
        self.assertEqual(['请平静地说'], VoiceDirective(
            context_text='请平静地说', emotion='happy',
        ).context_texts())
        self.assertIsNone(VoiceDirective(explicit_dialect='sichuan').context_texts())

    def test_chat_default_scope_preserves_explicit_one_turn_requests(self):
        self.assertTrue(VoiceDirective.from_mapping(
            {'explicit_dialect': 'sichuan'}, default_persist=True,
        ).persist)
        self.assertFalse(VoiceDirective.from_mapping(
            {'explicit_dialect': 'sichuan', 'session_preference': False},
            default_persist=True,
        ).persist)
        self.assertFalse(VoiceDirective.from_mapping({'explicit_dialect': 'sichuan'}).persist)
        self.assertIsNone(VoiceDirective.from_mapping({}, default_persist=True))

    def test_accepts_supported_language_dialect_and_context(self):
        directive = VoiceDirective.from_mapping({
            "context_text": "请用温柔、自然的语气回答",
            "explicit_language": "zh",
            "explicit_dialect": "sichuan",
            "speed": 0.8,
            "persist": True,
        })
        self.assertEqual(
            directive,
            VoiceDirective(
                "请用温柔、自然的语气回答", "zh", "sichuan", None, True, 0.8
            ),
        )
        self.assertEqual(directive.context_texts(), ["请用温柔、自然的语气回答"])

    def test_accepts_speed_alias_and_chinese_dialect_name(self):
        directive = VoiceDirective.from_mapping({
            "explicit_language": "zh-cn",
            "explicit_dialect": "四川话",
            "speech_rate": 1.2,
        })
        self.assertIsNotNone(directive)
        self.assertEqual("sichuan", directive.explicit_dialect)
        self.assertEqual(1.2, directive.speed)

    def test_normalizes_natural_language_aliases(self):
        directive = VoiceDirective.from_mapping({
            "language": "英语",
            "dialect": "粤语",
        })
        self.assertEqual("en", directive.explicit_language)
        self.assertIsNone(directive.explicit_dialect)

    def test_invalid_speed_is_dropped_without_discarding_dialect(self):
        directive = VoiceDirective.from_mapping({
            "explicit_language": "zh",
            "explicit_dialect": "粤语",
            "speed": 3.0,
        })
        self.assertIsNotNone(directive)
        self.assertEqual("yue", directive.explicit_dialect)
        self.assertIsNone(directive.speed)

    def test_accepts_current_vivi_dialect_enum(self):
        supported = {
            "dongbei", "sichuan", "shaanxi", "yue",
            "beijing", "henan", "tianjin", "shanghai",
        }
        for dialect in supported:
            with self.subTest(dialect=dialect):
                directive = VoiceDirective.from_mapping({
                    "explicit_language": "zh-cn",
                    "explicit_dialect": dialect,
                })
                self.assertIsNotNone(directive)
                self.assertEqual("zh-cn", directive.explicit_language)
                self.assertEqual(dialect, directive.explicit_dialect)

    def test_zh_cn_keeps_dialect(self):
        directive = VoiceDirective.from_mapping({
            "explicit_language": "zh-cn",
            "explicit_dialect": "henan",
        })
        self.assertEqual("henan", directive.explicit_dialect)

    def test_invalid_metadata_is_dropped_without_failing_reply(self):
        directive = VoiceDirective.from_mapping({
            "explicit_language": "not a language",
            "explicit_dialect": "unknown",
            "context_text": "   ",
        })
        self.assertIsNone(directive)

    def test_dialect_is_dropped_for_non_chinese_language(self):
        directive = VoiceDirective.from_mapping({
            "explicit_language": "en",
            "explicit_dialect": "sichuan",
        })
        self.assertEqual("en", directive.explicit_language)
        self.assertIsNone(directive.explicit_dialect)

    def test_cantonese_alias_is_normalized_to_yue(self):
        directive = VoiceDirective.from_mapping({
            "explicit_language": "zh-cn",
            "explicit_dialect": "cantonese",
        })
        self.assertIsNotNone(directive)
        self.assertEqual("yue", directive.explicit_dialect)

    def test_one_turn_directive_does_not_persist(self):
        directive = VoiceDirective.from_mapping({
            "explicit_language": "en",
            "session_preference": True,
            "speed": 0.8,
        })
        self.assertFalse(directive.for_one_turn().persist)
        self.assertEqual(0.8, directive.for_one_turn().speed)


if __name__ == "__main__":
    unittest.main()
