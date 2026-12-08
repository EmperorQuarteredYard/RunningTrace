# RunningTrace

校园操场人流观测与预测。左侧用跑道示意当前选定时刻的预计人数，右侧调整时间；数据来自只读的 `datas/观测数据集.xlsx`。客户端查询由 DeepSeek 在 LangChain 工具上下文中完成；其他服务器可以通过标准 MCP 或 REST 接口直接调用同一套工具。

## 架构

```
React (client/) ──20 分钟轮询──▶ GET /api/headcount
                                      │ 提示词 + 工具列表
                                      ▼
                          LangChain ChatDeepSeek
                                      │ tool_calls
                                      ▼
其他服务器 ──MCP /mcp──────────────▶ tools/（pkgutil 动态加载）
          ──REST /mcp/tools...────▶   ├─ query_running_headcount_history
                                      └─ predict_running_headcount
                                      │
                                      ▼
                        datas/观测数据集.xlsx（openpyxl 只读）
```

- 浏览器只访问 `/api/headcount`，每次轮询（以及用户改时间）都会调用一次模型；模型读入提示词和工具列表，调用预测工具，再输出固定 JSON，服务端校验 `count` 与工具返回值一致。
- 其他服务器通过 `/mcp`（标准 MCP Streamable HTTP）或 `/mcp/tools...`（REST 镜像，`/api/mcp/...` 等价）获取工具列表、工具详情并调用工具。
- 所有工具均为只读，不会修改观测数据。

## 目录

```
datas/观测数据集.xlsx   唯一数据源，运行期间只读
tools/                  工具包（项目根目录，pkgutil 动态发现）
  __init__.py           load_tools()
  registry.py           @register_tool 注册表
  headcount_history.py
  headcount_forecast.py
server/
  app.py                FastAPI 应用与接口
  mcp_api.py            MCP 服务、REST 工具目录/调用
  serve.py              启动 Web 服务器（python -m server）
  agent.py              LangChain + DeepSeek 工具调用
  analytics.py          历史统计与线性回归口径
  data_source.py        xlsx 只读加载，按 mtime/size 自动重载
client/                 React + Vite 前端（构建产物在 client/dist）
```

## 快速开始

```bash
# 1. 服务端依赖
pip install -r requirements.txt

# 2. 构建前端（首次或改动前端后）
cd client
npm install
npm run build
cd ..

# 3. 配置 API Key
# 项目根目录已生成 .env（Key 为空），直接编辑并填入：
# DEEPSEEK_API_KEY=sk-...

# 4. 启动（API、MCP 与构建好的网页一起提供）
python -m server
# 打开 http://127.0.0.1:8000
```

没有 Key 时，服务和网页仍能启动；客户端人数接口返回 `503`，但 MCP/REST 工具接口不依赖模型，可以直接使用。数据文件路径可通过 `DATA_FILE` 覆盖，默认是 `datas/观测数据集.xlsx`。

开发模式：

```bash
python -m server --reload          # 后端 :8000
cd client && npm run dev           # 前端 :5173，/api 已代理到 :8000
```

## 接口

### 1. 客户端数据查询：`GET /api/headcount`

前端轮询入口，由模型调用预测工具并格式化返回。

| 参数 | 说明 |
| --- | --- |
| `at` | 目标时间点 `YYYY-MM-DDTHH:MM`，默认当前时间 |
| `start` / `end` | 训练日期区间，默认取数据源的最早/最晚日期 |

响应示例：

```json
{
  "predicted_count": 55,
  "summary": "20:00 预计 55 人，依据 10 月 8 日至 12 月 1 日的观测。",
  "at": "2026-12-08T20:00",
  "training": {"start_date": "2026-10-08", "end_date": "2026-12-01"},
  "tool_calls": [
    {
      "name": "predict_running_headcount",
      "args": {
        "start_date": "2026-10-08",
        "end_date": "2026-12-01",
        "target_datetime": "2026-12-08T20:00"
      },
      "result": "55"
    }
  ],
  "model": "deepseek-chat",
  "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
  "data_source": "观测数据集.xlsx",
  "generated_at": "2026-12-08T20:01:12"
}
```

模型输出不是合法 JSON、没有先调用工具，或 `count` 与工具结果不一致时，服务端会追加纠正提示重试；最终仍失败则返回 `502`。

### 2. MCP 工具目录：列表与详情

| 接口 | 说明 |
| --- | --- |
| `GET /mcp/tools` | 可用工具列表：`name`、`description`、`input_schema`（`/api/mcp/tools` 为等价别名） |
| `GET /mcp/tools/{name}` | 工具详情：说明与完整参数 JSON Schema（`/api/mcp/tools/{name}` 为等价别名） |
| `POST /mcp` | 标准 MCP Streamable HTTP：`initialize`、`tools/list`（列表与详情都在 `inputSchema` 中） |

```bash
curl http://127.0.0.1:8000/mcp/tools
curl http://127.0.0.1:8000/mcp/tools/predict_running_headcount
```

