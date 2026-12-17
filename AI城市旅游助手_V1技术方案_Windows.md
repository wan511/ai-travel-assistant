# AI 城市旅游助手：第一版技术方案（Windows 本地开发）

日期：2026-09-10  
依据：同目录《AI城市旅游助手_V1需求说明.md》  
状态：技术设计草案。本轮仅产出文档，尚未安装依赖、配置服务或编写业务代码。

## 1. 推荐方案

采用 **React + TypeScript + Vite 前端、Node.js + Express 后端、阿里云百炼 Qwen Plus 模型、高德地图、IndexedDB 本地数据库**。

前后端放在同一项目、共用数据定义，开发时通过一条 npm 命令启动。第一版保持一个后端进程，数据库由浏览器提供，降低 Windows 环境安装和日常维护成本。

| 层次 | 推荐选择 | 具体职责 | 选择依据 |
| --- | --- | --- | --- |
| 前端 | React、TypeScript、Vite；Ant Design 基础组件；React Router | 条件表单、时间表、地图、聊天、草稿状态与保存反馈 | 复用日期选择、表单、抽屉等组件；Vite 提供开发服务和静态构建 |
| 后端 | Node.js 24 LTS、Express 5、TypeScript | 输入校验、调用模型和地图、排程、费用计算、异常处理、密钥管理 | 前后端统一语言，减少环境种类，服务可以直接在 Windows 运行 |
| 模型 | 阿里云百炼北京地域的 qwen-plus，默认非思考模式、JSON Object 输出 | 理解兴趣和修改意图、从候选地点中推荐活动、给出理由及结构化修改指令 | 本版先使用一个模型、一个供应商；模型名与接入地址可配置 |
| 地图 | 高德 JS API 2.0 + Web 服务 API + URI 导航 | 地点检索与定位、交通路线查询、地图标注与绘线、跳转导航 | 地点、路线和展示统一使用一个地图体系 |
| 数据库 | 浏览器 IndexedDB，使用 Dexie 封装 | 保存多份行程快照，列表、读取、覆盖、另存为和删除 | 与“同一浏览器保存”需求一致，不需要安装数据库服务 |
| 共享规则 | Zod + 普通 TypeScript 业务函数 | 校验数据结构、计算天数/费用、检查时间窗口与锁定条件 | 前后端共享格式；业务规则集中维护 |

