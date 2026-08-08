import sys
import unittest
from pathlib import Path


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.core.request_context import RequestContextPolicy, require_session_id, resolve_request_context


class RequestContextTests(unittest.TestCase):
    def test_resolve_request_context_uses_aliases_and_defaults(self):
        context = resolve_request_context({
            "session_id": "s-123",
            "userId": "tester",
        })

        self.assertEqual(context.session_id, "s-123")
        self.assertEqual(context.user_id, "tester")
        self.assertEqual(context.player_id, "tester")
        self.assertEqual(context.setting, "fantasy")
        self.assertEqual(context.game_mode, "guided")

    def test_resolve_request_context_prefers_explicit_player_and_session_keys(self):
        context = resolve_request_context({
            "sessionId": "s-explicit",
            "session_id": "s-legacy",
            "userId": "tester",
            "playerId": "avatar",
            "setting": "sci-fi",
            "gameMode": "script",
        })

        self.assertEqual(context.session_id, "s-explicit")
        self.assertEqual(context.user_id, "tester")
        self.assertEqual(context.player_id, "avatar")
        self.assertEqual(context.setting, "sci-fi")
        self.assertEqual(context.game_mode, "script")

    def test_require_session_id_falls_back_when_missing(self):
        self.assertEqual(require_session_id({}), "default_session")

    def test_request_context_policy_controls_payload_keys(self):
        policy = RequestContextPolicy(
            session_id_keys=("sid", "legacySid"),
            user_id_key="uid",
            player_id_key="pid",
            setting_key="world",
            game_mode_key="mode",
        )

        context = resolve_request_context(
            {
                "sid": "s-policy",
                "uid": "user-policy",
                "pid": "player-policy",
                "world": "clockwork",
                "mode": "sandbox",
            },
            policy=policy,
        )

        self.assertEqual(context.session_id, "s-policy")
        self.assertEqual(context.user_id, "user-policy")
        self.assertEqual(context.player_id, "player-policy")
        self.assertEqual(context.setting, "clockwork")
        self.assertEqual(context.game_mode, "sandbox")
        self.assertEqual(require_session_id({"legacySid": "s-legacy"}, policy=policy), "s-legacy")


if __name__ == "__main__":
    unittest.main()
