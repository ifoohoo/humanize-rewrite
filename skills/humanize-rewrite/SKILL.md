---
name: humanize-rewrite
description: 通过 agent-method-registry 按 humanize-rewrite 名称解析中文表达方法，再执行所选实现。默认使用 chinese-humanize-rewrite，项目可覆盖为 shuorenhua 或其他方法。
---

# 按注册方法优化中文表达

本入口维护中文表达能力的名称与调用约定。实际写作方法由 Registry 返回的 Skill 提供。默认是 `chinese-humanize-rewrite`，它实际调用 Qwen；`shuorenhua` 保留为独立的原稿编辑方法，不将两套指令叠加执行。

## 输入与方法解析

取得项目根目录、完整原稿或已核实材料、目标读者、阅读任务、允许修改的范围、必须保留的事实与字面值、最新用户裁决，以及候选输出位置。需要衔接时提供已接受的前文。缺少会影响判断的业务事实，向调用方说明缺口，不补造。

从本技能目录执行下列命令，按当前宿主使用 `codex` 或 `claude-code`。命令仅读配置并解析方法，不调用模型、不改原稿。

```bash
node scripts/resolve.mjs --project-root /absolute/project/path --host codex
```

检查退出码和 JSON 的 `ok`。成功后读取 `skillPath` 指向的完整 `SKILL.md`，再按需读取它引用的资源。不得仅根据技能名称猜测行为。`protocol: registry-v1` 表示目录解析与实际入口核验，不宣称具有 v2 的信任证明或运行锁。

默认目录位于本技能目录的 `registry/catalog.json`。项目根存在 `agent-methods.yaml` 时自动合并该覆盖。调用方已明确其他覆盖文件时传入 `--overlay`。禁用、缺入口、坏覆盖或重复注册必须报告原始错误并停止此表达步骤，不绕过配置调用默认方法。解析结果误指向本入口时拒绝递归。

首次准备环境或注册其他方法时，读取 [接入说明](../humanize-rewrite-setup/SKILL.md)。宿主不是 Registry 已支持的 `codex` 或 `claude-code` 时，报告具体能力缺口，不冒用另一个宿主身份。

## 执行与返回

依据所选实现的步骤完成编辑和语义核对。遵守调用方对外发材料的授权，凭据不进入文稿、上下文或日志。Qwen 方法保留实际调用证据；原稿编辑方法如实记录由当前编辑模型执行，不声称调用 Qwen。

在独立候选文件中输出完整稿件，保留原稿。向调用方返回实际实现路径、实际模型或执行方式、候选路径、完成范围、语义核对结果及未解决项。只有经核对的候选可标为编辑者接受；这不替代调用方的领域验收。配置缺失、模型失败或候选未接受时明确报告未完成，不用原稿回退冒充完成。

本入口不执行发布，也不接管消费者的页面结构、用户故事拆分或正式写入。
