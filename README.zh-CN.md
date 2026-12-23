# pdf-parse-guard

[English](README.md) | [简体中文](README.zh-CN.md)

**你有没有花半小时转完一本教材，却发现 `≠` 悄悄变成了 `3`、行内公式被甩到了段末，或者工程手册表格里的多层繁分数悄悄丢了分母——而解析器还稳稳地给你打了个 `parse_score = 1.0 (EXCELLENT)`？**

> **[配图占位 #1 · 开篇痛点对比小图（等高三栏）]**
> - **目标**：让第一次打开页面的人 3 秒钟看懂什么是“静默错误”。
> - **内容**：抽取极小局部（仅 1–2 行，不含整页正文或书名），展示使用 `PearsonMATHPRO*` 等专有数学字体的页面，并排对比：**原 PDF 截图｜普通解析（出现 `HXXXXX` 或符号错码）｜开启体检并切到 OCR 后**。
> - **待你确认**：确认要截取的具体公式行和标注文字后再制图。

这种“看上去没报错、其实内容已经歪了”的**静默错误**最折磨人：轻则返工排查半天，重则直接污染知识库、误导下游大模型（LLM / RAG）。**尤其是那些一版再版、不断改进排版、靠各种装饰性元素提升阅读体验的经典教科书**，解析时翻车往往最严重。

**Docling** 和 **MinerU** 各有优势，也各有局限。为了在本地把电子书转成适合 LLM 读取、更省 token 的格式，并配合自己的阅读/学习 skill 少踩坑，我搭了一套轻量护栏 `pdf-parse-guard`。现在把它开源出来，希望能帮到遇到类似问题的人，也在更广泛的真实实践中继续完善它。它不替代你原本的解析引擎（也和 `pdfguardrail` 这类防提示词注入安全工具无关），运行时几乎不增加可感知的额外耗时。

核心特点：
- **针对常见类型备好两套各自独立的默认预设**（Docling 一套、MinerU 一套，均以**质量与稳定性**为优先）；*（未来还会另开第二个独立仓库，专门做跨引擎自动路由以取长补短，复用这里的绝大部分核心代码。）*
- **自动挑出可疑页抽查**，开跑整本书前先花几秒锁定最容易翻车的 4–6 页，自动生成左右对照网页；
- **方便按自己的书库持续迭代**，导出一份本地配置文件就能调参，配合任意 Agent 工具（Claude Code、Antigravity、Pi 等）几乎一句话就能完成迭代。

> **[配图占位 #2 · 极简全景示意图（SVG，少字大框）]**
> - **目标**：首屏一眼看懂全貌，不塞参数细节。
> - **内容**：主线用 5 个清爽大框写自然语言步骤（**确定材料类型选预设参数 → 按你的引擎解析 → 自动查错 → 坏块切片保底 → 输出 Markdown 及配套图片/压缩包**）；“坏块切片保底”旁可额外配一张迷你小图（示意坏块变切片、好公式不变）。主线下方用虚线框标出另外两条支路：**跑前抽查把关** 与 **按书库迭代调优**。
> - **待你确认**：框内文案和布局是否够直观，确认后再画 SVG。

---

## 真实案例：它到底能拦住哪些坑

下面所有局部对比图均来自真实电子书测试（只截 1–2 行关键区域，脱敏不展示书名）。前两组来自 **Docling**（占实测痛点的大头），第 3 组来自 **MinerU**，最后一组是通用的**元素级原图保底**（Docling 与 MinerU 均可使用）。

### Docling 案例

#### 案例 1：旧字体映射泄漏 + 行内公式甩尾，修完反而快了 **2.1 倍**
在某经典理工教材页面上，Docling 默认模式漏出了 `HS11005` 乱码、把行内 `λ` 抽离正文甩到段末、标题拆成 `E XAMP L E 1`，整页耗时 **121.61s** 且评级仍是 `EXCELLENT`。经开跑前字体体检提示切到全页 OCR 后，乱码清零、公式归位，耗时降到 **57.96s**。

> **[配图占位 #3 · Docling 案例 1 极小等高三栏对比图]**
> - **来源**：来自本地某经典理工教材对照报告中的真实页面。
> - **裁剪原则**：**只截问题公式及前后紧邻的少量文字**，三栏（**原 PDF｜普通解析｜体检后解析**）高度一致、并排展示，去掉所有多余留白。
> - **待你确认**：具体选用报告中的哪一行作为截图窗口。

#### 案例 2：专有数学字体缺 `/ToUnicode`，`≠` 悄悄变成 `3`
另一份计量教材使用了 8 个缺 `/ToUnicode` 映射表的专有数学字体。就算打开 Docling 原生的 `replace_broken_text_layer=True`，因为它吐出来的还是“看起来像合法数字的 ASCII”，引擎依然打了 **`parse_score = 1.0 / EXCELLENT`**。体检脚本 1–2 秒扫字体表就能提前标红。

> **[配图占位 #4 · Docling 案例 2 极小等高三栏对比图]**
> - **裁剪原则**：只截含 `≠ → 3`、`() → 12`、`> → 7` 的那一小行式子（原 PDF｜默认模式｜体检切全页 OCR 后），三栏等高、字号可清晰阅读。
> - **待你确认**：是否与占位 #1 合并，还是保留为两张独立小图（分别突出 `HXXXXX` 与 `≠→3`）。

### MinerU 案例

#### 案例 3：表格内多层繁分数丢分母与词典单列表格塌缩
在 MinerU 4.4.6 的本地实测中，最典型的两类静默问题是：
- **工程手册表格里的多层繁分数悄悄丢掉分母**（`standard` 档位漏分母，`advanced` 档位完整恢复）；
- **词典双栏词条被塌缩成单列 HTML 表格**（`standard` 档位发生，调整档位后消失）。

`pdf-parse-guard` 在解析后会把 HTML `<table>` 完整展开成二维网格查错（同时也兼容拦截公开社区 issue `#5882` 中报告过的 `rowspan=465` 类极端跨行溢出），并在 `probe --engine mineru` 中针对工程手册和词典给出更稳的默认档位。

> **[配图占位 #5 · MinerU 案例极小对比图]**
> - **内容**：待选一张本地实测小图（工程手册表内多层繁分数在 `standard` 丢分母 vs `advanced` 完整保留，或词典双栏塌缩成单列表格前后对比）。
> - **待你确认**：优先展示哪一个 MinerU 本地局部样本。

### 通用保底案例（Docling / MinerU 均适用）

#### 案例 4：无论哪个模型都难解对的复杂图式，只换坏块不伤好公式
面对为了便于理解而带辅助线的分块矩阵、多层 `\underbrace` 等“几乎不可能靠纯 LaTeX 准确还原”的块，与其整本书重跑或把所有公式粗暴截图，元素级保底裁图（`fallback_crop`，默认 `auto`）只把**确定损坏**的块精准换成高清原图切片，并留下原因注释；健康的大框公式继续保留为可编辑的 LaTeX。

> **[配图占位 #6 · 元素级原图保底对比图（便于理解而带辅助线的分块矩阵）]**
> - **来源**：选用某德语数学教材（原稿中便于理解而带辅助线的分块矩阵）局部 1 块。
> - **内容**：对比 **原 PDF 矩阵｜强行解析出的错位/残缺 LaTeX｜`fallback_crop` 精准替换为高清原图切片（旁附健康大框公式未被动过的对照角标）**。
> - **待你确认**：页码与裁剪边界确认后再生成。

---

## 三种运行模式

1. **正式处理模式（全自动，开环）**
   全程自动完成，无需手动调参：自动判定材料类型与文本层状态 → 匹配内置预设（或第 3 种模式里你自己调好的预设）→ 交给 Docling 或 MinerU 解析 → 自动查错并对确凿坏块做原图切片保底 → 输出结果（Markdown 及配套图片/压缩包）。额外耗时几乎感知不到。
2. **跑前抽检把关模式（自动抽样 + 自动弹开对照页）**
   开跑一本几百页的大部头之前，只需对 Agent 说一句 `“抽检某书”`（或执行一条 `sample` 命令），工具就会自动按材料类型与字体风险挑出最容易翻车的 4–6 页并切出小 PDF；跑完这几页后自动生成左右对照网页并**在默认浏览器中自动打开**，同时输出文字总结，方便最后确认一遍。
3. **个性化迭代模式（配合 Agent 一句话闭环）**
   配合任意 Agent Harness（如 **Claude Code、Antigravity、Pi** 等），几乎一键就能完成个性化调优：只需说一句 *“用我的这几本教材试跑并微调配置，优先保证公式和表格稳定”*，即可在默认预设基础上自动导出本地 TOML 配置、抽样测试、生成对比表并更新参数与规则。

> **[配图占位 #7 · 工作流细节示意图（SVG）]**
> - **目标**：把占位 #2 故意藏起来的工程细节在这里展开，讲清“为什么快、为什么准”。
> - **内容**：重点画出三个亮点块：
>   1. **1–2 秒前置体检**：扫字体表（`/ToUnicode` / `/Type3` / `PUA`）→ 自动判定语言 / 文本层 / 材料类型；
>   2. **双引擎独立参数库**：左边 **Docling 参数块**，右边 **MinerU 参数块**，明确标出“各自独立，本版本不做跨引擎切换”；
>   3. **高亮独立块 `fallback_crop`**：展示“单块健康检查 → 坏块才切片替原图 + 写原因注释，好公式原样保留”。
> - **待你确认**：确认三块比重与配色后再画 SVG。

---

## 为什么好维护、也好扩展

- **开箱即用，也能轻松按自己的硬件改**：默认配置侧重**质量与稳定性**（非速度最优）。一条命令导出个人 TOML 配置就能覆盖阈值、参数或开关规则，无需改源码，也不用额外维护常驻网页 UI。
- **原生适配 AI Agent 与自动化流程**：所有命令都支持结构化 `--json` 输出和带 MathML 的单文件 HTML 对照报告，方便直接接进 Antigravity、Claude Code、Pi、Cursor 等 Agent 框架或 RAG 入库流水线。
- **自动化沉淀经验，会“举一反三”**：项目用 [PATCH_LEDGER.md](PATCH_LEDGER.md) 记录每条检查规则的根因层（字体映射、编码、公式/正文边界、表格网格、解码死循环）。当发现新问题时，优先收敛成可复用的通用规则并配套正反例测试，持续把个案经验转化为长期可用的检查能力。
- **核心零重型依赖**：体检、抽样、查错和对比报告只依赖 `pypdf`、`pypdfium2`、`latex2mathml` 与 `markdown-it-py`，几乎不增加额外耗时，也不用为了跑检查而额外装一套模型。

> **[配图占位 #8 · 趣味可扩展架构示意图（立体多维表 + 可插拔砖块 SVG）]**
> - **目标**：用直观好玩的视觉隐喻，让想深入了解的人一眼看出“这东西不是死脚本，而是能增减砖块的积木结构”。
> - **推荐画法（放在本节下方）**：画成一个 **3 层立体方块/抽屉**：
>   - **底层维度**：`语言 × 文本层 × 材料类型` 组成的立体参数矩阵（标明 Docling / MinerU 各自一本账）；
>   - **中层砖块**：`规则注册表`（每一块代表一条检查规则，如字体健康、表格网格、公式吞正文）；
>   - **动态动作**：画出一块**正在移入的“自定义规则/新材料类型砖块”**和一块**正在移出的“误报规则/停用预设砖块”**，旁边标上 `PATCH_LEDGER` 自动沉淀箭头。
> - **备选方案**：只画三轴立体表 + 移入新材料类型砖块（聚焦电子资料类型库本身）。
> - **待你确认**：选推荐画法还是备选画法，确认后再绘制。

---

## 内置预设参数库（Docling 与 MinerU 严格分开）

`pdf-parse-guard` v0.1 **不做跨引擎自动切换**——用哪个引擎就显式指定 `--engine docling` 或 `--engine mineru`，因为两者的可调参数完全不同。（跨引擎自动路由以取长补短，计划在后续第二个独立仓库中提供。）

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

| 材料类型 | 默认档位（原生/损坏） | 扫描件档位（`scan`） | `disable_image_analysis` | 选型经验 |
| --- | --- | --- | --- | --- |
| 理工 / 数学教材（`stem_textbook`） | `standard` | `advanced` | `false` | 目录更稳、公式与高档打平；极难页可单页升档 |
| 工程手册 / 参数表（`eng_handbook`） | `advanced` | `advanced` | `false` | 更能保住表格里的多层繁分数，减少丢分母 |
| 编程 / 算法书（`code_book`） | `basic` | `basic` | `false` | 代码围栏与缩进完整且更快 |
| 横版课件 / PPT（`slides`） | `standard` | `standard` | `false` | 规避稀疏版面下公式吞正文 |
| 词典 / 词汇书（`dictionary`） | `flash` | `advanced` | 原生 `true` / 扫描 `false` | 原生快且零单列表格塌缩；扫描件升档防坍塌 |
| 通识 / 社科 / 经济（`general`） | `basic` | `standard` | `false` | 平衡速度与稳定性 |

---

## 快速开始

### 方式 A：直接交给 Agent Harness（最省事）

在 Claude Code、Antigravity、Pi 或 Cursor 中打开项目目录，直接发送类似下面的提示词即可：

- **抽检某本书**：`用 pdf-parse-guard 对 path/to/book.pdf 做一次体检和抽样（引擎选 docling / mineru），告诉我哪些页最容易翻车，并打开 HTML 对照报告。`
- **迭代出适合自己书库的预设**：`帮我先执行 pdf-parse-guard init 生成本地配置，然后拿这几本教材做对比测试，优先保证公式和表格准确率，给出调整建议。`

### 方式 B：命令行手动体验（无需提前装 Docling 或 MinerU）

```bash
pip install -e ".[dev]"

# 第 1 步：看看内置了哪些检查规则（共 31 条，随时可开关或改阈值）
pdf-parse-guard rules

# 第 2 步：导出属于你自己的配置文件（之后想怎么调都在这里改）
pdf-parse-guard init -o my_profile.toml

# 第 3 步：给 PDF 做 1–2 秒体检，并按你选的引擎打印对应预设参数
pdf-parse-guard probe path/to/book.pdf --engine docling --config my_profile.toml
pdf-parse-guard probe path/to/book.pdf --engine mineru --config my_profile.toml

# 第 4 步：跑整本书之前，自动挑出最容易翻车的 6 页（可选顺手切成小 PDF）
pdf-parse-guard sample path/to/book.pdf --max-pages 6 --export-pdf sample.pdf

# 第 5 步：用你自己的引擎跑完那几页后，检查结果并在默认浏览器自动打开 HTML 对照报告
pdf-parse-guard check path/to/parsed.md --engine mineru --lang zh --html report.html --open

# 第 6 步：如果调了两种参数想比较优劣，可以一键出对比表
pdf-parse-guard compare run_a_summary.json run_b_summary.json -o compare.md

# 可选：运行工程回归测试（只验证规则逻辑没写坏，不等同于真实准确率评测）
pytest -v
```

---

## 对应已公开的真实 Issue

| 项目 | 相关 Issue | `pdf-parse-guard` 提供的补充保护 |
| --- | --- | --- |
| Docling | [#2963](https://github.com/docling-project/docling/issues/2963)（坏文本层自动回退 OCR） | 提前探测缺 `/ToUnicode` / `/Type3` / PUA，补上原生开关漏检的盲区 |
| Docling | [#2737](https://github.com/docling-project/docling/issues/2737)（表格内仍泄漏 `GLYPH`） | 解析后 Unicode/PUA 复检 + 元素级原图切片保底 |
| Docling | [#4082](https://github.com/docling-project/docling/issues/4082)（构造后赋值失效） | 输出的 Python 代码示例统一采用安全的构造级传参 |
| MinerU | [#5882](https://github.com/opendatalab/MinerU/issues/5882)（4.4.6 退化出 `rowspan=465` 表格） | 展开 HTML `<table>` 二维网格检查，拦截跨行跨列溢出（`>50`）与错列 |
| MinerU | [#4742](https://github.com/opendatalab/MinerU/issues/4742)（无 `ToUnicode` 字体乱码） | 整书开跑前标红坏字体层，避免白跑一轮 |
| MinerU | [#1233](https://github.com/opendatalab/MinerU/issues/1233)（德语变音符 OCR 短板） | 提供德语变音符断格检查（`umlaut_gap`）与针对性抽样提示 |
| MinerU | [#4464](https://github.com/opendatalab/MinerU/issues/4464)（代码块/公式误判为正文） | 档位建议 + 行内公式残留与代码围栏完整性检查 |

## 实测数据与验证说明

- **Docling `replace_broken_text_layer` A/B 实验脱敏报告**：[benchmarks/experiments/docling_replace_broken_ab.md](benchmarks/experiments/docling_replace_broken_ab.md)。实验同时说明为什么不能无脑对所有书开全页 OCR：在健康原生对照页上强制 `FULL_PAGE` 反而**慢了 48%**（215.01s vs 145.02s）。
- **验证方法与 52 份样本普查**：[benchmarks/README.md](benchmarks/README.md)（严格区分合成回归测试与真实样本统计：元素级保底 `auto` 命中 27 处真损坏，健康大框 0 误伤）。
- **英 / 德 / 中三语开放许可演示源**：[benchmarks/public_demos/README.md](benchmarks/public_demos/README.md)。

## 已知局限与下游消费端防错补丁

下面这些问题本工具目前**只能帮忙发现或缓解，不能自动根治**：

1. **Docling 行内公式扁平化问题（未自动解决）**：部分数学符号（如 `∫` / `∑` / `∏` / `√`）可能以普通 Unicode 字符留在公式块之外，而未被包进 `$...$`。当前 `inline_math_flattened` 规则会标出 `WARN` 提醒抽查，但不会自动重写 LaTeX。
   - *对照说明*：旧字体页上“行内公式被剥离甩到段末”（`inline_math_displaced`）在切到 `OcrMode.FULL_PAGE` 后，实测已能恢复归位。
2. **全页 OCR 下的形近字符残余错误**：即便切到 `OcrMode.FULL_PAGE` 消除了缺 `/ToUnicode` 引起的系统性错码，OCR 仍可能偶发把形近符号看错（例如下标 `0` 误识为字母 `o`）。
3. **体裁与语言识别只是可覆写的启发式判断**：基于采样页文本与通用文件名线索猜测 `lang` / `genre`，遇到特殊命名或混排文档时，可以通过 `--lang` / `--genre` 或个人配置文件直接指定。
4. **暂不做跨引擎自动切换**：本版本只负责把 Docling 和 MinerU 各自管好；在两个引擎之间自动路由以取长补短，将放在后续第二个独立仓库中提供。

### 推荐配套：下游 LLM / 笔记工作流的「解析稿防御」补丁

除了在解析端加护栏，也建议在**分析结果消费端（例如精读/整理笔记的 Skill 系统提示词）**补上下面这条 4 级防御规则，防止 LLM 静默脑补错数据：

| 异常分级 | 典型信号 | 处置方式 |
| --- | --- | --- |
| **可自验硬错误** | 矩阵乘法对不上、负号/指数/积分上限明显错、特征向量代回不成立 | 优先回查原 PDF 页面；无法回查时自验修正并显式标注「解析稿疑误 / 推断」 |
| **无法自验的冲突** | 习题给定系数、实验/统计表数值存疑、向量缺分量、公式截断、PUA 乱码、`formula-not-decoded` | **严禁靠模型记忆脑补参数或数据**；就地标注「待核实（请回原页 P.xx 核对）」 |
| **无害版面噪音** | 宽字距标题（`E XAMP L E`）、轻微断词、良性尖括号转义 | 不影响理解时静默跳过或顺手规范化 |
| **自带裁图 / 告警** | 嵌入 `crop_formula_*.png` / `crop_table_*.png` 或摘要 `WARN` 标红页 | **裁图优先级高于草稿 LaTeX**；结合原图理解，不用错文本覆盖图内信息 |

## 参与贡献与协议

- 想新增通用检查规则、分享适合自己硬件的参数预设，或反馈新的翻车案例，请看 [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md)（英文版 [CONTRIBUTING.md](CONTRIBUTING.md)）和 [PATCH_LEDGER.md](PATCH_LEDGER.md)。
- 开源协议：[MIT](LICENSE)。
