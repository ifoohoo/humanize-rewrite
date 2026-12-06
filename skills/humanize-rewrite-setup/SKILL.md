---
name: humanize-rewrite-setup
description: 诊断并接入 humanize-rewrite 共享入口与中文表达实现，指导本地依赖安装，或按用户选择在 agent-methods.yaml 中配置项目级方法覆盖。
---

# 接入与诊断中文表达方法

本技能负责检查和配置 `humanize-rewrite` 在目标项目与当前宿主中的可用性，帮助协作者以统一方式完成默认安装、运行时依赖准备、多宿主技能链接与项目级方法覆盖。

## 一、适用场景与不做边界

- **什么时候用**：首次在项目或宿主中接入 `humanize-rewrite`、排查方法解析失败或宿主目录缺失、安装运行时依赖，或需要在某个项目中把默认实现从 `shuorenhua` 切换到 `chinese-humanize-rewrite` 或第三方中文编辑技能时使用。支持 AGY（Antigravity）、DSH（DeepSeek Harness）、Claude Code、Codex、Kimi、Qoder、CodeBuddy、WorkBuddy、Grok、Cursor 等多宿主环境。
- **核心解决的问题**：把环境体检、依赖安装与覆盖配置收口成安全可核对的步骤，避免只复制入口目录导致找不到目标实现，或因环境变量缺失在写作中途报错。
- **不适用与不做边界**：
  - 用户只要求检查或诊断时，严格只读核查并汇报状态，不修改任何文件，也不调用大模型。
  - 明确要求安装或注册覆盖时，仅在本次授权范围内操作，不擅自覆盖用户已有的其他技能目录或已选定的覆盖配置，也不替用户执行实际文稿改写。
  - 诊断环境变量时只核对变量名是否存在且非空，严禁回显密钥或服务端地址原文。

## 二、核心对象与输入输出契约

### 1. 输入参数与核查对象

- **目标项目信息**：项目根目录路径（`--project-root`）与当前宿主标识（`--host`）。
- **包与插件资产**：公开版本 `humanize-rewrite`（当前公开标签 `v0.1.4`）通过 GitHub 仓库 `ifoohoo/humanize-rewrite` 分发，自带同名 marketplace 与 plugin，未发布至 npm。包内 `skills/` 同级包含四个目录：`humanize-rewrite`（共享入口）、`shuorenhua`（默认直接编校方法）、`chinese-humanize-rewrite`（可选 Qwen 重写方法）与 `humanize-rewrite-setup`（本接入技能），以及 `skills/humanize-rewrite/registry/catalog.json`（`registry-v1` 目录清单）。
- **运行约束与环境变量**：Node.js 版本须满足 `package.json` 中的 `engines.node`（`>=22.22.2 <23`）。默认方法 `shuorenhua` 无需配置外部模型服务；显式切换到 `chinese-humanize-rewrite` 时，须检查 `LLM_BASE_URL` 与 `LLM_API_KEY`（默认模型 `qwen3-30b-a3b-instruct-2507`），若启用开放式可读性审阅则另查 `READABILITY_REVIEW_BASE_URL`、`READABILITY_REVIEW_MODEL` 与 `READABILITY_REVIEW_API_KEY`。
- **项目覆盖对象**：项目根目录的 `agent-methods.yaml`（兼容 `.yml` 或 `.json`，同一目录下仅允许存在一份）。

### 2. 输出产物与汇报结构

- **配置改动（仅在用户授权接入或切换方法时写入）**：项目内技能软链接或 `agent-methods.yaml` 中的 `overrides` 配置块。
- **固定诊断汇报模板**：

```markdown
### humanize-rewrite 环境与接入诊断
- **目标项目与宿主**：`<项目根路径>`（宿主：`<codex / claude-code / antigravity / ...>`）
- **方法解析状态**：`<成功 / 失败>` → 命中提供方 `<provider.scope>:<provider.skill>`（实际入口：`<skillPath 或错误诊断>`）
- **项目覆盖配置**：`<未配置（使用包默认） / 已启用 agent-methods.yaml 覆盖>`
- **外部模型凭据检查**：`<当前方法无需外部服务 / 已配置 LLM_BASE_URL 与 LLM_API_KEY / 缺少变量：...>`
- **真实改写验证**：`未执行`（诊断与安装步骤不调用模型，亦不代表文稿已通过验收）
- **下一步处理建议**：`<可直接调用 humanize-rewrite / 需先修复上述配置项>`
```