标准 MCP 使用 JSON-RPC 2.0，`/mcp` 与 `/mcp/` 等价：

```bash
curl -X POST http://127.0.0.1:8000/mcp \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
```

MCP 客户端配置（Streamable HTTP）示例：

```json
{
  "mcpServers": {
    "runningtrace": {
      "type": "http",
      "url": "http://127.0.0.1:8000/mcp"
    }
  }
}
```

### 3. MCP 工具调用

| 接口 | 说明 |
| --- | --- |
| `POST /mcp/tools/{name}/call` | REST 调用，body：`{"arguments": {...}}`（`/api/mcp/...` 为等价别名） |
| `POST /mcp` | 标准 MCP `tools/call` |

```bash
curl -X POST http://127.0.0.1:8000/mcp/tools/predict_running_headcount/call \
  -H "Content-Type: application/json" \
  -d '{"arguments":{"start_date":"2026-10-08","end_date":"2026-12-01","target_datetime":"2026-12-08T20:00"}}'
```

返回统一结构：

```json
{
  "name": "predict_running_headcount",
  "is_error": false,
  "content": "55",
  "result": 55
}
```

标准 MCP 调用：

```bash
curl -X POST http://127.0.0.1:8000/mcp \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"predict_running_headcount","arguments":{"start_date":"2026-10-08","end_date":"2026-12-01","target_datetime":"2026-12-08T20:00"}}}'
```

### 辅助接口

- `POST /api/ask`：自然语言问答，模型可自行调用全部工具（示例：`{"message":"上周三晚上八点大概有多少人跑步？","history":[]}`）。
- `GET /api/meta`：数据源概况（日期范围、场次、有效/缺测条数）。
- `GET /api/health`：服务、数据源、模型配置状态。
- `GET /docs`：FastAPI 自动文档。

## 工具

两个工具都在项目根目录 `tools/` 包内，导入时通过 `@register_tool` 登记；`load_tools()` 用 `pkgutil.iter_modules` 自动发现，**新增工具不需要改任何注册清单，也不需要改 MCP 配置**。

1. `query_running_headcount_history(start_date, end_date)` →
   返回 JSON：`overview`（区间有效观测的平均数、中位数、样本数、极值）、`detail`（每天的均值/中位数/峰值时刻/时间窗口/天气）、`time_profile`（每个 5 分钟时刻的平均人数）。
2. `predict_running_headcount(start_date, end_date, target_datetime)` →
   返回一个整数（人）。先对训练区间内每天的日均在场人数做一元线性回归，预测目标日期当天人数；再以
   `max(0, 当天预测) / 历史一天平均人数` 缩放目标时刻的历史平均人数。

新增工具示例：

```python
# tools/my_tool.py
from pydantic import BaseModel, Field
from .registry import register_tool

class Args(BaseModel):
    query: str = Field(description="查询内容")

@register_tool(name="my_tool", description="……", args_schema=Args)
def my_tool(query: str) -> str:
    return "结果"
```

重启后 `/mcp/tools`、`/mcp` 的 `tools/list` 与模型都会自动看到它。

## 数据口径

- `datas/观测数据集.xlsx` 是唯一数据源，服务端不写入；文件在服务停止期间被人工修改也没关系，`(mtime, size)` 一变就整体重读。
- 人数为整数，`0` 是有效观测；空单元格（合计为空）表示缺测，不参与统计。
- 「合计」只在 A、B 两区都有效时有值；文件若给出 A、B 但合计为空，会按 `A+B` 兜底。
- 缺测样本（如 11-16 换电中断、11-18 B 区遮挡）不会污染均值和中位数。
- 目标时刻落在已有观测的时间窗口之外（15:00 之前或 22:00 之后）时，时段均值按 0 处理。
- 默认训练区间为整个数据源；`/api/headcount` 可通过 `start` / `end` 指定。

## 前端

- 左侧：8 条跑道的操场示意，按预测人数生成跑步者，逆时针匀速运动（支持 `prefers-reduced-motion`）。
- 右侧：日期、24 小时制时刻、全天滑块、快捷时段；显示模型说明、实际调用的工具、训练区间与数据源。
- 轮询：每 20 分钟自动请求一次 `/api/headcount`；修改时间会防抖 500 ms 后重新请求。回看模式不会随时间流逝自动前进，「回到现在」恢复实时跟随。
- 构建产物在 `client/dist`，由 FastAPI 挂载在 `/`；开发时用 Vite 代理 `/api`。

## 说明

- 模型需要具备 function calling 能力，默认使用 `deepseek-chat`。
- 客户端轮询接口会消耗模型 token；MCP/REST 工具接口直接执行工具，不经过模型。
- MCP 默认无鉴权，且 `HOST` 默认只监听 `127.0.0.1`；如果要给其他机器上的服务器使用，请自行控制网络边界或在前面加鉴权代理。
- 工具为只读操作，不会修改观测数据。
