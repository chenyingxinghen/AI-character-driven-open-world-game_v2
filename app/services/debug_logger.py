"""
调试日志服务 - 跟踪Agent工具执行过程和结果
"""
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional
from loguru import logger


DebugClock = Callable[[], datetime]


@dataclass(frozen=True)
class DebugLoggerPolicy:
    max_history_per_session: int = 50
    result_preview_chars: int = 200
    result_preview_suffix: str = "..."
    success_status_label: str = "成功"
    failure_status_label: str = "失败"
    unknown_tool_name: str = "unknown"

    def result_preview(self, result: Any) -> str:
        text = str(result)
        if not result or len(text) <= self.result_preview_chars:
            return text
        if self.result_preview_chars <= 0:
            return self.result_preview_suffix
        return text[:self.result_preview_chars] + self.result_preview_suffix

    def status_label(self, success: bool) -> str:
        return self.success_status_label if success else self.failure_status_label


@dataclass(frozen=True)
class ToolStatsPolicy:
    empty_success_rate: float = 0.0
    success_rate_multiplier: float = 100.0
    success_rate_precision: int = 2


class ToolExecutionInfo:
    """工具执行信息记录"""
    def __init__(
        self,
        tool_name: str,
        args: Dict[str, Any],
        session_id: str,
        start_time: Optional[datetime] = None,
    ):
        self.tool_name = tool_name
        self.args = args
        self.session_id = session_id
        self.start_time = start_time or datetime.now()
        self.end_time: Optional[datetime] = None
        self.result: Any = None
        self.success: bool = False
        self.error: Optional[str] = None

    def complete(
        self,
        result: Any,
        success: bool = True,
        error: Optional[str] = None,
        end_time: Optional[datetime] = None,
    ):
        """标记工具执行完成"""
        self.end_time = end_time or datetime.now()
        self.result = result
        self.success = success
        self.error = error

    @property
    def execution_time_ms(self) -> float:
        """执行时间(毫秒)"""
        if self.end_time:
            return (self.end_time - self.start_time).total_seconds() * 1000
        return 0.0

    def to_dict(self, policy: Optional[DebugLoggerPolicy] = None) -> Dict[str, Any]:
        """转换为字典格式"""
        policy = policy or DebugLoggerPolicy()
        return {
            "tool_name": self.tool_name,
            "args": self.args,
            "session_id": self.session_id,
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "execution_time_ms": self.execution_time_ms,
            "success": self.success,
            "error": self.error,
            "result_preview": policy.result_preview(self.result),
        }


