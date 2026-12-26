<div align="center">

# Multi-Agent Orchestrator

**基于 OpenAI Agents SDK 的多任务编排调度系统**

识别一句话里的多个子任务，按条件分发给技术专家与综合服务智能体，汇总后流式回复。

![Python](https://img.shields.io/badge/Python-3.12-315D89?style=flat-square)
![Agents SDK](https://img.shields.io/badge/OpenAI_Agents_SDK-Agents_as_Tools-412991?style=flat-square)
![FastAPI](https://img.shields.io/badge/FastAPI-流式_API-087F70?style=flat-square)
![MCP](https://img.shields.io/badge/MCP-搜索与地图-555555?style=flat-square)

[调用链](#调用链) · [代码导航](#代码导航) · [编排评测](#编排评测) · [本地运行](#本地运行)

</div>

> **"电脑无法开机怎么办？问完这个，请帮我导航去清华大学，我想去拍夜景。"**
>
> 这条请求来自[评测集](experiments/datasets/orchestrator_business_cases.json)。它包含两个有先后顺序的任务：调度智能体先咨询技术专家排查故障，再把导航需求交给综合服务智能体。用户没给起点时，评测还要求回答里追问出发位置——**编排层的正确性不只看答案，还看工具选得对不对、参数没丢信息、顺序没颠倒**。

## 调用链

专家 Agent 通过 `@function_tool` 包装成普通工具暴露给调度智能体（Agents as Tools），子任务在各自的 Agent 循环里完成 MCP 调用，只把最终结果交回汇总。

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
    classDef step fill:#EAF2FF,stroke:#658DC7,color:#183965
    classDef ext fill:#FFF2D9,stroke:#BD8427,color:#74480D
    classDef result fill:#DDF5EE,stroke:#278670,color:#114F43
    class C,D,E step
    class F,G,H,I ext
    class J result
```

| 角色 | 入口 | 职责 |
| --- | --- | --- |
| 调度智能体 | [orchestrator_v1.md](prompts/orchestrator_v1.md) | 识别子任务、决定调用顺序、补齐交接参数、汇总结果 |
| [技术专家](multi_agent/technical_agent.py) | `consult_technology_expert` | 处理设备故障、技术咨询和实时信息查询 |
| [综合服务智能体](multi_agent/service_agent.py) | `query_service_station_and_navigate` | 解析位置、查询附近维修网点、调用地图服务 |

[调度装配](multi_agent/orchestrator_agent.py) · [工具封装](multi_agent/agent_factory.py) · [MCP 客户端](infrastructure/tools/mcp/mcp_services.py) · [知识库工具](infrastructure/tools/local/knowledge_base.py)

## 代码导航

| 想了解什么 | 从这里开始 |
| --- | --- |
| 请求如何进入编排 | [FastAPI 入口](api/main.py) → [路由](api/routers.py) → [会话服务](services/) |
| 专家如何变成工具 | [agent_factory.py](multi_agent/agent_factory.py) 的 `@function_tool` 包装 |
| 提示词如何约束路由 | [orchestrator_v1.md](prompts/orchestrator_v1.md) 与 [prompts/](prompts/) 下的专家模板 |
| 模型如何接入 | [openai_client.py](infrastructure/ai/openai_client.py)（主模型 SiliconFlow，子模型百炼，均为 Chat Completions） |
| 评测怎么跑 | [main_evaluator.py](experiments/main_evaluator.py) · [评测集](experiments/datasets/orchestrator_business_cases.json) · [trace 采集](experiments/evaluate/console_trace_processor.py) |

## 编排评测

评测对象是**调度智能体本身**：不判答案文笔，只判"该调谁、调没调对、传话丢没丢信息、顺序对不对"。评分依据来自 trace 而非最终回答——[ConsoleTraceProcessor](experiments/evaluate/console_trace_processor.py) 把每条用例的 span 写入 `main_trace_logs/`，解析出调度层的工具调用序列后逐项断言。

### 评测集构成

72 条业务用例按调度行为分层，难的不是单任务路由，而是条件判断和"不该调工具"的两类：

| 类别 | 条数 | 考察点 |
| --- | ---: | --- |
| 单任务 | 48 | 基础路由：技术问题找专家 A，位置问题找专家 B |
| 组合任务 | 11 | 一句话两个任务都要接住 |
| 顺序任务 | 3 | 先咨询后导航，调用顺序进断言 |
| 条件任务 | 5 | "如果确实要送修再导航"——调与不调都可能对，看条件是否成立 |
| 超范围 | 3 | 点咖啡、讲笑话：必须直接拒答，不许调工具 |
| 追问澄清 | 2 | 缺位置/缺城市：正确行为是先追问，不是猜 |

另有 2 条**路由陷阱**用例（带地点的纯技术问题、纯资讯问题），专门检测"看到地名就调导航"的误路由；12 条用例带 `handoff_must_include`，要求交接 query 里保留地点、品牌等关键词，防止主 Agent 转述时丢信息。

### 断言指标

每条用例的标注是**三值逻辑**——`expected_tools`（必调）/ `conditional_tools`（看条件）/ `forbidden_tools`（禁调）：

| 指标 | 判定方式 |
| --- | --- |
| `tool_correct` | 必调工具全部出现在调度层调用记录中 |
| `no_forbidden` | 禁调工具一个没碰（超范围、追问类用例的主要防线） |
| `no_extra` | 实际调用 ⊆ 必调 ∪ 条件工具，白名单外即多余调用 |
| `tool_arguments_correct` | `handoff_must_include` 中每个关键词都出现在交接 query 参数里 |
| `tool_order_correct` | 顺序用例按 trace 时间戳检查首次调用的先后 |
| `tool_success` | 工具无 error span，且输出不以专家兜底文案开头（防止"调了但失败"被当成通过） |

`passed` 为全部非空断言的合取，批量报告另统计各指标通过率、总 token、延迟 P50/P95/P99，落盘到 `experiments/reports/`。

<details>
<summary><strong>运行方式与产物</strong></summary>

```bash
cd backend/app
python experiments/main_evaluator.py        # 先切 test_cases[:N] 控制规模
```

- **前置**：`.env` 配好 SiliconFlow / 百炼 / DashScope MCP 密钥，知识库服务起在 8001（[本地运行](#本地运行)）。
- **产物**：`experiments/main_trace_logs/<trace_id>.jsonl` 原始 span；`experiments/reports/<时间戳>.json` 含 summary 与逐用例 scores。
- **口径边界**：`conditional_tools` 用例只保证"调用合法"，**条件推理本身**（该不该调）需 LLM-judge 或人工复核；子 Agent 内部的 MCP 参数不在调度层评测范围。

</details>

**全量跑分结果**：待补充（当前 evaluator 尚在补齐 conditional 用例的 judge 分流）。

## 本地运行

```bash
cd backend/app
pip install -r requirements.txt

# 1. 配置 .env：主模型（SiliconFlow）、子模型（百炼）、两个 MCP 的密钥
# 2. 若用例涉及知识库问答，先启动 knowledge 服务（8001）
# 3. 启动后端（8000，lifespan 里自动建立/释放 MCP 连接）
uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload

# 单条用例手动验证编排行为（不经 HTTP，直接跑调度 Agent）
python -m multi_agent.orchestrator_agent
```

| 环境变量 | 作用 |
| --- | --- |
| `MAIN_MODEL_NAME` / `SF_*` | 调度智能体模型与 SiliconFlow 接入 |
| `SUB_MODEL_NAME` / `AL_BAILIAN_*` | 专家 Agent 模型与百炼接入 |
| `DASHSCOPE_API_KEY` / `AMAP_BASE_URL` | 搜索 MCP 与高德地图 MCP |
| `KNOWLEDGE_BASE_URL` | 知识库服务地址（默认 `http://localhost:8001`） |

> **模型接入注意**：百炼的 `/responses` 实现对 `role: "tool"` 回传不兼容，SDK 侧必须用 `OpenAIChatCompletionsModel`，否则多轮工具调用会 400。

---

**数据与使用说明**　项目用于学习与研究。知识库文档版权归原站点或厂商所有，仓库不分发原文。请自行准备授权资料，并将密钥、会话数据和评测产物保留在本地。
