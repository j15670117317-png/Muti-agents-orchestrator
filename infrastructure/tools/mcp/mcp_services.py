import asyncio
import json
from typing import Dict, Any

from agents.mcp import MCPServerSse, MCPServerSseParams, MCPServerStreamableHttp, MCPServerStreamableHttpParams

from config.settings import settings
import inspect


search_mcp_client = MCPServerStreamableHttp(
    name='网页搜索工具',
    params=MCPServerStreamableHttpParams(
        url=settings.DASHSCOPE_BASE_URL,
        headers={
            "Authorization": f"Bearer {settings.DASHSCOPE_API_KEY}",
        },
        timeout=60,
    )
)

amap_mcp_client = MCPServerStreamableHttp(
    name='高德地图工具',
    params=MCPServerStreamableHttpParams(
        url=settings.AMAP_BASE_URL,
        headers={
            "Authorization": f"Bearer {settings.DASHSCOPE_API_KEY}",
        },
        timeout=60,
    )
)

# ==============================================================================
# 3. 通用测试执行器 (新增：列出工具 -> 查看参数 -> 调用)
# ==============================================================================
async def run_mcp_call(
        mcp_instance: MCPServerStreamableHttp,
        tool_name: str,
        tool_args: Dict[str, Any]
):
    """
    执行流程：连接 -> 列出所有工具(看参数) -> 调用指定工具 -> 打印结果 -> 断开
    """
    server_name = mcp_instance.name
    print(f"\n{'=' * 60}")
    print(f" [测试启动] 服务: {server_name}")
    print(f"{'=' * 60}")

    try:
        # --- 1. 连接 ---
        print(f" [连接] 正在连接服务器...")
        await mcp_instance.connect()
        print(f" [连接] 成功")

        # --- 2. 列出工具  mcp服务下有多少个工具---
        print(f"\n [列表] 正在获取工具列表及参数定义...")
        tools_list = await mcp_instance.list_tools()

        if tools_list:
            print(f"   发现 {len(tools_list)} 个工具：")
            for i, tool in enumerate(tools_list, 1):
                print(f"\n    [{i}] 工具名: {tool.name}")
                print(f"       描述: {tool.description}")
                print(f"       参数定义 (Schema):")
                # 使用 indent=2 让参数结构清晰可见(inputSchema:工具参数（字典）)
                print(json.dumps(tool.input_schema, indent=2, ensure_ascii=False))
        else:
            print("    未获取到工具列表")

        print(f"\n{'-' * 40}")

        # # --- 3. 调用工具 ---

        print(f"    发送参数: {json.dumps(tool_args, ensure_ascii=False)}")

        # 执行核心调用（调用mcp服务中某一个工具）
        result = await mcp_instance.call_tool(tool_name, tool_args)
        print(f"\n [响应] 服务器返回结果:")

        # --- 4. 打印结果 ---
        for content in result.content:
            if hasattr(content, 'text'):
                # 尝试解析 JSON 字符串以便美化打印
                # json_res = json.loads(content.text)
                # print(json.dumps(json_res, indent=2, ensure_ascii=False))
                json_res = content.text
                print(json_res)
            else:
                print(f" [Non-Text]: {content}")

    except Exception as e:
        print(f"\n [异常] 测试失败: {str(e)}")
        import traceback
        traceback.print_exc()

    finally:
        # --- 5. 清理 ---
        print(f"\n [断开] 正在清理连接...")
        await mcp_instance.cleanup()
        print(f" {server_name} 测试结束\n")


async def test_search_mcp():
    await run_mcp_call(search_mcp_client, "search_pro",tool_args={"query": "小米公司今天的股价如何?"} )

async def test_amap_mcp():
    await run_mcp_call(
        amap_mcp_client,
        'amap_geocode_convert',
        tool_args={
            "convert_direction":'address_to_coord',
            "address": "北京市昌平区",
        })

if __name__ == '__main__':
    print(f"inspect.signature(amap_mcp_client.call_tool): {inspect.signature(amap_mcp_client.call_tool)}")
    asyncio.run(test_amap_mcp())