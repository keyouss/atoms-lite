# Atoms Lite 2.0 架构与迁移

## 1.x 基线

- Vite 工作区的 `main.tsx` 管理匿名会话和项目导航。`ProjectWorkspace.tsx` 负责对话、SSE、运行状态恢复和预览。`preview.tsx` 使用 Sandpack React TS 模板，版本历史和只读文件访问已经存在。
- FastAPI 的 `sessions.py`、`projects.py` 和 `versions.py` 做所有权校验。`runs.py` 在等待模型前释放数据库连接，按运行状态写入 PostgreSQL。`provider.py` 通过 OpenAI-compatible API 返回整包文件，`generated_files.py` 校验路径、类型和大小。
- 当前持久化模型包括会话、项目、消息、生成运行、不可变版本。版本 JSONB 已保存实际文件，`current_version_id` 指向当前快照。恢复通过追加新版本完成。

## 升级后的边界

1. 前端工作区负责对话、计划、文件树、Monaco、预览、诊断和版本操作。编辑草稿属于当前项目并带有基准版本。保存或 Agent 更新交由同源 API。
2. FastAPI 共用原有所有权策略、项目事务锁和版本落库函数。文件操作通过路径、类型、数量和大小校验，整批操作失败时保留原文件映射。
3. Agent 先向同一 Provider 请求结构化计划，再基于真实读取的文件和近期消息输出有限的创建、修改、删除或重命名。后台执行结果生成可核验的活动事件。
4. 沙箱候选与当前版本分离。Sandpack 客户端针对候选 ID 报告编译结果。与基准一致且收到正向预览结果时才追加版本。出现代码错误时自动修复最多三轮，网络超时保留上一版并提供重试机会。浏览器结果代表该预览环境的观察。
5. 可见模型配置仅含显示名称和状态。URL、密钥及模型请求继续在服务端，类型检查、预览与真实模型流分别验收。

## 数据兼容和部署

- 保持 `project_versions.files` 和追加式版本语义。迁移追加 `generation_candidates`，保存当前候选文件、基准版本、诊断和修复次数。计划和工具记录存入 `generation_runs.metadata`。已有客户端可沿用原生成接口，新工作区通过 `workspace: true` 启用候选验收。
- 编辑、候选提交与恢复都要检验当前快照和项目所有权。数据库持久层保持 PostgreSQL，部署使用 Neon 池化连接。Vercel 项目和公网 SSE 属于 Phase 6 的线上验证。
- Monaco 0.58.0 的 Vite ESM worker 和编辑器延迟加载。Monaco 提供 TSX 语法编辑与版本 Diff，Sandpack 独立报告浏览器编译和运行时诊断。ZIP 从不可变历史快照生成，附带固定 Vite/React 启动模板。
