import json
import threading
from pathlib import Path
from datetime import datetime

from agents import TracingProcessor


class ConsoleTraceProcessor(TracingProcessor):

    def __init__(self):
        self.log_dir = Path(__file__).resolve().parents[1] / 'main_trace_logs'
        self.log_dir.mkdir(exist_ok=True)
        # todo 后续增加生产环境和评测隔离，评测用到内存records，生产要对敏感数据过滤持久化
        self.records = {}
        self.lock = threading.Lock()
    def save(self, trace_id, record):
        """保存原始追踪数据"""
        file_path = self.log_dir / f"{trace_id}.jsonl"

        with file_path.open("a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    record,
                    ensure_ascii=False,
                    default=str
                ) + "\n"
            )

    def on_trace_start(self, trace):
        with self.lock:
            self.records[trace.trace_id] = []
        print(f"\n[Trace Start] {trace.trace_id}")
    def on_span_start(self, span):
        print(f"[Span Start] {span.trace_id} {span.span_id}")

    def on_span_end(self, span):

        record = span.export()

        if record is None:
            return

        trace_id = record['trace_id']
        with self.lock:
            if trace_id in self.records:
                self.records[trace_id].append(record)

            self.save(trace_id, record)

        print(f'[Span End] {span.trace_id} {span.span_id}')
    def on_trace_end(self, trace):
        with self.lock:
            self.save(trace.trace_id, {
                'object':'trace',
                'trace_id':trace.trace_id,
                'status':'trace_complete'
            })
        print(f"[Trace End] {trace.trace_id}")

    def shutdown(self):
        pass

    def force_flush(self):
        pass

    def take(self,trace_id):
        with self.lock:
            return self.records.pop(trace_id)
