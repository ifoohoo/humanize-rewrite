---
name: chinese-humanize-rewrite
description: 可选的 Qwen 顺序重写技能：先根据完整原稿重构并审核全文大纲，再按完整语义单元逐节调用 Qwen 拟稿并传递已接受前文，同时核对图表、代码、引用与业务事实。仅在项目显式选择 Qwen 分节重写流程时使用。
---

# 中文文稿 Qwen 顺序重写（可选方法）

本技能提供基于外部 Qwen 模型的全文大纲重构与分节顺序重写流程：Qwen 负责生成候选大纲与各节候选草稿，主调用模型负责补齐读者可见背景、逐节审核语义、校订偏差并决定是否接受。改写目标是让目标读者准确理解同一组业务事实并作出一致判断，不以字数增减、文本相似度或脚本退出码作为验收依据。

## 一、适用场景与不做边界

- **什么时候用**：仅当项目通过 `agent-methods.yaml` 显式覆盖选用 `chinese-humanize-rewrite`，需要将较长的中文技术或业务文稿交给外部 Qwen 模型重构大纲并逐节顺序重写时使用。在 AGY（Antigravity）、DSH（DeepSeek Harness）、Claude Code、Codex 等宿主下遵循同一套脚本与审阅规则。
- **核心解决的问题**：通过“先全局大纲、再按完整语义单元顺序传前文”以及确定性字面值/漂移校验，防止小参数模型分块重写时丢失跨节指代、删改代码块或篡改机器标识。
- **不适用与不做边界**：
  - 默认直接编校应优先走 `shuorenhua`；两套方法各自独立闭环，绝不串联执行。
  - **严禁并行生成相互依赖的章节**：必须等前一节经主控模型审阅校订并接受后，才能作为前文传给下一节。
  - 严禁把脚本退出码 `0` 自动视为语义验收通过；严禁让 Qwen 猜测缺失规则或编造业务因果；严禁将 API 密钥或私密地址写入命令行参数、文稿、证据文件或日志。
  - 旧版 `--protect`、`--retry-from`、关键句冻结与批量自动重试接口均已移除，不得尝试调用。

## 二、核心对象与输入输出契约

### 1. 输入材料与配置对象

- **读者背景与阅读目标（`brief.json`）**：必须包含 `role`（具备当前业务理解的中文技术编辑，不能只写空泛的“润色专家”）、`reader`（目标读者已掌握的知识与约定前置阅读材料）与 `task`（读者读完后要理解的关系、作出的判断或执行的操作）三个非空字符串：
  ```json
  {"role":"理解本文业务领域的中文技术编辑","reader":"有相关工程经验、首次接触本方案的协作者","task":"看懂核心对象关系与约束条件，判断下一步实施动作"}
  ```
- **完整原稿与辅助约束**：完整原稿 Markdown、`decisions.md`（用户最新裁决）、可选的 `--literals`（JSON 字符串数组，仅登记不可改动的标识符、枚举值、配置键、命令参数，不塞入自然语言要求）与 `--table-policy preserve-structure`（冻结表格行列与表头，单元格叙述文字仍可改顺）。
- **外部服务环境变量**：
  - 主重写脚本 `scripts/rewrite.py` 读取 `LLM_BASE_URL` 与 `LLM_API_KEY`（默认模型 `qwen3-30b-a3b-instruct-2507`）。
  - 可选开放式可读性初审脚本 `scripts/review_readability.py` 读取 `READABILITY_REVIEW_BASE_URL`、`READABILITY_REVIEW_MODEL` 与 `READABILITY_REVIEW_API_KEY`。

### 2. 输出产物与退出状态约定

- **候选文件与证据目录**：所有重写输出必须命名为 `*.candidate.md`，每次调用指定独立的 `--evidence-dir`（不复用已有目录）。
- **脚本退出码与 `semantic_review`（语义审阅状态）**：
  - 退出码 `0` 仅表示候选文本通过了格式、长度范围以及代码、图片与显式字面值比对，可供主控模型审阅，元数据中 `semantic_review` 始终为 `pending`（待主控核对）。
  - 遇到输出截断、空输出、长度比越界、或代码块/图片/显式指定保护的字面值被改动或遗漏时，脚本返回非零退出码，并将已生成文本保留为失败候选备查，绝不复制原稿冒充成功。

## 三、分步工序与脚本/子智能体分工

### 步骤 1：清点全文材料并补齐正文的读者背景（主控模型）

通读完整原稿，梳理章节脉络、事实条件、例外边界、情态力度、数字单位、案例编号、链接引用、代码块与图表（含 PNG 与 SVG/drawio 等可编辑图源，缺失图源时如实记录缺口，不以“保留原图”敷衍）。编写 `brief.json`，并在调用外部模型前检查正文：读者理解某个概念所需的背景说明，必须在正文中首次用到该概念前交代清楚，不能只留在给编辑者的附加笔记里；原本自然准确的表达直接保留。发现缺失业务条件时，先从已核实材料补齐并同步写入 `decisions.md`；仍无法确认的关键问题向用户澄清或如实保留未知边界。

