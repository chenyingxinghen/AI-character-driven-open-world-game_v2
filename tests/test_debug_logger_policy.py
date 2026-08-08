import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.services.debug_logger import (
    DebugLogger,
    DebugLoggerPolicy,
    ToolStats,
    ToolStatsPolicy,
)


class SequenceClock:
    def __init__(self, *times: datetime):
        self.times = list(times)

    def __call__(self) -> datetime:
        if not self.times:
            raise AssertionError("clock exhausted")
        return self.times.pop(0)


class DebugLoggerPolicyTests(unittest.TestCase):
    def test_policy_controls_history_limit_preview_and_clock(self):
        base = datetime(2024, 1, 1, 12, 0, 0)
        clock = SequenceClock(
            base,
            base + timedelta(milliseconds=100),
            base + timedelta(milliseconds=200),
            base + timedelta(milliseconds=300),
            base + timedelta(milliseconds=400),
            base + timedelta(milliseconds=500),
        )
        service = DebugLogger(
            policy=DebugLoggerPolicy(
                max_history_per_session=2,
                result_preview_chars=6,
                result_preview_suffix="<more>",
            ),
            clock=clock,
        )

        for index in range(3):
            execution_id = service.start_tool_execution("s1", "lookup", {"index": index})
            service.complete_tool_execution("s1", execution_id, "abcdefghij")

        debug_info = service.get_session_debug_info("s1")

        self.assertEqual([item["args"]["index"] for item in debug_info], [1, 2])
        self.assertEqual(debug_info[0]["result_preview"], "abcdef<more>")
        self.assertEqual(debug_info[0]["execution_time_ms"], 100.0)

    def test_complete_missing_execution_does_not_crash(self):
        service = DebugLogger(
            policy=DebugLoggerPolicy(unknown_tool_name="missing-tool"),
            clock=lambda: datetime(2024, 1, 1, 12, 0, 0),
        )

        service.complete_tool_execution(
            "missing-session",
            "malformed",
            None,
            success=False,
            error="not found",
        )

        self.assertEqual(service.get_session_debug_info("missing-session"), [])

    def test_tool_stats_policy_controls_empty_rate_and_precision(self):
        stats = ToolStats(
            policy=ToolStatsPolicy(
                empty_success_rate=-1,
                success_rate_multiplier=1.0,
                success_rate_precision=3,
            )
        )

        self.assertEqual(stats.get_stats_summary()["success_rate"], -1)

        stats.record_execution("lookup", success=True)
        stats.record_execution("lookup", success=False)
        stats.record_execution("move", success=True)

        summary = stats.get_stats_summary()
        self.assertEqual(summary["success_rate"], 0.667)
        self.assertEqual(summary["tool_usage"], {"lookup": 2, "move": 1})
        self.assertEqual(summary["tool_errors"], {"lookup": 1})


if __name__ == "__main__":
    unittest.main()
