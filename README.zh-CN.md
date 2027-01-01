# pdf-parse-guard

[English](README.md) | [简体中文](README.zh-CN.md)

**一款轻量、开箱即用的 Docling / MinerU 质检与调优底座——拦住静默 PDF 解析错误，内置质量优先预设、预检/后检双视角规则与最小范围原图兜底，支持随本地资料库持续迭代。**

![旧字体映射失败真实案例：Docling 将 ≠ 识别成 HS11005 并将行内公式移至段末](docs/assets/hero_silent_swap_zh.png)

我们在使用 Docling、MinerU 等工具把 PDF 转成 Markdown 时，最怕的莫过于一路绿灯静默输出（连自检打分都报 `parse_score = 1.0 / EXCELLENT`），打开却发现 `≠` 被识别成 `HS11005` 或 `3`、行内公式错位至段末、表格多层繁分数丢失分母... 这种情况在**一版再版、为便于人类理解而不断加入装饰性排版的经典教科书**中尤为常见，而这恰恰是 PDF 解析器最重要的应用场景之一。

`pdf-parse-guard` 不替代原引擎（与防注入工具 `pdfguardrail` 无关），核心零重型模型依赖、几乎不增加额外耗时；它不是写死的静态脚本，而是开箱即用的轻量底座，能根据你本地 PDF 的实际情况持续沉淀规则与调整参数，**用约两成抽检与泛化精力撬动八成以上常见引擎参数预设与静默解析错误收益**（当前版本不侧重于提供财务、法务等零容错场景所需的绝对质量保证，因为 100% 全检反而失去省 token 的意义）。

### 核心亮点

- **本地持续迭代**：配合任意 Agent 工具（Claude Code、Antigravity、Pi、DeepSeek Harness 等），支持**规则收集与泛化**（双视角两级泛化）、不重复抽样、旧错页回归与**引擎参数**微调，并可脱敏导出回流社区。
- **双视角规则库（当前 37 条）**：拆开**预检（PDF 原件视角）**与**后检（Markdown 输出视角）**，能前移到预检的尽量前移以减少返工，并共用一套底层坏块判据降低误报（详见 [PATCH_LEDGER.md](PATCH_LEDGER.md)）。
- **预设分开 + 单引擎开环 `run`**：Docling 与 MinerU 各自独立维护质量优先预设矩阵；内置单引擎 `run` 串联预检、快跑、坏页补跑 OCR 与坏块裁图，不跨引擎切换（跨引擎自动路由的第二个仓库计划另行开发）。
- **最小范围原图兜底**：仅把确凿损坏的块（如带辅助线的分块矩阵、失控公式、错列表格）替换为高清原图切片并附原因注释，不误伤健康大框公式。
- **轻量即装，开箱即用**：`pip install pdf-parse-guard` 即可使用，自带标准 Agent Skill（`skills/pdf-parse-guard/`，VLM 审稿循环默认关闭 HTML 对照）。

![pdf-parse-guard v0.3.0 两条核心流程与彩色规则库来源对照](docs/assets/workflows_v03.zh-CN.svg)

### 文档导览

<table>
  <tr>
    <td width="33%" valign="top">
      <a href="#真实案例它到底能拦住哪些坑"><b>01 · 真实案例</b></a><br>
      <sub>Docling / MinerU 6 组局部对比图：乱码、丢分母、词典塌缩与原图保底</sub>
    </td>
    <td width="33%" valign="top">
      <a href="#两条核心工作流v03-双视角规则库"><b>02 · 两条核心工作流</b></a><br>
      <sub>日常全文解析 · VLM 两级泛化 · 双视角规则库与飞轮</sub>
    </td>
    <td width="33%" valign="top">
      <a href="#为什么好维护也好扩展"><b>03 · 维护与扩展</b></a><br>
      <sub>个人 TOML 配置 · JSON / MathML 输出 · 规则自动泛化与零重型依赖</sub>
    </td>
  </tr>
  <tr>
    <td width="33%" valign="top">
      <a href="#内置预设参数库docling-与-mineru-严格分开"><b>04 · 内置预设参数库</b></a><br>
      <sub>Docling 与 MinerU 严格分开：语言 × 文本层 × 材料类型完整矩阵</sub>
    </td>
    <td width="33%" valign="top">
      <a href="#快速开始"><b>05 · 快速开始</b></a><br>
      <sub>Agent 一句话提示词 · 3 条命令体验核心功能 · 完整 CLI 参考</sub>
    </td>
    <td width="33%" valign="top">
      <a href="#对应已公开的真实-issue"><b>06 · 对应公开 Issue</b></a><br>
      <sub>对标 Docling #6420 / #2963 / #2737 / #4082 与 MinerU #5882 / #4742 等</sub>
    </td>
  </tr>
  <tr>
    <td width="33%" valign="top">
      <a href="#实测数据与验证说明"><b>07 · 实测数据与验证</b></a><br>
      <sub>A/B 脱敏实验报告 · 52 份样本普查 · 英/德/中三语公开演示源</sub>
    </td>
    <td width="33%" valign="top">
      <a href="#已知局限与下游接收端防错补丁"><b>08 · 已知局限与防错补丁</b></a><br>
      <sub>工具边界说明 + 下游 LLM / 学习 skill 的 4 级解析稿防御提示词</sub>
    </td>
    <td width="33%" valign="top">
      <a href="#参与贡献与协议"><b>09 · 参与贡献与协议</b></a><br>
      <sub>规则泛化账本 PATCH_LEDGER · 双语贡献指南 · MIT 协议</sub>
    </td>
  </tr>
