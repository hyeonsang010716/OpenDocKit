<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/banner-dark.png">
    <img src="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/banner-light.png" alt="OpenDocKit" width="880">
  </picture>
</h1>

<p align="center">
  <b>어떤 문서든 LLM에 바로 넣을 수 있는 깔끔한 Markdown으로.</b><br>
  PDF · DOCX · PPTX · XLSX · HWP/HWPX · ODF · RTF · EPUB · HTML · 이메일 · 이미지<br>
  Python 함수 하나. GPU도, 내려받을 모델도 없습니다. MIT 라이선스.<br>
  그림과 스캔은 OpenAI, Claude, Gemini로 · LangChain · LlamaIndex · LightRAG · Langflow · MCP · Dify · Open WebUI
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
  <b>한국어</b> ·
  <a href="https://github.com/hyeonsang010716/OpenDocKit/blob/main/README.zh-CN.md">简体中文</a> ·
  <a href="https://github.com/hyeonsang010716/OpenDocKit/blob/main/README.ja.md">日本語</a>
</p>

---

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/demo-dark.gif">
    <img src="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/demo-light.gif" alt="한글 보고서, 엑셀 시트, PDF 페이지가 Markdown으로 바뀌는 모습: 병합 셀은 행마다 반복되고, 숫자는 시트에 보이는 대로 옮겨지며, 테두리 없는 표도 표로 인식됩니다" width="880">
  </picture>
</p>

<p align="center">
  <b><a href="https://huggingface.co/spaces/hyeonsang010716/OpenDocKit">브라우저에서 바로 써 보기 →</a></b><br>
  설치가 필요 없고, 파일은 내 컴퓨터 밖으로 나가지 않습니다.
</p>

```python
from opendockit import convert_file

result = convert_file("quarterly-report.hwp")

result.text        # Markdown: 제목, 표, 목록, 각주, LaTeX 수식
result.sections    # 페이지 / 슬라이드 / 시트 단위 — 청킹과 출처 표기("3쪽")에 사용
result.warnings    # 건너뛰었거나 근사 처리한 내용을 평이한 문장으로
```

## 왜 OpenDocKit인가

대부분의 변환기는 잘 만들어진 문서만 잘 처리합니다. OpenDocKit은 사람들이 실제로 올리는 파일을 기준으로 만들었습니다.

- **구조를 그대로 살립니다.** 병합된 표 셀, 다단 PDF, 테두리 없는 표, 중첩 목록, 각주, 발표자 노트를 살립니다.
  차트는 데이터 표로, SmartArt는 중첩 목록으로, Word · PowerPoint · 한글 수식(수식 편집기 3.0과
  MathType 개체도)은 LaTeX로, 링크와 굵게 · 기울임은
  Markdown으로 옮깁니다.
- **한국어 문서를 제대로 읽습니다.** 처음부터 직접 만든 HWP 5.x 파서, HWPX, CP949 감지, NFC 정규화, 그리고 한국
  사무 환경 특유의 서식 위주 표까지 다룹니다. 범용 변환기 대부분은 이런 파일을 아예 읽지 못합니다.
- **확장자가 아니라 내용으로 판별합니다.** `.xls`로 저장된 HTML 표, 제목 줄이 붙은 CSV, `.doc`라는 이름의 MHTML
  페이지도 실제 형식대로 읽고, 그 사실을 경고로 알려 줍니다.
- **신뢰할 수 없는 업로드에도 안전합니다.** 압축 폭탄, 터무니없는 병합 셀 개수, 재귀하는 PDF 객체, 수 기가바이트짜리
  이미지에 상한을 둡니다. `IsolatedConverter`는 파일마다 메모리와 시간 제한이 걸린 일회용 워커 프로세스에서
  변환합니다.
- **그림은 원하는 모델로 읽습니다.** 그림, 차트, 스캔된 페이지를 추출하고 걸러 냅니다. OpenAI, Claude, Gemini 중
  하나를 연결하면 문서에서 그림이 있던 바로 그 자리에 설명을 넣거나, 글자만 옮겨 적습니다.
- **글자 수 한도에서 바로 멈춥니다.** `max_chars`는 변환을 끝낸 뒤 잘라 내는 것이 아니라 그 지점에서 작업을 *멈춥니다*.
  어차피 거절될 파일에 파싱 시간도 비전 모델 호출 비용도 쓰지 않습니다.
