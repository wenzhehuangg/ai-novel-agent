# 墨间 · 本地 AI 小说创作工作台

当前版本：**0.1.0，Phase 1 可运行预览版**。作者已回复“继续”，关键架构获准，现已从 Phase 0 进入实现。

本地三栏界面：项目与资料树 → 可编辑正文/大纲 → AI 任务、上下文、差异提案和执行记录。无需 API Key，可以手写或用 mock 完整走通审核闭环。示例小说和测试数据不会写进正式项目。

## 启动

本机依赖与前端构建已准备完成。双击项目根目录的 [墨间启动器.exe](墨间启动器.exe)，启动本地服务并打开默认浏览器。再次双击会复用已运行的墨间服务。浏览器关闭后服务仍在后台运行，启动日志位于 `.local/launcher.log`。如需重新编译启动器，运行 `powershell -File scripts/build-launcher.ps1`。

也可以在项目目录使用前台启动命令，按 Ctrl+C 停止：

```powershell
powershell -File scripts/start.ps1
```

打开 **http://127.0.0.1:8765**。前台运行，按 Ctrl+C 停止；只监听本机。首次在其他环境安装：

```powershell
powershell -File scripts/setup.ps1
powershell -File scripts/start.ps1
```

要求 Windows、Python 3.12、Node 24 与 npm；锁定依赖见 [实施与测试记录](docs/PHASE1_DELIVERY.md)。若系统策略限制脚本，可直接运行 `& '.\.venv\Scripts\python.exe' -m uvicorn backend.main:app --host 127.0.0.1 --port 8765 --no-access-log`。不需要 Docker、pnpm、uv、CUDA 或本地模型。

## 已实现

- 多项目创建、改名、归档/恢复；创意、世界观、人物、文风、状态、大纲与正文手动增删改，回收站。
- 大纲各层可独立编辑，层级可省略；拖拽排序、上下移动、跨卷移动；正文用稳定章节 ID 关联。
- 文本/Markdown 编辑与阅读预览；人物/大纲等属性表单、可编辑关系，选区精修、正文定稿。
- 拆分、合并、操作组撤销；不可变历史与恢复；并发保存冲突比较；未保存草稿可从浏览器缓存取回。
- 八类显式任务、Prompt 编辑/默认/历史、mock 流式与错误模拟；原始输出、用量估算、取消与重试记录。
- AI 内容先成为候选；候选可编辑、差异比较、接受/拒绝。接受时复查全部输入 revision，重复接受不会重复创建状态。
- 固定约束、当前大纲、此前确认状态、近期定稿的上下文预览与保守预算；正式/废弃过滤与中文短词检索。
- TXT/Markdown 导入为草案；JSON、Markdown、TXT 导出；完整 ZIP 备份与恢复为独立新项目。
- 一个 OpenAI-compatible 流式适配器，已用本地模拟 HTTP 传输验证，**尚未调用真实供应商**。

## 先试一次

新建项目 → 添加世界观/人物并手动保存 → 新建章节大纲并设为“正式” → 助手选择“正文写作 / Mock” → 生成候选 → 修改并接受 → 确认正文定稿 → 选择“状态整理” → 核实并接受状态提案。

下一章读取有效的此前确认状态。mock 明确标注模拟，仅验证流程，不是小说质量示范。可完全跳过 AI 直接写作。精修选区时，在正文编辑器选中文字，先保存，再选择“选区精修”。

## 数据与模型配置

默认数据：`data/<项目 UUID>/project.sqlite3`。可在启动环境设置 `NOVEL_DATA_DIR`。数据库版本目前为 2；从版本 1 升级前自动保存 `before-schema-v2.sqlite3`。

设置面板可导出完整备份。不要在程序写入时直接复制主数据库而遗漏 WAL；使用工作台备份。阅读导出和当前对象 JSON 不含完整历史，不能代替备份。恢复创建新项目，保留实体 ID、修订、关系、提案和 Prompt，不覆盖原项目。

真实模型需在**后端启动前**设置 `OPENAI_API_KEY`、`OPENAI_MODEL`，可选 `OPENAI_BASE_URL`（包含 `/v1`）；界面选择“兼容 API”，模型名可在任务中覆盖。参见 [.env.example](.env.example)。程序不自动加载 `.env`，不保存 Key 到浏览器、数据库、日志或备份。真实模型生成会将上下文发往配置接口；未配置时继续使用 mock。

## 验证与当前边界

```powershell
powershell -File scripts/test.ps1
```

检查 OpenAPI 契约、后端边界、前端类型/构建及真实 Edge 无头浏览器 E2E。浏览器测试使用 8766 端口与 `.local/e2e-data`，和正式小说隔离。结果、已知限制见 [交付记录](docs/PHASE1_DELIVERY.md)。

仍是预览版：基础章后状态为可审核的状态记录，尚无完整事件投影/故事时间/角色知识权限系统；未实现向量检索、关系图、批量自动写作、ST/Obsidian 交换、自动跨步骤续跑或桌面安装包。当前读取全部条目，百万字性能尚未验收。真实 API、中文输入法组合输入、其他浏览器仍需后续验证。

## 开发文档

- [需求基线](AI_Novel_Agent_Handover.md)、[Phase 0 评审](docs/PHASE0_REVIEW.md)、[开源调查](docs/OPEN_SOURCE_REVIEW.md)
- [架构](docs/ARCHITECTURE.md)、[数据模型](docs/DATA_MODEL.md)、[界面设计](docs/UI_DESIGN.md)
- [阶段计划](docs/ROADMAP.md)、[任务清单](docs/TASKS.md)、[架构决策](docs/adr/README.md)、[开发记录](docs/DEVELOPMENT_LOG.md)
- [安装依赖清单](docs/DEPENDENCIES.json)、[第三方许可证与声明](THIRD_PARTY_NOTICES.txt)

目录：`backend/` 是 API/事务存储/任务/SQL 迁移，`frontend/` 是 React/CodeMirror UI，`tests/` 是后端测试，`frontend/e2e/` 是浏览器流程，`scripts/` 是安装/启动/检查工具。修改 API 后在 frontend 执行 `npm run generate:api` 更新契约和生成类型。