### 步骤 2：可选的开放式可读性初审（脚本 `scripts/review_readability.py` + 主控裁决）

材料准备就绪后，可先调用独立模型从中文母语读者视角指出阅读障碍（默认只发原稿全文，可通过 `--brief` 附加读者背景）：

```bash
python3 scripts/review_readability.py original.md --out review-001.json --max-tokens 12000
```

若三个 `READABILITY_REVIEW_*` 变量任一未配置，脚本记录 `skipped` 并以退出码 `0` 结束，直接进入下一步；若已配置但调用失败，脚本保留错误记录并返回非零退出码，须按实际故障处理，绝不把调用失败当作“零问题通过”。对返回的观察意见，由主控逐条裁决为采纳、拒绝或暂留并修正原稿后再进入重写。

### 步骤 3：重构并审核全文大纲（脚本 `scripts/rewrite.py --stage outline` + 主控审核）

```bash
python3 scripts/rewrite.py original.md --stage outline --brief brief.json \
  --decisions decisions.md -o outline.candidate.md --evidence-dir calls/outline
```

主调用模型逐项核对候选大纲是否遗漏条件、弱化限制、颠倒依赖或无源扩写，并**先把用户的最新裁决直接落实到审核大纲 `outline-reviewed.md` 中**。严禁保留含旧规则的大纲而只靠附加一句“以新规则为准”让小模型自行消解冲突。

### 步骤 4：按完整语义单元顺序拟稿与逐节核对（脚本 `scripts/rewrite.py --stage section` / `refine` + `check_drift.py` + 主控核对）

按完整问题或语义单元切分小节（不按固定字数、自然段或表格机械切断）。第一节显式传入 `--first-section`，后续短文通过 `--previous` 传入全部已接受前文（长文传上一节全文并用 `--earlier-summary` 传更早范围摘要）：

```bash
# 拟写第一节候选（显式声明无前文）
python3 scripts/rewrite.py section-01-source.md --stage section --brief brief.json \
  --outline outline-reviewed.md --unit section-01-task.md --decisions decisions.md \
  --first-section -o section-01.candidate.md --evidence-dir calls/section-01

# 拟写后续小节候选（传入已核对接受的前文）
python3 scripts/rewrite.py section-02-source.md --stage section --brief brief.json \
  --outline outline-reviewed.md --unit section-02-task.md --decisions decisions.md \
  --previous section-01-accepted.md -o section-02.candidate.md --evidence-dir calls/section-02

# 检查数字、标识符、代码块、图片与表格漂移线索
python3 scripts/check_drift.py section-02-source.md section-02.candidate.md
```

每节生成后，主调用模型对照本节原材料核查事实因果、条件例外、限制强度、数字单位、角色归属及首现解释。发现偏差时使用 `--stage refine`（附 `--draft` 与 `--feedback`）针对本节重修，或由主控做有依据的最小校订；同一类问题连续出现两次时停止原样重试，先排查大纲与原材料是否冲突。**只有经主控核对接受的小节才能作为下一节的 `--previous` 传入。**

### 步骤 5：全文拼接通读与图文同步（主控模型）

将各节接受稿用空行拼接后通读整篇，消除跨节重复解释、指代断层、定义滞后或局部示例夸大问题；仅凭交付正文与约定前置材料模拟首次阅读，确认每处信息自洽。随后逐图核对标签、箭头、分组与编号，如有授权语义调整先更新可编辑图源（如 SVG/drawio），导出 PNG 后目视核验文字完整性、排版无重叠并与正文图注一一对应。

## 四、AI 首轮自审清单与完成判据

交付最终拼接候选稿前，AI 必须逐条核验：

1. **大纲与顺序约束**：是否先落实用户最新裁决生成并审核了 `outline-reviewed.md`？各节是否严格按顺序传递已核对接受的前文，没有并行生成有依赖关系的章节？
2. **读者背景与语义保真**：正文中概念首次出现前是否已交代读者所需背景？各节是否由主控逐项核对过条件、例外、情态力度与因果关系，而非只看脚本退出码 `0`？
3. **字面与图文核对**：`check_drift.py` 与重写脚本报告的代码块、表格、图片及 `--literals` 显式字面值是否零漂移？所有关联图示是否逐一核对并记录核查要点？
4. **安全与证据规范**：所有产出是否均写入 `*.candidate.md` 与独立证据目录，原稿未受污染，且上下文、日志与请求记录中零凭据泄漏？

- **失败阻断条件**：未配置或误配服务地址/密钥导致脚本失败、可选可读性初审已完整配置但输入校验或服务调用失败（返回退出码 2 或 3）；或配置不全时未静默记为 skipped 而外显报错、候选出现代码/图片/显式字面值改动、或同类语义偏差连续两次重修未消除时，必须停止交付并报告真实故障，绝不拿原稿冒充结果。
- **完成判据**：大纲与全部语义单元小节均经主控语义核对接受、字面与漂移检查通过、图文对应核验无误，并完整保留调用证据目录。

<!-- @feature F-HR-003 @scenario S-004 -->