</table>

---

## 真实案例：它到底能拦住哪些坑

下面所有局部对比图均来自真实电子书测试（只截 1–2 行关键区域，脱敏不展示书名）。前两组来自 **Docling**，中间 3 组来自 **MinerU**（分别对应工程手册、词典、横版课件三类预设），最后一组是通用的**最小范围原图保底**（minimal fallback crop，Docling 与 MinerU 均可使用）。

### Docling 案例

#### 案例 1：旧字体映射泄漏 + 行内公式移至段末，修完反而快了 **2.1 倍**
在某经典理工教材的 A/B 实测样本上（同书另见开头 `HS11005` 乱码），Docling 默认模式将行内 `λ` 抽离正文并移至段末、标题拆成 `E XAMP L E 1`，并伴随旧字体字形泄漏（如 `H17039`），整组耗时 **121.61s** 且评级仍是 `EXCELLENT`。经开跑前字体体检提示切到全页 OCR 后，乱码清零、公式归位，耗时降到 **57.96s**。

![Docling 案例 1：旧字体页行内公式移至段末与 2.1 倍提速对比](docs/assets/case_docling_inline_zh.png)

#### 案例 2：专有数学字体缺 `/ToUnicode`，`≠` 悄悄变成 `3`
另一份计量教材使用了 8 个缺 `/ToUnicode` 映射表的专有数学字体。就算打开 Docling 原生的 `replace_broken_text_layer=True`，因为它吐出来的还是“看起来像合法数字的 ASCII”，引擎依然打了 **`parse_score = 1.0 / EXCELLENT`**。体检脚本 1–2 秒扫字体表就能提前标红。

![Docling 案例 2：括号变 12 与大于号变 7 的三栏对比](docs/assets/case_docling_mathfont_zh.png)

### MinerU 案例

#### 案例 3：工程手册表内多层繁分数丢分母
在 MinerU 4.4.6 的本地实测中，**工程手册表格里的多层繁分数在 `standard` 档位下悄悄丢掉分母**（切到 `advanced` 档位后完整恢复）。`pdf-parse-guard` 在解析后会把 HTML `<table>` 完整展开成二维网格查错（同时也兼容拦截公开社区 issue `#5882` 中报告过的 `rowspan=465` 类极端跨行溢出），并在 `precheck --engine mineru` 中针对工程手册给出更稳的默认档位。

![MinerU 案例：工程手册表内多层繁分数丢分母对比](docs/assets/case_mineru_fraction_zh.png)

#### 案例 4：词典双栏塌缩成单列表格并丢变位，切 `flash` 快 **47 倍**
在 3 页原生德语词典抽样上，MinerU `standard` 档耗时 **132.1s**，把双栏词条塌缩成单列 Markdown 表格（触发 `single_col_table` + `entry_loss`），将语法标签与词头粘连（`be-glei·chenmit OBJ`），并悄悄丢掉了整段动词变位 `<begleichst, beglich, hat beglichen>`。按 `dictionary` 预设切到 `flash` 档后，词条完整流畅、**0 `WARN`**，耗时仅 **2.8s**。

![MinerU 案例：词典双栏塌缩成单列表格与 flash 47 倍提速对比](docs/assets/case_mineru_dict_zh.png)

#### 案例 5：横版课件公式里英文关键词被拆散字母，切 `standard` 快 **1.8 倍**
在 3 页横版学术课件抽样上，MinerU `basic` 档耗时 **29.8s**，把优化问题标签吐成 `\mathsf { m i n i m i z e }` 与 `\mathsf { s u b j e c t ~ t o }`（触发 `formula_swallows_prose`），破坏检索并多耗 token。按 `slides` 预设切到 `standard` 档后，恢复为规范的 `\text {minimize}` 与 `\text {subject to}`，**0 `WARN`**，耗时降到 **16.5s**。

![MinerU 案例：横版课件公式英文关键词拆散与 standard 1.8 倍提速对比](docs/assets/case_mineru_slides_zh.png)

### 图片保底案例（Docling / MinerU 均适用）

