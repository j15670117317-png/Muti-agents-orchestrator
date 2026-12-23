import asyncio
import json
from contextlib import AsyncExitStack
from pathlib import Path
from agents import Runner, trace
from langsmith.integrations.openai_agents_sdk import OpenAIAgentsTracingProcessor

from infrastructure.logging.logger import logger
from infrastructure.tools.mcp.mcp_services import search_mcp_client, amap_mcp_client
from multi_agent.orchestrator_agent import orchestrator_agent
from evaluate.console_trace_processor import ConsoleTraceProcessor
from statistics import mean
import numpy as np
from agents import (
    set_trace_processors,
    set_tracing_disabled
)

set_tracing_disabled(False)

set_trace_processors([
    ConsoleTraceProcessor()
])

BASE_DIR = Path(__file__).resolve().parent

def load_dataset():

    file_path = BASE_DIR / "datasets" / "orchestrator_business_cases.json"

    with file_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_trace(trace_path):
    with open(trace_path) as f:
        return [json.loads(line) for line in f if line.strip()]


def extract_tool_calls(records:list[dict]):
    tool_calls = []
    for record in records:
        data:dict = record.get('span_data')

        if data["type"] == "function":
            tool_calls.append({
                'name':data.get('name'),
                'arguments':data.get('input'),
                'output':data.get('output')
            })
    return tool_calls

def extract_final_answer(records:list[dict]):
    final_answer = ''
    for record in records:
        data:dict = record.get('span _data')

        if data['type'] == 'generation':
            outputs = data['output']
            for output in outputs:
                if (output.get('role') == 'assistant'
                        and not output.get('tool_calls')
                        and output.get('content')):
                    final_answer = output.get('content')

    return final_answer

def evaluate_tool_calls(tool_calls, expected_tool_calls):
    args = tool_calls['arguments']
    return (args is not None
            and args == expected_tool_calls['arguments'])

def evaluate_final_answer(final_answer, expected_answer):
    return (final_answer is not None
            and final_answer == expected_answer)

def evaluate(records:list[dict],test_case):
    tool_calls = extract_tool_calls(records)
    tool_match = evaluate_tool_calls(tool_calls,test_case['expected_tools'])

    final_answer = extract_final_answer(records)
    answer_match = evaluate_final_answer(final_answer, test_case['expected_answer'])

    return {
        "tool_correct": tool_match,
        "answer_correct": answer_match,
        "passed": tool_match and answer_match
    }
async def run_test_case(test_case):

    # 1. 执行 Agent
    with trace(
        workflow_name="Batch-Evaluation",
        metadata={
            "case_id": test_case["id"]
        }
    ) as current_trace:

        result = await Runner.run(
            orchestrator_agent,
            test_case["input"]
        )

        trace_id = current_trace.trace_id

    # 2. 加载本地 Trace
    trace_path = Path("main_trace_logs") / f"{trace_id}.jsonl"

    records:list[dict] = load_trace(trace_path)

    # 3. 执行本地评测
    scores = evaluate(records, test_case)

    # 6. 返回评测结果
    return {
        "case_id": test_case["id"],
        "input": test_case["input"],
        "trace_id": trace_id,
        "final_answer": result.final_output,
        **scores
    }

def calculate_metrics(results):

    total = len(results)

    if total == 0:
        return {}

    metrics = {
        "total_cases": total
    }

    # 1. 正确性指标
    fields = [
        "tool_correct",
        "arguments_correct",
        "execution_success",
        "answer_correct",
        "passed"
    ]

    for field in fields:

        correct = sum(
            result[field]
            for result in results
        )

        metrics[field + "_rate"] = correct / total

    # 2. 延迟指标
    latencies = [
        result["latency_ms"]
        for result in results
    ]

    metrics["latency"] = {
        "mean_ms": round(mean(latencies), 2),
        "p50_ms": round(
            float(np.percentile(latencies, 50)), 2
        ),
        "p95_ms": round(
            float(np.percentile(latencies, 95)), 2
        ),
        "p99_ms": round(
            float(np.percentile(latencies, 99)), 2
        ),
        "min_ms": round(min(latencies), 2),
        "max_ms": round(max(latencies), 2)
    }

    # 3. Token 消耗
    metrics["tokens"] = {
        "total_input_tokens": sum(
            r["input_tokens"] for r in results
        ),
        "total_output_tokens": sum(
            r["output_tokens"] for r in results
        ),
        "total_tokens": sum(
            r["total_tokens"] for r in results
        ),
        "mean_tokens": round(
            mean(r["total_tokens"] for r in results),
            2
        )
    }
    total_cached_tokens = sum(
        r["cached_input_tokens"]
        for r in results
    )

    total_input_tokens = metrics["tokens"]["total_input_tokens"]

    metrics["tokens"]["total_cached_input_tokens"] = (
        total_cached_tokens
    )

    metrics["tokens"]["cache_hit_rate"] = (
        round(total_cached_tokens / total_input_tokens, 4)
        if total_input_tokens > 0
        else 0.0
    )
    # 4. 调用次数
    metrics["requests"] = {
        "total_llm_requests": sum(
            r["llm_requests"] for r in results
        ),
        "mean_llm_requests": mean(
            r["llm_requests"] for r in results
        ),
        "total_tool_calls": sum(
            r["tool_calls"] for r in results
        ),
        "mean_tool_calls": mean(
            r["tool_calls"] for r in results
        )
    }

    return metrics

async def main():

    dataset = load_dataset()

    results = []
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(search_mcp_client)
        await stack.enter_async_context(amap_mcp_client)
        try:
            for test_case in dataset:

                result = await run_test_case(test_case)

                results.append(result)

                print(json.dumps(
                    result,
                    ensure_ascii=False,
                    indent=4
                ))
        except Exception as e:
            logger.exception(e)
            print(f"\n MCP连接异常原因 {e}\n")
    metrics = calculate_metrics(results)

    print("\n========== 评测报告 ==========")

    report_path = BASE_DIR / "reports" / "main_evaluation_report.json"
    with open(report_path, "w") as f:
        f.write(json.dumps(metrics, ensure_ascii=False, indent=4))



if __name__ == "__main__":

    set_tracing_disabled(False)

    set_trace_processors([
        ConsoleTraceProcessor()
    ])

    asyncio.run(main())
