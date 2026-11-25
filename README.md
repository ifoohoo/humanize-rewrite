# Humanize Rewrite

`humanize-rewrite` 为技术设计、项目说明、操作手册与用户故事提供统一的中文表达优化入口。调用方只需按固定名称 `humanize-rewrite` 向 `agent-method-registry` 请求方法，即可拿到当前项目选用的中文写作与编辑技能。

## 为什么默认由旗舰大模型结合个人文风一步改好，而不再用小模型洗稿

早期处理中文文稿时，常见的做法是先写一份生硬的初稿，再交给参数规模较小的外部模型（例如 30B 级别的 Qwen）逐小节“润色洗稿”。在实际项目里，这种流水线容易带来三个问题：

1. **丢失全局业务语境**：按小节切分外发后，小模型看不到跨章节的对象关系与前置假设，容易把“有条件成立”磨平为绝对判断，或把相近概念混成同一件事。
2. **用一套机器套话换另一套机器套话**：缺乏作者亲笔材料约束时，小模型往往加入空洞的过渡句、排比词或同义词替换，表面通顺，细读却增加了理解负担，主控智能体还得逐节返工核对。
3. **割裂业务推理与中文表达**：把事情讲清楚的前提是先理顺“谁在什么条件下做什么、带来什么结果”，单靠末端换词无法补齐正文中缺失的处境和因果。

因此，当前本地版本将默认实现切换为 `shuorenhua`：不再调用外部小模型洗稿，而是由正在工作的旗舰大模型直接读取随包提供的[中文行文偏好](skills/shuorenhua/references/chinese-style.md)，在完整上下文中一次完成编辑与语义核对。`chinese-humanize-rewrite`（基于 Qwen 的分节顺序重写）仅保留为可由项目显式覆盖的独立备选方法；两套方法互不串联，也不叠加彼此的步骤约束。（注：公开发布的 `v0.1.0` 历史固定标签仍保持发布时的原始配置。）

## 默认方法怎样把技术与业务文稿写顺

默认方法 `shuorenhua` 所读取的[中文行文偏好](skills/shuorenhua/references/chinese-style.md)，提炼自维护者的亲笔样稿、手写修订与直接审稿反馈。它不是全局替换词表，而是一组面向读者理解过程的判断准则：

- **先看读者任务与文体，再定写法**：正式规范直接写清对象、义务与例外；架构设计先摆清整体位置和取舍，再展开局部；原理讲解与用户故事从具体人物处境进入，顺着条件、动作和结果推进；操作步骤直接写动作与异常分支。同一篇文档内允许段落、表格、列表和短标签各司其职，既不把所有正文拆成碎短句，也不把表格短语硬扩成整句。
- **减轻阅读负担，而不是盲目压字数**：面向普通读者的说明保留进入情境、理解因果和接住下一步的必要铺垫。用户授权结构调整或参照范文改写时，编辑者可以在已有事实范围内把过度压缩的条款式句子说开；但缺失的业务背景与规则仍退回作者补齐，绝不靠流畅措辞掩盖事实缺口。
- **严守技术事实与编辑范围**：代码、命令、路径、字段名、版本号与责任归属原样保留。若用户指定了原位微调（`in-place`）或保留句段结构（`bounded`），个人行文偏好不会突破该边界；当原稿与用户手写修订或明确原话冲突时，优先向作者指出冲突并核清，不只验证改稿与错误原稿同义。

<!-- release-skill:safe-first-command -->
首次接入前，可在宿主中调用 `humanize-rewrite-setup` 执行只读环境诊断，检查当前项目的方法解析结果与配置状态；也可运行以下命令查看可选重写脚本的参数说明。这两项操作均不调用外部模型，不修改文稿，也不触发提交、推送或发布：

```bash
python3 skills/chinese-humanize-rewrite/scripts/rewrite.py --help
```

<!-- release-skill:external-write-boundary -->
执行中文编辑时，输出始终先写入独立的候选文件，不直接覆盖原稿。默认采用 `shuorenhua` 时无需配置任何外部模型服务；仅当项目显式覆盖为 `chinese-humanize-rewrite` 且获得调用方外发授权时，原稿与审校材料才会发送至已配置的 Qwen 接口（读取环境变量 `LLM_BASE_URL` 与 `LLM_API_KEY`，默认模型为 `qwen3-30b-a3b-instruct-2507`，严禁将密钥写入文稿、提示词或日志）。编辑者完成逐项语义与字面要求核对后返回候选稿，由主调用方完成业务验收并决定正式写入。

## 目录结构与方法解析

所有技能均维护在 `skills/` 目录下：

