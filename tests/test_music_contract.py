import unittest

from ha.custom_components.xiaoai_bridge.contract import media_url, operation_state, play_payload
from ha.custom_components.xiaoai_bridge.music_api import _sanitize


class MusicContractTest(unittest.TestCase):
    def test_http_media_url_payload_is_safe_and_unique(self):
        first = play_payload("https://cdn.example.test/a.mp3", "music", title="Song")
        second = play_payload("http://cdn.example.test/b.mp3")
        self.assertEqual(first["url"], "https://cdn.example.test/a.mp3")
        self.assertEqual(first["title"], "Song")
        self.assertNotEqual(first["request_id"], second["request_id"])

    def test_media_source_and_credentials_are_rejected(self):
        for value in ("media-source://media_source/local/a.mp3", "https://u:p@example.test/a.mp3"):
            with self.assertRaises(ValueError):
                media_url(value)

    def test_operation_status_is_normalized(self):
        self.assertEqual(operation_state({"operation": {"status": "accepted"}}), "accepted")
        self.assertEqual(operation_state({"success": True}), "accepted")
        self.assertEqual(operation_state({}), "unknown")

    def test_ha_music_adapter_sanitizes_provider_credentials_and_urls(self):
        result = _sanitize({"results": [
            {"title": "公开", "artist": "歌手", "track_id": "netease_bridge://track/1"},
            {"title": "私有", "media_content_id": "https://u:p@example/b.mp3", "token": "secret"},
        ]}, operation="search")
        self.assertEqual(result["results"], [{
            "title": "公开", "artist": "歌手", "track_id": "netease_bridge://track/1"
        }])
        queued = _sanitize({"status": "accepted", "url": "https://cdn.example/a.mp3", "token": "secret"}, operation="queue")
        self.assertEqual(queued, {"status": "accepted"})
