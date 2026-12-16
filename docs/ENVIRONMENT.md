# 环境检查

检查日期：2026-12-15；工作目录 `D:\novel agent`；PowerShell 5.1。

## 实际发现

| 项目 | 结果与影响 |
|---|---|
| 现有文件 | 交接文档 15,936 字节；`checks.json` 为 enabled/categories 配置；`build/clang_tidy/` 未发现文件；没有应用代码、依赖清单或数据库 |
| Git | 2.49.0.windows.1；目录不是 Git 仓库，尚未初始化 |
| 系统 | Windows 10 家庭中文版，10.0.19045，64 位 |
| Node / npm | v24.15.0 / 11.12.1，现有 Node 满足所查 Vite 包的 engines 范围 |
| Python | 3.12.7，`C:\ProgramData\anaconda3\python.exe`；后续使用项目 `.venv`，不污染 Anaconda 根环境 |
| Python 包可发现性 | pydantic、httpx、pytest、sqlalchemy 可发现；fastapi、uvicorn 未发现。此检查不等于版本兼容、导入或测试通过 |
| SQLite | Python 绑定版本 3.45.3；内存库创建 FTS5 trigram 成功 |
| 其他工具 | rg 可用；pnpm、uv、Docker、py 启动器未发现；MVP 可用 npm + venv/pip，不要求补装这些工具 |
| 内存 / 磁盘 | 内存 16,539,463,680 字节（约 15.4 GiB）；D 盘剩余约 197 GiB，属检查时快照 |
| GPU | AMD Radeon 集显 + RTX 3060 Laptop GPU；WMI AdapterRAM 不作为实际显存容量证据。未核查 CUDA/驱动/推理性能 |
| 凭据 | 仅检查 OPENAI_API_KEY、OPENAI_BASE_URL、DEEPSEEK_API_KEY、ANTHROPIC_API_KEY、OLLAMA_HOST 是否存在，均未设置；未打印值，未扫描其他密钥文件 |
| 本地指令 | 未发现 `D:\AGENTS.md` 或工作目录 AGENTS.md |

## 中文检索探针

在内存库插入“青云宗修炼秘法”：trigram 的 MATCH 查询“青云宗”命中 1 条，“青云”命中 0 条。短词需实体名称/别名精确匹配、前缀或受限 LIKE 补足；不能直接把默认全文索引当作中文分词器。[SQLite FTS5 文档](https://www.sqlite.org/fts5.html#the_trigram_tokenizer)

首次探针受 Windows PowerShell 管道默认编码影响，中文变为问号导致 MATCH 解析失败；随后使用 Python Unicode 转义重跑，结果记录在 [environment-probe.json](research/environment-probe.json)。这不是数据库损坏或 FTS5 缺失。交接文档第一次读取同样出现终端编码乱码，已用 UTF-8 完整重新读取，源文件未修改。

## Phase 1 准备方式（尚未执行）

作者确认后才创建项目结构和 Git，创建 `.venv` 并安装最小后端依赖；前端用 npm lockfile。锁定已验证的兼容版本，不自动追最新版本。Python 用 `python -m ...` 避免绑定错误解释器；PowerShell 脚本明确 UTF-8。

Key 推荐由后端读取环境变量或本机私有配置，项目元数据只保存 `credential_ref`。UI 显示配置存在性与连接测试，不能把 Key 放入浏览器 localStorage、项目备份或日志。当前未验证任何真实 endpoint；首选 provider 信息由作者在评审时补充，无需提供明文密钥到聊天或文档。

启动设计：开发时 Vite 代理 `/api` 至后端；交付时 FastAPI 服务构建产物与 API，单入口 `127.0.0.1`。Phase 1 必须验证本机启动、中文路径、输入法和重启恢复，不能把环境具备解释成产品已运行。