#### 案例 6：无论哪个模型都难解对的复杂图式，只换坏块不伤好公式
面对为了便于理解而带辅助线的分块矩阵、多层 `\underbrace` 等“几乎不可能靠纯 LaTeX 准确还原”的块，与其整本书重跑或把所有公式粗暴截图，最小范围原图保底（`fallback_crop`，默认 `auto`）只把**确定损坏**的块精准换成高清原图截图，并留下原因注释；健康的大框公式继续保留为可编辑的 LaTeX。它作为与引擎无关的 Python 后处理模块 `pdf_parse_guard.fallback_crop` 提供，保持 Docling 与 MinerU 两套 CLI 入口完全对称。

![最小范围原图保底：带辅助线的分块矩阵替换对比](docs/assets/case_fallback_matrix_zh.png)

<details>
<summary><b>展开看机制速览：怎么判定、规则从哪来、如何一键迭代</b></summary>

1. **三档模式（默认 `auto` 不按尺寸误切）**：
   - **`auto`（默认）**：只看单个元素本身是否确凿损坏——**公式**（未解码标记、乱码/私用区字符、`\intertext`、失控重复循环、拆散单字母、MathML 编译失败）、**表格**（跨行/列溢出 `>50`、错列、单列长正文塌缩、乱码）、**代码块**（残留 `&lt;`/`&gt;`/`&amp;` 或替换符）；不会因尺寸大误切健康公式。
   - **`strict`**：在 `auto` 基础上额外叠加几何大框阈值；**`off`**：关闭。
2. **内容指纹精准定位**：用归一化文本与去标签签名匹配目标块，找不到就放弃替换——宁可不换，也绝不盲目替换页内第一个表格或公式。*（当前公式定位覆盖块级 `$$...$$`。）*
3. **写回格式保留可追溯原因**：替换成高清原图切片并附原因注释（方便人工复核与下游 LLM 识别“此处原图优先”）：

```markdown
![formula_p12_1](images/crop_formula_p12_1.png)<!-- fallback: MathML compilation failed -->
```

4. **规则从哪来**：当前基线全部沉淀自真实教材、工程手册与词典的解析翻车实践（而非凭空臆造），并按 [PATCH_LEDGER.md](PATCH_LEDGER.md) 去除书名/出版社硬编码、收敛为通用不变量——例如公式与表格规则源自辅助线分块矩阵、失控循环、HTML 表格跨行溢出、双栏词典塌缩与私用区字形泄漏等案例，经 52 份样本普查验证（27 处命中全为真损坏、健康大框 0 误伤）；代码块规则采用保守策略，仅拦截确凿的实体转义残留与替换符，避免误伤正常注释。
5. **根据你的实际情况一键迭代**：无需受限于默认基线——阈值和开关（如 `max_span`、`strict_*` 几何阈值）可直接改本地 TOML 配置；遇到新的损坏类型时，只需把脱敏样本交给 Claude Code / Antigravity / Pi 等 Agent Harness（配合 [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md) 与 [PATCH_LEDGER.md](PATCH_LEDGER.md)），即可一键完成根因层抽象、更新规则并补齐正反例测试。

</details>

---

## 两条核心工作流（v0.3 双视角规则库）

![pdf-parse-guard v0.3.0 完整循环与双视角细节图](docs/assets/workflows_v03_detail.zh-CN.svg)

如上方主图与细节图所示，工具围绕 **“预检规则库（PDF 原件视角，蓝）”** 与 **“后检规则库（Markdown 输出视角，紫）”** 组织，并坚持 **“能左移到预检的尽量左移”** 以减少后检返工。底层上，后检与原图裁图共用一套坏块判据（消除重复循环阈值分叉与代码块智能引号误报），并补齐源 PDF 协议级自相矛盾探测与遗留字形名泄漏对账（详见 [PATCH_LEDGER.md](PATCH_LEDGER.md)）。图中彩色流光标出日常全文解析里各规则库的更新源头（均严格保持单引擎 Docling **或** MinerU，不做跨引擎切换）：

1. **流程 1｜日常全文解析（开环，原生 PDF 优先，零 VLM 成本）**
   `材料归类 + 选引擎预设参数` → **预检**（可疑页改走 OCR，绝大多数正常页走原生；纯扫描件直接全书 OCR）→ **Docling / MinerU 解析** → **后检**（**坏页检查**触发同引擎单页重跑 OCR；**坏块检查**触发 `crop-blocks` / `fallback_crop` 原图兜底；**低置信线索**仅提示不返工）→ 输出最终 Markdown。
   - 可直接通过内置单引擎入口 `pdf-parse-guard run` 执行（`--dry-run` 可先看执行计划），无需跨引擎路由仓。
