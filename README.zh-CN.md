# pdf-parse-guard

[English](README.md) | [简体中文](README.zh-CN.md)

**你有没有花半小时转完一本教材，却发现 `≠` 悄悄变成了 `3`、公式被甩到了段末、或者表格炸出了 `rowspan=465`——而解析器还稳稳地给你打了个 `parse_score = 1.0 (EXCELLENT)`？**

这种“看上去没报错、其实内容已经歪了”的**静默错误**最坑人：轻则返工排查半天，重则直接污染你的知识库、误导下游大模型（LLM / RAG）。

`pdf-parse-guard` 就是为了少踩这些坑做出来的。它不替换你原有的 **Docling** 或 **MinerU**，而是在解析前后帮你做好**体检、选型、查错和坏块兜底**：零重型模型依赖、开箱即用（默认以**质量与稳定性**为优先），同时一条命令就能按你的硬件和偏好自由调整。

![pdf-parse-guard 工作流程图](docs/assets/architecture.zh-CN.svg)

---

## 10 秒看懂它解决了什么真实问题

### 1. 专有数学字体缺 `/ToUnicode` —— 符号悄悄变成数字
不少出版商 PDF 使用了缺 `/ToUnicode` 映射表的专有数学字体。就算打开 Docling 原生的 `replace_broken_text_layer=True`，因为它吐出来的还是“看起来合法的 ASCII 数字”，引擎依然会给出 **`parse_score = 1.0 / EXCELLENT`**。`pdf-parse-guard` 只需 1–2 秒扫描字体表，就能在开跑前标红提醒切到 OCR 模式绕开。

![案例 1：专有数学字体缺 /ToUnicode 导致符号静默错码](docs/assets/case_silent_math_zh.png)

### 2. 行内公式剥离甩尾 + 乱码泄漏 —— 修完反而快了 **2.1 倍**
在另一份真实理工教材上，Docling 默认模式把所有 `λ` 抽离正文甩到段末，还漏出 `HS11005` 乱码、把标题拆成 `E XAMP L E 1`，耗时 **121.61s** 且评级仍是 `EXCELLENT`。经预探分流到 OCR 后，乱码清零、公式归位，耗时降到 **57.96s**。

![案例 2：行内公式甩尾与乱码泄漏修复前后对比](docs/assets/case_glyph_leak_zh.png)

### 3. 只换坏块，不伤好公式（元素级原图保底）
与其整本书重跑、或者把所有公式粗暴截图，`fallback_crop`（默认 `auto`）会单独检查每一个公式、表格和代码块：只有**确定损坏**的块才精准替换成高清原图切片并留下原因注释；健康的大框矩阵和公式依然保留为可编辑的 LaTeX。

![案例 3：元素级原图保底对比](docs/assets/case_fallback_crop_zh.png)

---

## 它还有哪些实用的设计

- **开箱即用，也能“一键”按个人需求改**：默认预设偏重**质量与稳定性**（基于消费级硬件调优，不盲目拼速度）。执行 `pdf-parse-guard init` 即可导出自己的 TOML 配置文件，随时开关某条规则、改阈值、调整档位偏好，无需改源码、也不用维护沉重的网页 UI。
- **零重依赖，拆开用哪一个引擎都行**：`probe`、`check`、`compare` 只依赖 `pypdf`、`pypdfium2`、`latex2mathml` 与 `markdown-it-py`。只用 Docling、只用 MinerU，甚至别的输出 Markdown 的工具都能直接接上。
- **对 AI Agent 与自动化流程友好**：所有命令都支持结构化 `--json` 输出和自带 MathML 的单文件 HTML 报告（浏览器双击即看），方便直接接入 Claude Code、Antigravity、Cursor 等 Agent 框架或 RAG 入库流水线。
- **能沉淀、会“举一反三”**：不是见一个错打一个补丁——项目用 [PATCH_LEDGER.md](PATCH_LEDGER.md) 记录每条规则的根因层（字体映射 / 编码 / 公式正文边界 / 表格网格 / 解码死循环），把个例问题持续抽象成可复用的通用检查规则，架构保持干净好维护。
- **边界清楚**：它**不是**新的 PDF 解析器，也和 `pdfguardrail` 这类防提示词注入安全过滤工具无关。

## 已预设的常见电子书类型与参数策略

`probe` 会根据语言、文本层健康度与版式特征给出整书推荐路线（任一字段都可用命令行参数或个人 TOML 配置随时覆盖）：

