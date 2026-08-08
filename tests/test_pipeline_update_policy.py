import sys
import unittest
from pathlib import Path
from unittest.mock import patch


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.main import PipelineUpdatePolicy, send_pipeline_update


class PipelineUpdatePolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_policy_controls_pipeline_update_message_type_and_payload_keys(self):
        sent_messages = []

        class Manager:
            async def send_message(self, ws, message_type, payload):
                sent_messages.append((ws, message_type, payload))

        with patch("app.main.manager", Manager()):
            await send_pipeline_update(
                "ws-1",
                "intent",
                "working",
                policy=PipelineUpdatePolicy(
                    message_type="pipeline",
                    stage_key="phase",
                    status_key="state",
                    message_key="detail",
                    default_message="no detail",
                ),
            )

        self.assertEqual(sent_messages, [
            ("ws-1", "pipeline", {"phase": "intent", "state": "working", "detail": "no detail"})
        ])


if __name__ == "__main__":
    unittest.main()
