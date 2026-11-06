---
name: humanize-rewrite-setup
description: 检查并接入 humanize-rewrite 共享入口与中文实现，指导本地安装，或按用户选择通过 Registry 项目覆盖注册其他表达方法。
---

# 接入中文表达方法

先检查项目根、宿主、已安装的 `humanize-rewrite` 入口和项目 `agent-methods.yaml`。只读请求只诊断。用户已要求安装或注册时，在该授权范围内执行，不重复要求批准。不能覆盖用户已有技能目录或已有方法选择。

## 默认安装

本版本 `humanize-rewrite` 0.1.0 按公开仓库 `ifoohoo/humanize-rewrite`、标签 `v0.1.0` 分发，自带 marketplace 和 plugin 均名为 `humanize-rewrite`，面向 Codex 与 Claude Code。公开运行包未发布到 npm。

Codex 安装需顺序执行以下两条命令：

```bash
codex plugin marketplace add ifoohoo/humanize-rewrite
codex plugin add humanize-rewrite@humanize-rewrite
```

Claude Code 用户通过其标准插件市场流程添加 `ifoohoo/humanize-rewrite`，再安装 `humanize-rewrite` 插件。

首次安装先读取包根 `package.json` 中的 Node 约束；本版本要求 `>=22.22.2` 且 `<23`。确认运行时匹配后，在安装所得完整包的根目录执行：

```bash
npm ci --omit=dev --ignore-scripts --no-audit --no-fund
```

该命令仅安装锁定的运行时依赖，不执行任何脚本或审计。

默认提供方为 `chinese-humanize-rewrite`，与共享入口、`shuorenhua` 和本 setup 一同位于包内 `skills` 目录。包名为 `humanize-rewrite`，本地工作区目录仍为 `humanize-rewrite-workspace`。Registry v1 清单位于 `skills/humanize-rewrite/registry/catalog.json`。安装时须保留完整包内的同级实现、清单与依赖，不可仅复制共享入口 `dispatcher`。

Codex 本地安装将四个技能目录链接至用户技能目录，或采用宿主正式插件安装方式。目录已有内容时先确认来源；同一目标已安装则保留，其他内容先报告，未经授权不覆盖。链接必须指向整包内的真实技能目录，不能仅复制 `dispatcher`。

解析项目实际选中的方法后，再读取该实现的配置说明。`chinese-humanize-rewrite` 使用现有 `LLM_BASE_URL`、`LLM_API_KEY`，默认模型为 `qwen3-30b-a3b-instruct-2507`。可选开放式审阅的 `READABILITY_REVIEW_*` 按实现自身规则处理。检查仅报告变量是否配置，不显示值。解析成功不代表模型配置齐全，配置齐全不代表完成真实改写。setup 不调用模型。

## 注册其他方法

保留同一个逻辑名称 `humanize-rewrite`。确认用户选择的 Skill 已安装、能处理中文，并能接受原稿、读者和编辑范围，保留语义并返回候选。将其目录放在项目内，或在项目内建立指向已确认安装目录的链接。

例如，用户选择 `shuorenhua` 时，将项目内 `.agents/skills/chosen-chinese-editor` 链接到该技能实际安装目录，然后在项目根 `agent-methods.yaml` 合并以下覆盖。不要覆盖其他 entries、overrides 或 disabled 项。用户已有覆盖时尊重原选择，不自动恢复默认。

```yaml
schemaVersion: 1
overrides:
  humanize-rewrite:
    provider:
      scope: project
      skill: .agents/skills/chosen-chinese-editor
```

其他实现使用同样的 Registry 项目覆盖合同。相对路径从项目根解析。现存禁用项代表用户选择，修改前核实本次请求是否授权重新启用。解析失败不得回落。

从本 setup 技能目录运行以下命令，核对返回的真实 `skillPath` 与所选安装一致：

```bash
node ../humanize-rewrite/scripts/resolve.mjs --project-root /absolute/project/path --host codex
```

报告方法解析、模型配置、实际改写验证各自的状态。只检查或安装时，实际改写状态应为未执行。当前自动解析已支持 Codex 和 Claude Code；其他宿主保留未支持状态，不伪装通过。