| 材料类型 | 默认推荐策略 | 选型原因 |
| --- | --- | --- |
| **理工 / 数学教材** | `mineru(standard)`（扫描件升 `advanced`） | 目录结构更稳，公式识别准确率高 |
| **工程手册 / 技术资料** | `mineru(advanced)` | 更能保住表格里的多层繁分数，减少静默丢分母 |
| **编程 / 算法书** | `mineru(basic)`（可选 Docling） | 代码围栏与缩进完整且更快；追求更准语言标记可选 Docling |
| **横版课件 / PPT** | `mineru(standard)`（扫描件升 `advanced`） | 避开版面稀疏导致的公式吞正文问题 |
| **词典 / 词汇书** | 健康原生用 `mineru(flash)`（扫描件升 `advanced`） | 规避密集分栏词条塌缩成单列表格，速度也快得多 |
| **德语 / 多语 OCR** | `docling` | 避开以中英为主的 OCR 模型丢变音符（`ä/ö/ü/ß`）的短板 |
| **通识 / 普通正文** | `docling` | 保留页眉页脚边注且自带原生置信度分数 |

## 对应已公开的真实 Issue

| 项目 | 相关 Issue | `pdf-parse-guard` 的补充保护 |
| --- | --- | --- |
| Docling | [#2963](https://github.com/docling-project/docling/issues/2963)（坏文本层自动回退 OCR） | 提前探测缺 `/ToUnicode` / `/Type3` / PUA，补上 `replace_broken_text_layer=True` 漏掉的盲区 |
| Docling | [#2737](https://github.com/docling-project/docling/issues/2737)（表格内仍泄漏 `GLYPH`） | 解析后 Unicode/PUA 复检 + 元素级原图切片保底 |
| Docling | [#4082](https://github.com/docling-project/docling/issues/4082)（构造后赋值失效） | CLI 提示统一采用安全的构造级参数 |
| MinerU | [#5882](https://github.com/opendatalab/MinerU/issues/5882)（4.4.6 退化出 `rowspan=465` 表格） | 展开 HTML `<table>` 网格检查，拦截跨行跨列溢出（`>50`）与错列 |
| MinerU | [#4742](https://github.com/opendatalab/MinerU/issues/4742)（无 `ToUnicode` 字体乱码） | 整书开跑前标红坏字体层，避免白跑一轮 |
| MinerU | [#1233](https://github.com/opendatalab/MinerU/issues/1233)（德语变音符 OCR 短板） | 语言感知路由建议 + `umlaut_gap` 断格检查 |
| MinerU | [#4464](https://github.com/opendatalab/MinerU/issues/4464)（代码块/公式误判为正文） | 档位建议 + `inline_math_flattened` 与 `code_fence` 检查 |

## 快速开始（60 秒跑通）

```bash
pip install -e ".[dev]"

# 1. 查看内置 31 条检查规则（均可按需开关或改阈值）
pdf-parse-guard rules

# 2. 一键生成可编辑的个人配置文件
pdf-parse-guard init -o my_profile.toml

# 3. 给 PDF 做字体健康体检，拿到推荐的 Docling / MinerU 执行命令
pdf-parse-guard probe path/to/book.pdf --config my_profile.toml

# 4. 检查解析后的 Markdown 并生成可在浏览器双击查看的 HTML 报告
pdf-parse-guard check path/to/parsed.md --engine mineru --lang zh --html report.html --open

# 5. 横向对比两次解析结果
pdf-parse-guard compare run_a_summary.json run_b_summary.json -o compare.md

# 运行工程回归测试（仅验证规则逻辑不退化，不等同于真实准确率评测）
pytest -v
```

## 评测数据与坦诚的边界

- **Docling A/B 实验完整脱敏报告**：[benchmarks/experiments/docling_replace_broken_ab.md](benchmarks/experiments/docling_replace_broken_ab.md)。实验同时验证了“健康页不要硬开全页 OCR”——在健康原生对照页上强制 `FULL_PAGE` 反而**慢了 48%**（215.01s vs 145.02s）。
- **验证方法与 52 份样本普查**：[benchmarks/README.md](benchmarks/README.md)（严格区分合成 `pytest` 回归测试与真实样本统计：`fallback_crop` `auto` 命中 27 处真损坏、健康大框 0 误伤）。
- **英 / 德 / 中三语开放许可演示源**：[benchmarks/public_demos/README.md](benchmarks/public_demos/README.md)。
- **已知局限**：即便切到全页 OCR，个别形近字符（如案例 1 中的下标 `0` 与字母 `o`）仍可能被看错，关键公式和参数表仍建议快速视觉抽查。

## 参与贡献与协议

- 想新增规则、分享适合自己硬件的参数预设，或反馈新的翻车案例，请看 [CONTRIBUTING.md](CONTRIBUTING.md) 和 [PATCH_LEDGER.md](PATCH_LEDGER.md)。
- 开源协议：[MIT](LICENSE)。
- 本工具从真实电子书解析工作流中抽象与泛化而来。
