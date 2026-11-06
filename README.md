# Humanize Rewrite

本技能族为技术文档与用户故事提供共享的中文表达能力。调用方通过 `agent-method-registry` 查询 `humanize-rewrite`，默认获取 `chinese-humanize-rewrite` 方法。该方法实际调用 Qwen，依据读者任务组织文稿并审核候选内容。`shuorenhua` 作为另一套原稿编辑方法保留，用户可通过项目配置选择启用，但默认不与主流程叠加执行。

<!-- release-skill:safe-first-command -->
先在宿主调用 `humanize-rewrite-setup` 并请求只读诊断，以检查当前环境、方法和模型配置状态，该操作不调用模型，也不提交、推送或发布，仅用于报告配置状态。

```bash
python3 skills/chinese-humanize-rewrite/scripts/rewrite.py --help
```

<!-- release-skill:external-write-boundary -->
实际编辑由所选实现处理。默认采用 Qwen 方法时，经调用方授权的原稿与编辑材料将外发至配置的 Qwen 服务，返回候选结果。编辑者核对候选内容，待主调用方完成领域验收后，方可正式写入。

所有技能均来源于 `skills` 目录，`skills/humanize-rewrite/registry/catalog.json` 为 Registry v1 目录文件。默认中文入口、原稿编辑方法、共享解析入口及 `setup` 逻辑均位于 `skills` 下。包使用 `agent-method-registry@0.3.0` 解析目录结构、覆盖规则与实际文件，不自建注册引擎。v1 入口核验不构成 v2 的信任证明，亦不提供运行锁定保障。

本版本按公开仓库 `ifoohoo/humanize-rewrite`、标签 `v0.1.0` 分发，自带 marketplace 和 plugin 均名为 `humanize-rewrite`，面向 Codex 与 Claude Code 两个宿主。公开运行包未发布到 npm。

Codex 安装需顺序执行以下两条命令：

1. `codex plugin marketplace add ifoohoo/humanize-rewrite`  
2. `codex plugin add humanize-rewrite@humanize-rewrite`

Claude Code 用户可通过其标准插件市场流程添加 `ifoohoo/humanize-rewrite`，再安装 `humanize-rewrite` 插件。

首次安装需 Node.js 版本 ≥22.22.2 且 <23。在完整包的根目录执行 `npm ci --omit=dev --ignore-scripts --no-audit --no-fund` 完成依赖安装，仅安装锁定的运行时依赖。本地开发工作区名称仍为 `humanize-rewrite-workspace`，包名为 `humanize-rewrite`。

使用个人本地链接安装时，将 `skills` 目录下的四个技能子目录链接至 Codex 的用户技能目录，完整保留工作区及依赖关系，禁止仅复制共享入口。若已有安装，须核对来源路径，避免覆盖其他目录。同一来源的安装应保留，不强制覆盖。

在宿主环境中调用 `humanize-rewrite-setup` 可检查运行环境。默认使用 `LLM_BASE_URL` 和 `LLM_API_KEY`，默认模型为 `qwen3-30b-a3b-instruct-2507`。严禁在文稿、提示或日志中直接嵌入密钥。具体配置与调用方式请以对应 Skill 的文档为准。

如需替换默认方法，可在项目内放置或链接用户选定的技能，并在 `agent-methods.yaml` 中为 `humanize-rewrite` 设置 `project provider` 覆盖。具体示例参见 `skills/humanize-rewrite-setup/SKILL.md`。如果方法被禁用、显式覆盖指向的入口缺失或覆盖配置存在错误，调用会失败，不回落。没有项目覆盖时使用默认方法。当前自动解析支持 Codex 与 Claude Code 身份，其他宿主尚未验证，不冒用已有身份。

编辑者返回候选文稿及语义核对结果，调用方负责领域验收与正式写入。安装、解析、模型调用与验收属于不同执行状态。开发工作区使用 `npm test` 验证；该命令用于验证注册与覆盖行为，`npm run test:python` 执行迁入的中文重写脚本测试。上述测试用于开发检查；前述仅安装运行依赖的命令不安装开发测试依赖。真实编辑场景仍需另行试用。

本项目新增实现采用 Apache-2.0 许可。`shuorenhua` 保留原作者 MrGeDiao 的 MIT 许可，详见 `skills/shuorenhua/LICENSE` 与 `NOTICE`。

Licensed under Apache-2.0 by 广州市风荷科技有限公司.
