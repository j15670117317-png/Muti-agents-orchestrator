import asyncio
import json
import time
from collections import Counter
from contextlib import AsyncExitStack
from datetime import datetime
from pathlib import Path
from evaluate.console_trace_processor import ConsoleTraceProcessor
from statistics import mean
import numpy as np
from agents import (
    set_trace_processors,
    set_tracing_disabled, trace, Runner
)

from infrastructure.tools.mcp.mcp_services import search_mcp_client, amap_mcp_client
from multi_agent.orchestrator_agent import orchestrator_agent

#专家名
EXPERTS = {
    "consult_technology_expert",
    "query_service_station_and_navigate"
}
#主调度Agent名称
ORCHESTRATOR_NAME = "调度智能体"

#专家Agent运行错误前缀
EXPERT_ERROR_PREFIXES = (
    "当前咨询和技术专家不能回答",
    "业务专家暂时无法回答"
)
# Usage 统计字段
USAGE_FIELDS = (
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "requests"
)
BASE_DIR = Path(__file__).resolve().parent

def load_dataset():

    file_path = BASE_DIR / "datasets" / "orchestrator_business_cases.json"

    with file_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_trace(trace_path):
    with open(trace_path) as f:
        return [json.loads(line) for line in f if line.strip()]

# ================解析parse==============

def _find_owner(span_id_to_span:dict, span):

    while span['parent_id'] in span_id_to_span:
        span = span_id_to_span[span['parent_id']]
        span_data = span.get('span_data')
        if span_data.get('type') == 'agent':
            return span_data.get('name')

    return None

#遍历一个trace，找到所有tool_calls、usages、orchestrator_tool_calls
def parse_trace(records):

    span_id_to_span = {
        record['id']:record
        for record in records
        if record.get('id') and record['object'] == 'trace.span'
    }

    tool_calls = []
    generation_usages = []

    for span in span_id_to_span.values():
        span_data = span.get('span_data')
        span_type = span_data.get('type')

        if span_type == 'generation':
            generation_usages.append(span_data.get('usage',{}))
        elif span_type == 'function':
            tool_calls.append({
                'name':span_data.get('name'),
                'arguments':span_data.get('input'),
                'output':span_data.get('output'),
                'owner':_find_owner(span_id_to_span, span),
                'error':span.get('error'),
                'started_at':span.get('started_at'),
                'ended_at':span.get('ended_at')
            })
    tool_calls.sort(key=lambda x:x.get('started_at') or "")
    total_usage = {}
    for field in USAGE_FIELDS:

        total_usage[field] = sum(
            generation.get(field) or 0
            for generation in generation_usages
            if isinstance(generation, dict)
        )

    orchestrator_tool_calls = [tool for tool in tool_calls if tool.get('owner') == ORCHESTRATOR_NAME]

    return total_usage, tool_calls,orchestrator_tool_calls

# ================评估工具调用================

#返回工具是否调用正确、没有调用禁止的工具、没有调用额外的工具
def evaluate_tools_selection(test_case,tool_calls):

    actual_tools = {tool['name'] for tool in tool_calls}

    expected_tools = set(test_case.get('expected_tools'))
    conditional_tools = set(test_case.get('conditional_tools', []))
    forbidden_tools = set(test_case.get('forbidden_tools', []))

    #拿到工具白名单
    allowlist = expected_tools | conditional_tools

    tool_correct = expected_tools.issubset(actual_tools)

    no_forbidden = forbidden_tools.isdisjoint(actual_tools)

    no_extra = actual_tools.issubset(allowlist)

    return {
        'tool_correct': tool_correct,
        'no_forbidden': no_forbidden,
        'no_extra': no_extra
    }

# ================评估工具参数================

def evaluate_tool_arguments(test_case,tool_calls):

    argument_constraints = test_case.get('handoff_must_include', {})

    if not argument_constraints:
        return None
    for tool_name, required_args in argument_constraints.items():

        match_tools = [tool for tool in tool_calls if tool['name'] == tool_name]
        arguments_correct = False
        for tool in match_tools:
            arguments = tool.get('arguments')

            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except json.JSONDecodeError:
                    continue

            if not isinstance(arguments, dict):
                continue

            query = arguments.get('query') or ""

            if not isinstance(query, str):
                continue

            if all(
                keyword in query
                for keyword in required_args
            ):
                arguments_correct = True
        #如果存在不满足的工具，直接退出
        if not arguments_correct:
            return False
    #全部正常
    return True

# ================评估工具顺序================

def evaluate_tool_order(test_case,tool_calls):

    evaluation = test_case.get('evaluation',{})
    if not evaluation.get('check_tool_order',False):
        return None

    expected_tool_calls = test_case.get('expected_tools')
    first_tool_calls = {}
    for tool in tool_calls:
        first_tool_calls.setdefault(tool['name'],tool)

    if not set(expected_tool_calls).issubset(first_tool_calls):
        return False

    for pre_tool_call,cur_tool_call in zip(expected_tool_calls,expected_tool_calls[1:]):
        if first_tool_calls[pre_tool_call]['ended_at'] > first_tool_calls[cur_tool_call]['started_at']:
            return False
    return True

# ================检测工具是否执行成功================

def evaluate_tool_success(test_case,tool_calls):
    if not tool_calls:
        return None

    for tool_call in tool_calls:
        #如果工具调用过程中出现错误直接返回False
        if tool_call.get('error'):
            return False

        output = tool_call.get('output')
        #如果工具调用输出以专家错误前缀开头，返回False
        if output.startswith(EXPERT_ERROR_PREFIXES):
            return False

    return True

