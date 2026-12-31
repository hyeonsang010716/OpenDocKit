<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/banner-dark.png">
    <img src="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/banner-light.png" alt="OpenDocKit" width="880">
  </picture>
</h1>

<p align="center">
  <b>把任何文档转换成干净、可直接交给 LLM 的 Markdown。</b><br>
  PDF · DOCX · PPTX · XLSX · HWP/HWPX · ODF · RTF · EPUB · HTML · 电子邮件 · 图片<br>
  一个 Python 函数。无需 GPU，无需下载模型，MIT 许可证。<br>
  图片和扫描件可交给 OpenAI、Claude 或 Gemini · LangChain · LlamaIndex · LightRAG · Langflow · MCP · Dify · Open WebUI
</p>

<p align="center">
  <a href="https://pypi.org/project/opendockit/"><img alt="PyPI" src="https://img.shields.io/pypi/v/opendockit"></a>
  <a href="https://pypi.org/project/opendockit/"><img alt="Python" src="https://img.shields.io/pypi/pyversions/opendockit"></a>
  <a href="https://github.com/hyeonsang010716/OpenDocKit/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/hyeonsang010716/OpenDocKit/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/hyeonsang010716/OpenDocKit/blob/main/LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue"></a>
  <a href="https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/opendockit.yaml"><img alt="Hermes Agent plugin catalog" src="https://img.shields.io/badge/Hermes%20Agent-plugin%20catalog-6e56cf"></a>
  <a href="https://clawhub.ai/hyeonsang010716/opendockit"><img alt="ClawHub" src="https://img.shields.io/badge/ClawHub-skill-e8590c"></a>
  <a href="https://marketplace.dify.ai/plugin/hyeonsang010716/opendockit"><img alt="Dify Marketplace" src="https://img.shields.io/badge/Dify-Marketplace-155eef"></a>
</p>

<p align="center">
  <a href="https://github.com/hyeonsang010716/OpenDocKit/blob/main/README.md">English</a> ·
  <a href="https://github.com/hyeonsang010716/OpenDocKit/blob/main/README.ko.md">한국어</a> ·
  <b>简体中文</b> ·
  <a href="https://github.com/hyeonsang010716/OpenDocKit/blob/main/README.ja.md">日本語</a>
</p>

---

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/demo-dark.gif">
    <img src="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/demo-light.gif" alt="韩文 HWP 报告、Excel 工作表和 PDF 页面被转换成 Markdown：合并单元格在每一行重复，数字按工作表中显示的样子输出，没有边框的表格仍被识别为表格" width="880">
  </picture>
</p>

<p align="center">
  <b><a href="https://huggingface.co/spaces/hyeonsang010716/OpenDocKit">在浏览器中直接试用 →</a></b><br>
  无需安装，文件始终留在你的电脑上。
</p>

```python
from opendockit import convert_file

result = convert_file("quarterly-report.hwp")

result.text        # Markdown：标题、表格、列表、脚注、LaTeX 公式
result.sections    # 按页 / 幻灯片 / 工作表划分 —— 用于分块和标注出处（“第 3 页”）
result.warnings    # 被跳过或近似处理的内容，用平实的句子说明
```

## 为什么选择 OpenDocKit

大多数转换工具只照顾理想情况。OpenDocKit 面向的是人们实际上传的文件。

- **结构原样保留。** 合并单元格、多栏 PDF、无边框表格、嵌套列表、脚注和演讲者备注都会保留；
  原生图表转成数据表，SmartArt 转成嵌套列表，Word / PowerPoint / Hancom（韩文办公软件）的公式（包括公式编辑器 3.0
  和 MathType 对象）转成 LaTeX，
  链接和粗体 / 斜体转成 Markdown。
- **韩文文档是重点支持对象。** 从零实现的 HWP 5.x 解析器、HWPX、CP949 编码检测、NFC 规范化，
  以及韩国办公环境中常见的表单式表格。大多数通用转换工具根本读不了这些文件。
