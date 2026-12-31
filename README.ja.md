<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/banner-dark.png">
    <img src="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/banner-light.png" alt="OpenDocKit" width="880">
  </picture>
</h1>

<p align="center">
  <b>あらゆるドキュメントを、LLM にそのまま渡せるきれいな Markdown に。</b><br>
  PDF · DOCX · PPTX · XLSX · HWP/HWPX · ODF · RTF · EPUB · HTML · メール · 画像<br>
  Python の関数ひとつで完結。GPU 不要、モデルのダウンロード不要、MIT ライセンス。<br>
  画像やスキャンは OpenAI、Claude、Gemini で読み取り · LangChain · LlamaIndex · LightRAG · Langflow · MCP · Dify · Open WebUI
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
  <a href="https://github.com/hyeonsang010716/OpenDocKit/blob/main/README.zh-CN.md">简体中文</a> ·
  <b>日本語</b>
</p>

---

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/demo-dark.gif">
    <img src="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/demo-light.gif" alt="韓国語の HWP 報告書、Excel シート、PDF ページが Markdown に変換される様子。結合セルは行ごとに繰り返され、数値はシートに表示されているとおりに出力され、罫線のない表も表として読み取られる" width="880">
  </picture>
</p>

<p align="center">
  <b><a href="https://huggingface.co/spaces/hyeonsang010716/OpenDocKit">ブラウザーで試す →</a></b><br>
  インストール不要で、ファイルがパソコンの外に出ることはありません。
</p>

```python
from opendockit import convert_file

result = convert_file("quarterly-report.hwp")

result.text        # Markdown: 見出し、表、リスト、脚注、LaTeX の数式
result.sections    # ページ / スライド / シートごと — チャンク分割や出典表示(「3 ページ」)に
result.warnings    # スキップや近似をした箇所を平易な文で
```

## OpenDocKit を選ぶ理由

多くの変換ツールは、素直なファイルしか想定していません。OpenDocKit は、ユーザーが実際にアップロードしてくるファイルを前提に作られています。

- **構造をそのまま保持。** 結合セル、段組みの PDF、罫線のない表、入れ子のリスト、脚注、
  発表者ノートを保持し、ネイティブのグラフはデータ表に、SmartArt は入れ子のリストに、Word / PowerPoint / Hancom の数式(Equation Editor
  3.0 や MathType のオブジェクトも含む)は LaTeX に、リンクと太字 / 斜体は Markdown に変換します。
- **韓国語ドキュメントにしっかり対応。** ゼロから実装した HWP 5.x パーサー、HWPX、CP949 の判別、NFC 正規化、そして
  韓国の官公庁や企業が作る書式の多い表に対応します。汎用の変換ツールの多くは、これらをまったく読めません。
- **拡張子ではなく中身で判別。** `.xls` として保存された HTML の表、タイトル部分のある CSV、`.doc` という名前の
  MHTML ページも、実際の形式で読み取り、そのことを警告で知らせます。
- **信頼できないアップロードでも安全。** ZIP 爆弾、際限なく増える結合セル、再帰する PDF オブジェクト、数 GB の画像には
  上限を設けています。`IsolatedConverter` は、すべてのファイルを使い捨てのワーカープロセスで、メモリと時間の制限付きで処理します。
- **画像は好きなモデルで読み取り。** 画像、グラフ、スキャンされたページを抽出し、選別します。OpenAI、Claude、Gemini の
  いずれかを接続すれば、それぞれの画像がドキュメント中の元の位置で説明され、あるいは文字だけが書き起こされます。
- **厳格な文字数の上限。** `max_chars` は変換後に切り詰めるのではなく、処理そのものを*止めます*。そのため、どのみち
  拒否されるファイルに解析時間も Vision モデルの呼び出しも費やしません。
- **Python からすぐ使える。** `pip install` 一回と関数ひとつ。LangChain、LlamaIndex、LightRAG 用のローダー、
  Langflow のコンポーネント、エージェント向けの MCP サーバー、Open WebUI 用のドキュメントローダー、Dify、Hermes Agent、Claude
  Code 用のプラグイン、そして OpenClaw 用のスキルがあります。