class DebugLogger:
    """调试日志管理器"""

    def __init__(
        self,
        policy: Optional[DebugLoggerPolicy] = None,
        clock: DebugClock = datetime.now,
    ):
        self.policy = policy or DebugLoggerPolicy()
        self.clock = clock
        self.active_executions: Dict[str, List[ToolExecutionInfo]] = {}
        self.max_history_per_session = self.policy.max_history_per_session

    def start_tool_execution(self, session_id: str, tool_name: str, args: Dict[str, Any]) -> str:
        """开始工具执行跟踪，返回执行ID"""
        start_time = self.clock()
        execution_id = f"{session_id}_{tool_name}_{start_time.timestamp()}"

        if session_id not in self.active_executions:
            self.active_executions[session_id] = []

        execution_info = ToolExecutionInfo(tool_name, args, session_id, start_time=start_time)
        self.active_executions[session_id].append(execution_info)

        # 限制历史记录数量
        if self.max_history_per_session <= 0:
            self.active_executions[session_id] = []
        elif len(self.active_executions[session_id]) > self.max_history_per_session:
            self.active_executions[session_id] = self.active_executions[session_id][-self.max_history_per_session:]

        logger.info(f"[DEBUG] 工具执行开始 - Session: {session_id}, Tool: {tool_name}, Args: {args}")
        return execution_id

    def complete_tool_execution(self, session_id: str, execution_id: str, result: Any, success: bool = True, error: Optional[str] = None):
        """完成工具执行跟踪"""
        executions = self.active_executions.get(session_id, [])
        matched_execution: Optional[ToolExecutionInfo] = None
        # 找到最后一个匹配的执行记录
        for execution in reversed(executions):
            if execution_id.endswith(f"{execution.tool_name}_{execution.start_time.timestamp()}"):
                execution.complete(result, success, error, end_time=self.clock())
                matched_execution = execution
                break

        status = self.policy.status_label(success)
        tool_name = matched_execution.tool_name if matched_execution else self._tool_name_from_execution_id(execution_id)
        execution_time_ms = matched_execution.execution_time_ms if matched_execution else 0.0
        logger.info(f"[DEBUG] 工具执行完成 - Session: {session_id}, Tool: {tool_name}, Status: {status}, Time: {execution_time_ms:.2f}ms")
        if error:
            logger.error(f"[DEBUG] 工具执行错误: {error}")

    def get_session_debug_info(self, session_id: str) -> List[Dict[str, Any]]:
        """获取会话的调试信息"""
        if session_id not in self.active_executions:
            return []
        return [exec_info.to_dict(self.policy) for exec_info in self.active_executions[session_id]]

    def clear_session_debug_info(self, session_id: str):
        """清除会话的调试信息"""
        if session_id in self.active_executions:
            del self.active_executions[session_id]
            logger.info(f"[DEBUG] 清除会话 {session_id} 的调试信息")

    def _tool_name_from_execution_id(self, execution_id: str) -> str:
        parts = execution_id.split("_")
        return parts[1] if len(parts) > 1 else self.policy.unknown_tool_name


# 全局调试日志实例
debug_logger = DebugLogger()


def log_tool_execution(session_id: str, tool_name: str, args: Dict[str, Any]):
    """装饰器：自动记录工具执行"""
    def decorator(func):
        async def wrapper(*func_args, **func_kwargs):
            # 记录开始执行
            execution_id = debug_logger.start_tool_execution(session_id, tool_name, args)

            try:
                # 执行工具
                result = await func(*func_args, **func_kwargs)
                # 记录成功完成
                debug_logger.complete_tool_execution(session_id, execution_id, result, success=True)
                return result
            except Exception as e:
                # 记录执行失败
                error_msg = str(e)
                debug_logger.complete_tool_execution(session_id, execution_id, None, success=False, error=error_msg)
                logger.error(f"[DEBUG] 工具 {tool_name} 执行失败: {error_msg}")
                raise e

        return wrapper
    return decorator


# 工具执行统计
class ToolStats:
    """工具执行统计信息"""

    def __init__(self, policy: Optional[ToolStatsPolicy] = None):
        self.policy = policy or ToolStatsPolicy()
        self.tool_counts: Dict[str, int] = {}  # 工具调用次数
        self.tool_errors: Dict[str, int] = {}  # 工具错误次数
        self.total_executions = 0
        self.failed_executions = 0

    def record_execution(self, tool_name: str, success: bool = True):
        """记录工具执行"""
        self.total_executions += 1
        if tool_name not in self.tool_counts:
            self.tool_counts[tool_name] = 0
        self.tool_counts[tool_name] += 1

        if not success:
            self.failed_executions += 1
            if tool_name not in self.tool_errors:
                self.tool_errors[tool_name] = 0
            self.tool_errors[tool_name] += 1

    def get_stats_summary(self) -> Dict[str, Any]:
        """获取统计摘要"""
        if self.total_executions > 0:
            success_rate = (
                (self.total_executions - self.failed_executions)
                / self.total_executions
                * self.policy.success_rate_multiplier
            )
        else:
            success_rate = self.policy.empty_success_rate

        return {
            "total_executions": self.total_executions,
            "failed_executions": self.failed_executions,
            "success_rate": round(success_rate, self.policy.success_rate_precision),
            "tool_usage": self.tool_counts,
            "tool_errors": self.tool_errors
        }

# 全局统计实例
tool_stats = ToolStats()