- **Python에서 바로 씁니다.** `pip install` 한 번, 함수 하나면 됩니다. LangChain, LlamaIndex, LightRAG용 로더와
  Langflow 컴포넌트, 에이전트용 MCP 서버, Open WebUI용 문서 로더, 그리고 Dify, Hermes Agent, Claude Code 플러그인과 OpenClaw 스킬이 있습니다.
- **기본 설치는 MIT·BSD·Apache 계열뿐입니다.** MIT 라이선스이며, `pip install opendockit`으로 설치되는 것은 모두
  MIT / BSD / Apache 계열입니다(PyMuPDF, pyhwp 없음). ML 모델도 GPU도 필요 없습니다. 카피레프트 코드는 선택
  설치인 `heic` 추가 기능에만 있습니다.

이 주장을 뒷받침하는 수치와 OpenDocKit이 뒤지는 부분은 [다른 도구와의 비교](#다른-도구와의-비교)에 있습니다.

## 설치

```bash
pip install opendockit                # 변환만 — 네트워크를 전혀 사용하지 않음
pip install "opendockit[openai]"      # + 비전 모델로 이미지 설명 (OpenAI)
pip install "opendockit[anthropic]"   # + Anthropic의 Claude로 같은 일을
pip install "opendockit[gemini]"      # + Google의 Gemini로 같은 일을
pip install "opendockit[heic]"        # + HEIC/HEIF 이미지 (GPL/LGPL 라이선스 코덱 라이브러리가 함께 설치됨)
pip install "opendockit[langchain]"   # + LangChain 로더
pip install "opendockit[llamaindex]"  # + LlamaIndex 리더
pip install "opendockit[lightrag]"    # + LightRAG 파서 엔진
pip install "opendockit[mcp]"         # + 에이전트용 MCP 서버
pip install "opendockit[open-webui]"  # + Open WebUI용 문서 로더
```

Linux, macOS 또는 Windows에서 Python 3.11.5 이상이 필요합니다. Windows에서는 256 K자를 넘거나 아주 깊게 중첩된 잘못된 형식의
HTML 페이지·메일 본문이 구버전 파서로 읽히며 내용이 일부 누락될 수 있고, 그때는 경고가 함께 나옵니다
([이유](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md#platforms)).

Arm64 Python을 쓰는 Windows on Arm, 32비트 Python을 쓰는 Windows, Intel Mac에서는
`pip install --prefer-binary opendockit`으로 설치하세요. PDF 리더에 필요한 cryptography는 최신 버전에 이 환경용 휠이
없어서 pip가 소스에서 빌드하려 하는데, 여기에는 Rust와 C 빌드 도구가 필요합니다
([자세히](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md#platforms)).

선택 사항: 구형 `.doc`와 `.ppt` 파일을 머리말·꼬리말과 차트까지 읽으려면 [LibreOffice](https://www.libreoffice.org/)를
설치하세요 (`brew install --cask libreoffice`, `apt install libreoffice`, `winget install TheDocumentFoundation.LibreOffice`).
그 밖의 형식, 그리고 `.doc`와 `.ppt`의 글, 표, 제목, 목록, 주석, 강조, 그림은 모두 OpenDocKit이 직접 읽습니다.

## 빠른 시작

### 변환

```python
from opendockit import convert, convert_file

result = convert_file("report.pdf")              # 경로에서
result = convert(data, "report.pdf")             # 바이트에서 (파일명은 힌트일 뿐)

print(result.text)
print(result.char_count, result.exceeded)        # 출력 크기와, 제한에 걸려 멈췄는지 여부
```

`convert`는 동기 방식이고, 오프라인으로 동작하며, 같은 입력에 항상 같은 결과를 냅니다(유일한 예외: LibreOffice가 설치되어 있으면
`.doc`와 `.ppt`는 로컬 LibreOffice 프로세스를 실행합니다). 그림은 `result.images`에 모이고, 본문에는 그림이 있던 자리마다
`[Image]` 자리표시자가 남습니다.

### 검색용으로 나누기

```python
for chunk in result.chunks(1000):                # 최대 1,000자 조각
    print(chunk.path, chunk.text)                # 조각이 속한 제목들. 표 조각에는 표 머리글이 붙습니다

for item in result.outline():                    # 제목과 표, 그리고 result.text 안의 위치
    print(item.kind, item.level, item.title)
```

조각은 페이지, 슬라이드, 시트의 경계를 넘지 않으며 어디에 있는지 알려 줍니다. [docs/options.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/options.md#chunks-for-search)를 참고하세요.

### 비전 모델로 이미지 설명하기

```python
from opendockit import AnthropicImageDescriber, GeminiImageDescriber, OpenAIImageDescriber, aconvert

result = await aconvert(data, "report.pdf", describer=OpenAIImageDescriber())      # OPENAI_API_KEY를 읽음
result = await aconvert(data, "report.pdf", describer=AnthropicImageDescriber())   # ANTHROPIC_API_KEY를 읽음
result = await aconvert(data, "report.pdf", describer=GeminiImageDescriber())      # GEMINI_API_KEY를 읽음
```

차트는 데이터 표가 되고, 다이어그램은 목록이 되고, 스캔된 페이지는 글자로 옮겨지며, 장식용 이미지는 빠집니다.
셋은 GPT, Claude, Gemini로 같은 일을 합니다. 쓰는 쪽의 추가 기능만 설치하면 되고, `image_describer("gemini")`는
이름으로 하나를 고릅니다. `transcribe=True`를 주면 셋 모두 요약 없이 그림 속 글자만 읽습니다.
`OpenAIImageDescriber(model)`에는 어떤 LangChain 채팅 모델이든 넣을 수 있고, `async describe(image) -> str`
메서드만 있으면 무엇이든 설명기로 쓸 수 있습니다. [docs/images.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/images.md)를 참고하세요.

### 비전 모델로 PDF 표와 제목 바로잡기

선이 없는 표와 본문처럼 생긴 제목은 규칙만으로 읽기 가장 어려운 부분입니다. 원할 때만 켜면, 비전 모델이 페이지를 보고 바로잡습니다.

```python
from opendockit import OpenAIRefiner, aconvert

result = await aconvert(data, "report.pdf", refiner=OpenAIRefiner())   # 또는 AnthropicRefiner, GeminiRefiner
```

모델은 페이지에 있는 글자를 배치하고 어느 줄이 제목인지만 정합니다. 단어나 숫자가 하나라도 빠지거나 더해지거나 바뀐 수정은 버립니다. 글자가 있는 페이지마다
한 번, 문서마다 한 번 호출하고, 그 페이지는 제공사로 전송됩니다. 개발에 쓰지 않은 웹 PDF와 한국 기관 PDF 244개 가운데서 제목을 찾은 점수(F1)가
각각 0.68에서 0.88로, 0.71에서 0.85로 올랐고, 웹 PDF의 표 점수(TEDS)는 0.72에서 0.85로 올랐습니다.
[docs/refine.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/refine.md)를 참고하세요.

### 서버에서 사용하기

```python
from opendockit import ConversionError, IsolatedConverter

async with IsolatedConverter(workers=2) as converter:      # 기본값: 파일당 2 GB, 2분
    try:
        result = await converter.convert(data, filename)
    except ConversionError as exc:
        print(exc.code, exc)                               # 고정된 코드 + 사용자에게 그대로 보여 줘도 되는 메시지
```

문제 있는 파일 하나는 워커 하나만 끝낼 뿐, 서버와 다음 업로드는 계속 동작합니다. 워커는 스크립트의 메인 모듈을
실행하지 않습니다. 그래도 이 코드는 `if __name__ == "__main__":` 아래에 두는 편이 안전합니다.
[docs/server.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/server.md)를 참고하세요.

### 명령줄

```bash
opendockit report.pdf                 # Markdown은 표준 출력, 경고는 표준 오류로
opendockit report.pdf --json          # 섹션, 메타데이터, 경고, 이미지
opendockit report.pdf --count         # 글자 수만
opendockit report.pdf -o report.md    # 파일로 바로 저장 (UTF-8, Windows PowerShell에서는 이 방법으로)
opendockit documents/ -o results/     # 폴더 안의 문서를 모두 변환해 파일별로 저장, 실패한 파일은 끝에 정리
opendockit report.pdf --max-chars none --no-images   # 변환 옵션 (opendockit --help, docs/options.md)
opendockit scan.pdf --describe        # 비전 모델로 이미지 설명 (OPENAI_API_KEY 사용)
opendockit scan.pdf --describe --provider gemini   # 또는 anthropic: Gemini (GEMINI_API_KEY), Claude (ANTHROPIC_API_KEY)
opendockit scan.pdf --transcribe      # 설명 없이 이미지 속 글자만 (--provider도 함께 쓸 수 있음)
opendockit report.pdf --refine-tables --refine-headings   # 비전 모델로 PDF의 표와 제목 바로잡기
```

### LangChain, LlamaIndex, MCP

```python
from opendockit.integrations.langchain import OpenDocKitLoader
from opendockit.integrations.llama_index import OpenDocKitReader

docs = OpenDocKitLoader("report.pdf", mode="sections").load()       # 페이지 / 슬라이드 / 시트마다 Document 하나
docs = OpenDocKitReader(mode="sections").load_data("report.pdf")
docs = OpenDocKitLoader("report.pdf", mode="chunks").load()         # 검색용 조각: 조각마다 제목이, 표에는 머리글이 붙음
```

```bash
opendockit-mcp --root ~/Documents     # MCP 서버: Claude, Cursor 등의 에이전트가 내 문서를 Markdown으로 읽음
```

미리 설치하지 않고 클라이언트가 서버를 직접 실행하게 하려면, 클라이언트의 MCP 설정에 다음을 추가합니다.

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

`mode="sections"`를 주면 페이지, 슬라이드, 시트가 각각 하나의 Document가 되고, 그 번호가 메타데이터에 들어 있어 출처 표기에 쓸 수 있습니다. `mode="chunks"`를 주면 바로 임베딩할 수 있는 조각이 나옵니다. 따로 정하지 않으면 최대 1,000자이고, 조각마다 상위 제목이 붙습니다([자르는 방식](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/options.md#chunks-for-search), 프레임워크 없이는 `result.chunks()`).
[docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md)를 참고하세요.

[![hyeonsang010716/OpenDocKit MCP server](https://glama.ai/mcp/servers/hyeonsang010716/OpenDocKit/badges/score.svg)](https://glama.ai/mcp/servers/hyeonsang010716/OpenDocKit)

### LightRAG

[LightRAG](https://github.com/HKUDS/LightRAG)는 둘이 함께 설치되어 있으면 파서 엔진 `opendockit`을 스스로 찾습니다. 코드는
필요 없고, 어떤 문서를 맡길지는 라우팅 규칙으로 정합니다.

```bash
pip install "opendockit[lightrag]"
export LIGHTRAG_PARSER="hwp:opendockit,hwpx:opendockit,doc:opendockit,ppt:opendockit,xls:opendockit"
```

이 규칙을 주면 LightRAG의 로컬 엔진이 읽지 못하는 한글 문서와 구형 Office 형식을 LightRAG가 받습니다. `pdf:opendockit`이나
`docx:opendockit`을 더하면 그 문서들도 표와 제목이 살아 있는 Markdown으로 들어갑니다.
[docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md#lightrag)를 참고하세요.

### Langflow

[Langflow](https://github.com/langflow-ai/langflow) 1.13 이상과 같은 환경에 설치하면 팔레트에 **OpenDocKit** 컴포넌트가
생깁니다. extra도 코드도 필요 없습니다.

```bash
pip install opendockit
```

Langflow의 File 컴포넌트가 받지 않는 HWP, HWPX, DOC, PPT, ODT, RTF, EPUB, 메일을 읽고, PPTX와 XLSX도 Docling 없이
읽습니다. 파일마다 별도 작업자 프로세스에서 변환합니다.
[docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md#langflow)를 참고하세요.

### Hermes Agent

OpenDocKit은 [Hermes Agent 플러그인 카탈로그](https://github.com/NousResearch/hermes-agent/tree/main/plugin-catalog)에 등록되어 있습니다. 이 카탈로그의 플러그인은 모두 Hermes
메인테이너가 검토하고 커밋 하나에 고정합니다.

```bash
hermes plugins install opendockit
hermes plugins enable opendockit
```

새 세션에서 내 컴퓨터에 있는 파일에 대해 물어보면 됩니다. 긴 문서는 페이지·슬라이드·시트 단위로 읽고, 문서를 어디에도
보내지 않으며 API 키도 필요 없습니다. 플러그인이 실행하는 것과 읽을 수 있는 폴더를 제한하는 방법은
[plugins/hermes-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/hermes-plugin/README.md)에 있습니다.

### Claude Code

이 저장소가 플러그인의 마켓플레이스입니다. 다음 한 줄로 설치합니다.

```text
/plugin install opendockit --marketplace hyeonsang010716/OpenDocKit
```

그다음 내 컴퓨터의 문서에 대해 Claude에게 물어보세요. Read 도구가 열지 못하는 Word, PowerPoint, Excel, HWP/HWPX 파일을 읽고,
긴 PDF는 페이지 단위로 읽습니다. 플러그인이 실행하는 것과 읽을 수 있는 폴더를 제한하는 방법은
[plugins/claude-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/claude-plugin/README.md)에 있습니다.

### OpenClaw

OpenDocKit은 OpenClaw의 스킬 저장소인 [ClawHub](https://clawhub.ai/hyeonsang010716/opendockit)에 스킬로 올라가 있습니다. ClawHub은 모든 버전을 공개 전에
검사합니다.

```bash
openclaw skills install @hyeonsang010716/opendockit
```

스킬에는 `opendockit` 명령이 필요합니다. `openclaw skills info opendockit`가 설치 방법(`uv tool install
opendockit==0.4.5`)을 보여 줍니다. 그다음 새 세션에서 내 컴퓨터의 파일에 대해 에이전트에게 물어보세요.
에이전트가 이 명령을 실행하고, 긴 문서는 나눠서 읽으며, API 키가 필요 없습니다. 스킬이 실행하는 것은
[plugins/openclaw-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/openclaw-plugin/README.md)에 있습니다.

### Dify

OpenDocKit은 [Dify Marketplace](https://marketplace.dify.ai/plugin/hyeonsang010716/opendockit)에 등록되어 있습니다. Dify 메인테이너의 검토를 거쳤습니다. 내 Dify에서 **Plugins**를
열고 Marketplace에서 OpenDocKit을 찾아 설치하세요. 그다음 Workflow나 Chatflow에서:

1. **Start** 노드에 **File** 변수를 추가합니다. HWP와 HWPX는 **Other file types**를 고르고 `.hwp`와 `.hwpx`를
   추가합니다.
2. **OpenDocKit → Convert to Markdown** 도구를 추가하고 파일을 넘깁니다.
3. LLM 노드에서 `text`를 쓰거나, 페이지·슬라이드·시트마다 하나씩 나오는 `documents`를 씁니다.

Dify는 HWP와 HWPX를 직접 읽지 못합니다. 파일은 내 Dify 안에서, 메모리와 시간 제한이 걸린 작업 프로세스에서 변환되며 API
키가 필요 없고 다른 곳으로 아무것도 보내지 않습니다. 출력과 한계는
[plugins/dify-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/dify-plugin/README.md)에 있습니다.

### Open WebUI

`opendockit-open-webui`는 Open WebUI의 **External** 콘텐츠 추출 엔진에 붙이는 문서 로더입니다. Open WebUI가 업로드된
파일을 모두 이 로더로 보내고, 페이지·슬라이드·시트마다 문서 하나씩을 색인합니다. PDF에서 온 인용은 해당 페이지를 표시하고
그 페이지를 엽니다. Open WebUI는 HWP와 HWPX를 직접 읽지 못합니다.

```bash
pip install "opendockit[open-webui]"
export OPENDOCKIT_OPEN_WEBUI_API_KEY=$(openssl rand -hex 32)
opendockit-open-webui --host 0.0.0.0     # then in Open WebUI: Documents → External, this URL and the same key
```

**Admin Settings → Documents**에서 **Content Extraction Engine**을 **External**로 바꾸고 로더의 URL과 같은 API 키를
넣으세요. 파일은 메모리와 시간 제한이 걸린 작업 프로세스에서 오프라인으로 변환됩니다. Docker Compose 설정, 제한과 오류는
[docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md#open-webui-document-loader)에 있습니다.

## 지원 형식

| 형식 | 섹션 단위 | 주요 기능 |
| --- | --- | --- |
| PDF | 페이지 | 다단과 일본어 세로쓰기의 읽기 순서, 선이 있는 표와 테두리 없는 표, 양식 필드 값, 글자 크기와 굵기로 추정한 제목, LaTeX 수식, 반복되는 머리글 · 바닥글 제거, 근거가 확실한 페이지의 각주 연결, 스캔 페이지는 비전 모델로 |
| DOCX | 문서 | 제목 스타일, 목록 번호, 병합 셀, 차트 → 표, SmartArt, 각주 · 미주, 수식 → LaTeX, 메모 |
| PPTX | 슬라이드 | 화면에 보이는 순서, 글머리 기호 수준, 표, 차트 → 표, SmartArt, 수식, 발표자 노트 |
| XLSX · XLS · Excel 2003 XML · CSV | 시트 | 한 시트 안의 여러 표, 병합 셀, 숫자 · 날짜 표시 형식, 차트, 셀 메모 |
| HWP · HWPX | 문서 | 개요 제목, 문단 번호, 병합 셀, 캡션, 각주, 수식 → LaTeX |
| ODT · ODS · ODP | 문서 / 시트 / 슬라이드 | 패키지를 직접 읽음: 제목, 목록, 병합 셀, 차트, 수식 → LaTeX, 발표자 노트 |
| RTF | 문서 | 내장 파서: 구형 코드 페이지(CP949), 병합 셀이 있는 표, 목록, 각주, 그림 |
| EPUB | 문서 | 읽는 순서대로의 장, 책에 포함된 그림, 메타데이터 |
| DOC · PPT | 문서 / 슬라이드 | LibreOffice가 설치되어 있으면 이를 통해 변환한 뒤 DOCX / PPTX처럼 읽음; 없으면 둘 다 Python으로 읽음 (글, 표, 제목, 목록, 주석, 강조, 그림) |
| HTML · MHTML | 문서 | rowspan/colspan이 있는 표, 레이아웃용 표 풀기, MathML → LaTeX, 숨겨진 요소 제거 |
| 이메일 (`.eml`, mbox) | 문서 | 헤더, HTML 또는 일반 텍스트 본문, 전달된 메시지, 일정 초대 |
| TXT · Markdown | 문서 | 인코딩 감지 (UTF-8, CP949, Shift_JIS, UTF-16, Windows-1252) |
| 이미지 | 문서 / 페이지 | JPEG, PNG, WebP, GIF, BMP, TIFF, AVIF, 그리고 `heic` 추가 기능으로 HEIC — 비전 모델이 설명 |

구형 `.doc`와 `.ppt`의 머리말·꼬리말과 차트는 LibreOffice가 설치되어 있어야 하고, 나머지는 모두 OpenDocKit이 직접 읽습니다. 형식별로
무엇을 복원하는지는 [docs/formats.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/formats.md)에,
무엇을 못 하는지는 [docs/limitations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md)에
숨김없이 적어 두었습니다.

## 다른 도구와의 비교

변환기 일곱 개에 같은 파일을 주고, 표준 GitHub 러너에서 돌렸습니다. 4코어, GPU 없음, API 키 없음. 요약하면 이렇습니다.

- **모든 형식을 잘 읽습니다.** 시험한 다섯 형식 모두에서 0.95 이상인 도구는 OpenDocKit뿐입니다.
- **아무도 준비할 수 없었던 PDF에서 최상위와 같은 수준입니다.** 상위 셋 가운데 모델을 싣지 않은 것은 OpenDocKit뿐입니다.
- **가볍고 튼튼합니다.** 설치 크기 105 MB, 공격용 파일 113개에서 죽거나 멈춘 적이 없습니다.

뒤지는 곳도 아래에 수치와 함께 적었습니다. 측정 방법과 모든 원본 결과, 다시 돌리는 방법은
[전체 보고서](https://github.com/hyeonsang010716/OpenDocKit/blob/main/benchmarks/README.md)에 있습니다.

|  | OpenDocKit | MarkItDown | Kreuzberg | Unstructured | Docling | kordoc | DocVortex |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **범위** | | | | | | | |
| 읽는 형식 수, 31개 중 | **26** | 19 | 22 | 24 | 22 | 11 | 16 |
| HWP와 HWPX | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ |
| **품질** | | | | | | | |
| 0.95 이상인 오피스·웹 형식 수, 5개 중 | **5** | 2 | 3 | 4 | 4 | 1 | 4 |
| 통과한 구조 검사, 49개 중 (우리가 만든 검사) | **49** | 31 | 29 | 12 | 37 | 22 | 35 |
| 실제 HWPX 파일 49개에서 빠뜨린 단어 | **40** | 못 읽음 | 못 읽음 | 못 읽음 | 못 읽음 | 915 | 못 읽음 |
| 아무도 준비할 수 없었던 PDF, 303개 | 0.804 | 0.646 | 0.689 | 0.664 | 0.804 | **0.806** | 0.787 |
| 공개 PDF 벤치마크, 200개 | 0.891 | 0.589 | 0.689 | 0.697 | 0.892 | **0.965** | 0.907 |
| **비용** | | | | | | | |
| 공개 PDF 200개에 걸린 초 | 35 | 50 | **4** | 56 | 1,402 | 850 | 30 |
| 새 라운드의 PDF 321개에 걸린 초 | 406 | 364 | **37** | 349 | 14,729 | 96 | 359 |
| 공개 PDF에서의 최대 메모리, MB | 220 | 309 | **79** | 2,129 | 3,029 | 1,242 | 167 |
| 설치 크기, MB | **105** | 337 | 5,792 | 6,763 | 6,000 | 670 | 259 |

### 모든 형식을 잘 읽습니다

<p align="center">
  <img alt="같은 문서 200개를 DOCX, ODT, RTF, HTML, EPUB로 읽고 정답과 비교한 점수: OpenDocKit은 다섯 형식 모두 0.99, 다른 도구는 모두 한 형식을 못 읽거나 한 형식에서 0.95 아래"
       src="https://github.com/hyeonsang010716/OpenDocKit/raw/main/benchmarks/charts/formats-scored.svg" width="720">
</p>

공개 벤치마크의 문서 200개를 DOCX, ODT, RTF, HTML, EPUB로 만들어 그 벤치마크의 정답으로 채점했습니다. OpenDocKit은
다섯 형식 모두 0.99입니다. 다른 도구는 모두 한 형식을 아예 읽지 못하거나 한 형식에서 0.95 아래로 떨어집니다.

- **구조가 남습니다.** "병합된 칸이 자기 행에 붙어 있는가" 같은 검사 49개를 OpenDocKit은 모두 통과합니다. 다음 도구는
  37개입니다. 이 검사는 우리가 만들었고, 그것이 무엇을 뜻하는지는 보고서에 적었습니다.
- **Word와 LibreOffice로 만든 PDF.** 두 프로그램은 PDF를 저장할 때 제목과 표를 태그로 함께 적고, OpenDocKit은 그 태그를
  읽습니다. 같은 문서 200개를 태그 있는 PDF로 저장하면 OpenDocKit 0.979, DocVortex 0.969, kordoc 0.931, Docling
  0.916입니다.
- **한국어 오피스 문서.** HWP와 HWPX를 읽는 도구는 OpenDocKit과 kordoc뿐입니다. 실제 HWPX 파일 49개의 단어 32,166개 중
  OpenDocKit은 40개, kordoc은 915개를 빠뜨립니다. 읽는 형식은 OpenDocKit 26개, kordoc 11개입니다.

### 미리 공부할 수 없는 시험

공개 벤치마크는 문서와 정답이 모두 공개되어 있어서, 변환기를 거기에 맞춰 다듬을 수 있습니다. 이 라운드는 그럴 수
없습니다. 공개 웹의 PDF 8,410,703개 가운데, 라운드를 예고한 시점에는 아직 존재하지 않던 난수로 문서를 뽑았습니다.
정답은 문서 자체의 태그에서 가져왔고, 그 태그는 어느 도구에도 보여 주지 않았습니다. 점수는 모든 도구가 텍스트를
돌려준 문서 303개 기준이며, [규칙과 모든 라운드](https://github.com/hyeonsang010716/OpenDocKit/blob/main/benchmarks/ROUNDS.md)는 공개되어 있습니다.

<p align="center">
  <img alt="공개 PDF 벤치마크와 새 라운드의 종합 점수: kordoc 0.965와 0.806, OpenDocKit 0.891과 0.804, Docling 0.892와 0.804, DocVortex 0.907과 0.787"
       src="https://github.com/hyeonsang010716/OpenDocKit/raw/main/benchmarks/charts/fresh-round.svg" width="720">
</p>

- **최상위와 같은 수준.** kordoc 0.806, OpenDocKit 0.804, Docling 0.804. 이 표본으로는 셋을 가를 수 없습니다.
  셋 가운데 모델을 싣지 않은 것은 OpenDocKit뿐입니다.
- **공개 벤치마크의 우위는 이어지지 않습니다.** 공개 벤치마크에서는 kordoc이 OpenDocKit보다 0.074, DocVortex가
  0.016 높습니다. 여기서는 kordoc이 같은 수준이고 DocVortex는 0.017 낮습니다. 두 도구 모두 공개 문서를 곁에 두고
  개발되었습니다([kordoc](https://github.com/chrisryugj/kordoc/blob/main/docs/benchmarks.md),
  [DocVortex](https://github.com/myhloli/DocVortex/tree/main/tests/unittest/pdfs/flash_review_20261003)).
- **매번 답을 돌려주었습니다.** 라운드에서 뽑은 문서는 모두 621개입니다. OpenDocKit, MarkItDown, Kreuzberg는 전부
  텍스트를 돌려주었고, DocVortex는 47개, Docling은 27개에서 아무것도 돌려주지 못했습니다.

이 라운드의 문서는 태그와 함께 저장된 오피스 문서입니다. 스캔은 없고 병합된 칸도 드뭅니다. 라운드가 보여 주지 못하는 것은 보고서에 적었습니다.

### 가볍고 튼튼합니다

- **105 MB, 모델 없음, GPU 없음.** 다른 도구의 설치 크기는 259 MB에서 6,763 MB입니다.
- **누가 올렸는지 모르는 파일을 전제로 만들었습니다.** 퍼저가 찾은 파일과 공격용 파일 113개에서 한 번도 죽거나 멈추지
  않았고, 가장 큰 프로세스가 97 MB였습니다. 그중 한 파일은 다른 도구 2개의 메모리를 6 GB 넘게 끌어올렸습니다.

### 뒤지는 곳

- **공개 PDF 벤치마크.** kordoc 0.965, DocVortex 0.907이고 OpenDocKit은 0.891입니다. 거기서 가장 약한 점수는
  표입니다(0.831, kordoc 0.981).
- **새 라운드의 표, 제목, 속도.** 표는 kordoc이(0.636 대 0.580), 제목은 Docling이(0.487 대 0.439) 더 높습니다.
  라운드의 PDF 321개를 kordoc은 96초에 읽었고 OpenDocKit은 406초가 걸렸습니다.
- **OCR 없음.** 스캔과 이미지는 직접 연결하는 비전 모델(OpenAI, Claude, Gemini)이 필요합니다.
- **그 밖에.** Kreuzberg가 훨씬 빠르고, DOCX와 ODT는 Unstructured가 0.996으로 OpenDocKit의 0.992보다 높으며,
  옛 `.doc`와 `.ppt`의 머리말·꼬리말과 차트는 LibreOffice가 있어야 읽습니다.

## 예제

[`examples/`](https://github.com/hyeonsang010716/OpenDocKit/tree/main/examples/)에는 형식마다 샘플 문서 하나와,
OpenDocKit이 그 문서에서 만들어 낸 Markdown이 비전 모델을 쓴 경우와 쓰지 않은 경우로 나뉘어 들어 있습니다.
설치하기 전에 출력을 직접 보고 판단할 수 있습니다.

## 문서

아래 문서는 영어로 작성되어 있습니다.

| | |
| --- | --- |
| [형식](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/formats.md) | 형식별로 무엇을 추출하고 어떻게 표현하는지 |
| [옵션](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/options.md) | `ConvertOptions`, 제목 목록과 검색용 조각, 경고 코드, 명령줄, 예외, 오류 코드 |
| [이미지](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/images.md) | 추출, 필터링, 비전 모델, 직접 만드는 설명기 |
| [비전 모델로 표와 제목 바로잡기](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/refine.md) | PDF 표와 제목 수정: 도움이 되는 경우, 모델, 비용, 검사 |
| [서버에서 실행하기](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/server.md) | `IsolatedConverter`, 자원 제한, 글자 수 예산 |
| [연동](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md) | LangChain, LlamaIndex, LightRAG, Langflow, MCP 서버, Hermes Agent, Claude Code, OpenClaw, Dify, Open WebUI |
| [연동 가이드](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integration-guide.md) | 업로드 화면에서 사용자에게 알려야 할 것 |
| [설계](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/design.md) | 왜 이렇게 만들었고 어떻게 검증했는지 |
| [한계](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md) | 알려진 한계를 있는 그대로 |
| [결정 기록](https://github.com/hyeonsang010716/OpenDocKit/tree/main/docs/decisions/) | 의도적으로 내린 모든 절충과, 그것을 고정하는 테스트 |

## 기여

기여를 환영합니다. 문제를 재현하는 최소한의 문서가 첨부된 버그 리포트가 특히 큰 도움이 됩니다.
[CONTRIBUTING.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/CONTRIBUTING.md)부터 읽어 주세요.

```bash
git clone https://github.com/hyeonsang010716/OpenDocKit.git && cd OpenDocKit
uv sync
uv run pytest -n auto -m "not timing"   # 테스트 대부분을 병렬로
uv run pytest -m timing                  # 시간을 재는 테스트를 하나씩
uv run ruff check
```

## 라이선스

[MIT](https://github.com/hyeonsang010716/OpenDocKit/blob/main/LICENSE)

---

이 문서는 [README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/README.md)의 한국어 번역입니다.
내용이 서로 다르면 영어판이 기준입니다.