- **デフォルトは寛容なライセンスだけ。** MIT ライセンスです。素の `pip install opendockit` で入るものはすべて MIT / BSD /
  Apache 系のライセンスで(PyMuPDF も pyhwp も含みません)、機械学習モデルも GPU も使いません。コピーレフトのコードは、オプトインの
  `heic` extra の中にしかありません。

これらの主張を裏付ける数値と、OpenDocKit が負けている点は、[他のツールとの比較](#他のツールとの比較)にあります。

## インストール

```bash
pip install opendockit                # 変換のみ — ネットワークには一切アクセスしない
pip install "opendockit[openai]"      # + Vision モデルによる画像の説明(OpenAI)
pip install "opendockit[anthropic]"   # + 同じことを Anthropic の Claude で
pip install "opendockit[gemini]"      # + 同じことを Google の Gemini で
pip install "opendockit[heic]"        # + HEIC/HEIF 画像(GPL/LGPL ライセンスのコーデックライブラリが入ります)
pip install "opendockit[langchain]"   # + LangChain ローダー
pip install "opendockit[llamaindex]"  # + LlamaIndex リーダー
pip install "opendockit[lightrag]"    # + LightRAG パーサーエンジン
pip install "opendockit[mcp]"         # + エージェント向け MCP サーバー
pip install "opendockit[open-webui]"  # + Open WebUI 用ドキュメントローダー
```

Python 3.11.5 以降が必要で、Linux、macOS、Windows で動作します。Windows では、256 K 文字を超える、あるいは非常に深く入れ子になった
不正な形式の HTML ページやメール本文は古いパーサーで読み取られるため、警告とともに内容の一部が失われることがあります
([理由](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md#platforms))。

Arm64 版 Python を使う Windows on Arm、32 ビット版 Python を使う Windows、Intel Mac では、
`pip install --prefer-binary opendockit` でインストールしてください。PDF リーダーが必要とする cryptography の最新リリースにはこれらの環境向けの wheel がなく、
pip がソースからビルドしようとするため、Rust と C のツールチェーンが必要になります
([詳細](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md#platforms))。

オプション: 旧形式の `.doc` や `.ppt` ファイルをヘッダーとフッター、グラフまで含めて読み取るには、[LibreOffice](https://www.libreoffice.org/) をインストールしてください(`brew install --cask libreoffice`、`apt install libreoffice`、
`winget install TheDocumentFoundation.LibreOffice`)。そのほかのすべての形式と、`.doc`
や `.ppt` のテキスト、表、見出し、リスト、ノート、強調、画像は、OpenDocKit 自身が読み取ります。

## クイックスタート

### 変換する

```python
from opendockit import convert, convert_file

result = convert_file("report.pdf")              # パスから
result = convert(data, "report.pdf")             # バイト列から(ファイル名はヒントにすぎない)

print(result.text)
print(result.char_count, result.exceeded)        # 出力のサイズと、上限で処理が止まったかどうか
```

`convert` は同期的で、オフラインで、決定的です(唯一の例外: LibreOffice がインストールされている場合、`.doc` と `.ppt`
はローカルの LibreOffice プロセスを起動します)。画像は `result.images` に集められ、テキストには各画像があった位置に
`[Image]` というプレースホルダーが残ります。

### 検索用に分割する

```python
for chunk in result.chunks(1000):                # 最大 1,000 文字ずつ
    print(chunk.path, chunk.text)                # 属する見出しのパス。表の断片には表のヘッダーが付く

for item in result.outline():                    # 見出しと表、それぞれが result.text のどこにあるか
    print(item.kind, item.level, item.title)
```

チャンクがページ、スライド、シートをまたぐことはなく、どのページのものかがわかります。詳しくは [docs/options.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/options.md#chunks-for-search) を参照してください。

### Vision モデルで画像を説明する

```python
from opendockit import AnthropicImageDescriber, GeminiImageDescriber, OpenAIImageDescriber, aconvert

result = await aconvert(data, "report.pdf", describer=OpenAIImageDescriber())      # OPENAI_API_KEY を読む
result = await aconvert(data, "report.pdf", describer=AnthropicImageDescriber())   # ANTHROPIC_API_KEY を読む
result = await aconvert(data, "report.pdf", describer=GeminiImageDescriber())      # GEMINI_API_KEY を読む
```

グラフはデータ表に、図はリストになり、スキャンされたページは書き起こされ、装飾的な画像は取り除かれます。
三つのクラスは、それぞれ GPT、Claude、Gemini で同じ処理を行います。使うものの extra をインストールしてください。
`image_describer("gemini")` で名前から選ぶこともできます。`transcribe=True` を指定すると、どれも画像内の文字だけを読み取り、
要約は付け加えません。
`OpenAIImageDescriber(model)` には LangChain の任意のチャットモデルを渡せます。また、
`async describe(image) -> str` メソッドを持つものなら何でも describer として使えます。詳しくは [docs/images.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/images.md) を参照してください。

### Vision モデルで PDF の表と見出しを補正する

罫線なしで組まれた表や、本文と見分けのつかない見出しは、ルールにとって PDF の最も難しい部分です。指定すれば、Vision モデルが
各ページを見て、それらを正しく直します:

```python
from opendockit import OpenAIRefiner, aconvert

result = await aconvert(data, "report.pdf", refiner=OpenAIRefiner())   # または AnthropicRefiner、GeminiRefiner
```

モデルが行うのは、ページのテキストを並べ直すことと、どの行が見出しかを示すことだけです。語や数値を失う、加える、変える補正は
破棄されます。費用は、テキストのあるページそれぞれと、ドキュメント全体に対して一回ずつの呼び出しで、ページはプロバイダーに送信されます。開発には使っていない Web と韓国官公庁の
244 個の PDF で、見出しの検出(F1)はそれぞれ 0.68 から 0.88 に、0.71 から 0.85 に向上し、Web の PDF の表(TEDS)は 0.72 から 0.85 に向上しました。
詳しくは [docs/refine.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/refine.md) を参照してください。

### サーバーで使う

```python
from opendockit import ConversionError, IsolatedConverter

async with IsolatedConverter(workers=2) as converter:      # デフォルトはファイルごとに 2 GB、2 分
    try:
        result = await converter.convert(data, filename)
    except ConversionError as exc:
        print(exc.code, exc)                               # 安定したコード + ユーザーに見せても安全なメッセージ
```

不正なファイルで落ちるのはそのワーカーだけで、サーバーも次のアップロードの処理もそのまま続きます。ワーカーはスクリプトのメイン
モジュールを実行しませんが、このコードを `if __name__ == "__main__":` で囲んでおくほうが安全です。詳しくは [docs/server.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/server.md) を参照してください。

### コマンドライン

```bash
opendockit report.pdf                 # Markdown は標準出力に、警告は標準エラー出力に
opendockit report.pdf --json          # セクション、メタデータ、警告、画像
opendockit report.pdf --count         # 文字数だけ
opendockit report.pdf -o report.md    # 代わりにファイルへ書き出す(UTF-8。Windows PowerShell ではこちらを使う)
opendockit documents/ -o results/     # フォルダー内の全ドキュメントを、それぞれファイルとして出力。失敗したものは最後に一覧表示
opendockit report.pdf --max-chars none --no-images   # 変換のオプション(opendockit --help、docs/options.md)
opendockit scan.pdf --describe        # Vision モデルで画像を説明する(OPENAI_API_KEY を使用)
opendockit scan.pdf --describe --provider gemini   # または anthropic: Gemini(GEMINI_API_KEY)、Claude(ANTHROPIC_API_KEY)
opendockit scan.pdf --transcribe      # 説明なしで画像内の文字だけ(--provider も指定可)
opendockit report.pdf --refine-tables --refine-headings   # Vision モデルが PDF の表と見出しを補正する
```

### LangChain、LlamaIndex、MCP

```python
from opendockit.integrations.langchain import OpenDocKitLoader
from opendockit.integrations.llama_index import OpenDocKitReader

docs = OpenDocKitLoader("report.pdf", mode="sections").load()       # ページ / スライド / シートごとに Document ひとつ
docs = OpenDocKitReader(mode="sections").load_data("report.pdf")
docs = OpenDocKitLoader("report.pdf", mode="chunks").load()         # 検索用に分割: 各チャンクに見出し、表にはヘッダー付き
```

```bash
opendockit-mcp --root ~/Documents     # MCP サーバー: Claude、Cursor などのエージェントがドキュメントを Markdown で読む
```

事前に何もインストールせず、クライアント自身にサーバーを起動させるには、クライアントの MCP 設定に次を追加します:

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

`mode="sections"` では、各ページ、スライド、シートがそれぞれひとつの Document になり、出典表示のための番号がメタデータに入ります。`mode="chunks"` では、そのまま埋め込みに使えるチャンクになります。指定しなければ最大 1,000 文字で、それぞれが自分の見出しの下に置かれます([分割の仕方](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/options.md#chunks-for-search)。フレームワークなしでは `result.chunks()` で同じものが得られます)。詳しくは [docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md) を参照してください。

[![hyeonsang010716/OpenDocKit MCP server](https://glama.ai/mcp/servers/hyeonsang010716/OpenDocKit/badges/score.svg)](https://glama.ai/mcp/servers/hyeonsang010716/OpenDocKit)

### LightRAG

両方をインストールすると、[LightRAG](https://github.com/HKUDS/LightRAG) はパーサーエンジン `opendockit` を自動で見つけます。
コードは不要です。どのドキュメントを読ませるかはルーティングルールで指定します:

```bash
pip install "opendockit[lightrag]"
export LIGHTRAG_PARSER="hwp:opendockit,hwpx:opendockit,doc:opendockit,ppt:opendockit,xls:opendockit"
```

このルールにより、LightRAG はローカルエンジンでは読めないハングル文書と旧形式の Office ファイルを受け付けるようになります。
`pdf:opendockit` や `docx:opendockit` を加えれば、それらも表と見出しを保った Markdown として届きます。詳しくは
[docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md#lightrag) を参照してください。

### Langflow

[Langflow](https://github.com/langflow-ai/langflow) 1.13 以降と同じ環境にインストールすると、OpenDocKit はそのパレットに **OpenDocKit**
コンポーネントを追加します。extra もコードも不要です:

```bash
pip install opendockit
```

Langflow の File コンポーネントが受け付けない HWP、HWPX、DOC、PPT、ODT、RTF、EPUB、メールを読み取り、PPTX と XLSX も
Docling なしで読み取ります。各ファイルはそれぞれ専用のワーカープロセスで処理されます。詳しくは
[docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md#langflow) を参照してください。

### Hermes Agent

OpenDocKit は [Hermes Agent プラグインカタログ](https://github.com/NousResearch/hermes-agent/tree/main/plugin-catalog) に掲載されています。このカタログのプラグインはすべて Hermes の
メンテナーがレビューし、特定のコミットに固定しています:

```bash
hermes plugins install opendockit
hermes plugins enable opendockit
```

あとは新しいセッションで、手元のマシンにあるファイルについて Hermes に尋ねるだけです。長いドキュメントはページ、スライド、シート単位で読み、
どこにも何も送信せず、API キーも不要です。プラグインが何を実行するか、読み取れるフォルダーをどう制限するかは
[plugins/hermes-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/hermes-plugin/README.md) を参照してください。

### Claude Code

このリポジトリ自体がマーケットプレイスになっているので、ここからプラグインをインストールします:

```text
/plugin install opendockit --marketplace hyeonsang010716/OpenDocKit
```

あとは手元のマシンにあるドキュメントについて Claude に尋ねるだけです。Read ツールでは開けない Word、PowerPoint、Excel、HWP/HWPX ファイルを読み取り、
長い PDF はページ単位で読みます。プラグインが何を実行するか、読み取れるフォルダーをどう制限するかは
[plugins/claude-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/claude-plugin/README.md) を参照してください。

### OpenClaw

OpenDocKit は OpenClaw のスキルレジストリである [ClawHub](https://clawhub.ai/hyeonsang010716/opendockit) 上のスキルです。ClawHub ではすべてのリリースが掲載前に
スキャンされます:

```bash
openclaw skills install @hyeonsang010716/opendockit
```

このスキルには `opendockit` コマンドが必要です。`openclaw skills info opendockit` でそのインストール方法 `uv tool install
opendockit==0.4.5` が表示されます。あとは新しいセッションで、手元のマシンにあるファイルについてエージェントに尋ねるだけです。エージェントはコマンドを実行し、長いドキュメントは分割して読み、API キーは不要です。スキルが何を実行するかは
[plugins/openclaw-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/openclaw-plugin/README.md) を参照してください。

### Dify

OpenDocKit は Dify のメンテナーによるレビューを経て [Dify Marketplace](https://marketplace.dify.ai/plugin/hyeonsang010716/opendockit) に掲載されています。お使いの Dify で **Plugins** を開き、
Marketplace で OpenDocKit を探してインストールしてください。そのうえで Workflow または Chatflow で次のようにします:

1. **Start** ノードに **File** 変数を追加します。HWP と HWPX の場合は **Other file types** を選び、`.hwp` と
   `.hwpx` を追加します。
2. ツール **OpenDocKit → Convert to Markdown** を追加し、ファイルを渡します。
3. その `text` を LLM ノードで使うか、ページ、スライド、シートごとに一項目となる `documents` を使います。

Dify 自体は HWP も HWPX も読めません。ファイルはお使いの Dify の中で、メモリと時間の制限付きのワーカープロセスで変換され、
API キーは不要で、ほかのどこにも送信されません。出力と制限については
[plugins/dify-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/dify-plugin/README.md) を参照してください。

### Open WebUI

`opendockit-open-webui` は、Open WebUI の **External** コンテンツ抽出エンジン用のドキュメントローダーです。Open WebUI は
アップロードされたすべてのファイルをこれに送り、ページ、スライド、シートごとにひとつのドキュメントとしてインデックス化します。PDF からの引用は
正しいページを示し、そのページを開きます。Open WebUI 自体は HWP も HWPX も読めません。

```bash
pip install "opendockit[open-webui]"
export OPENDOCKIT_OPEN_WEBUI_API_KEY=$(openssl rand -hex 32)
opendockit-open-webui --host 0.0.0.0     # 次に Open WebUI で: Documents → External に、この URL と同じキーを設定
```

**Admin Settings → Documents** で **Content Extraction Engine** を **External** にし、ローダーの URL と同じ API
キーを設定します。各ファイルはメモリと時間の制限付きのワーカープロセスでオフラインで変換されます。Docker Compose、制限、エラーについては
[docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md#open-webui-document-loader) を参照してください。

## 対応形式

| 形式 | セクション単位 | 主な特長 |
| --- | --- | --- |
| PDF | ページ | 段組みと縦書きの読み順、罫線ありの表と罫線なしの表、フォームフィールドの値、フォントサイズと太さによる見出し判定、LaTeX の数式、繰り返されるヘッダー/フッターの除去、ページ上で対応が確認できる脚注のリンク、Vision モデルによるスキャンページの読み取り |
| DOCX | ドキュメント | 見出しスタイル、リスト番号、結合セル、グラフ → 表、SmartArt、脚注/文末脚注、数式 → LaTeX、コメント |
| PPTX | スライド | 画面上の順序、箇条書きのレベル、表、グラフ → 表、SmartArt、数式、発表者ノート |
| XLSX · XLS · Excel 2003 XML · CSV | シート | シートごとに複数の表、結合セル、数値と日付の書式、グラフ、セルのコメント |
| HWP · HWPX | ドキュメント | アウトライン見出し、段落番号、結合セル、キャプション、脚注、数式 → LaTeX |
| ODT · ODS · ODP | ドキュメント / シート / スライド | パッケージから直接読み取り: 見出し、リスト、結合セル、グラフ、数式 → LaTeX、発表者ノート |
| RTF | ドキュメント | 組み込みパーサー: 旧来のコードページ(CP949)、結合セルを含む表、リスト、脚注、画像 |
| EPUB | ドキュメント | 読み順どおりの章、書籍内に格納された画像、メタデータ |
| DOC · PPT | ドキュメント / スライド | LibreOffice がインストールされていればそれで変換し、DOCX / PPTX と同様に読み取り。なければどちらも Python で読み取り(テキスト、表、見出し、リスト、ノート、強調、画像) |
| HTML · MHTML | ドキュメント | rowspan/colspan を含む表、レイアウト用の表の展開、MathML → LaTeX、非表示要素の除去 |
| メール(`.eml`、mbox) | ドキュメント | ヘッダー、HTML またはプレーンテキストの本文、転送されたメッセージ、カレンダーの招待 |
| TXT · Markdown | ドキュメント | 文字コードの判別(UTF-8、CP949、Shift_JIS、UTF-16、Windows-1252) |
| 画像 | ドキュメント / ページ | JPEG、PNG、WebP、GIF、BMP、TIFF、AVIF、`heic` extra 使用時は HEIC — Vision モデルが説明 |

旧形式の `.doc` と `.ppt` ファイルのヘッダーとフッター、グラフには LibreOffice のインストールが必要です。それ以外はすべて
OpenDocKit 自身が読み取ります。各形式で何を復元できるかの
完全な一覧は [docs/formats.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/formats.md) に、できないことの率直な一覧は
[docs/limitations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md) にあります。

## 他のツールとの比較

七つの変換ツール、同じファイル、標準の GitHub ランナー(4 コア、GPU なし、API キーなし)で比較しました。要点は次のとおりです:

- **どの形式もよく読めます。** テストした五つの形式すべてで 0.95 以上を記録したのは OpenDocKit だけです。
- **事前に対策しようのない PDF でトップと互角**、しかも上位三つの中でモデルを同梱していないのは OpenDocKit だけです。
- **小さく、壊れにくい。** インストールサイズは 105 MB、113 個の攻撃ファイルでクラッシュもハングもしませんでした。

負けている点も、数値とともに以下に載せています。[完全なレポート](https://github.com/hyeonsang010716/OpenDocKit/blob/main/benchmarks/README.md) には
測定方法、すべての生の結果、再実行の方法があります。

|  | OpenDocKit | MarkItDown | Kreuzberg | Unstructured | Docling | kordoc | DocVortex |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **対応範囲** | | | | | | | |
| 読める形式の数(31 形式中) | **26** | 19 | 22 | 24 | 22 | 11 | 16 |
| HWP と HWPX | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ |
| **品質** | | | | | | | |
| 0.95 以上のオフィス形式と Web 形式の数(5 形式中) | **5** | 2 | 3 | 4 | 4 | 1 | 4 |
| 合格した構造チェック(49 項目中、私たちが作成) | **49** | 31 | 29 | 12 | 37 | 22 | 35 |
| 実在する 49 個の HWPX ファイルで失われた語 | **40** | 読めない | 読めない | 読めない | 読めない | 915 | 読めない |
| 事前に対策しようのない PDF、303 ファイル | 0.804 | 0.646 | 0.689 | 0.664 | 0.804 | **0.806** | 0.787 |
| 公開 PDF ベンチマーク、200 ファイル | 0.891 | 0.589 | 0.689 | 0.697 | 0.892 | **0.965** | 0.907 |
| **コスト** | | | | | | | |
| 公開 PDF 200 個の処理時間(秒) | 35 | 50 | **4** | 56 | 1,402 | 850 | 30 |
| 新ラウンドの PDF 321 個の処理時間(秒) | 406 | 364 | **37** | 349 | 14,729 | 96 | 359 |
| 公開 PDF でのピークメモリ、MB | 220 | 309 | **79** | 2,129 | 3,029 | 1,242 | 167 |
| インストールサイズ、MB | **105** | 337 | 5,792 | 6,763 | 6,000 | 670 | 259 |

### どの形式もよく読める

<p align="center">
  <img alt="同じ 200 個のドキュメントを DOCX、ODT、RTF、HTML、EPUB として参照解答と照合したスコア: OpenDocKit は五つすべてで 0.99。ほかのツールはどれも、いずれかの形式をまったく読めないか、いずれかの形式で 0.95 を下回る"
       src="https://github.com/hyeonsang010716/OpenDocKit/raw/main/benchmarks/charts/formats-scored.svg" width="720">
</p>

ある公開ベンチマークの 200 個のドキュメントを DOCX、ODT、RTF、HTML、EPUB で書き出し、そのベンチマーク自身の解答で採点しました。
OpenDocKit は五つすべてで 0.99 です。ほかのツールはどれも、いずれかの形式をまったく読めないか、いずれかの形式で
0.95 を下回ります。

- **構造が残ります。** 「結合セルが元の行に付いたままか」といった 49 項目のチェックすべてに OpenDocKit は合格します。
  次点のツールは 37 項目です。これらのチェックは私たちが作成したもので、それが何を意味するかはレポートに書いています。
- **Word と LibreOffice が出力した PDF。** どちらもデフォルトで PDF の見出しと表をタグに書き込み、
  OpenDocKit はそれを読み取ります。同じ 200 個のドキュメントをタグ付き PDF として保存すると、スコアは OpenDocKit が 0.979、DocVortex が 0.969、
  kordoc が 0.931、Docling が 0.916 です。
- **韓国のオフィス文書。** HWP と HWPX を読めるのは OpenDocKit と kordoc だけです。実在する 49 個の HWPX ファイルに含まれる 32,166 語のうち、
  OpenDocKit が失ったのは 40 語、kordoc は 915 語でした。また、OpenDocKit は 26 形式を読めますが、kordoc は 11 形式です。

### 対策しようのないテスト

公開ベンチマークはドキュメントも解答も公開しているため、変換ツールをそれに合わせて調整できてしまいます。このラウンドは調整できません。
PDF は公開 Web 上の 8,410,703 個の中から、ラウンドの告知時点ではまだ存在しなかった乱数によって抽出されました。
解答はドキュメント自身のタグから取られており、どのツールにも見せていません。スコアは、すべてのツールがテキストを返した
303 個のドキュメントで計算しています。[ルールとすべてのラウンド](https://github.com/hyeonsang010716/OpenDocKit/blob/main/benchmarks/ROUNDS.md) は公開されています。

<p align="center">
  <img alt="公開 PDF ベンチマークと新ラウンドでの総合スコア: kordoc 0.965 と 0.806、OpenDocKit 0.891 と 0.804、Docling 0.892 と 0.804、DocVortex 0.907 と 0.787"
       src="https://github.com/hyeonsang010716/OpenDocKit/raw/main/benchmarks/charts/fresh-round.svg" width="720">
</p>

- **トップと互角。** kordoc 0.806、OpenDocKit 0.804、Docling 0.804 で、このサンプルでは三つの差を見分けられません。
  三つの中でモデルを同梱していないのは OpenDocKit だけです。
- **公開ベンチマークでの差は、ここでは再現しない。** 公開ベンチマークでは kordoc が OpenDocKit より 0.074、DocVortex が
  0.016 上回っています。ここでは kordoc は互角で、DocVortex は 0.017 下回ります。どちらも公開ドキュメントを手元に置いて
  開発されています([kordoc](https://github.com/chrisryugj/kordoc/blob/main/docs/benchmarks.md)、
  [DocVortex](https://github.com/myhloli/DocVortex/tree/main/tests/unittest/pdfs/flash_review_20261003))。
- **毎回、必ず結果を返す。** このラウンドで抽出されたドキュメントは全部で 621 個です。OpenDocKit、MarkItDown、Kreuzberg は
  そのすべてでテキストを返しました。DocVortex は 47 個、Docling は 27 個で何も返しませんでした。

このラウンドはタグ付きで書き出されたオフィス文書で、スキャンはなく、結合セルもわずかです。このラウンドで示せないことはレポートに書いています。

### 小さく、壊れにくい

- **105 MB、モデルなし、GPU なし。** ほかのツールのインストールサイズは 259 MB から 6,763 MB です。
- **不特定多数からのアップロードを前提に設計。** ファザーが見つけたファイルと攻撃ファイル 113 個でクラッシュもハングもせず、
  最大のプロセスは 97 MB でした。そのうちの一つは、ほかのツール 2 つのメモリ使用量を 6 GB 超えまで押し上げました。

### 弱いところ

- **公開 PDF ベンチマーク。** kordoc は 0.965、DocVortex は 0.907、OpenDocKit は 0.891 です。そこで最も弱いのは表のスコアで、
  OpenDocKit の 0.831 に対して 0.981 です。
- **新ラウンドでの表、見出し、速度。** 表は kordoc のスコアが高く(kordoc 0.636、OpenDocKit 0.580)、見出しは
  Docling のスコアが高くなっています(Docling 0.487、OpenDocKit 0.439)。kordoc はこのラウンドの 321 個の PDF を 96 秒で読みましたが、OpenDocKit は 406 秒かかりました。
- **OCR はありません。** スキャンや画像には、接続する Vision モデル(OpenAI、Claude、Gemini)が必要です。
- **その他。** Kreuzberg ははるかに高速で、Unstructured は DOCX と ODT で 0.996(OpenDocKit は 0.992)を記録します。
  また、旧形式の `.doc` と `.ppt` ファイルのヘッダーとフッター、グラフには LibreOffice が必要です。

## サンプル

[`examples/`](https://github.com/hyeonsang010716/OpenDocKit/tree/main/examples/) には、形式ごとのサンプルドキュメントと、それぞれから OpenDocKit が生成した Markdown が、
Vision モデルを使った場合と使わない場合の両方で入っています。何かをインストールする前に出力を確かめられます。

## ドキュメント

以下のドキュメントはすべて英語です。

| | |
| --- | --- |
| [形式](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/formats.md) | 各形式から何を抽出し、どう出力するか |
| [オプション](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/options.md) | `ConvertOptions`、アウトラインとチャンク、警告コード、コマンドライン、例外とエラーコード |
| [画像](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/images.md) | 抽出、選別、Vision モデル、独自の describer |
| [Vision モデルによる表と見出しの補正](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/refine.md) | PDF の表と見出しの補正: 効果がある場面、モデル、費用、チェック |
| [サーバーでの運用](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/server.md) | `IsolatedConverter`、リソース制限、文字数の上限 |
| [連携](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md) | LangChain、LlamaIndex、LightRAG、Langflow、MCP サーバー、Hermes Agent、Claude Code、OpenClaw、Dify、Open WebUI |
| [連携ガイド](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integration-guide.md) | アップロード UI がユーザーに伝えるべきこと |
| [設計](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/design.md) | なぜこのように作られているか、どう検証したか |
| [制限事項](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md) | 既知の不足点を率直に |
| [設計判断の記録](https://github.com/hyeonsang010716/OpenDocKit/tree/main/docs/decisions/) | 意図的に選んだすべてのトレードオフと、それを固定するテスト |

## コントリビューション

コントリビューションを歓迎します。再現できる最小限のドキュメントを添えたバグ報告は特に役立ちます。
まずは [CONTRIBUTING.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/CONTRIBUTING.md) をお読みください。

```bash
git clone https://github.com/hyeonsang010716/OpenDocKit.git && cd OpenDocKit
uv sync
uv run pytest -n auto -m "not timing"   # テストの大部分を並列で実行
uv run pytest -m timing                  # 時間を計測するテストを一つずつ実行
uv run ruff check
```

## ライセンス

[MIT](https://github.com/hyeonsang010716/OpenDocKit/blob/main/LICENSE)

---

本ドキュメントは [README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/README.md) の日本語訳です。
内容に相違がある場合は、英語版が優先されます。