2. **流程 2｜VLM 驱动的规则生长与两级泛化（默认由 Agentic Harness + 第三方 VLM 参与）**
   **挑抽检页（`sample`）** → **Docling / MinerU 解析** → **VLM 左右对比审稿（默认关闭 HTML 对照网页，仅保留给传统 CLI 人工介入）** → 逐页记录未能被【二次泛化库】捕获的具体问题（拆 PDF / Markdown 两视角）→ **初步泛化（`generalize first`）** 并回验本页可捕获，写入 **【每份资料初步泛化缓存（2 份临时缓存，只去重与标冲突）】** → 循环 *n* 轮直至问题全被捕获 → **二次泛化（`generalize merge`）**（比对原库、去重、消解冲突、能左移预检的尽量左移）→ 并入本地 **【二次泛化库（正式双库）】** 并 **清空临时缓存**。
   - 每份资料完成后即可立刻用新规则跑全文；如想回馈社区，用 `export-contribution` 导出剥离书名、路径与版权内容的脱敏包，经 GitHub PR / Issue 提交审核后合入主仓，形成飞轮。

<details>
<summary><b>展开看新旧命令对照表（供感兴趣的读者与 Agent 详查）</b></summary>

#### 新直观命令 ↔ 兼容旧名 ↔ 职责速查（旧名全部保留可用）

| 动作（中文固定叫法） | 推荐新命令 | 兼容旧名 | 吃什么 → 吐什么 |
| --- | --- | --- | --- |
| 材料归类 + 选引擎预设参数 / 预检 | `precheck` / `classify` | `probe` | `PDF → 类别 + 预设 + 预检 OCR 可疑页` |
| 同引擎解析与坏页补跑 | `run --engine ...` | *(新增)* | `PDF → 预检分流 → 快跑 → 坏页子集 OCR 重跑` |
| 挑抽检页 | `sample` | `sample` | `PDF (+ 账本) → 高危/未测页 + 小 PDF` |
| 后检（坏页 / 坏块 / 低置信线索） | `postcheck` | `check` | `MD (+ PDF) → page_actions + 告警（HTML 默认关）` |
| 坏块裁图 | `crop-blocks` | *(新增 CLI)* | `MD + 坐标 JSON + PDF → 坏块换原图 PNG` |
| 对比多份后检报告（纯拼表，不调 VLM） | `compare-reports` | `compare` | `2+ 份 JSON → 横向 Markdown 对比表` |
| 本书抽检账本 / 引擎参数微调（辅线） | `loop` / `param-tune` | `iterate` / `iterate search` | `管理已测页、退出状态与参数尝试建议` |
| 初步泛化 / 二次泛化 | `generalize first` / `merge` | *(新增)* | `单页问题 → 每份资料缓存(2 份) → 并入正式双库并清缓存` |
| 重排高危抽样顺序 / 拆合材料类型 / 规则体检 | `maintain sampling-priorities / genres / rules` | `evolve priorities / taxonomy / govern` | `多书记录 → 维护抽样顺序 / 类型继承 / 规则健康` |
| 导出脱敏贡献包（社区飞轮） | `export-contribution` | *(新增)* | `本地双库/类型 → 去书名去路径去版权的 PR/Issue 包` |

</details>

---

## 为什么好维护、也好扩展

- **开箱即用，也能按本地资料库自由生长**：默认配置侧重**质量与稳定性**（非速度最优）。一条命令导出个人 TOML 配置就能覆盖阈值、开关规则，或用父子继承（`extends`）新增、分裂与合并材料类型，只写差异项，无需改源码也不用维护常驻网页 UI。
- **原生适配 AI Agent 与自动化流程**：所有命令都支持结构化 `--json` 输出和带 MathML 的单文件 HTML 对照报告，方便直接接进 Antigravity、Claude Code、Pi、Cursor 等 Agent 框架或 RAG 入库流水线。
- **规则治理可配阈值，也可随时立刻触发**：项目用 [PATCH_LEDGER.md](PATCH_LEDGER.md) 和规则元数据（根因层、材料作用域、生命周期）记录每条检查规则。默认当未泛化规则达到可配置的软提醒阈值（`[governance].generalize_threshold = 3`，设 `0` 可关闭自动提醒）时会建议先做根因归纳；任何时候也可直接执行 `maintain rules --now`（兼容旧名 `evolve govern --now`）立刻触发盘点。
- **核心零重型依赖**：体检、抽样、查错和对比报告只依赖 `pypdf`、`pypdfium2`、`latex2mathml` 与 `markdown-it-py`，几乎不增加额外耗时，也不用为了跑检查而额外装一套模型。

![可扩展架构：材料类型三维魔方与规则长条集装箱](docs/assets/cube_containers.zh-CN.svg)

---

## 内置预设参数库（Docling 与 MinerU 严格分开）

`pdf-parse-guard` **不做跨引擎自动切换**——用哪个引擎就显式指定 `--engine docling` 或 `--engine mineru`，因为两者的可调参数完全不同。

### Docling 预设矩阵（`语言 × 文本层 × 材料类型`）

公共默认值：`pipeline=standard`、`pdf_backend=docling_parse`、`table_mode=accurate`、`images_scale=2.0`、`heading_hierarchy=true`。

**1）按文本层健康度（决定是否开 OCR）**