- **按内容而不是扩展名识别格式。** 保存成 `.xls` 的 HTML 表格、带标题行的 CSV、命名为 `.doc` 的 MHTML 页面，
  都会按其真实格式读取，并给出一条警告告诉你。
- **可以安全处理不可信的上传文件。** 压缩炸弹、失控的合并单元格数量、递归的 PDF 对象以及数 GB 的图片都有上限。
  `IsolatedConverter` 让每个文件都在一次性的工作进程中转换，并带有内存和时间限制。
- **图片由你选的模型来读。** 图片、图表和扫描页面会被提取并筛选。接入 OpenAI、Claude 或 Gemini 后，
  模型会在每张图原来的位置写出描述，或只转写图中的文字。
- **严格的字符预算。** `max_chars` 是让转换*停下来*，而不是转换完再截断，
  所以一个注定会被拒绝的文件既不会耗费解析时间，也不会产生视觉模型调用费用。
- **融入 Python 生态。** 一次 `pip install`，一个函数。提供 LangChain、LlamaIndex 和 LightRAG 的加载器、
  Langflow 组件、面向智能体的 MCP 服务器、Open WebUI 的文档加载器，Dify、Hermes Agent 和 Claude Code 的插件，以及 OpenClaw 的技能。
- **默认只依赖宽松许可证。** 采用 MIT 许可证；`pip install opendockit` 带来的所有依赖都是 MIT / BSD / Apache
  一类的许可证（没有 PyMuPDF，没有 pyhwp），不含机器学习模型，也不需要 GPU。唯一的 copyleft 代码在可选的
  `heic` 附加组件中。

