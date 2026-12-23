import json
from pathlib import Path
from datetime import datetime

from agents import TracingProcessor


class ConsoleTraceProcessor(TracingProcessor):

    def __init__(self):
        self.log_dir = Path("trace_logs")
        self.log_dir.mkdir(exist_ok=True)

    def save(self, trace_id, data):
        """保存原始追踪数据"""
        file_path = self.log_dir / f"{trace_id}.jsonl"

        with file_path.open("a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    data,
                    ensure_ascii=False,
                    default=str
                ) + "\n"
            )

    def on_trace_start(self, trace):
        print(f"\n[Trace Start] {trace.trace_id}")

    def on_trace_end(self, trace):
        self.save(trace.trace_id, trace.export())
        print(f"[Trace End] {trace.trace_id}")

    def on_span_start(self, span):
        print(f"[Span Start] {span.trace_id} {span.span_id}")

    def on_span_end(self, span):

        data = span.export()

        if data is None:
            return

        # 保存完整数据
        self.save(span.trace_id, data)

        # 提取关键信息
        span_type = span.span_data.type
        span_data = data["span_data"]

        # 计算耗时
        start = datetime.fromisoformat(data["started_at"])
        end = datetime.fromisoformat(data["ended_at"])

        duration = (end - start).total_seconds() * 1000

        # 简化控制台输出
        print(f"[{span_type}] 耗时: {duration:.2f}ms")

        if span_type == "generation":
            usage = span_data.get("usage") or {}
            print(f"  模型: {span_data.get('model')}")
            print(f"  Token: {usage.get('total_tokens')}")

        elif span_type == "function":
            print(f"  工具: {span_data.get('name')}")
            print(f"  参数: {span_data.get('input')}")
            print(f"  结果: {span_data.get('output')}")

        elif span_type == "agent":
            print(f"  Agent: {span_data.get('name')}")

        elif span_type == "task":
            usage = span_data.get("data", {}).get("usage", {})
            print(f"  总Token: {usage.get('total_tokens')}")
            print(f"  请求次数: {usage.get('requests')}")

        if data.get("error"):
            print(f"  异常: {data['error']}")
        print(f'[Span End] {span.trace_id} {span.span_id}')
    def shutdown(self):
        pass

    def force_flush(self):
        pass