- `skills/humanize-rewrite/`：共享分发入口，包含 `registry/catalog.json`（Registry v1 目录清单）与 `scripts/resolve.mjs`（方法解析脚本）。
- `skills/shuorenhua/`：默认的原稿直接编辑与文风适配实现，内置 `references/chinese-style.md`、`editing-guide.md` 与 `examples.md`。
- `skills/chinese-humanize-rewrite/`：可选的 Qwen 大纲审核与逐节重写实现，包含开放式可读性审阅与字面值漂移检查脚本。
- `skills/humanize-rewrite-setup/`：环境只读诊断、本地安装指引与项目级方法覆盖接入技能。

`resolve.mjs` 通过 `agent-method-registry@0.3.0` 完成目录校验、项目覆盖合并与提供方文件核验，支持 `codex`、`claude-code`（兼容 `claude`）、`antigravity`（兼容 `antigravity-ide`、`agy`）、`kimi`（兼容 `kimi-code`）、`qoder`、`codebuddy`、`workbuddy`、`grok`、`cursor`、`deepseek-harness`（兼容 `dsh`）宿主标识，支持 `--help` / `-h` 查看命令行参数说明，并在缺少外部 `yaml` 依赖包时自动启用内置轻量 YAML/JSON 解析回退。`protocol: registry-v1` 仅代表目录解析与本地入口文件核验通过，不宣称具备 v2 的运行锁或资格证明。

## 安装与项目级覆盖

公开发行版通过 GitHub 仓库 `ifoohoo/humanize-rewrite`（当前公开标签 `v0.1.1`，自带同名 marketplace 与 plugin）分发，未发布至 npm。运行环境需满足 Node.js `>=22.22.2 <23`。

1. **Codex 插件安装**：
   ```bash
   codex plugin marketplace add ifoohoo/humanize-rewrite
   codex plugin add humanize-rewrite@humanize-rewrite
   ```
2. **Claude Code 插件安装**：通过标准插件市场流程添加 `ifoohoo/humanize-rewrite`，再安装 `humanize-rewrite` 插件。
3. **Google Antigravity（`agy`）安装与发现**：工作区目录下通过 `.agents/skills/` 自动发现四个技能入口；全局插件安装可将完整包放入 `~/.gemini/config/plugins/humanize-rewrite/`（读取根级官方白名单清单 `plugin.json` 与 `skills/`）。
4. **运行时依赖准备**：在安装后的完整包根目录执行以下命令，仅安装锁定的运行时依赖：
   ```bash
   npm ci --omit=dev --ignore-scripts --no-audit --no-fund
   ```
5. **个人本地链接安装**：如需从本地开发工作区（`humanize-rewrite-workspace`）接入，须将 `skills/` 下的四个技能子目录一同链接至宿主的技能目录，保留同级目录结构与注册清单，不得只单独复制 `humanize-rewrite` 入口。若目标位置已有其他来源的安装，应先核清路径，不擅自覆盖。

如果某个项目希望将 `humanize-rewrite` 切换到 `chinese-humanize-rewrite` 或第三方中文编辑技能，可在项目内放置或软链接目标技能目录，并在项目根目录的 `agent-methods.yaml` 中声明项目覆盖（详见 `skills/humanize-rewrite-setup/SKILL.md`）。如果方法被显式禁用、覆盖目标缺失或配置文件存在语法与重复键错误，解析调用会直接失败并返回结构化错误，绝不悄悄回退到默认方法；遇到环境或覆盖配置故障时，可先调用 `humanize-rewrite-setup` 执行只读诊断。

## 故障处理、开发验证与许可证

在开发工作区中可运行以下命令完成回归检查（上述 `--omit=dev` 的纯运行时安装不包含开发测试依赖）：

- `npm test`：验证多宿主方法解析、项目覆盖、损坏软链接拦截及内置轻量 YAML 解析回退。
- `npm run test:python`：验证 `chinese-humanize-rewrite` 的请求构造、机器字面值保护与凭据脱敏边界。
- `npm run check:foundation`：运行 Foundation 0.39.0 闭世界工程、契约与许可证一致性检查。

本项目新增代码与文档采用 Apache-2.0 许可证；`skills/shuorenhua/` 保留原作者 MrGeDiao 的 MIT 许可证与归属声明，详见 `skills/shuorenhua/LICENSE` 与 `NOTICE`。跨仓滚动实施四层文本重写的复用规范见 [`docs/four-layer-rewrite-guide.md`](docs/four-layer-rewrite-guide.md)。

Licensed under Apache-2.0 by 广州市风荷科技有限公司.