支撑这些说法的数字，以及 OpenDocKit 不如别人的地方，都在[与其他工具的比较](#与其他工具的比较)里。

## 安装

```bash
pip install opendockit                # 仅转换 —— 完全不访问网络
pip install "opendockit[openai]"      # + 用视觉模型描述图片（OpenAI）
pip install "opendockit[anthropic]"   # + 用 Anthropic 的 Claude 做同样的事
pip install "opendockit[gemini]"      # + 用 Google 的 Gemini 做同样的事
pip install "opendockit[heic]"        # + HEIC/HEIF 图片（会安装 GPL/LGPL 许可证的编解码库）
pip install "opendockit[langchain]"   # + LangChain 加载器
pip install "opendockit[llamaindex]"  # + LlamaIndex 读取器
pip install "opendockit[lightrag]"    # + LightRAG 解析引擎
pip install "opendockit[mcp]"         # + 供智能体使用的 MCP 服务器
pip install "opendockit[open-webui]"  # + Open WebUI 文档加载器
```

需要 Python 3.11.5 或更高版本，运行在 Linux、macOS 或 Windows 上。在 Windows 上，超过 256 K 个字符或嵌套极深的格式错误 HTML 页面
或邮件正文会由较旧的解析器读取，可能丢失内容，并附带警告
（[原因](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md#platforms)）。

在使用 Arm64 Python 的 Windows on Arm、使用 32 位 Python 的 Windows 以及 Intel Mac 上，请用
`pip install --prefer-binary opendockit` 安装。PDF 读取器所需的 cryptography 最新版本没有适用于这些环境的 wheel，pip
会尝试从源码构建，这需要 Rust 和 C 编译工具链
（[详情](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md#platforms)）。

可选：如需连同页眉页脚和图表读取旧版 `.doc` 和 `.ppt` 文件，请安装 [LibreOffice](https://www.libreoffice.org/)
（`brew install --cask libreoffice`、`apt install libreoffice`、`winget install TheDocumentFoundation.LibreOffice`）。
其他所有格式，以及 `.doc` 和 `.ppt` 的文本、表格、标题、列表、注释、强调和图片，都由 OpenDocKit 自己读取。

## 快速开始

### 转换

```python
from opendockit import convert, convert_file

result = convert_file("report.pdf")              # 从路径读取
result = convert(data, "report.pdf")             # 从字节读取（文件名只是提示）

print(result.text)
print(result.char_count, result.exceeded)        # 输出的大小，以及是否因达到上限而停止
```

`convert` 是同步的、离线的，并且结果是确定的（唯一的例外：安装了 LibreOffice 时，`.doc` 和 `.ppt` 会启动本地的 LibreOffice 进程）。
图片收集在 `result.images` 中，正文里每张图片原来的位置保留一个 `[Image]` 占位符。

### 分块，便于检索

```python
for chunk in result.chunks(1000):                # 每块最多 1,000 个字符
    print(chunk.path, chunk.text)                # 所属的各级标题；表格分块带有表头

for item in result.outline():                    # 标题和表格，以及各自在 result.text 中的位置
    print(item.kind, item.level, item.title)
```

分块不会跨页、跨幻灯片或跨工作表，并注明自己来自哪一页、哪张幻灯片或哪个工作表。详见 [docs/options.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/options.md#chunks-for-search)。

### 用视觉模型描述图片

```python
from opendockit import AnthropicImageDescriber, GeminiImageDescriber, OpenAIImageDescriber, aconvert

result = await aconvert(data, "report.pdf", describer=OpenAIImageDescriber())      # 读取 OPENAI_API_KEY
result = await aconvert(data, "report.pdf", describer=AnthropicImageDescriber())   # 读取 ANTHROPIC_API_KEY
result = await aconvert(data, "report.pdf", describer=GeminiImageDescriber())      # 读取 GEMINI_API_KEY
```

图表变成数据表，示意图变成列表，扫描页面被转写成文字，装饰性图片则被丢弃。
三者分别用 GPT、Claude 和 Gemini 做同样的事；只需安装你所用那一家的附加组件，`image_describer("gemini")`
按名称选择其中之一。加上 `transcribe=True`，三者都只读取图片中的文字，不加摘要。
`OpenAIImageDescriber(model)` 接受任意 LangChain 聊天模型；任何带有 `async describe(image) -> str`
方法的对象都可以作为描述器。详见 [docs/images.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/images.md)。

### 用视觉模型修正 PDF 中的表格和标题

没有边框线的表格，以及看起来像正文的标题，是规则最难读对的部分。在你要求时，视觉模型会查看每一页，并把它们修正过来：

```python
from opendockit import OpenAIRefiner, aconvert

result = await aconvert(data, "report.pdf", refiner=OpenAIRefiner())   # 或 AnthropicRefiner、GeminiRefiner
```

模型只负责排列页面上已有的文字，并指出哪些行是标题：只要丢失、增加或改动了任何一个词或数字，该修正就会被丢弃。每个有文字的页面调用一次模型，
整个文档再调用一次，页面内容会发给所选的服务商。在 244 个未用于开发的网络 PDF 和韩国机构 PDF 中，标题识别得分（F1）分别从 0.68 升到 0.88，
从 0.71 升到 0.85；网络 PDF 的表格得分（TEDS）从 0.72 升到 0.85。
详见 [docs/refine.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/refine.md)。

### 在服务器上使用

```python
from opendockit import ConversionError, IsolatedConverter

async with IsolatedConverter(workers=2) as converter:      # 默认每个文件 2 GB、2 分钟
    try:
        result = await converter.convert(data, filename)
    except ConversionError as exc:
        print(exc.code, exc)                               # 稳定的错误码 + 可以直接展示给用户的消息
```

一个坏文件最多让一个工作进程退出，服务器照常运行，下一个上传也不受影响。工作进程不会运行脚本的主模块；
不过把这段代码放在 `if __name__ == "__main__":` 之下仍是稳妥的做法。
详见 [docs/server.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/server.md)。

### 命令行

```bash
opendockit report.pdf                 # Markdown 输出到标准输出，警告输出到标准错误
opendockit report.pdf --json          # 分节、元数据、警告、图片
opendockit report.pdf --count         # 只输出字符数
opendockit report.pdf -o report.md    # 直接写入文件（UTF-8；在 Windows PowerShell 中请用这种方式）
opendockit documents/ -o results/     # 转换文件夹中的所有文档，各存为一个文件；失败的文件在最后列出
opendockit report.pdf --max-chars none --no-images   # 转换选项（opendockit --help、docs/options.md）
opendockit scan.pdf --describe        # 用视觉模型描述图片（使用 OPENAI_API_KEY）
opendockit scan.pdf --describe --provider gemini   # 或 anthropic：Gemini（GEMINI_API_KEY）、Claude（ANTHROPIC_API_KEY）
opendockit scan.pdf --transcribe      # 只读取图片中的文字，不作描述（同样可加 --provider）
opendockit report.pdf --refine-tables --refine-headings   # 用视觉模型修正 PDF 中的表格和标题
```

### LangChain、LlamaIndex 和 MCP

```python
from opendockit.integrations.langchain import OpenDocKitLoader
from opendockit.integrations.llama_index import OpenDocKitReader

docs = OpenDocKitLoader("report.pdf", mode="sections").load()       # 每页 / 每张幻灯片 / 每个工作表一个 Document
docs = OpenDocKitReader(mode="sections").load_data("report.pdf")
docs = OpenDocKitLoader("report.pdf", mode="chunks").load()         # 为检索切分：每块带有标题，表格带有表头
```

```bash
opendockit-mcp --root ~/Documents     # MCP 服务器：让 Claude、Cursor 等智能体把你的文档读成 Markdown
```

如果想让客户端自行启动服务器、无需事先安装，请在客户端的 MCP 设置中加入：

```json
{
  "mcpServers": {
    "opendockit": {
      "command": "uvx",
      "args": ["--no-build-package", "cryptography", "opendockit-mcp", "--root", "/path/to/documents"]
    }
  }
}
```

使用 `mode="sections"` 时，每一页、每张幻灯片或每个工作表各成为一个 Document，其编号保存在元数据中，可用于标注出处。使用 `mode="chunks"` 时，得到可直接用于嵌入的文本块：默认最多 1,000 个字符，每块都带有其上级标题（[切分方式](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/options.md#chunks-for-search)；不使用框架时可调用 `result.chunks()`）。
详见 [docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md)。

[![hyeonsang010716/OpenDocKit MCP server](https://glama.ai/mcp/servers/hyeonsang010716/OpenDocKit/badges/score.svg)](https://glama.ai/mcp/servers/hyeonsang010716/OpenDocKit)

### LightRAG

两者都安装后，[LightRAG](https://github.com/HKUDS/LightRAG) 会自行发现解析引擎 `opendockit`，无需编写代码。用路由规则指定交给它的文档：

```bash
pip install "opendockit[lightrag]"
export LIGHTRAG_PARSER="hwp:opendockit,hwpx:opendockit,doc:opendockit,ppt:opendockit,xls:opendockit"
```

有了这条规则，LightRAG 就能接收其本地引擎无法读取的韩文 HWP 文档和旧版 Office 格式。加上 `pdf:opendockit` 或
`docx:opendockit`，这些文档也会转换为保留表格和标题的 Markdown。
详见 [docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md#lightrag)。

### Langflow

与 [Langflow](https://github.com/langflow-ai/langflow) 1.13 或更高版本装在同一环境中，OpenDocKit 会在其组件面板中添加
**OpenDocKit** 组件，无需 extra，也无需编写代码：

```bash
pip install opendockit
```

它能读取 Langflow 的 File 组件不接受的 HWP、HWPX、DOC、PPT、ODT、RTF、EPUB 和邮件，读取 PPTX 和 XLSX 也不需要
Docling；每个文件都在独立的工作进程中转换。详见
[docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md#langflow)。

### Hermes Agent

OpenDocKit 已收录于 [Hermes Agent 插件目录](https://github.com/NousResearch/hermes-agent/tree/main/plugin-catalog)。目录中的每个插件都经过 Hermes 维护者审核，并固定到一个提交：

```bash
hermes plugins install opendockit
hermes plugins enable opendockit
```

之后在新会话中向 Hermes 询问本机上的文件即可。长文档按页、幻灯片或工作表分段读取，文档不会发送到任何地方，也不需要 API
密钥。插件在本机运行什么、如何限制它可读取的文件夹，见 [plugins/hermes-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/hermes-plugin/README.md)。

### Claude Code

本仓库就是该插件的插件市场，一行命令即可安装：

```text
/plugin install opendockit --marketplace hyeonsang010716/OpenDocKit
```

然后向 Claude 询问你电脑上的文档。它能读取 Read 工具打不开的 Word、PowerPoint、Excel 和 HWP/HWPX 文件，并按页读取较长的 PDF。插件运行的内容以及如何限制可读取的文件夹见
[plugins/claude-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/claude-plugin/README.md)。

### OpenClaw

OpenDocKit 是 OpenClaw 技能仓库 [ClawHub](https://clawhub.ai/hyeonsang010716/opendockit) 上的一个技能，每个版本在上架前都会经过扫描：

```bash
openclaw skills install @hyeonsang010716/opendockit
```

该技能需要 `opendockit` 命令：`openclaw skills info opendockit` 会显示其安装方式 `uv tool install
opendockit==0.4.5`。然后在新会话中向智能体询问你电脑上的文件即可：它运行该命令，分段读取长文档，无需 API 密钥。技能运行的内容见
[plugins/openclaw-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/openclaw-plugin/README.md)。

### Dify

OpenDocKit 已上架 [Dify Marketplace](https://marketplace.dify.ai/plugin/hyeonsang010716/opendockit)，经过 Dify 维护者审核。在你的 Dify 中打开 **Plugins**，在 Marketplace 中找到
OpenDocKit 并安装。然后在 Workflow 或 Chatflow 中：

1. 在 **Start** 节点添加一个 **File** 变量。HWP 和 HWPX 需选择 **Other file types**，并添加 `.hwp` 和 `.hwpx`。
2. 添加工具 **OpenDocKit → Convert to Markdown**，把文件传给它。
3. 在 LLM 节点中使用 `text`，或使用每页、每张幻灯片或每个工作表一项的 `documents`。

Dify 本身无法读取 HWP 或 HWPX。文件在你自己的 Dify 中、在有内存和时间限制的工作进程里转换，不需要 API 密钥，也不会发送到任何其他地方。输出和限制见
[plugins/dify-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/dify-plugin/README.md)。

### Open WebUI

`opendockit-open-webui` 是用于 Open WebUI **External** 内容提取引擎的文档加载器。Open WebUI 把每个上传的文件发给它，
并按每页、每张幻灯片或每个工作表索引一个文档；来自 PDF 的引用会标出并打开正确的页面。Open WebUI 本身无法读取 HWP 或 HWPX。

```bash
pip install "opendockit[open-webui]"
export OPENDOCKIT_OPEN_WEBUI_API_KEY=$(openssl rand -hex 32)
opendockit-open-webui --host 0.0.0.0     # 然后在 Open WebUI 中：Documents → External，填入此 URL 和相同的密钥
```

在 **Admin Settings → Documents** 中把 **Content Extraction Engine** 设为 **External**，填入加载器的 URL 和相同的 API
密钥。每个文件都在有内存和时间限制的工作进程中离线转换。Docker Compose、限制和错误见
[docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md#open-webui-document-loader)。

## 支持的格式

| 格式 | 分节单位 | 要点 |
| --- | --- | --- |
| PDF | 页 | 跨栏和日文竖排的阅读顺序、有线表格和无边框表格、表单字段的值、根据字号和字重推断标题、LaTeX 公式、去除重复的页眉 / 页脚、能在页面上确认对应关系时链接脚注、扫描页面交给视觉模型 |
| DOCX | 文档 | 标题样式、列表编号、合并单元格、图表 → 表格、SmartArt、脚注 / 尾注、公式 → LaTeX、批注 |
| PPTX | 幻灯片 | 按屏幕上的顺序、项目符号层级、表格、图表 → 表格、SmartArt、公式、演讲者备注 |
| XLSX · XLS · Excel 2003 XML · CSV | 工作表 | 一张工作表中的多个表格、合并单元格、数字和日期格式、图表、单元格批注 |
| HWP · HWPX | 文档 | 大纲标题、段落编号、合并单元格、题注、脚注、公式 → LaTeX |
| ODT · ODS · ODP | 文档 / 工作表 / 幻灯片 | 直接读取文件包：标题、列表、合并单元格、图表、公式 → LaTeX、演讲者备注 |
| RTF | 文档 | 内置解析器：旧式代码页（CP949）、带合并单元格的表格、列表、脚注、图片 |
| EPUB | 文档 | 按阅读顺序排列的章节、书中内嵌的图片、元数据 |
| DOC · PPT | 文档 / 幻灯片 | 安装了 LibreOffice 时通过它转换，然后按 DOCX / PPTX 读取；未安装时两者都由 Python 读取（文本、表格、标题、列表、注释、强调、图片） |
| HTML · MHTML | 文档 | 带 rowspan/colspan 的表格、展开布局用表格、MathML → LaTeX、移除隐藏元素 |
| 电子邮件（`.eml`、mbox） | 文档 | 邮件头、HTML 或纯文本正文、转发的邮件、日历邀请 |
| TXT · Markdown | 文档 | 编码检测（UTF-8、CP949、Shift_JIS、UTF-16、Windows-1252） |
| 图片 | 文档 / 页 | JPEG、PNG、WebP、GIF、BMP、TIFF、AVIF，以及通过 `heic` 附加组件支持的 HEIC —— 由视觉模型描述 |

旧版 `.doc` 和 `.ppt` 的页眉页脚和图表需要安装 LibreOffice，其余格式都由 OpenDocKit 自己读取。每种格式能还原哪些内容，见
[docs/formats.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/formats.md)；它做不到的事情，如实列在
[docs/limitations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md) 中。

## 与其他工具的比较

七个转换器、同样的文件、标准 GitHub runner：4 核，无 GPU，无 API 密钥。简而言之：

- **每种格式都读得好。** 在测试的五种格式上全部达到 0.95 的工具只有 OpenDocKit。
- **在无法提前针对性调优的 PDF 上与最强的工具打平**，而且是前三名中唯一不自带模型的。
- **小巧，而且不易被攻破。** 安装体积 105 MB，在 113 个攻击文件上既未崩溃也未卡死。

落后之处也写在下面，并附上数字。测量方法、全部原始结果和重跑方式见
[完整报告](https://github.com/hyeonsang010716/OpenDocKit/blob/main/benchmarks/README.md)。

|  | OpenDocKit | MarkItDown | Kreuzberg | Unstructured | Docling | kordoc | DocVortex |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **范围** | | | | | | | |
| 可读格式数，共 31 种 | **26** | 19 | 22 | 24 | 22 | 11 | 16 |
| HWP 和 HWPX | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ |
| **质量** | | | | | | | |
| 达到 0.95 的办公与网页格式数，共 5 种 | **5** | 2 | 3 | 4 | 4 | 1 | 4 |
| 通过的结构检查，共 49 项（我们编写） | **49** | 31 | 29 | 12 | 37 | 22 | 35 |
| 49 个真实 HWPX 文件中丢失的词 | **40** | 不能读 | 不能读 | 不能读 | 不能读 | 915 | 不能读 |
| 谁也无法事先准备的 PDF，303 个 | 0.804 | 0.646 | 0.689 | 0.664 | 0.804 | **0.806** | 0.787 |
| 公开 PDF 基准，200 个文件 | 0.891 | 0.589 | 0.689 | 0.697 | 0.892 | **0.965** | 0.907 |
| **成本** | | | | | | | |
| 200 个公开 PDF 的耗时（秒） | 35 | 50 | **4** | 56 | 1,402 | 850 | 30 |
| 新一轮 321 个 PDF 的耗时（秒） | 406 | 364 | **37** | 349 | 14,729 | 96 | 359 |
| 读公开 PDF 时的峰值内存，MB | 220 | 309 | **79** | 2,129 | 3,029 | 1,242 | 167 |
| 安装体积，MB | **105** | 337 | 5,792 | 6,763 | 6,000 | 670 | 259 |

### 每种格式都读得好

<p align="center">
  <img alt="同样的 200 份文档以 DOCX、ODT、RTF、HTML、EPUB 读取并与参考答案比对的得分：OpenDocKit 五种格式均为 0.99，其他工具都有一种格式读不了或低于 0.95"
       src="https://github.com/hyeonsang010716/OpenDocKit/raw/main/benchmarks/charts/formats-scored.svg" width="720">
</p>

把一个公开基准的 200 份文档写成 DOCX、ODT、RTF、HTML 和 EPUB，并用该基准自己的答案评分。OpenDocKit 在五种格式上都是 0.99。
其他每个工具都有一种格式完全读不了，或在一种格式上低于 0.95。

- **结构得以保留。** 像“合并单元格是否仍属于它所在的行”这样的 49 项检查，OpenDocKit 全部通过，下一个工具通过 37 项。
  这些检查是我们写的，报告里说明了这意味着什么。
- **Word 和 LibreOffice 生成的 PDF。** 这两个程序默认会把标题和表格写进 PDF 的标签，OpenDocKit 会读取这些标签。
  同样的 200 份文档保存为带标签的 PDF 后，OpenDocKit 得分 0.979，DocVortex 0.969，kordoc 0.931，Docling 0.916。
- **韩文办公文档。** 只有 OpenDocKit 和 kordoc 能读 HWP 和 HWPX。在 49 个真实 HWPX 文件的 32,166 个词中，
  OpenDocKit 丢失 40 个，kordoc 丢失 915 个；OpenDocKit 可读 26 种格式，kordoc 可读 11 种。

### 一场无法提前复习的考试

公开基准的文档和答案都是公开的，转换器可以照着它调。这一轮测试没法照着调：文档是从公开网页的 8,410,703 个 PDF 中抽出的，
抽样用的随机数在这一轮公布时还没有生成。答案取自文档自身的标签，这些标签没有给任何工具看。得分按所有工具都返回了文本的
303 份文档计算，[规则和每一轮的记录](https://github.com/hyeonsang010716/OpenDocKit/blob/main/benchmarks/ROUNDS.md)全部公开。

<p align="center">
  <img alt="公开 PDF 基准与新一轮测试的综合得分：kordoc 0.965 和 0.806，OpenDocKit 0.891 和 0.804，Docling 0.892 和 0.804，DocVortex 0.907 和 0.787"
       src="https://github.com/hyeonsang010716/OpenDocKit/raw/main/benchmarks/charts/fresh-round.svg" width="720">
</p>

- **与最好的工具同一水平。** kordoc 0.806，OpenDocKit 0.804，Docling 0.804：这个样本分不出三者的高下。
  三者中只有 OpenDocKit 不自带模型。
- **公开基准上的领先没有延续。** 在公开基准上，kordoc 比 OpenDocKit 高 0.074，DocVortex 高 0.016。
  在这里，kordoc 与 OpenDocKit 持平，DocVortex 低 0.017。这两个工具都是对着公开文档开发的
  （[kordoc](https://github.com/chrisryugj/kordoc/blob/main/docs/benchmarks.md)、
  [DocVortex](https://github.com/myhloli/DocVortex/tree/main/tests/unittest/pdfs/flash_review_20261003)）。
- **每一次都有结果。** 这一轮共抽取 621 份文档。OpenDocKit、MarkItDown 和 Kreuzberg 每一份都返回了文本；
  DocVortex 有 47 份、Docling 有 27 份什么也没有返回。

这一轮的文档是带标签导出的办公文档：没有扫描件，合并单元格也很少。这一轮说明不了哪些问题，报告里都写明了。

### 小巧，而且不易被攻破

- **105 MB，无模型，无 GPU。** 其他工具的安装体积在 259 MB 到 6,763 MB 之间。
- **专为来路不明的上传文件设计。** 在 113 个模糊测试发现的文件和攻击文件上，它既未崩溃也未卡死，单个进程最多占用 97 MB。
  其中一个文件让另外 2 个工具的内存超过 6 GB。

### 落后之处

- **公开 PDF 基准。** kordoc 得分 0.965，DocVortex 0.907，OpenDocKit 0.891。表格是它在那里最弱的得分：0.831，对比 0.981。
- **新一轮测试中的表格、标题和速度。** kordoc 的表格得分更高（0.636 对 0.580），Docling 的标题得分更高（0.487 对 0.439）。
  这一轮的 321 个 PDF，kordoc 用 96 秒读完，OpenDocKit 用了 406 秒。
- **没有 OCR。** 扫描件和图片需要你接入的视觉模型（OpenAI、Claude 或 Gemini）。
- **其他方面。** Kreuzberg 快得多，Unstructured 在 DOCX 和 ODT 上得分 0.996，OpenDocKit 为 0.992；
  旧版 `.doc` 和 `.ppt` 的页眉页脚和图表需要 LibreOffice。

## 示例

[`examples/`](https://github.com/hyeonsang010716/OpenDocKit/tree/main/examples/) 中为每种格式准备了一个示例文档，
以及 OpenDocKit 由它生成的 Markdown（分别是使用和不使用视觉模型的结果），你可以在安装之前先判断输出质量。

## 文档

以下文档均为英文。

| | |
| --- | --- |
| [格式](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/formats.md) | 每种格式提取哪些内容，以及如何呈现 |
| [选项](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/options.md) | `ConvertOptions`、大纲与检索片段、警告代码、命令行、异常和错误码 |
| [图片](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/images.md) | 提取、筛选、视觉模型、自定义描述器 |
| [用视觉模型修正表格和标题](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/refine.md) | 修正 PDF 的表格和标题：适用情形、模型、费用、检查 |
| [在服务器上运行](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/server.md) | `IsolatedConverter`、资源限制、字符预算 |
| [集成](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md) | LangChain、LlamaIndex、LightRAG、Langflow、MCP 服务器、Hermes Agent、Claude Code、OpenClaw、Dify 和 Open WebUI |
| [集成指南](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integration-guide.md) | 上传界面应该告诉用户什么 |
| [设计](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/design.md) | 为什么这样设计，以及如何验证 |
| [局限](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md) | 已知的不足，如实说明 |
| [决策记录](https://github.com/hyeonsang010716/OpenDocKit/tree/main/docs/decisions/) | 每一个有意做出的取舍，以及固定它的测试 |

## 参与贡献

欢迎贡献 —— 附带最小复现文档的错误报告尤其有价值。
请先阅读 [CONTRIBUTING.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/CONTRIBUTING.md)。

```bash
git clone https://github.com/hyeonsang010716/OpenDocKit.git && cd OpenDocKit
uv sync
uv run pytest -n auto -m "not timing"   # 并行运行大部分测试
uv run pytest -m timing                  # 逐个运行测量时间的测试
uv run ruff check
```

## 许可证

[MIT](https://github.com/hyeonsang010716/OpenDocKit/blob/main/LICENSE)

---

本文档是 [README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/README.md) 的简体中文翻译。
如有出入，以英文版为准。