| 文本层状态 | `do_ocr` | `ocr_mode` | `replace_broken_text_layer` | 说明 |
| --- | --- | --- | --- | --- |
| `native`（健康原生） | `false` | `default` | `false` | 健康原生页不开 OCR，避免无谓变慢与置信度滑坡 |
| `broken`（混合/损坏） | `true` | `full_page` | `true` | 构造级安全传参（规避 Docling `#4082`） |
| `scan`（纯图扫描） | `true` | `full_page` | `false` | 整页 OCR + 对应语言包 |

**2）按语言（仅在开启 OCR 时生效，使用 `rapidocr`）**

| 语言标识 | `ocr_lang` | 适用场景 |
| --- | --- | --- |
| `de` | `["iso:de"]` | 德语 / 德英混合（保住 `ä/ö/ü/ß`） |
| `zh` | `["ch"]` | 中文 / 中英混合 |
| `en` | `["en"]` | 纯英文 |
| `multi` | `["latin"]` | 多语对照 / 词典 |

**3）按材料类型（决定结构与富化开关）**

| 材料类型 | `do_table_structure` | `do_formula_enrichment` | `do_code_enrichment` |
| --- | --- | --- | --- |
| 理工 / 数学教材（`stem_textbook`） | `true` | `true` | `false` |
| 工程手册 / 参数表（`eng_handbook`） | `true` | `true` | `false` |
| 编程 / 算法书（`code_book`） | `true` | `true` | `true` |
| 横版课件 / PPT（`slides`） | `true` | `true` | `false` |
| 词典 / 词汇书（`dictionary`） | `false` | `false` | `false` |
| 通识 / 社科 / 经济（`general`） | `true` | `false` | `false` |

### MinerU 预设矩阵（`文本层 × 材料类型`）

公共默认值：`format=zip`、`remote=false`、`export_md=true`、`export_middle_json=true`。

**1）按文本层健康度**

| 文本层状态 | `ocr_mode` | 说明 |
| --- | --- | --- |
| `native`（健康原生） | `txt` | 保留原生数学符号且速度更快 |
| `broken`（混合/损坏） | `ocr` | 强制 OCR 绕开缺 `/ToUnicode` 专有字体 |
| `scan`（纯图扫描） | `ocr` | 扫描件配合下表的档位升级策略 |

**2）按材料类型**

| 材料类型 | 默认档位（原生） | 损坏层（`broken`） | 扫描件（`scan`） | `disable_image_analysis` | 选型经验 |
| --- | --- | --- | --- | --- | --- |
| 理工 / 数学教材（`stem_textbook`） | `standard` | `standard` | `advanced` | `false` | 目录更稳、公式与高档打平；极难页可单页升档 |
| 工程手册 / 参数表（`eng_handbook`） | `advanced` | `advanced` | `advanced` | `false` | 更能保住表格里的多层繁分数，减少丢分母 |
| 编程 / 算法书（`code_book`） | `basic` | `standard` | `basic` | `false` | 原生代码围栏完整且更快；损坏层升至 `standard` 减少公式/乱码瑕疵 |
| 横版课件 / PPT（`slides`） | `standard` | `standard` | `standard` | `false` | 规避稀疏版面下公式吞正文 |
| 词典 / 词汇书（`dictionary`） | `flash` | `standard` | `advanced` | 原生 `true` / 损坏・扫描 `false` | 原生快且零单列表格塌缩；损坏层升至 `standard`、扫描件升至 `advanced` 防塌缩与行内公式扁平化 |
| 通识 / 社科 / 经济（`general`） | `basic` | `basic` | `standard` | `false` | 平衡速度与稳定性 |

---

## 快速开始

### 方式 A：直接交给 Agent Harness（最省事）

在 Claude Code、Antigravity、Pi 或 Cursor 中打开项目目录，直接发送类似下面的提示词即可：

- **抽检某本书**：`用 pdf-parse-guard 对 path/to/book.pdf 做一次预检和抽样（引擎选 docling / mineru），告诉我哪些页最容易翻车，并打开 HTML 对照报告。`
- **迭代出适合自己资料库的预设**：`帮我先执行 pdf-parse-guard init 生成本地配置，然后拿这几本教材做对比测试，优先保证公式和表格准确率，给出调整建议。`
- **跑多轮自适应收敛与分裂/泛化检查**：`用 pdf-parse-guard 的 loop 和 maintain 流程，针对我本地这批文档（仅选定单一引擎）跑多轮不重复抽样与回归复检；结束后检查是否有需要按继承关系分裂的材料类型，并立刻做一次规则泛化盘点。`
- **遇到新静默错误并沉淀规则**：`阅读 CONTRIBUTING.zh-CN.md 和 PATCH_LEDGER.md，针对我遇到的这个新解析错误先做根因层分析，判断能否泛化为通用规则（不要写死书名/出版社），并补充正反例测试。`

### 方式 B：先用 3 条命令试试最核心的功能（无需提前装 Docling 或 MinerU）

