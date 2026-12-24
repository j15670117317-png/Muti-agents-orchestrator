import asyncio
import json
import os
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

    total_usage = sum(
        usage
        for generation in generation_usages
        for usage in generation.values()
        if usage and usage is not None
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

    tool_correct = allowlist.issubset(actual_tools)

    no_forbidden = forbidden_tools.isdisjoint(actual_tools)

    no_extra = actual_tools.issubset(allowlist)

    return {
        'tool_correct': tool_correct,
        'no_forbidden': no_forbidden,
        'no_extra': no_extra
    }


if __name__ == "__main__":

    set_tracing_disabled(False)

    set_trace_processors([
        ConsoleTraceProcessor()
    ])