import sys
import unittest
from pathlib import Path
from unittest.mock import patch


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app import main


class RootStatusPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_root_status_policy_controls_payload(self):
        with patch.object(
            main,
            "_root_status_policy",
            main.RootStatusPolicy(
                status_key="state",
                version_key="build",
                status_value="ready",
                version_value="test",
            ),
        ):
            payload = await main.root()

        self.assertEqual(payload, {"state": "ready", "build": "test"})


if __name__ == "__main__":
    unittest.main()
