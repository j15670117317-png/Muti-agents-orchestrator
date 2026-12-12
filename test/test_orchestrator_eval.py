"""针对 backend/app/multi_agent/orchestrator_agent.py 的真实集成评测。

执行目录：backend/app
    python -m pytest tests/test_orchestrator_eval.py -v -s
单例：python -m pytest tests/test_orchestrator_eval.py -v -s -k case_002

需要实际模型与搜索/地图 MCP 服务可用；每个用例会产生真实请求和费用。
"""
import json
import pytest_asyncio
from contextlib import AsyncExitStack
from pathlib import Path

import pytest
from agents import RunConfig, Runner, ToolCallItem

from infrastructure.tools.mcp.mcp_services import amap_mcp_client, search_mcp_client
from multi_agent.orchestrator_agent import orchestrator_agent

DATASET = Path(__file__).parent / "datasets" / "orchestrator_cases.json"
CASES = json.loads(DATASET.read_text(encoding="utf-8"))


def _tool_name(item):
    # SDK 新版的公开属性；同时兼容 raw_item 为对象/字典的情况。
    if getattr(item, "tool_name", None):
        return item.tool_name
    raw = item.raw_item
    return raw.get("name") if isinstance(raw, dict) else getattr(raw, "name", None)

@pytest_asyncio.fixture(
    scope="module",
    loop_scope="module"
)
async def mcp_clients():

    async with AsyncExitStack() as stack:

        # 连接搜索 MCP
        await stack.enter_async_context(
            search_mcp_client
        )

        # 连接高德地图 MCP
        await stack.enter_async_context(
            amap_mcp_client
        )

        print("\nMCP 服务连接成功")

        yield

        print("\n所有测试结束，准备关闭 MCP 服务")
@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
async def test_orchestrator_eval(case,mcp_clients):
    # 与项目里原来的 run_single_test() 一样，连接两类 MCP。
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(search_mcp_client)
        await stack.enter_async_context(amap_mcp_client)
        result = await Runner.run(
            orchestrator_agent,
            input=case["input"],
            run_config=RunConfig(tracing_disabled=True),
            max_turns=3,
        )

    called = [name for item in result.new_items
              if isinstance(item, ToolCallItem)
              if (name := _tool_name(item))]
    output = str(result.final_output or "")
    expected = case.get("expected_tools", [])
    forbidden = case.get("forbidden_tools", [])
    conditional = case.get("conditional_tools", [])
    flags = case.get("evaluation", {})

    # 输出报告中保留关键上下文；不向输出泄露密钥。
    print(f"\n[{case['id']}] {case['name']}")
    print(f"实际工具调用: {called}")
    print(f"期望必须调用: {expected}")
    print(f"期望条件调用: {conditional}")
    print(f"回答摘要: {output[:500]}")

    assert output.strip(), "Agent 没有生成最终回复"

    if flags.get("check_required_tools", True):
        for tool in expected:
            assert tool in called, f"未调用必须工具 {tool}；实际：{called}"

    for tool in forbidden:
        assert tool not in called, f"调用了禁止工具 {tool}；实际：{called}"

    if flags.get("check_tool_order", False):
        # 只验证两个不同子 Agent 首次调用的相对顺序，不要求工具恰好调用一次。
        indices = [called.index(tool) for tool in expected if tool in called]
        assert len(indices) == len(expected) and indices == sorted(indices), (
            f"工具顺序不符合预期，期望：{expected}；实际：{called}"
        )

    if flags.get("check_conditional_tools", False):
        print("人工复核：需确认条件是否满足，再判断条件工具是否应当调用。")
    if flags.get("check_subtask_coverage", False):
        print("人工复核：需确认所有子任务是否完成。")
    if flags.get("check_factual_accuracy", False):
        print("人工复核：需对天气、新闻、营业时间等动态事实核查。")