## 三、分步工序与脚本/子智能体分工

### 步骤 1：核查宿主发现路径与本地包结构（只读核查 / 本地安装）

1. **宿主插件接入**：
   - Codex 用户依次执行 `codex plugin marketplace add ifoohoo/humanize-rewrite` 与 `codex plugin add humanize-rewrite@humanize-rewrite`。
   - Claude Code 用户通过标准插件市场添加 `ifoohoo/humanize-rewrite` 后安装 `humanize-rewrite` 插件。
   - Antigravity（`agy`）在工作区通过 `.agents/skills/` 自动发现四个技能入口，或在全局插件目录放置完整包。
2. **锁定运行时依赖**：确认 Node.js 版本符合 `>=22.22.2 <23` 后，在完整包根目录执行：
   ```bash
   npm ci --omit=dev --ignore-scripts --no-audit --no-fund
   ```
3. **四目录完整软链接规则**：若通过本地软链接接入宿主技能目录，必须将 `skills/` 下的四个技能子目录一同链接指向完整包内的真实目录，保留同级结构与注册清单，**禁止只单独复制 `humanize-rewrite` 方法入口**。若目标路径已有其他来源的目录或链接，先向用户报告，未经确认不得覆盖。

### 步骤 2：配置项目级覆盖切换（仅当用户要求切换方法时执行）

1. 确认目标技能已安装并支持处理中文业务材料、保留核心事实并输出独立候选文件。
2. 在项目内放置目标技能目录，或创建指向其真实安装目录的相对路径软链接（例如 `.agents/skills/chosen-chinese-editor`）。
3. 在项目根目录 `agent-methods.yaml` 中合并以下配置（保留文件中既有的其他配置项；若该入口原本被列入 `disabled`，须先向用户确认本次是否重新启用）：

```yaml
schemaVersion: 1
overrides:
  humanize-rewrite:
    provider:
      scope: project
      skill: .agents/skills/chosen-chinese-editor
```

### 步骤 3：运行解析脚本并检查对应环境变量（脚本 `resolve.mjs` + 诊断整理）

从本技能目录运行确定性解析脚本，将 `--host` 替换为当前宿主（支持 `codex`、`claude-code`/`claude`、`antigravity`/`antigravity-ide`/`agy`、`kimi`/`kimi-code`、`qoder`、`codebuddy`、`workbuddy`、`grok`、`cursor`、`deepseek-harness`/`dsh`）：

```bash
node ../humanize-rewrite/scripts/resolve.mjs --project-root /absolute/project/path --host codex
```

核对返回结果中的实际命中提供方：命中 `shuorenhua` 时确认无需外部模型服务；命中 `chinese-humanize-rewrite` 时检查相关环境变量是否非空；解析失败时直接如实报告诊断错误，绝不私自回退到默认实现。最后按“环境与接入诊断”模板向调用方汇报结果，并将“真实改写验证”固定标为 `未执行`。

## 四、AI 首轮自审清单与完成判据

汇报诊断或完成接入前，AI 必须逐条核验：

1. **只读边界是否守住**：用户仅要求诊断时，是否做到了零文件修改、零模型调用？
2. **版本与依赖是否核实**：是否核对了 Node.js 版本约束（`>=22.22.2 <23`）以及完整包四技能同级目录是否齐全？
3. **解析校验是否实跑**：是否实际执行了 `resolve.mjs` 并核对退出码为 `0` 且 `skillPath` 指向预期技能文件？
4. **凭据脱敏是否达标**：是否只报告了环境变量名存在与否，没有任何密钥或私密地址进入输出？
5. **汇报是否诚实完整**：是否使用了诊断汇报模板，并明确将“真实改写验证”标为 `未执行`？

- **失败阻断条件**：Node.js 版本不满足约束、缺少同级目标技能导致解析报错、项目覆盖配置存在语法或重复键冲突、目标路径存在未知来源占用且未获覆盖授权时，必须停止写入并如实报告阻塞原因。
- **完成判据**：诊断请求输出完整的结构化状态报告；接入请求完成依赖或覆盖配置后，`resolve.mjs` 实跑返回退出码 `0` 且 `skillPath` 与用户预期完全一致。

<!-- @feature F-HR-001 @scenario S-001 -->
