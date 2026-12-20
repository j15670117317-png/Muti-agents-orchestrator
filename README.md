# 多任务编排系统 · Multi-Agent Orchestrator

「电脑无法开机怎么办？然后帮我导航去清华大学。」这条请求同时涉及故障诊断和路线规划。调度智能体先调用技术专家，再调用综合服务智能体，最后汇总结果。起点不明确时，导航任务需要追问。

## 调度方式

项目使用 OpenAI Agents SDK 的 **Agents as Tools** 模式。[调度智能体](multi_agent/orchestrator_agent.py)根据[调度提示词](prompts/orchestrator_v1.md)选择[专家工具](multi_agent/agent_factory.py)。每个工具通过 `Runner.run` 执行专家任务，并将结果交回调度智能体。

| 角色 | 处理任务 | 可用工具 |
| --- | --- | --- |
| [技术专家](multi_agent/technical_agent.py) | 设备故障、操作咨询、实时信息 | 知识库 HTTP API、搜索 MCP |
| [综合服务智能体](multi_agent/service_agent.py) | 位置解析、维修网点查询、路线规划 | MySQL 网点查询、地图 MCP |

[FastAPI 对话服务](services/agent_service.py)通过 `Runner.run_streamed` 执行主调度循环，最多 5 轮。接口以 `text/event-stream` 返回结果。

## 编排评测

[16 条用例](test/datasets/orchestrator_cases.json)直接测试调度智能体。[评测脚本](test/test_orchestrator_eval.py)检查回复是否为空、必选和禁止工具，以及指定用例的调用顺序。评测将主调度限制为 3 轮。

以 `case_012` 为例，自动断言要求技术咨询先于导航。还需人工确认回答是否给出排障步骤、是否在起点缺失时追问。工具调用顺序正确并不能保证两个问题都已解决。

## 本地运行

在仓库根目录执行以下命令。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt pydantic-settings aiohttp pytest pytest-asyncio
cp -n .env.example .env
```

按 [配置模板](.env.example) 填写主模型和专家模型的服务地址及密钥，分别使用 Chat Completions 和 Responses 接口。配置搜索与地图 MCP、知识库 `/query` 和 MySQL 的 `repair_shops` 表。

**启动前检查**

- [网点工具](infrastructure/tools/local/service_station.py)仍引用旧包路径。独立运行时需将日志导入改为 `from infrastructure.logging.logger import logger`。
- HTTP 多轮对话需先统一[会话仓库](repositories/session_repository.py)与[会话服务](services/session_service.py)的读写格式，新会话返回空列表，已有会话做 JSON 编解码。会话列表接口还缺少 `get_all_sessions_metadata` 实现。

修正导入路径后，可先绕过 HTTP 会话层运行单条评测。评测会调用真实模型和外部服务，可能产生费用。

```bash
python -m pytest test/test_orchestrator_eval.py -v -s -k case_012
```

完成会话适配后，用 `python -m api.main` 启动服务，另开终端请求流式响应。

```bash
curl -N http://127.0.0.1:8000/api/query \
  -H 'Content-Type: application/json' \
  -d '{"query":"电脑无法开机怎么办？然后帮我导航去清华大学。","context":{"user_id":"demo","session_id":"s01"}}'
```