# ================检查重复执行================

def detect_duplicate_tool_calls(tool_calls):

    if not tool_calls:
        return None

    tool_names = [
        tool_call['name']
        for tool_call in tool_calls
    ]

    counter = Counter(tool_names)

    duplicate_tools = {
        tool_name:count
        for tool_name, count in counter.items()
        if count > 1
    }

    return duplicate_tools

# ================评估用例================

def evaluate_test_case(test_case,tool_calls):
    scores = {}

    scores.update(evaluate_tools_selection(test_case,tool_calls))

    scores['tool_arguments_correct'] = evaluate_tool_arguments(test_case,tool_calls)
    scores['tool_order_correct'] = evaluate_tool_order(test_case,tool_calls)
    scores['tool_success'] = evaluate_tool_success(test_case,tool_calls)

    duplicate_tool_calls = detect_duplicate_tool_calls(tool_calls)

    passed = all(score for score in scores.values() if score is not None)

    called_tools = [tool_call['name'] for tool_call in tool_calls]
    return {
        'scores':scores,
        'passed':passed,
        'called_tools':called_tools,
        'duplicate_tool_calls':duplicate_tool_calls
    }

# ================批量指标计算统计================

def calculate_metric_rates(results):

    metrics_names = [
        metric_name
        for result in results
        for metric_name in result['scores']
    ]
    metric_rates = {}
    for metric_name in metrics_names:
        metric_values = [
            result['scores'][metric_name]
            for result in results
            if result['scores'][metric_name] is not None
        ]

        pass_rate = (
            sum(metric_values) / len(metric_values)
            if len(metric_values) > 0
            else None
        )

        metric_rates[metric_name] = {
            'pass_rate': pass_rate,
            'number': len(metric_values)
        }
    return metric_rates

def calculate_usage(results):

    total_usage = {}

    for field in USAGE_FIELDS:
        total_usage[field] = sum(
            (result.get('total_usage') or {}).get(field) or 0
            for result in results
        )

    return total_usage

def calculate_latency(results):
    latency_ms = [
        result['latency_ms']
        for result in results
        if result.get('latency_ms') is not None
    ]
    if not latency_ms:
        return {
            'mean': None,
            'p50': None,
            'p95': None,
            'p99': None
        }
    p50, p95, p99 = np.percentile(latency_ms, [50, 95, 99])

    return {
        'mean':mean(latency_ms),
        'p50':p50,
        'p95':p95,
        'p99':p99
    }

# ================生成批量报告================

def summary(results):

    total_count = len(results)

    valid_results = [
        result
        for result in results
        if 'scores' in result
    ]

    error_count = total_count- len(valid_results)

    pass_count = sum(1 for result in valid_results if result['passed'])

    pass_rate = pass_count / total_count if len(valid_results) > 0 else 0

    metrics_rates = calculate_metric_rates(valid_results)

    usage = calculate_usage(results)

    latency = calculate_latency(results)

    return {
        'total_count': total_count,
        'error_count': error_count,
        'pass_count': pass_count,
        'pass_rate': pass_rate,
        'metrics_rates': metrics_rates,
        'usage': usage,
        'latency': latency
    }

async def main():
    processor = ConsoleTraceProcessor()

    set_tracing_disabled(False)

    set_trace_processors([
        processor
    ])
    selected_ids = {"biz_001", "biz_067"}

    test_cases = [
        test_case
        for test_case in load_dataset()
        if test_case["id"] in selected_ids
    ]
    # 1.加载数据集并运行
    #test_cases = load_dataset()[:1]
    results = []
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(search_mcp_client)
        await stack.enter_async_context(amap_mcp_client)

        for index, test_case in enumerate(test_cases):
            print(f"Processing test case {index + 1}")
            result = {
                'case_id': test_case['id'],
                'input': test_case['input'],
                'passed': False,
                'latency_ms': None,
                'total_usage': None,
            }

            try:
                with trace(workflow_name=f'test_case_{index + 1}',
                           metadata={'case_id': test_case['id']}) as cur_trace:
                    trace_id = cur_trace.trace_id

                    start_time = time.perf_counter()

                    agent_result = await Runner.run(
                        orchestrator_agent,
                        test_case["input"],
                        max_turns=5
                    )
                    result['latency_ms'] = (time.perf_counter() - start_time) * 1000
                    result['answer'] = agent_result.final_output

                # 2.加载trace
                records = processor.take(trace_id)
                # 3.解析trace
                total_usage, tool_calls,orchestrator_tool_calls = parse_trace(records)

                result['total_usage'] = total_usage
                # 4.评估用例
                result.update(evaluate_test_case(test_case, orchestrator_tool_calls))

            except Exception as e:
                result["error_type"] = type(e).__name__

                print(f"执行异常：{type(e).__name__}")

            results.append(result)

            print(
                f"{test_case['id']}评测结果：{'PASS' if result['passed'] else 'FAIL'}"
            )


    # 5.生成报告
    report = {
        'summary': summary(results),
        'results': results
    }

    report_dir = BASE_DIR / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)

    report_path = report_dir / (
            datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".json"
    )

    with report_path.open("w", encoding="utf-8") as f:
        json.dump(
            report,
            f,
            ensure_ascii=False,
            indent=2
        )

    print(
        json.dumps(
            report["summary"],
            ensure_ascii=False,
            indent=2
        )
    )

    print(f"\n评测报告保存至：{report_path}")

if __name__ == "__main__":

    asyncio.run(main())
