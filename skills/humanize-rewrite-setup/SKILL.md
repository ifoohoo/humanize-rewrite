---
name: humanize-rewrite-setup
description: 诊断并接入 humanize-rewrite 共享入口与中文表达实现，指导本地依赖安装，或按用户选择在 agent-methods.yaml 中配置项目级方法覆盖。
---

# 接入与诊断中文表达方法

收到请求后，先检查目标项目根目录、当前宿主类型、已安装的 `humanize-rewrite` 入口以及项目下的 `agent-methods.yaml`。

- 如果用户只要求检查或诊断，仅执行只读核查并汇报状态，不改任何文件，也不调用大模型。
- 如果用户明确要求安装依赖或注册方法，在本次授权范围内直接完成，无需逐步重复询问，但不得擅自覆盖用户已有的其他技能目录或已配置的方法选择。

## 一、默认安装与运行环境准备

公开版本 `humanize-rewrite`（当前公开标签 `v0.1.1`）通过 GitHub 仓库 `ifoohoo/humanize-rewrite` 分发，自带同名 marketplace 与 plugin，未发布至 npm。

1. **宿主插件安装**：
   - Codex 用户依次执行：
     ```bash
     codex plugin marketplace add ifoohoo/humanize-rewrite
     codex plugin add humanize-rewrite@humanize-rewrite
     ```
   - Claude Code 用户通过标准插件市场添加 `ifoohoo/humanize-rewrite`，再安装 `humanize-rewrite` 插件。
2. **Node.js 与运行时依赖安装**：
   先读取包根目录 `package.json` 的 `engines.node` 约束（要求 `>=22.22.2 <23`）。确认当前 Node.js 版本匹配后，在完整包根目录执行以下命令，仅安装锁定的运行时依赖（不运行生命周期脚本）：
   ```bash
   npm ci --omit=dev --ignore-scripts --no-audit --no-fund
   ```
3. **包内组件与本地软链接规则**：
   包内 `skills/` 目录同时包含共享入口 `humanize-rewrite`、默认原稿编辑方法 `shuorenhua`、可选 Qwen 重写方法 `chinese-humanize-rewrite` 以及本接入技能 `humanize-rewrite-setup`；Registry v1 目录清单位于 `skills/humanize-rewrite/registry/catalog.json`。（注：当前本地工作区 `humanize-rewrite-workspace` 默认指向 `shuorenhua`；历史公开标签 `v0.1.0` 保持发布时的原始配置。）
   若采用本地软链接方式接入宿主技能目录，必须将四个技能子目录一同链接指向完整包内的真实目录，保留同级目录与依赖结构，**禁止只单独复制 `humanize-rewrite` 分发器**。目标路径已有内容时先核对来源：指向同一源目录则直接保留；来自其他位置则先向用户报告，未经确认不覆盖。
4. **按所选方法核对模型环境变量**：
   先解析出当前项目实际命中的方法，再核对该方法的配置要求：
   - 命中默认的 `shuorenhua` 时，直接由当前编辑模型执行，**不需要配置任何外部 Qwen 服务**。
   - 显式命中 `chinese-humanize-rewrite` 时，检查环境变量 `LLM_BASE_URL` 与 `LLM_API_KEY` 是否存在且非空（默认模型为 `qwen3-30b-a3b-instruct-2507`；若启用开放式可读性审阅，另按其文档检查 `READABILITY_REVIEW_*` 变量）。诊断时只报告变量名是否已配置，**严禁回显密钥或地址原文**。

## 二、通过项目覆盖切换其他中文方法

逻辑名称始终保持为 `humanize-rewrite`。当用户希望在某个项目中改用 `chinese-humanize-rewrite` 或其他第三方中文编辑技能时：

1. 确认目标技能已安装，支持处理中文材料，能够接收原稿、读者任务与编辑范围，并在守住业务语义的前提下输出独立候选稿。
2. 将目标技能放入项目目录，或在项目内创建指向其真实安装目录的相对路径软链接（例如 `.agents/skills/chosen-chinese-editor`）。
3. 在项目根目录的 `agent-methods.yaml` 中合并以下 `overrides` 配置（保留文件中已有的其他 `entries`、`overrides` 或 `disabled` 项；若原文件已将该入口列入 `disabled`，须确认用户本次是否明确授权重新启用）：

```yaml
schemaVersion: 1
overrides:
  humanize-rewrite:
    provider:
      scope: project
      skill: .agents/skills/chosen-chinese-editor
```

## 三、验证解析结果与诊断汇报模板

从本技能目录运行解析脚本（将 `--host` 替换为当前宿主，支持 `codex`、`claude-code`［兼容 `claude`］、`antigravity`［兼容 `antigravity-ide`、`agy`］、`kimi`［兼容 `kimi-code`］、`qoder`、`codebuddy`、`workbuddy`、`grok`、`cursor`、`deepseek-harness`［兼容 `dsh`］），核对退出码为 `0` 且返回的 `skillPath` 与预期技能一致：

```bash
node ../humanize-rewrite/scripts/resolve.mjs --project-root /absolute/project/path --host codex
```

解析失败时直接报告具体错误原因，不得私自回退默认方法。完成检查或配置后，按以下结构向调用方汇报（仅做诊断或安装时，“真实改写验证”必须如实标为“未执行”）：

```markdown
### humanize-rewrite 环境与接入诊断
- **目标项目与宿主**：`<项目根路径>`（宿主：`<codex / claude-code / antigravity / ...>`）
- **方法解析状态**：`<成功 / 失败>` → 命中提供方 `<provider.scope>:<provider.skill>`（实际入口：`<skillPath 或错误诊断>`）
- **项目覆盖配置**：`<未配置（使用包默认） / 已启用 agent-methods.yaml 覆盖>`
- **外部模型凭据检查**：`<当前方法无需外部服务 / 已配置 LLM_BASE_URL 与 LLM_API_KEY / 缺少变量：...>`
- **真实改写验证**：`未执行`（诊断与安装步骤不调用模型，亦不代表文稿已通过验收）
- **下一步处理建议**：`<可直接调用 humanize-rewrite / 需先修复上述配置项>`
```

<!-- @feature F-HR-001 @scenario S-001 -->