```bash
pip install pdf-parse-guard   # 或从源码安装：pip install -e ".[dev]"（需坏块 PNG 渲染加 ".[crop]"）

# 1. 1–2 秒查出一本 PDF 是否有缺 /ToUnicode 等隐蔽字体风险，并给出对应引擎的预设
pdf-parse-guard precheck path/to/book.pdf --engine docling

# 2. 自动挑出全书最容易翻车的 6 页，并切出一个轻量小 PDF 供抽检
pdf-parse-guard sample path/to/book.pdf --max-pages 6 --export-pdf sample.pdf

# 3. 后检解析结果；传入抽检出的 4–6 页 sample.pdf 即可在浏览器打开左右对照 HTML 报告（不传 --pdf 则为单栏纯文本质检）
pdf-parse-guard postcheck path/to/parsed.md --pdf sample.pdf --engine mineru --lang zh --html report.html --open
```

#### 完整命令行步骤参考

> 下方统一使用 v0.3 直观主命令；旧别名（`probe` / `check` / `compare` / `iterate` / `evolve`）均保留兼容。

```bash
# 查看内置 37 条双视角检查规则（支持 --library precheck|postcheck 与 --action-class hard_page|hard_block|review_hint）
pdf-parse-guard rules

# 导出属于你自己的配置文件（之后想怎么调都在这里改）
pdf-parse-guard init -o my_profile.toml

# 带着个人配置做材料归类 + 预检（docling 或 mineru 二选一）
pdf-parse-guard precheck path/to/book.pdf --engine docling --config my_profile.toml
pdf-parse-guard precheck path/to/book.pdf --engine mineru --config my_profile.toml

# 同引擎开环运行（支持 --dry-run 先看计划；绝不跨引擎切换）
pdf-parse-guard run path/to/book.pdf --engine docling -o ./out --dry-run

# 挑出最容易翻车的 6 页（可选顺手切成小 PDF）
pdf-parse-guard sample path/to/book.pdf --max-pages 6 --export-pdf sample.pdf

# 后检结果（VLM 驱动循环默认不加 --html，直接消费 JSON 的 page_actions；加 --html --open 可人工对照）
pdf-parse-guard postcheck path/to/parsed.md --pdf sample.pdf --engine mineru --lang zh --html report.html --open -o run_a_summary.json

# 坏块裁图（仅替换确定损坏的块；不加 --dry-run 渲染 PNG 需可选依赖 pip install "pdf-parse-guard[crop]"）
pdf-parse-guard crop-blocks path/to/parsed.md --pdf sample.pdf --elements blocks.json -o patched.md

# 比较两种参数跑出来的优劣，一键输出对比表（纯拼表，不调 VLM）
pdf-parse-guard compare-reports run_a_summary.json run_b_summary.json -o compare.md

# --- 单书多轮抽检账本与辅助参数微调（Docling / MinerU 各自独立记账）---
# 1. 初始化单书迭代账本（可选 --mode light | balanced | thorough，默认 balanced；--tag 方便后续发现分裂信号）
pdf-parse-guard loop init path/to/book.pdf --engine mineru --mode balanced --state book_state.json

# 2. 有记忆抽样（自动排除已测页、随轮次错开窗口、预留随机探索名额）
pdf-parse-guard sample path/to/book.pdf --state book_state.json --export-pdf round.pdf -o round_sample.json

# 3. 外部引擎解析 + postcheck + 生成单页对照包供 VLM 逐页核验，再带防偷懒门禁记账并判断继续/收敛/熔断
pdf-parse-guard postcheck path/to/parsed.md --pdf round.pdf --page-no 12 --engine mineru -o round_summary.json
pdf-parse-guard prepare-review round.pdf --md path/to/parsed.md --sample round_sample.json -o ./review
pdf-parse-guard loop record --state book_state.json --sample round_sample.json --summary round_summary.json --vlm-review ./review/review_manifest.json --require-vlm-review --mode explore --bank mineru_bank.json

# 4. 辅助引擎参数微调建议（加 --optimize-speed 可在 0 WARN 后向下试探更快档位）
pdf-parse-guard param-tune --state book_state.json

# --- 两级双视角泛化、跨书维护与社区飞轮脱敏导出 ---
# 单页初步泛化写入每份资料缓存 -> 结束时二次泛化并入正式双库并清空缓存
pdf-parse-guard generalize first --cache book_cache.json --issues page_issues.json --secondary local_rules.json --engine docling
pdf-parse-guard generalize merge --cache book_cache.json --secondary local_rules.json --book-id book_1 --toml-out local_rules.toml

# 跨书维护（高危抽样顺序 / 类型拆合 / 规则体检）& 社区飞轮脱敏导出
pdf-parse-guard maintain sampling-priorities ./states/ --engine mineru --write-config my_profile.toml
pdf-parse-guard maintain rules --now
pdf-parse-guard export-contribution --secondary local_rules.json --profile my_profile.toml -o contrib.json --md-out pr_body.md

# 可选：运行工程回归测试（只验证规则逻辑没写坏，不等同于真实准确率评测）
pytest -v
```

