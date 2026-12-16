# 系统架构、Agent 与知识库

状态：Proposed。单机单用户、多项目，本地浏览器；远端模型是显式配置的可选外部服务。“数据本地保存”不等于“模型推理完全离线”。

## 边界与技术选择

```mermaid
flowchart LR
  U[作者] --> UI[React 工作台\n树 / 编辑器 / Diff / 上下文]
  UI --> API[FastAPI\nREST + 任务事件流]
  API --> CMD[领域命令\n人工编辑 / 审核提案]
  CMD --> DB[(项目 SQLite\n当前对象 / 不可变修订 / 操作)]
  API --> RUN[任务状态机]
  RUN --> CTX[上下文组装与预算]
  CTX --> R[检索适配器]
  R --> DB
  RUN --> LLM[Provider 适配器\nmock / compatible]
  LLM --> P[校验后的候选与提案]
  P --> UI
  DB --> IDX[可重建索引]
  CMD --> OUT[备份 / JSON / Markdown]
```

后端分为 api、application、domain、storage、providers、tasks、retrieval、export。HTTP 和模型客户端不得绕过领域命令直接改正式内容。只需一个本地服务进程，MVP 同项目最多一个生成任务；网络等待不持有数据库写事务。索引、导出、模型都是可替换边界，避免把 ORM、向量库或 Agent 框架对象作为领域模型。

Python/FastAPI 相比 TS 全栈：增加运行时和类型同步成本，但可使用已验证的标准 SQLite，无需先解决 Windows SQLite 原生 npm 构建，并便于后续中文检索与评测。TS 全栈依然可行，不因“AI 项目”必须 Python；当前权衡更看重存储正确性与后续实验。初期 sqlite3 + 参数化 SQL + 顺序编号 SQL 迁移，不引 ORM；复杂查询增加后再考虑 SQLAlchemy，业务不依赖其模型。OpenAPI 生成客户端类型，契约变更在 CI 检查。

React 对树、选区、差异与工作台状态适合；Vue 同样能做，但当前没有既有 Vue 代码/团队约束。Vite SPA 不需要服务端渲染。界面状态先用 React hooks/context，避免同时维护多套缓存；服务端 revision 是权威。

## 作者编辑与变更应用

人工编辑：立即保存为新修订，不走 AI 审批；作者可显式改为 Canon 或定稿。自动保存区分“本地未提交 / 保存中 / 已持久化 / 冲突”，不能显示假成功。AI 修改：只保存输出草稿与提案，接受时调用与人工编辑相同的领域命令。

所有修改带 `expected_revision`；冲突返回 409，保留本地文字，展示 base/当前/候选。应用提案在一个事务内完成 revision 检查、操作、不可变快照、审核记录、影响标记及索引失效。选中操作有依赖时要求整组接受，不能部分接受后产生悬空引用。拒绝、取消、网络失败均不改变正式内容。

撤销分两层：当前未保存编辑用编辑器 undo；已持久化操作用补偿命令创建新修订，历史不倒退、不抹除后续修改。多对象拆分/合并/移动有 operation_group_id，组级回滚同样检测冲突。

## Agent 编排

每个角色是 `TaskDefinition`：输入 schema、Prompt 模板版本、上下文策略、输出 schema、可提出的命令、默认模型参数、资源预算。角色不是常驻进程。策划/世界观/人物/大纲/写手/精修/审校/状态提取共享执行器，按用户选中范围工作；人物模拟后移。

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> preparing
  preparing --> running
  running --> validating
  validating --> awaiting_review
  validating --> failed
  awaiting_review --> completed: 作者完成审核
  preparing --> failed
  running --> failed
  running --> cancelled
  queued --> cancelled
  preparing --> cancelled
