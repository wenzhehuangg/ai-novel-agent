# 开源调查与复用决定

调查日期：2026-12-15 本地时间。通过 GitHub 页面、API 默认分支树、锁定提交的 raw 文件检查 README、LICENSE、关键源码和接口形态；**未运行这些项目**。维护情况是可观察快照，不以星数或 README 宣传替代质量验收。

可复核证据包括[仓库元数据与路径](research/github-metadata.json)、[已审查文件的固定链接、行号和哈希](research/source-audit.json)及 [npm 组件元数据](research/component-metadata.json)。GitHub 的 `pushed_at` 使用 UTC。

## 五个指定项目

| 项目 / 提交（短 SHA） | 实查与维护信号 | 复用决定 |
|---|---|---|
| [Biz / AI-Novel-Writing-Assistant](https://github.com/ExplosiveCoderflome/AI-Novel-Writing-Assistant) `3c7ef84e85c8` | 未归档，pushed 2026-12-16 UTC。README：React/Vite、LangGraph、可选 Qdrant；server package 标注 AGPL-3.0-only。抽查 `outlineEditOperations.ts` 和 `OutlineProposalService.ts`：操作选择、baseVersion 过期检查、apply/reject、初始节点 UUID | 借鉴版本门禁、操作级提案；不 fork、不复制代码。不能把作者此前使用体验等同于当前版本结论，当前源码已有编辑机制，完整自由编辑仍未 UI 验证 |
| [Xiaoyangy/novel-studio](https://github.com/Xiaoyangy/novel-studio) `ed04a106f665` | 未归档，pushed 2026-09-23 UTC；Apache-2.0。`go.mod` 要求 Go 1.25.5；`internal/store/outline.go` 读写分层 JSON/Markdown，章节按数字定位；`project_memory_rag.go` 分离记忆产物与索引 | 借鉴分层规划、RAG 生命周期与冻结快照；不加入 Go 服务。当前项目要求稳定章节 ID 与事务式版本，不能直接套章节号/文件存储接口 |
| [Huaji-Wang/novel-engine](https://github.com/Huaji-Wang/novel-engine) `392d567021bf` | 未归档，pushed 2026-08-25 UTC；产品 AGPL-3.0，NOTICE 另列部分 Apache-2.0 来源。抽查 FastAPI/LangGraph 依赖、`pending/service.py` 的确认/拒绝、按任务组装上下文；人物去重有按名称查询 | 借鉴待审状态闭环；自建 UUID、跨资产版本检查与编辑事务。不能因仓库带 Apache 文件就把整个引擎当作 Apache 复用 |
| [zilintea/long-novel-workflow](https://github.com/zilintea/long-novel-workflow) `ec89d1fd83c1` | 未归档，pushed 2026-12-02 UTC。LICENSE 前段 MIT，但另注明故事文本/模板/数据 CC BY-NC 4.0；API 识别为 NOASSERTION。实查 `outline_diff.py`、`bookStore.ts`，存在 MCP/Web 子目录及整本 JSON + Markdown 文件保存 | 借鉴章节契约、影响提示、知识清单；不把它归类成“只有 Prompt”，也不搬用其故事、模板或数据。其文件保存方式不替代本项目事务存储 |
| [SillyTavern](https://github.com/SillyTavern/SillyTavern) `82b64a45c34f` | 未归档，release 分支 pushed 2026-12-11 UTC；AGPL-3.0。实查 `src/endpoints/worldinfo.js` 的 list/get/import/edit/delete 与 characters 路由，依赖其目录、用户和文件语义 | Phase 3 仅做角色卡/Lorebook 文件交换；接口存在不等于稳定外部 SDK，不用它承担大纲、版本和正式状态 |

以上产品代码均不作为当前依赖。若日后需要复制某文件，按锁定提交核对文件许可证、来源与修改记录，再加入第三方清单；AGPL 项目的复制、分发或部署需按具体使用方式核查对应义务。此处不替未来发行方式作法律结论。许可证依据为各仓库 LICENSE，尤其应阅读 [long-novel-workflow 的附加条款](https://github.com/zilintea/long-novel-workflow/blob/ec89d1fd83c11a1bc1755a57430688a879057056/LICENSE)。

## 通用组件：复用能力，自建业务规则

| 组件 | 核查结果 | 选择与需要验证的边界 |
|---|---|---|
| [React](https://github.com/react/react)、[Vite](https://vite.dev/guide/) | npm 元数据 MIT；所查 Vite engines `^20.19.0 || >=22.12.0`，本机匹配 | React/TS SPA，避免本地应用不需要的 SSR；首次安装锁版本并实际 build |
| [CodeMirror 6](https://github.com/codemirror/view) | state/view/lang-markdown 包元数据 MIT；旧 GitHub dev README 明示仓库迁往 code.haverbeke.berlin | 选区、编辑事务、软换行、撤销与 Markdown；自建作者审核，验中文 IME、段落偏移、长章。GitHub 镜像静默不应直接判断项目停止维护 |
| [dnd-kit](https://github.com/clauderic/dnd-kit) | core/sortable 包及许可证 MIT | 拖拽传感与排序，合法树结构、跨卷事务与键盘移动由本项目实现；不直接拼装新旧两代 API |
| [jsdiff](https://github.com/kpdecker/jsdiff) | BSD-3-Clause，读取 README 与 LICENSE | 行/字符差异展示；实际应用变更必须基于 revision/选区校验，不能依赖模糊 patch 自动合入 |
| [FastAPI](https://fastapi.tiangolo.com/)、[Pydantic](https://docs.pydantic.dev/latest/) | 仓库 MIT，文档支持类型驱动请求与结构校验 | 边界 schema、OpenAPI；生成 TS 接口减少双语言漂移，不引入 Pydantic AI 等无必要框架 |
| [SQLite FTS5](https://www.sqlite.org/fts5.html) | 本机可执行 trigram；短词实测有缺口 | MVP 用关系+短词补偿+FTS；检索结果最终按权威 revision 过滤 |
| [sqlite-vec](https://github.com/asg017/sqlite-vec) | 有 Python/SQLite 向量扩展路线；仅调查未安装 | Phase 2 优先候选，先验证 Windows 包、过滤、删除与 embedding 版本；不在 MVP 加载扩展 |
| [LangGraph](https://docs.langchain.com/oss/python/langgraph/overview) | 官方定位包含持久执行、流式及人工介入 | 有能力但当前任务图简单；先自行显式编排，出现复杂恢复/分支证据再重新评估 |
| Qdrant / [pgvector](https://github.com/pgvector/pgvector) | 前者为候选小说项目可选检索服务；后者依赖 PostgreSQL | 当前单用户本地规模不引入额外数据库服务；未来以容量与延迟测量决定迁移 |

npm 查询得到的 latest 仅是调查时快照，不是已批准依赖版本或可运行性证明。具体依赖树、传递许可证、构建兼容性在 Phase 1 安装后记录；没有下载模型或安装开源应用。