#### 单书迭代档位（`loop init --mode`）

| 档位 | `batch_size` | `K`（连续干净轮数） | 最小覆盖（页数 / 比例） | `max_rounds` | `stagnation_rounds` | 适用场景 |
| --- | :---: | :---: | :---: | :---: | :---: | --- |
| `light` | `4` | `2` | `8` / `3%` | `5` | `2` | 轻量复核（仍要求连续 2 轮干净，避免单轮误判过关） |
| `balanced`（默认） | `4` | `2` | `12` / `5%` | `6` | `2` | 日常平衡（小批多轮，兼顾覆盖率与单轮稳定性） |
| `thorough` | `6` | `3` | `20` / `8%` | `10` | `3` | 严格验收（适合核心教材与复杂排版） |

> 若在个人 TOML 的 `[iteration]` 下直接写具体字段（如 `max_rounds = 4`），会覆盖当前档位的对应默认值。覆盖率门槛也会在两端自动适配：**超大文件**按 `batch_size × max_rounds` 预算封顶并明确标注原目标页数（避免数学上永远无法收敛）；**极小文件**（`total_pages <= batch_size`）首轮 100% 干净覆盖即可直接收敛，不会误触 `pool_exhausted`。

---

## 对应已公开的真实 Issue

| 项目 | 相关 Issue | 状态（2026-12） | `pdf-parse-guard` 提供的补充保护 |
| --- | --- | --- | --- |
| Docling | [#6420](https://github.com/docling-project/docling/issues/6420)（本仓作者提交：合法 ASCII 伪装类静默错码仍报 `parse_score = 1.0`，附最小复现） | Open | 预检补齐 ISO 协议级编码自相矛盾探测，后检对账编码型遗留字形名泄漏（`legacy_glyph_leak`），并将无法仅凭元数据区分的谎报字体诚实划为视觉/VLM 终审边界 |
| Docling | [#2963](https://github.com/docling-project/docling/issues/2963)（坏文本层自动回退 OCR） | Open | 提前探测缺 `/ToUnicode` / `/Type3` / PUA（Unicode 私用区：字体用来塞特殊符号的非标准码位，解析时常变成乱码或方框），补上原生开关漏检的盲区 |
| Docling | [#2737](https://github.com/docling-project/docling/issues/2737)（表格内仍泄漏 `GLYPH`） | Closed | 解析后 Unicode/PUA 复检 + 最小范围原图保底 |
| Docling | [#4082](https://github.com/docling-project/docling/issues/4082)（构造后赋值失效） | Closed | 输出的 Python 代码示例统一采用安全的构造级传参 |
| MinerU | [#5882](https://github.com/opendatalab/MinerU/issues/5882)（4.4.6 退化出 `rowspan=465` 表格） | Closed | 展开 HTML `<table>` 二维网格检查，拦截跨行跨列溢出（`>50`）与错列 |
| MinerU | [#4742](https://github.com/opendatalab/MinerU/issues/4742)（无 `ToUnicode` 字体乱码） | Closed | 整书开跑前标红坏字体层，避免白跑一轮 |
| MinerU | [#1233](https://github.com/opendatalab/MinerU/issues/1233)（德语变音符 OCR 短板） | Closed | 提供德语变音符断格检查（`umlaut_gap`）与针对性抽样提示 |
| MinerU | [#4464](https://github.com/opendatalab/MinerU/issues/4464)（代码块/公式误判为正文） | Closed | 档位建议 + 行内公式残留与代码围栏完整性检查 |

## 实测数据与验证说明

- **Docling `replace_broken_text_layer` A/B 实验脱敏报告**：[benchmarks/experiments/docling_replace_broken_ab.md](benchmarks/experiments/docling_replace_broken_ab.md)。实验同时说明为什么不能无脑对所有书开全页 OCR：在健康原生对照页上强制 `FULL_PAGE` 反而**慢了 48%**（215.01s vs 145.02s）。
- **验证方法与 52 份样本普查**：[benchmarks/README.md](benchmarks/README.md)（严格区分合成回归测试与真实样本统计：最小范围保底 `auto` 命中 27 处真损坏，健康大框 0 误伤）。
- **v0.2 本地资料库脱敏多轮验证**：对 290 份本地文档完成全库体检（288/290 成功，近 30% 为损坏文本层），并在严格分开的 MinerU / Docling 两条轨道上跑通多轮不重复抽样、升档后回归复检收敛、熔断停机及同层分类冲突检测；详见 [benchmarks/README.md](benchmarks/README.md)（与当时 v0.2 的 `pytest` 64 项合成回归测试严格区分）。
- **v0.3 源 PDF 协议级审计与离线重扫（脱敏）**：
  - 在 290 份本地 PDF（288 份成功）上验证：保留现有 14 字体族名单（命中 63 本），新增 ISO 自相矛盾预检命中 **6 本真数学/符号字体（独增 4 本，2 本翻转 `broken`，0 正常正文误报）**（排查思路受上游 [docling#6420](https://github.com/docling-project/docling/issues/6420) 中 `@starry-cpu` 的实测审计启发）；编码型遗留 `/Differences`（命中 16 本）仅作预检告警与抽样加权，结合后检 `legacy_glyph_leak` 交叉对账精确拦截字形泄漏、避免 `LCIRCLE10` 误翻。
  - 在 **704 份**历史真实 `.md` 产物离线重扫中：`page_action` 清晰分流为 `pass` 444 / `review_hint` 203 / `crop_block` 34 / `ocr_page` 23；统一 `runaway` 阈值（20 → 10）**0 新增误报**，智能引号 `code_damage` 3 处误报降为 `INFO / review_hint`。
  - 工程回归测试（合成样本，不等同于真实准确率评测）：**`pytest` 100 项全部通过**。
- **英 / 德 / 中三语开放许可演示源**：[benchmarks/public_demos/README.md](benchmarks/public_demos/README.md)。

## 已知局限与下游接收端防错补丁

下面这些问题本工具目前**只能帮忙发现或缓解，不能自动根治**：

0. **80/20 定位与“无绝对质量保证”边界**：本工具旨在用约两成抽检与泛化精力撬动八成以上的常见引擎参数预设与静默解析错误收益，**不能替代零容错人工核验**（如财务报表、法务合同等场景）。若需要 100% 逐页核查，反而失去转 Markdown 省 token 的意义。
1. **Docling 行内公式扁平化问题（未自动解决）**：部分数学符号（如 `∫` / `∑` / `∏` / `√`）可能以普通 Unicode 字符留在公式块之外，而未被包进 `$...$`。当前 `inline_math_flattened` 规则会标出 `WARN` 提醒抽查，但不会自动重写 LaTeX。
   - *对照说明*：旧字体页上“行内公式被抽离并移至段末”（`inline_math_displaced`）在切到 `OcrMode.FULL_PAGE` 后，实测已能恢复归位。
2. **全页 OCR 下的形近字符残余错误**：即便切到 `OcrMode.FULL_PAGE` 消除了缺 `/ToUnicode` 引起的系统性错码，OCR 仍可能偶发把形近符号看错（例如下标 `0` 误识为字母 `o`）。
3. **体裁与语言识别只是可覆写的启发式判断**：基于采样页文本与通用文件名线索猜测 `lang` / `genre`，遇到特殊命名或混排文档时，可以通过 `--lang` / `--genre` 或个人配置文件直接指定。
4. **暂不做跨引擎自动切换**：本版本只负责把 Docling 和 MinerU 各自管好；在两个引擎之间自动路由以取长补短，将放在后续第二个独立仓库中提供。

### 推荐配套：下游 LLM / 笔记工作流的「解析稿防御」补丁

除了在解析端加护栏，也建议在**分析结果接收端（例如精读/整理笔记的 Skill 系统提示词）**补上下面这条 4 级防御规则，防止 LLM 静默脑补错数据：

| 异常分级 | 典型信号 | 处置方式 |
| --- | --- | --- |
| **可自验硬错误** | 矩阵乘法对不上、负号/指数/积分上限明显错、特征向量代回不成立 | 优先回查原 PDF 页面；无法回查时自验修正并显式标注「解析稿疑误 / 推断」 |
| **无法自验的冲突** | 习题给定系数、实验/统计表数值存疑、向量缺分量、公式截断、PUA 乱码、`formula-not-decoded` | **严禁靠模型记忆脑补参数或数据**；就地标注「待核实（请回原页 P.xx 核对）」 |
| **无害版面噪音** | 宽字距标题（`E XAMP L E`）、轻微断词、良性尖括号转义 | 不影响理解时静默跳过或顺手规范化 |
| **自带裁图 / 告警** | 嵌入 `crop_formula_*.png` / `crop_table_*.png` 或摘要 `WARN` 标红页 | **裁图优先级高于草稿 LaTeX**；结合原图理解，不用错文本覆盖图内信息 |

## 参与贡献与协议

- **社区飞轮（欢迎提交你的本地迭代成果）**：使用者本地调优的新规则、材料类型与预设不会改写公开仓默认配置；确认脱敏后可运行 `pdf-parse-guard export-contribution` 生成不含书名、路径与版权内容的 PR/Issue 包，提交至 GitHub 经审核后融入主仓，让更多人受益。
- 想新增通用检查规则、分享适合自己硬件的参数预设，或反馈新的翻车案例，请看 [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md)（英文版 [CONTRIBUTING.md](CONTRIBUTING.md)）和 [PATCH_LEDGER.md](PATCH_LEDGER.md)。
- 开源协议：[MIT](LICENSE)。