```

提案单独记录 pending / partially_applied / applied / rejected / conflicted，任务完成不意味着所有候选已接受。流式输出仅显示在候选区。schema 失败保留原输出，默认至多一次格式修复，仍失败则允许人工改候选或重新尝试；不能悄悄采用解析残片。

任务固化 Prompt 版本、输入修订清单、最终消息上下文、模型参数、输出、usage、request ID 与各步骤状态。不保存模型隐含推理。Prompt 可编辑、恢复默认、另存新版本；恢复默认不删除历史。

MVP 用 DB 持久化任务与输出，SSE 可按事件序号重新读取。启动时把残留 running 标记 interrupted；用户可查看已保存部分并创建 linked retry。**不承诺从供应商半个 token 流无缝继续**；Phase 3 才做跨步骤自动恢复和队列。取消先持久化取消状态、终止请求；迟到 token 不得重新开启任务或写入正式数据。重试有 attempt ID，提案应用有唯一幂等键，避免重复事件。

正文任务要求选定且确认的章节/场景大纲版本；作者可以纯手写正文，不受此生成门禁限制。发现设定缺口时返回“补充上游提案”，暂停当前自动后续步骤；拒绝后不更新正式知识。逻辑审校仅给证据与建议，不把模型判断当作确定真理。

## Provider 与隐私

接口：`capabilities()`、`stream(messages, parameters, cancellation)`、`usage()`、`healthcheck()`。先做 mock 和兼容 Chat Completions 的一个适配器，base URL、model、timeout、输出上限、temperature 可配；其他协议后续独立适配。

“兼容”不代表支持所有参数：能力表区分 streaming、JSON Schema、取消和 usage；不支持结构化输出时后端校验返回文本，显式标注降级。输出上限和输入预算分离，重试不会自动接受提案。供应商未返 usage 时标“估算”，价格未配置就显示费用未知。Mock 覆盖成功、延迟、取消、非法 JSON、过期版本和流中断。

密钥仅后端读取；日志脱敏，正文日志默认关闭，任务详情保存在本机可清理。默认仅绑定回环地址，生产同源，开发严格 allowlist Origin；写接口校验 Origin/会话 token，避免其他网页访问 localhost 发起修改。Markdown 预览过滤危险 HTML，导入/导出限制路径、zip 路径穿越与大小。AI 不获得 shell、任意 SQL、任意文件路径或联网工具。外部资料进入数据区，不能提升为系统指令。

## 知识库：先保证事实范围，再考虑相似度

1. 核心约束按任务显式选择，必须注入，不交给相似度竞争。
2. 当前状态读取目标章节之前、已确认且未失效的状态；加本章确认大纲、指定角色、近期摘要。MVP 仅支持主线按章的基本状态，不宣称完整时间推理。
3. 历史知识从 Canon 资料、已定稿前文章节、显式实体关系检索。候选、草稿与未来大纲默认不入正文历史召回；用户附加暂定资料需标记并在预览中可见。
4. 关键词查询：短名称/别名精确匹配优先，trigram 命中长词，1–2 字词在受限项目/类型集合内 LIKE 补偿并限制结果。参数化并转义 LIKE 通配符，不能将任意用户文本直接拼入 MATCH 表达式。Phase 2 用固定中文评测集比较分词索引方案。
5. Phase 2 接 embedding 与可替换 VectorIndex，优先评估 sqlite-vec；RRF 融合关键词、语义、实体候选，不让向量排序跳过状态/项目/时间/可知性过滤。不满足 Windows 包或过滤正确性时保留关键词模式。

Chunk 包含 project、source entity/revision、正文范围/段落、内容 hash、资料状态、故事时间、可知范围和 embedding model/dimension。角色知识的可知范围必须在召回前约束，并在最终上下文再次验证；不能先把作者秘密送给模型，再让它“不要说”。人物档案的秘密需能分段标注受众，不能把整个档案当作所有角色可读。

同步策略：正式事务增加索引任务/失效标记；后台按 revision 幂等重建。查询结果再次与权威 revision、tombstone、Canon 状态核对，旧索引不得泄漏已删除事实。索引滞后时 UI 显示状态并用有效资料回退。FTS 与向量均可从 SQLite 重建，不进入权威数据判断。

上下文预算预留输出和安全余量，优先级为系统指令、作者要求、硬规则、确认大纲、当前状态、历史、文风范文、前文片段；全局文风硬约束属于必须项。先缩短低优先级材料；必须项放不下则阻止生成并说明需要减少范围，不能静默截断。tokenizer 未匹配模型时保守估计并明确标记。实际发送内容、引用修订、估算及省略项可预览；作者修改输入后使旧预览过期。

外部 TXT/Markdown 首先作为未确认参考资料导入；AI 从中提取事实仍要审核。Phase 2 再增加 PDF/DOCX 等解析，不把外部文本直接转换成 Canon。

## 运维与扩展

SQLite 每项目一库，启用外键、busy timeout、WAL，单写入队列；迁移前备份，schema_version 阻止旧应用误写新库。在线备份使用 SQLite backup API，不简单复制活跃 WAL 的主文件。完整包含 DB、附件、manifest 与校验值，排除密钥、venv、缓存和可再建索引；恢复到新目录先验证，再切换，不覆盖现存项目。

百万字不应每次全书加载：项目树/摘要轻载，正文按章，历史分页，段落级 chunk；Phase 2 用 300 章合成资料验证预算和查询，文学质量另用作者盲评。多人协同、联网部署、插件沙箱和桌面打包是独立变更，不在 MVP 隐含支持。
