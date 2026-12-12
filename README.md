# 多任务编排系统 · Multi-Agent Orchestrator

「电脑无法开机怎么办？问完这个，请帮我导航去清华大学，我想去拍夜景。」

这条请求来自[评测集](test/datasets/orchestrator_cases.json)的 `case_012`。它包含两个有先后顺序的任务。调度智能体先咨询技术专家，再把导航需求交给综合服务智能体。起点缺失时，评测要求检查回答是否追问起点。

项目基于 **OpenAI Agents SDK、FastAPI 和 MCP**。采用 Agents as Tools 模式，两个专家通过函数工具向调度智能体返回结果，由调度智能体组织最终回复。

[调度代码](multi_agent/orchestrator_agent.py) · [工具封装](multi_agent/agent_factory.py) · [本地运行](#本地运行) · [编排评测](#编排评测)

## 调用链

```mermaid
flowchart TD
    A["POST /api/query"] --> B["加载会话历史"]
    B --> C["调度智能体"]
    C -->|技术咨询或实时问题| D["技术专家"]
    C -->|网点查询或导航| E["综合服务智能体"]
    D --> F["知识库 HTTP API"]
    D --> G["搜索 MCP"]
    E --> H["位置解析与 MySQL 网点查询"]
    E --> I["地图 MCP"]
    D -->|返回结果| C
    E -->|返回结果| C
    C --> J["汇总并流式回复"]
```

| 角色 | 入口 | 职责 |
| --- | --- | --- |
| 调度智能体 | [orchestrator_v1.md](prompts/orchestrator_v1.md) | 识别子任务、决定调用顺序、汇总结果 |
| [技术专家](multi_agent/technical_agent.py) | `consult_technology_expert` | 处理设备故障、技术咨询和实时信息查询 |
| [综合服务智能体](multi_agent/service_agent.py) | `query_service_station_and_navigate` | 解析位置、查询附近维修网点、调用地图服务 |

[对话服务](services/agent_service.py)通过 `Runner.run_streamed` 执行主调度循环，设置 `max_turns=5`。专家工具内部使用 `Runner.run`，将最终输出交回主调度循环。主调度轮数和专家内部的执行轮数分别计算。

## 本地运行

### 1. 安装依赖

以下示例使用 Python 3.12 和 Bash，在仓库根目录执行。安装命令补充了 `requirements.txt` 未列出的配置、HTTP 和测试依赖。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt pydantic-settings aiohttp pytest pytest-asyncio
```

### 2. 配置模型与工具

在仓库根目录执行 `cp .env.example .env`，将占位符替换为本地配置。变量名区分大小写。请勿提交密钥、带鉴权参数的地址或用户会话文件。

```dotenv
SF_API_KEY=replace_me
SF_BASE_URL=https://main-model.example.com/v1
MAIN_MODEL_NAME=your_main_model
AL_BAILIAN_API_KEY=replace_me
AL_BAILIAN_BASE_URL=https://expert-model.example.com/v1
SUB_MODEL_NAME=your_expert_model
DASHSCOPE_API_KEY=replace_me
DASHSCOPE_BASE_URL=https://search.example.com/mcp
AMAP_BASE_URL=https://maps.example.com/mcp
KNOWLEDGE_BASE_URL=https://knowledge.example.com
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=app
MYSQL_PASSWORD=replace_me
MYSQL_DATABASE=its_db
```

- [模型客户端](infrastructure/ai/openai_client.py)同时构建两个客户端。主模型使用 Chat Completions，专家模型使用 Responses，需分别提供兼容的端点和模型名。
- [MCP 客户端](infrastructure/tools/mcp/mcp_services.py)使用 Streamable HTTP。搜索和地图请求都使用 `DASHSCOPE_API_KEY` 作为 Bearer 凭据，请核对两端的鉴权要求。
- [知识库工具](infrastructure/tools/local/knowledge_base.py)向 `KNOWLEDGE_BASE_URL` 下的 `/query` 发送 POST 请求，请求体形如 `{"question":"电脑无法开机怎么办？"}`。
- [网点工具](infrastructure/tools/local/service_station.py)查询 MySQL 的 `repair_shops` 表。需按查询语句准备网点字段和经纬度数据。会话历史单独保存在 `repositories/user_memory/`。

### 3. 启动前检查

当前独立仓库有以下已知问题，使用对应功能前需先处理。

| 现象 | 原因与处理位置 |
| --- | --- |
| 导入时报 `No module named 'backend'` | [网点工具](infrastructure/tools/local/service_station.py)沿用了旧包路径，将日志导入改为 `from infrastructure.logging.logger import logger` |
| 首次对话或恢复历史时报错 | [会话仓库](repositories/session_repository.py)读取时返回空值或原始字符串，[会话服务](services/session_service.py)按列表处理。需为新会话提供空列表，并在读写时完成 JSON 解码和编码 |
| 查询会话列表失败 | 服务调用的 `get_all_sessions_metadata` 尚未在会话仓库实现 |

处理导入问题后，可启动 [FastAPI 应用](api/main.py)并打开 [Swagger UI](http://127.0.0.1:8000/docs)。启动日志若提示 MCP 连接失败，HTTP 服务仍可能继续运行，需单独检查工具连接。

```bash
python -m api.main
```

### 4. 调用接口

完成会话读写适配后，在另一个终端使用 `curl -N` 观察 `text/event-stream` 响应。复用同一组 `user_id` 和 `session_id` 可标识同一段对话。

```bash
curl -N http://127.0.0.1:8000/api/query \
  -H 'Content-Type: application/json' \
  -d '{"query":"电脑无法开机怎么办？然后帮我导航去清华大学。","context":{"user_id":"demo","session_id":"s01"}}'
```

`POST /api/user_sessions` 接收 `{"user_id":"demo"}`，依赖上表中尚待补齐的会话列表方法。

## 编排评测

[评测脚本](test/test_orchestrator_eval.py)直接调用调度智能体，绕过 HTTP 和会话层。运行前需解决导入问题并配置真实服务。**评测会发起模型和工具请求，可能产生费用。**

```bash
# 先检查单个顺序任务
python -m pytest test/test_orchestrator_eval.py -v -s -k case_012

# 执行全部 16 条用例
python -m pytest test/test_orchestrator_eval.py -v -s
```

评测将主调度上限设为 3 轮，接口路径为 5 轮。比较两边的结果时需考虑这个差异。

| 检查方式 | 判断内容 |
| --- | --- |
| 自动断言 | 最终回复非空、禁止工具未被调用，按用例配置检查必选工具及调用顺序 |
| 人工复核 | 条件是否成立、所有子任务是否完成、新闻和营业时间等动态信息是否准确 |

例如，`case_012` 的自动断言会检查技术工具是否先于导航工具调用。即使顺序正确，仍需阅读回答，确认它同时给出了故障排查建议，并在缺少起点时追问。
