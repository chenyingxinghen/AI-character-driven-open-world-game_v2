import sys
import unittest
from pathlib import Path


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.core.session_utils import error_payload, extract_session_id, require_existing_session


class StubDB:
    def __init__(self, existing_ids=None):
        self.existing_ids = set(existing_ids or [])

    def get_game_session(self, session_id):
        if session_id in self.existing_ids:
            return type("Session", (), {"id": session_id})()
        return None


class SessionUtilsTests(unittest.TestCase):
    def test_extract_session_id_supports_both_field_names(self):
        self.assertEqual(extract_session_id({"sessionId": "s1"}), "s1")
        self.assertEqual(extract_session_id({"session_id": "s2"}), "s2")

    def test_require_existing_session_reports_missing_session_id(self):
        result = require_existing_session(StubDB(), {}, missing_message="need session")

        self.assertFalse(result.exists)
        self.assertIsNone(result.session_id)
        self.assertEqual(result.error_message, "need session")

    def test_require_existing_session_reports_not_found(self):
        result = require_existing_session(StubDB(), {"sessionId": "ghost"})

        self.assertFalse(result.exists)
        self.assertEqual(result.session_id, "ghost")
        self.assertEqual(result.error_message, "Session not found")

    def test_require_existing_session_returns_success_for_existing_session(self):
        result = require_existing_session(StubDB({"live"}), {"sessionId": "live"})

        self.assertTrue(result.exists)
        self.assertEqual(result.session_id, "live")
        self.assertIsNone(result.error_message)

    def test_error_payload_includes_message_and_extra_fields(self):
        payload = error_payload("boom", sessionId="s1", code="missing")

        self.assertEqual(payload["message"], "boom")
        self.assertEqual(payload["sessionId"], "s1")
        self.assertEqual(payload["code"], "missing")

    def test_error_payload_preserves_character_context_fields(self):
        payload = error_payload("Character not found", characterId="ghost")

        self.assertEqual(payload["message"], "Character not found")
        self.assertEqual(payload["characterId"], "ghost")


if __name__ == "__main__":
    unittest.main()
