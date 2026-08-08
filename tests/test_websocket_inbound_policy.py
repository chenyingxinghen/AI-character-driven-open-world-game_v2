import sys
import unittest
import json
from pathlib import Path
from unittest.mock import patch


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app import main
from app.main import WebSocketInboundPolicy, handle_message


class FakeEndpointWebSocket:
    def __init__(self, messages):
        self.messages = list(messages)
        self.accepted = False
        self.sent_texts = []

    async def accept(self):
        self.accepted = True

    async def send_text(self, text):
        self.sent_texts.append(text)

    async def receive_text(self):
        if self.messages:
            return self.messages.pop(0)
        raise main.WebSocketDisconnect()


class WebSocketInboundPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_policy_controls_handle_message_envelope_keys(self):
        calls = []

        async def custom_handler(context):
            calls.append((context.client_id, context.message_type, context.payload, context.db))

        fake_db = object()
        with patch("app.main.get_websocket_message_handlers", return_value={"custom": custom_handler}), patch(
            "app.main.get_world_service",
            return_value=object(),
        ), patch("app.main.get_character_service", return_value=object()), patch(
            "app.main.DatabaseService.get_instance",
            return_value=fake_db,
        ), patch("app.main.get_event_log_service", return_value=object()), patch(
            "app.main.get_game_action_service",
            return_value=object(),
        ), patch("app.main.get_turn_pipeline", return_value=object()):
            await handle_message(
                ws="ws-1",
                client_id="client-1",
                message={"kind": "custom", "body": {"value": 1}},
                policy=WebSocketInboundPolicy(message_type_key="kind", payload_key="body"),
            )

        self.assertEqual(calls, [("client-1", "custom", {"value": 1}, fake_db)])

    async def test_policy_controls_unhandled_message_log(self):
        warnings = []

        with patch("app.main.get_websocket_message_handlers", return_value={}), patch(
            "app.main.get_world_service",
            return_value=object(),
        ), patch("app.main.get_character_service", return_value=object()), patch(
            "app.main.DatabaseService.get_instance",
            return_value=object(),
        ), patch("app.main.get_event_log_service", return_value=object()), patch(
            "app.main.get_game_action_service",
            return_value=object(),
        ), patch("app.main.get_turn_pipeline", return_value=object()), patch(
            "app.main.logger.warning",
            side_effect=warnings.append,
        ):
            await handle_message(
                ws="ws-1",
                client_id="client-1",
                message={"kind": "missing"},
                policy=WebSocketInboundPolicy(
                    message_type_key="kind",
                    unhandled_message_template="policy ignored {message_type}",
                ),
            )

        self.assertEqual(warnings, ["policy ignored missing"])

    async def test_websocket_endpoint_uses_inbound_policy_for_logging_and_dispatch(self):
        calls = []
        debug_logs = []
        policy = WebSocketInboundPolicy(
            message_type_key="kind",
            payload_key="body",
            quiet_message_types=("quiet",),
        )
        ws = FakeEndpointWebSocket([
            json.dumps({"kind": "quiet", "body": {"value": 1}}),
        ])

        async def fake_handle_message(ws_arg, client_id, message, policy=None):
            calls.append((ws_arg, client_id, message, policy))

        with patch.object(main, "_websocket_inbound_policy", policy), patch(
            "app.main.handle_message",
            new=fake_handle_message,
        ), patch("app.main.logger.debug", side_effect=debug_logs.append):
            await main.websocket_endpoint(ws)

        self.assertTrue(ws.accepted)
        self.assertEqual(calls[0][0], ws)
        self.assertEqual(calls[0][2], {"kind": "quiet", "body": {"value": 1}})
        self.assertIs(calls[0][3], policy)
        self.assertEqual(debug_logs, [])


if __name__ == "__main__":
    unittest.main()