Node.js 官方发布计划将 24.x 列为 Active LTS；Vite 支持 React TypeScript 模板，Express 5 的运行要求可由 Node.js 24 满足。[Node.js 发布计划](https://github.com/nodejs/Release)、[Vite 入门](https://vite.dev/guide/)、[Express 安装说明](https://expressjs.com/en/starter/installing/)

Ant Design 提供 React 组件及 TypeScript 类型，Zod 用于运行时结构校验；本项目中的排程算法仍需单独编写。[Ant Design 官方说明](https://ant.design/docs/react/introduce/)、[Zod 官方文档](https://zod.dev/)

版本策略：实施时选择互相兼容的稳定版本，固定 Node.js 主版本，并提交 package-lock.json。React、Vite 等依赖的精确版本在初始化验证后锁定，不在需求文档中长期追随 latest。

### 数据库选择与上一版需求的关系

“Windows 本地开发”描述应用在哪里运行；“同一浏览器保存”描述用户数据在哪里保存。按已确定需求，本版使用 IndexedDB，后端暂不持久化用户行程。

IndexedDB 支持结构化对象、索引和事务，并按来源隔离；Dexie 提供 React 使用方式。[IndexedDB 官方说明](https://developer.mozilla.org/en-US/docs/Web/API/IndexedDB_API/Basic_Terminology)、[Dexie React 文档](https://dexie.org/docs/Tutorial/React)

代码、配置和文档放在 D:\download\shixi\111；行程数据由浏览器管理，不会生成该目录下的 .db 文件。如果未来要求换浏览器仍可打开，或要求数据落在项目目录，再把存储改为后端 SQLite 文件；届时属于保存范围变更，不在本版同时维护两套数据库。

## 2. 整体架构与职责边界

```mermaid
flowchart LR
    U[用户] --> F[React 页面与草稿]
    F <--> D[(IndexedDB 已保存行程)]
    F --> B[Express API]
    B --> P[排程与校验]
    P <--> L[百炼模型]
    P <--> M[高德地点与路线服务]
    F --> V[高德地图展示]
    F --> N[外部地图导航]
```

- 前端展示同一份结构化行程，同时派生时间轴、费用汇总和地图内容；三个视图不各自维护一套行程。
- 后端对所有输入再次校验，把模型、地点查询、交通查询与规则计算组合为完整结果。HTTP 请求结束后，不保留用户会话作为业务必需状态。
- 模型输出推荐与修改意图。真实坐标、已核实票价、具体公交线路来自数据服务或人工核验资料，不能由模型自行认定为事实。
- 地图服务解决“地点在哪里、两个地点怎么走”；一天选哪些地点、先后顺序与预算取舍由业务排程负责。
- IndexedDB 只在用户保存时写入方案；聊天期间的草稿和撤销快照放在前端内存。

第一版不需要 Docker、WSL、Python、MySQL、Redis、向量数据库、模型本地部署或复杂任务队列。完整体验需要联网调用模型和地图；本地启动不代表模型在本机离线运行。

## 3. Windows 本地运行设计

### 3.1 环境与启动方式

| 项目 | 约定 |
| --- | --- |
| 开发环境 | Windows、Node.js 24 LTS（对应系统架构）、随 Node 安装的 npm、现代 Edge/Chrome |
| 项目目录 | D:\download\shixi\111 |
| 开发启动 | 计划提供 npm run dev，同时启动 Vite 和 Express；通过 concurrently 统一管理进程 |
| 固定访问地址 | http://localhost:5173；开发与本地构建运行保持一致 |
| 开发后端 | 仅监听本机回环地址的 3001 端口；Vite 将 /api 和地图安全代理路径转发给它 |
| 本地构建运行 | 计划提供 npm run build 与 npm start；Express 在 5173 端口同时提供构建页面和 API，与开发模式择一运行 |
| 端口占用 | 明确报错，不自动换端口；Vite 开启 strictPort |
| 安装复现 | 初次建立锁文件后，使用 npm ci 按锁定版本安装 |

Vite 原生支持代理配置与 strictPort；以上端口和统一启动脚本属于本项目的设计约定。[Vite 服务配置](https://vite.dev/config/server-options)

必须统一使用 localhost:5173，不混用 127.0.0.1:5173、localhost:5174 或 Vite 默认预览端口。网址来源发生变化时，原浏览器数据库不会自动出现在新地址。当前浏览器访问本地页面还需要本地服务运行；本版不做离线页面安装。

手机布局先用桌面浏览器设备模拟检查。真实手机访问 Windows 主机需要额外配置局域网访问，属于联调方式，不改变默认只监听本机的设置；手机数据与电脑浏览器数据互不共享。

### 3.2 配置与凭据

| 配置名（拟定） | 保存位置 | 说明 |
| --- | --- | --- |
| LLM_API_KEY | 后端 .env | 百炼 API Key |
| LLM_BASE_URL | 后端 .env | 从对应地域/工作空间控制台取得，与 Key 地域一致 |
| LLM_MODEL | 后端 .env | 初始使用 qwen-plus，完成样例验证后可固定可用快照 |
| AMAP_WEB_SERVICE_KEY | 后端 .env | 地点及路线 Web 服务使用的 Key |
| AMAP_JS_KEY | 后端配置，按需返回前端 | 浏览器地图必须使用的公开应用标识 |
| AMAP_SECURITY_CODE | 后端 .env | JS API 安全密钥，通过服务端代理处理 |
| APP_DATA_MODE | 后端 .env | live 为真实服务；fixture 为明确标注的演示/测试数据 |

提交 .env.example 说明变量，但不提交真实密钥。LLM_API_KEY、Web 服务 Key 与安全密钥不进入前端构建或 IndexedDB。API 返回公开地图配置时只返回白名单字段。

高德官方支持 serviceHost 安全代理，并说明可使用 Node 服务完成代理；本项目复用 Express，避免额外安装 Nginx。代理仅允许地图需要的固定路径与固定上游，不能接受任意目标 URL。[高德 JS API 安全密钥说明](https://developer.amap.com/api/javascript-api-v2/guide/abc/jscode)

### 3.3 计划目录结构

| 目录/文件 | 用途 |
| --- | --- |
| client/pages | 创建行程、行程详情、我的行程 |
| client/components | 条件表单、日期标签、活动卡片、地图、聊天抽屉 |
| client/state | 当前草稿、已保存基线、请求状态、一步撤销 |
| client/storage | Dexie 数据库与 TripRepository |
| server/routes | HTTP 接口和参数处理 |
| server/services | 生成、修改、排程、交通与费用汇总 |
| server/providers | 百炼与高德适配器，隔离第三方字段与错误码 |
| server/data | 城市目录、带来源的景点补充资料、明确标注的估算规则 |
| shared | 数据 Schema、枚举、日期/金额等通用规则 |
| tests/fixtures | 固定测试地点、路线、模型响应及异常数据 |
| docs | 技术方案与接口说明 |
| package.json / package-lock.json | 一套 npm 依赖与启动命令 |

以上仅为计划结构，本轮不创建应用目录和脚手架。

## 4. 页面布局

### 4.1 创建行程页面：/

桌面使用居中的表单卡片，手机使用单列。

| 区域 | 内容 |
| --- | --- |
| 顶部 | 产品名称、“我的行程”入口 |
| 基本条件 | 城市自动补全；开始日期、结束日期与天数联动；预算及口径说明 |
| 兴趣区域 | 历史、美食、自然、艺术、购物等多选标签，自由文本补充 |
| 更多条件 | 每日时段、首末日限制、酒店/起终点、交通偏好、节奏 |
| 生成前摘要 | 生效的默认兴趣、地点、时间与费用范围 |
| 操作区域 | “生成行程”按钮、字段错误、加载或失败反馈 |

日期与预算仍由用户填写。三天是可调整的天数默认值，不自动替用户决定出游日期。

### 4.2 行程详情页面：/planner，已保存方案为 /trips/:id

桌面采用时间表和地图两列布局，聊天使用可开关的右侧抽屉，避免默认同时显示三条狭窄内容列。

```text
┌──────────────────────────────────────────────────────┐
│ 行程名称 / 城市日期     未保存状态  撤销  保存  聊天   │
├──────────────────────────────────────────────────────┤
│ 预算与费用差额 / 兴趣摘要 / 待核实与冲突提示           │
├──────────────────────────────────────────────────────┤
│ 第 1 天  第 2 天  第 3 天 ...                         │
├───────────────────────┬──────────────────────────────┤
│ 当天时间轴            │ 当天地图                     │
│ 起点 → 交通 → 景点    │ 编号地点 / 路线 / 图例       │
│ 午餐 → 景点 → 返回    │ 选中地点与卡片互相定位       │
│ 每项费用与导航入口    │                              │
└───────────────────────┴──────────────────────────────┘
```

- 桌面聊天抽屉包含对话、修改摘要、输入框和提交按钮；窄屏时占满页面可用宽度。
- 手机顶部保留日期和预算摘要，正文切换“行程 / 地图”，聊天从底部进入全屏面板。
- 保存、撤销、聊天操作有稳定入口；键盘弹起时输入框可见，操作栏不遮挡最后一项活动。
- 选择地图标记时定位对应活动卡片；切换天数时替换地图覆盖物。
- 生成和修改阶段显示加载状态；结果完整通过校验后一次性替换草稿，不边接收 JSON 边渲染半份行程。
- 发生澄清或冲突时，聊天区域展示问题和候选调整，原草稿保持可读。

### 4.3 我的行程页面：/trips

显示“新建行程”入口和按最近保存时间排序的行程卡片。每张卡片包含名称、城市、日期、预算估算、保存时间，以及打开、重命名、另存为和删除操作。

无记录时显示创建入口；读取失败显示重试，不能误显示为“没有行程”。删除前展示目标名称并确认。

## 5. 模型、排程与地图协作

### 5.1 模型接入方案

初始模型采用百炼 qwen-plus，选择非思考模式，通过后端 HTTP 调用并要求 JSON Object。官方文档列出该模型的结构化输出能力；JSON Object 保证输出格式这一层面，不保证符合业务字段和排程规则，因此仍必须经过 Schema 与业务校验。若后续选择支持严格 JSON Schema 的型号，可在同一适配器中升级输出方式。[Qwen Plus 模型说明](https://help.aliyun.com/zh/model-studio/qwen-plus)、[百炼结构化输出](https://help.aliyun.com/zh/model-studio/qwen-structured-output)

生成和聊天修改共用一个模型适配器，使用不同任务提示和输出 Schema。接入地址与模型名通过配置管理，本版不增加复杂 Agent 框架。正式接入前验证账户权限、地域、输出格式和样例效果；本轮文档核查不能代替真实 Key 的联调。

模型输出只允许引用已提供的候选地点 ID，给出建议停留时间、排序、兴趣理由或允许的修改操作。模型不能直接写数据库、调用任意 URL，不能直接决定最终金额合计，也不能把未经检索的信息标为已核实。

### 5.2 首次生成流程

1. **规范条件**：后端校验城市、日期、预算和时段；统一默认假设，保留用户明确条件。
2. **取得地点候选**：按城市和兴趣查询高德，合并已核验的景点补充资料；起终点也必须有明确地点。对歧义地点要求选择，不用模型猜坐标。
3. **推荐活动草案**：模型从候选中选择各日活动，返回地点 ID、建议时长和推荐理由。
4. **安排路线**：程序先按地理位置分组并生成顺序，再查询相邻地点的实际交通方案；保留用户明确指定的顺序。
5. **排入时间表**：加入餐饮、休息、出发和返回；每段交通的查询耗时与默认 10 分钟缓冲分别记录，检查开放窗口和当天截止时间。
6. **检查费用与约束**：确定性程序汇总费用，检查预算、重复活动、用户保留项和时间重叠。必要时调整未锁定活动，不能擅自放宽硬条件。
7. **返回结果**：可执行则返回完整草稿；不能满足则返回具体冲突或需要用户补充的信息。不把不满足硬约束的半成品返回为成功。

无需第一版实现全局最优路线算法。使用地理分组、近邻顺序和实际路段校验，目标是路线合理、时间可执行，而非声称数学最短。

### 5.3 聊天修改流程

每次请求携带当前方案快照、用户消息、选中日期/活动、草稿版本、必要的最近对话和未完成的澄清上下文。后端能够据此继续工作，不依赖完整历史聊天。

模型只返回受控业务操作，例如新增、删除、替换、移动活动、更新条件；操作引用稳定的日期和活动 ID。后端验证目标存在、锁定范围未改变，再重新查询受影响路线和排程。

成功响应包含完整新快照与变更摘要。前端核对返回的 baseDraftRevision 与当前版本一致后，保存一步撤销快照并替换草稿。澄清、冲突或失败响应不改变草稿。

同一编辑器一次只提交一个生成/修改请求。每次内容变化与撤销都递增草稿版本；晚到的旧响应不能覆盖新内容。用户要求“第一天保持不变”时，第一天的时间、活动、交通和费用均保持不变；涉及全程预算的冲突需要明确提示。

### 5.4 地图与资料边界

高德 Web 服务提供地点检索和路径查询，JS API 负责显示，URI 负责外部导航。[高德地点检索](https://developer.amap.com/api/webservice/guide/api-advanced/search)、[高德路径规划](https://developer.amap.com/api/webservice/guide/api/direction)

本项目统一存储高德 GCJ-02 坐标，顺序为经度、纬度；不混用原始 GPS 坐标。[高德坐标说明](https://developer.amap.com/api/javascript-api-v2/guide/abc/basetype)

| 情况 | 实现约定 |
| --- | --- |
| 步行和公共交通 | 从高德取可用路线、耗时、距离与换乘信息；具体线路仅展示真实响应中的内容 |
| 出租车建议 | 可利用驾车路径估算道路距离和行车时间，单独标注出租车建议；费用有来源才给估算，不声称已叫车或获得网约车报价 |
| 外部导航 | 显式传起终点和出行方式；桌面打开网页地图，移动端尝试唤起 App，保留网页与地址复制入口 |
| 路线失败 | 保留地点与文字说明；没有可用道路几何时显示标记或明确标注的顺序虚线，不能伪装为真实路线 |
| 再次打开 | 先恢复保存的时间、费用和地点；路线查询结果仅用于查看，用户通过聊天要求按新交通信息调整后才重排并标记未保存 |
| 营业/票价/预约 | 高德返回可用信息时保留来源；缺失部分由带来源的景点资料补充；仍缺失时标为待核实 |
| 餐饮及交通预算 | 可使用明确标注的产品估算规则，记录依据；没有可靠估算则为未知，不能生成虚假官方价格 |

高德 URI 支持公交、步行等模式，移动端唤起受到终端条件影响；本版按路段导航，不依赖外部地图接收整份多日方案。[高德 URI 路径规划](https://developer.amap.com/api/uri-api/guide/travel/route)

首批至少为 3 个验收城市准备经过核验的重点景点资料，并让其他城市继续通过地点检索工作。资料覆盖度有限时展示待核实标记，不把人工资料未覆盖等同于城市不支持。

## 6. 数据结构

### 6.1 通用约定

- 标识：行程和活动使用稳定 UUID；外部地点另存 providerPlaceId。
- 日期：YYYY-MM-DD 字符串；旅行时区为 Asia/Shanghai。
- 日内时间：用距当天零点的分钟数存储，如 09:00 为 540。区间采用开始包含、结束不包含，允许上一项结束等于下一项开始。
- 保存时间和查询时间：带时区的 ISO 时间戳。
- 金额：人民币整数“分”，展示时转“元”；未知使用 null，明确免费才为 0。
- 枚举状态代替不明确的布尔值；保存 schemaVersion 供以后升级数据格式。

### 6.2 核心实体

| 实体 | 主要字段 | 说明 |
| --- | --- | --- |
| TripConstraints | city、startDate、endDate、dayWindows、budgetFen、interests、interestText、transportPreference、pace、startPlaceId、endPlaceId、lockedItemIds、lockedDates、excludedPlaceIds、assumptions | 旅行条件；dayWindows 逐日包含 date、startMinute、endMinute 和可覆盖的起终点，首末日限制并入窗口；天数从日期推导 |
| City | adcode、name、province、timezone | 城市唯一标识及展示信息，不能只存一个名称字符串 |
| Place | id、provider、providerPlaceId、name、address、cityAdcode、lng、lat、coordinateSystem、category、openingRules、reservationInfo、evidenceRefs | 已确认地点；坐标来自地图检索；开放规则可为空或含常规/特殊日期窗口 |
| ItinerarySnapshot | schemaVersion、constraints、places、evidence、days、costSummary、warnings、generatedAt、generationMeta | 可独立恢复的完整方案；generationMeta 包含模型、提示版本与规则版本 |
| DayPlan | date、items、costSummary、warnings | 当天按时间排序的条目；地图和时间轴都从 items 派生 |
| TimelineItem | id、kind、title、startMinute、endMinute、placeId、reason、costLines、evidenceRefs；交通项另有 route | kind 为 start/end/activity/meal/rest/travel；起终点为零时长锚点，游玩和交通项必须有正时长 |
| RouteLeg | fromPlaceId、toPlaceId、mode、durationMinutes、bufferMinutes、distanceMeters、walkingMinutes、transfers、geometry、status、queriedAt、evidenceRefs | 嵌在 travel 条目中；status 为 routed/estimated/unavailable，几何可为空 |
| CostLine | id、category、amountFen、status、basis、evidenceRefs | category 为 ticket/food/transport；status 为 quoted/estimated/unknown；quoted 仅代表查到报价，整体仍不承诺成交价格 |
| CostSummary | knownAmountFen、unknownCount、budgetFen、budgetStatus | 每日和全程统一计算，budgetStatus 为 within/over/unknown |
| Evidence | id、kind、provider、sourceUrl、queriedAt、validFrom、validTo、note、verificationStatus | 来源可为地图响应、人工核验资料、产品估算；没有原始链接时保留提供者和查询元信息，不能虚构来源 URL |
| SavedTrip | id、name、cityAdcode、startDate、endDate、savedAt、savedRevision、schemaVersion、snapshot | IndexedDB 中的一条完整记录；列表字段从 snapshot 派生并原子写入 |
| EditorState | tripId、draft、draftRevision、savedBaseline、savedRevision、undoSnapshot、requestState、pendingClarification、recentMessages | 仅前端内存；不把聊天或撤销状态当作已保存方案 |

places 和 evidence 可以采用按 ID 索引的对象表。TimelineItem 的不同 kind 采用有区分字段的 Schema：游玩项必须引用 placeId，交通项必须带 route，避免无关字段全部成为可选项。

### 6.3 必须保持的数据规则

1. days 日期集合与旅行日期一致；每个条目落在当天窗口内，时间单调且不重叠。
2. 相邻异地活动之间必须有交通条目；首尾锚点连接每日出发和返回。交通条目结束减开始等于交通耗时加缓冲。
3. routed 路段的几何来自地图服务；estimated 路段允许明确标注的耗时估算，但不显示为真实道路；unavailable 且无法合理估算时不得声称时间已验证。
4. 所有地点引用必须存在且已消歧；起终点、活动和交通端点在位置上连贯。
5. 所有费用只在对应活动或交通条目记一次，汇总不再重复记账。
6. 已知金额超过预算时 budgetStatus=over；否则，只要还有未知费用就是 unknown；全部已知且未超出才为 within。
7. 用户明确锁定的日期或活动不能被模型操作改变；扩大修改范围需要先获得明确选择。
8. 来源、待核实状态和默认假设随方案保存，不能在重开时丢失。

### 6.4 数据库存储设计

第一版只需要一个主要对象仓库 trips：主键 id，索引 savedAt、cityAdcode、startDate。每条记录保存完整快照，不拆成多张关系表，便于一次保存和一次恢复。

写入前校验快照，并在同一读写事务中检查 expectedSavedRevision，再写入完整记录。新建版本为 1，覆盖后递增；不同浏览器标签页基于旧版本保存时，提示重新打开或另存为，避免静默覆盖。

只有事务成功才显示“保存成功”。读取旧 schemaVersion 时执行明确的数据迁移；遇到未知的新版本保留原记录并提示，不删除或覆盖。

页面内部导航使用自定义保存/放弃/继续编辑提示；关闭标签页或刷新由浏览器原生离开提醒提供尽力保护，不能承诺自定义三按钮或自动恢复未保存草稿。

## 7. 接口清单

### 7.1 浏览器与后端之间的 HTTP 接口

全部使用 /api 前缀及 JSON。后端不持久化行程，生成/修改都接收所需条件或当前快照。

| 方法与路径 | 请求要点 | 返回要点 | 用途 |
| --- | --- | --- | --- |
| GET /api/health | 无 | 服务状态、配置是否齐全、数据模式；不返回密钥 | 启动诊断 |
| GET /api/client-config | 无 | 公开地图 JS Key、代理地址、功能开关 | 地图初始化 |
| GET /api/cities?q= | 城市关键词 | 匹配城市、adcode、省份 | 消除同名城市歧义 |
| GET /api/places?cityAdcode=&q= | 城市和地点关键词 | Place 摘要列表 | 酒店、起终点、景点搜索 |
| GET /api/places/:providerPlaceId | 已选地图地点标识 | 规范化 Place 及来源 | 地点确认与详情 |
| POST /api/itineraries/generate | requestId、constraints | ready + snapshot；或 needs_input / conflict 及说明 | 生成完整行程草稿 |
| POST /api/itineraries/revise | requestId、baseDraftRevision、snapshot、message、selection、recentMessages、clarificationContext | applied + snapshot + changes；或 clarify / conflict；回传 baseDraftRevision | 聊天修改与澄清续接 |
| POST /api/routes/preview | requestId、城市、起终点、方式、计划出发时间 | RouteLeg 与来源、降级状态 | 查看/刷新单段路线，不自动改变保存的方案 |
| GET /_AMapService/受限子路径 | JS API 所需参数 | 代理指定地图响应 | 地图安全代理，非普通业务 JSON 接口 |

交通查询能力以实际接入接口为准；若不支持指定远期出发时刻，应返回查询时刻和适用范围，不把当前耗时说成未来实时结果。

成功响应使用 requestId 与 data；错误响应使用 requestId、code、message、fieldErrors、retryable。业务层的澄清/约束冲突正常返回 200 并用 status 区分；输入无效返回 422，额度限制返回 429，第三方失败返回 502，超时返回 504。地图允许降级成功时在数据中明确 warnings 和 route.status。

后端为同一 requestId 的在途请求做短期去重，结束后释放；前端也禁止重复提交。无持久化任务队列，因此后端重启后的失败请求由用户重试；任何重复或迟到的响应均不能自动新增已保存记录。

### 7.2 保存相关的本地接口

这些是前端 TripRepository 的模块接口，不是伪装成 HTTP 的后端 CRUD。

| 接口 | 输入/输出 | 行为 |
| --- | --- | --- |
| listTrips | 排序条件 → 摘要列表 | 默认最近保存优先 |
| getTrip | id → SavedTrip 或不存在 | 用于再次打开 |
| saveTrip | snapshot、name、id?、expectedSavedRevision? → SavedTrip | 新建或事务内覆盖 |
| renameTrip | id、name、expectedSavedRevision → SavedTrip | 保留内容，只更新名称与版本 |
| saveAsTrip | 当前 snapshot、newName → 新 SavedTrip | 分配新 ID，原记录不变 |
| deleteTrip | id、expectedSavedRevision → 删除结果 | UI 确认后调用；发现旧版本先提示 |

读取、保存、重命名和删除的失败均转换成用户能理解的反馈。生成式模型不会调用这些接口；由用户的保存和管理操作触发。

## 8. 开发顺序与阶段交付

| 阶段 | 开发内容 | 阶段完成标准 |
| --- | --- | --- |
| 1. 建立运行基线 | Node/npm 项目、固定端口、统一启动、环境变量、基础日志、健康检查；用最小请求核验百炼与高德接入 | Windows 一条命令启动；密钥缺失有明确提示；确认真实依赖能否使用 |
| 2. 固定数据结构 | 共享 Schema、日期联动、金额计算、时间和来源状态、固定测试数据 | 关键规则可以独立验证，避免前后端各自定义字段 |
| 3. 完成页面与保存闭环 | 三个页面、固定示例行程、IndexedDB、打开/保存/另存为/删除、未保存提示 | 不依赖模型就能演示“创建草稿—保存—关闭—重开”，演示数据有明确标识 |
| 4. 接入真实地图 | 地点检索、城市消歧、起终点、路线、地图联动、外部导航与失败回退 | 真实地点和路段可查看；统一坐标与图例，无假路线 |
| 5. 完成排程与真实生成 | 候选地点、景点资料、模型推荐、路段查询、时段安排、预算校验 | 1/3/7 天方案生成；冲突和未知数据正确处理 |
| 6. 完成聊天修改 | 受控修改操作、澄清、锁定条件、局部重排、摘要、一步撤销、旧响应丢弃 | 修改后时间/地图/费用一致；失败不改草稿；保留项不被改动 |
| 7. 联调与交付准备 | 3 个城市真实链路、手机布局、超时/额度/保存异常、README 与构建启动 | 上一版 24 项验收全部通过；从干净环境按说明可重复运行 |

先验证服务接入可用性，再分步完成界面和业务。不要等页面全部完成才发现账号无法调用模型或地图；也不要把演示数据模式当成真实 AI 版本交付。

## 9. 验证、性能与维护要求

### 验证重点

- 规则测试：使用固定数据检查跨月日期计算、每日窗口、交通缓冲、营业冲突、未知费用和总额、锁定项及非法修改指令。
- 存储测试：保存重开、不同方案独立、事务失败、版本冲突、旧数据迁移和另存为。可用浏览器端端到端测试覆盖核心闭环。
- 外部适配测试：模拟模型无效 JSON、缺失字段、超时、额度限制、地点歧义和路线失败；错误不会变成成功状态。
- 真实服务检查：至少 3 城市、1/3/7 天、不同兴趣和预算，以及主要聊天修改类型；验证外部导航实际起终点。
- UI 检查：约 390px 与 1440px 两类宽度；保存提示、聊天输入、地图和时间轴可用。

工具建议：规则与适配器使用 Vitest，核心页面流程使用 Playwright。以需求中的 24 项标准为最终依据，不要求模型生成固定措辞。

### 响应与调用控制

- 保留需求目标：操作 1 秒内反馈，完整生成目标 60 秒内，单次修改目标 30 秒内；这需要真实服务联调验证。
- 后端整次流程设置 85 秒截止时间，前端 90 秒终止等待；每个模型/地图子请求共享剩余时间预算，避免多次重试累积无限等待。
- 默认最多一次模型格式修复；失败时不渲染坏数据。无效输入和额度不足不盲目重试。
- 地图查询并发设置上限，并按实际账户额度调整；一次生成内复用相同地点/路段结果，跨请求缓存先不作为第一版必需能力。
- 模型接收精简的活动、约束和来源摘要，不发送大段路线几何；减少上下文体积与调用时间。
- 日志记录 requestId、耗时、服务错误码、模型及规则版本，默认不记录完整聊天、酒店地址或凭据。

### 后续维护边界

第三方适配器只负责字段转换；排程、费用和保存状态不依赖特定模型返回结构。以后更换模型或调整高德接口，优先修改对应适配器并运行规则和链路测试。

本版用“一个代码仓库、一个 Node 后端、一个浏览器数据库、两个外部服务供应商”实现核心体验。未来增加账号和跨设备同步时，再设计后端持久化与身份系统，不在第一版提前建设。

## 10. 实施前仍需落实的条件

1. 取得百炼的可用 API Key、地域/工作空间地址和模型调用权限。
2. 取得高德 JS API Key、安全密钥和 Web 服务 Key，确认实际可调用的地点/路线服务及本地来源配置。
3. 选定至少 3 个验收城市，并准备重点景点营业、门票和预约来源。
4. 初始化时验证依赖兼容性并锁定版本，完成 Windows 启动与真实服务最小联调。

以上条件在开发接入阶段处理，本轮未申请服务、购买额度或验证真实账户。当前方案可作为下一步建立项目骨架的技术基线。
