# Image handling

OpenDocKit extracts the pictures, charts and scanned pages inside a document, filters and normalizes them, and — when you pass a describer — has a vision model turn them into text that is put back at the place where the image was. This page covers what is extracted per format, what is filtered out, how images are normalized, how to cap cost, what the model is asked, what the output looks like, and how failures are handled. Design notes are in [decisions/images.md](decisions/images.md).

## Pipeline

```
extractor ──(original bytes + placeholder ⟦IMG:<key>:n⟧)──> converter ──(filter, normalize)──> result.images ──> describer (vision model) ──> filled in place
```

Conversion and description are separate steps. Without a describer, `convert(data, filename)` never calls a vision model: images are returned in `result.images` and the text only contains `[Image]` or `[Image: alt text]`.

```python
from opendockit import OpenAIImageDescriber, aconvert, convert, describe_images

# One step
result = await aconvert(data, "report.hwp", describer=OpenAIImageDescriber())

# Two steps: convert now, describe later
result = convert(data, "report.hwp")
result = await describe_images(result, OpenAIImageDescriber())
```

There are three built-in describers, one for each provider; each needs its own optional extra and reads its own key:

| Describer | Extra | Key | Default model |
| --- | --- | --- | --- |
| `OpenAIImageDescriber()` | `opendockit[openai]` | `OPENAI_API_KEY` | `gpt-5.6-terra` |
| `AnthropicImageDescriber()` | `opendockit[anthropic]` | `ANTHROPIC_API_KEY` | `claude-opus-5-5` |
| `GeminiImageDescriber()` | `opendockit[gemini]` | `GEMINI_API_KEY` | `gemini-4-hydrogen` |

`image_describer("gemini")` gives one by the name of its provider (`"openai"`, `"anthropic"`, `"gemini"`), and all three ask the same
questions and treat the answers the same way (the second look at a picture called empty, tiles for very long pictures). The
rest of this paragraph is about the first. It needs the optional extra, `pip install "opendockit[openai]"`. `OpenAIImageDescriber()` reads `OPENAI_API_KEY` from the environment; `OpenAIImageDescriber(model)` accepts any LangChain chat model you have already built. Its parameters are listed in [options.md](options.md#openaiimagedescriber). On the command line, `opendockit file.hwp --describe [--provider NAME] [--model NAME]` does the same, and `--transcribe` in place of `--describe` reads only the text ([below](#text-only-transcribe)).

## Which images are extracted

| Format | Images extracted |
| --- | --- |
| PDF | Pages without text (scans), and pages of a scanned document whose text layer has no real body text (no Hangul and only sparse characters), are rendered as a **whole page** for OCR. On other pages the **picture regions are cropped** from the rendered page |
| DOCX | Pictures in the body, inside tables and in text boxes (`a:blip`, legacy `v:imagedata`), with their alt text (`descr`) |
| PPTX | Picture shapes and picture placeholders (including those inside groups) |
| XLSX, XLS | Pictures attached to a sheet (placed after the table) |
| HWP, HWPX | Pictures in the body, inside tables and in grouped objects (`BinData`) |
| ODT, ODS, ODP | Pictures stored in the package or written inline (`office:binary-data`), with their title or description as alt text; in a sheet they follow the table. Linked pictures are never fetched |
| RTF | The data of every `\pict` group (PNG, JPEG; WMF and EMF stay placeholders, unless they only wrap a bitmap), where the picture stands. The copy kept for old readers (`\nonshppict`) is skipped |
| EPUB | Pictures stored in the book and shown by a chapter, up to 20 MB each and 64 MB per book. SVG pictures and remote pictures keep only their alt text |
| DOC, PPT | As DOCX and PPTX, from the file LibreOffice converts them to. Without LibreOffice: in a `.ppt` the pictures of a slide in the order of its shapes, also one that fills a shape; in a `.doc` those in the line and those anchored in the text, after their paragraph, not those of headers, footers and notes, nor any of a Word 6.0 / 95 or PowerPoint 95 file |
| HTML | Pictures embedded as `data:` URIs, and picture parts saved inside MHTML. **External URLs are never fetched** (SSRF prevention) — only the alt text is kept |
| MD | Pictures embedded as `![alt](data:image/…;base64,…)` or `<img src="data:image/…;base64,…" alt="alt">`. Inside code blocks and inline code they are left untouched, whether line endings are LF, CRLF or CR. Non-base64 data: URIs and SVG keep only the alt text, as in HTML. External URLs are never fetched |
| Image files | JPG, PNG, WEBP, GIF, BMP, TIFF, AVIF and HEIC uploaded on their own (HEIC/HEIF needs `pip install "opendockit[heic]"`; without it such a file is rejected with `unsupported_format` and the install hint). A multi-page TIFF (fax or scan bundle) gives one image per page, up to 1,000 pages. When the pixel total of the pages exceeds about 1.79 billion (about 200 color A4 pages at 300 dpi), only the leading pages are read and a warning is added |

## Filtering before the vision model

The following are not sent to the vision model:

- images whose short side is under 64 px (icons, bullets);
- images with an aspect ratio above 20:1 whose short side is under 256 px (divider lines);
- a picture repeated 3 or more times in the document (logos, backgrounds);
- duplicates of an identical picture. Below the repetition threshold, the picture is described once and the same description is inserted at every place it appears.

The thresholds are `min_image_side` and `repeated_image_threshold` in [`ConvertOptions`](options.md).

## Normalization

- Every image is re-encoded as PNG (when it has transparency) or JPEG and its long side is reduced to 2048 px (`image_max_side`). OpenAI downsizes images anyway, so anything larger only slows the upload.
- An 8-bit RGBA PNG that needs no change (within the long side, not turned, not animated) is passed on as its own file rather than compressed again, with its text, EXIF and XMP chunks removed and its colour profile written as a re-encoded one writes it — the same pixels and the same metadata left out as a re-encoded one, without most of the cost. A file with anything unusual in it (data in the end chunk or past the rows of the picture, a second, unreadable or misplaced colour profile) is re-encoded instead.
- EXIF rotation is corrected.
- The prepared pictures of one document take at most `max_uncompressed_bytes` (500 MB by default) together. A picture can grow far beyond its file when re-encoded; pictures past the bound keep their `[Image]` placeholder (scanned pages are prepared first) and a warning is added.
- A picture inside a document is read only when it is one of the raster formats decoded in this process (JPEG, PNG, GIF, BMP, TIFF, WEBP, AVIF, HEIC with the extra, ICO, JPEG 2000, PCX, PPM) or a WMF or EMF that only wraps such a bitmap, as Office wrote many pasted photos and screenshots; anything else — EPS, WMF / EMF, and rare formats such as TGA or PSD — keeps its `[Image]` placeholder. A WMF or EMF
  without alt text gets the text drawn in it instead: `[Image: Membership 2011]` (the labels of a chart, the boxes of a
  diagram, the caption of an object shown as an icon).
- A JPEG larger than about 179 million pixels is decoded at reduced size; a progressive JPEG of that size is refused as too large, because its decoder needs the memory of the whole picture.
- Very long images such as product detail pages and long screen captures (long side > short side × 4 and long side > 4096 px) lose their text when shrunk as a whole. For these, tiles cut along the long side are also produced (`DocumentImage.tiles`, up to 8), and the built-in describers send them in order within a single query.

## Cost cap

By default there is no limit: every image is described (a scanned PDF costs one call per page). To bound cost, set `max_images` to a number. When there are more images than the cap, whole-page images of scanned pages are chosen first (they are the only content of their page); the rest stay as `[Image]` placeholders and a warning is added.

## Prompts by image kind

The instruction depends on the kind of image (`ImageKind`, in `describe.py`).

- **Figure** (a picture inside a document): a one-line summary first; text is transcribed verbatim; a chart becomes a table of its values; a diagram is described by its connections.
  - If the picture is decoration such as a logo, the model answers `SKIP` and the picture is removed from the text. However, if the author supplied alt text, it stays as `[Image: alt text]`.
  - When a "no information" answer comes back (`SKIP`, `(illegible)`, "empty image"), one more confirmation query that only transcribes text is sent, and the picture is removed only when both find nothing. Real models occasionally answer "illegible" for a picture of perfectly clear text. Only in this case is there one extra call.
  - If the first answer was a description that did read the picture (it overlaps with the text transcribed by the confirmation query), the first answer is kept; text that the first answer lacks is appended after it.
- **Office auto-generated alt text** ("…이(가) 표시된 사진 / 자동 생성된 설명", "Description automatically generated") is not treated as author alt text: it is neither sent to the describer nor left in the text.
- **Scanned page**: the content is transcribed in full.
- **Standalone image file**: description and text transcription together.
- **Context**: the 400 characters of body text just before the picture, and the alt text, are sent along as context.

## Text only (`transcribe`)

A describer made with `transcribe=True` (`OpenAIImageDescriber(transcribe=True)`, `image_describer("gemini", transcribe=True)`,
`opendockit file --transcribe`) asks a different question of a picture inside a document and of an uploaded picture: the
letters and numbers in it, in reading order, one line of the picture per line, and nothing else.

| | Described (the default) | Transcribed |
| --- | --- | --- |
| A chart | A summary line, then its title, axes, legend and values as a table | The letters on it, line by line |
| A table in a picture | A Markdown table | The text of its cells, line by line |
| A photo without text | What it shows, in the document's context | Removed, like a decoration (its alt text stays) |
| A scanned page | Transcribed in its structure | The same |
| Context and alt text | Sent with the picture | Not sent |

Choose it when the text must hold only what the document itself says: a description adds words that are true of the
picture and stand nowhere in it. On the benchmark of [evals/README.md](../evals/README.md#pictures-read-by-a-vision-model-2026-11-29)
the transcription raises the score and the description lowers it for that reason, which says what each is, not which is
better: a search for what a chart shows needs the description.

- For a picture without text the model is asked to answer with one word no picture holds (`describe.NO_TEXT`), and the picture is taken to be without text only when it answers that word and nothing else twice (one more call for such a picture). The word is never written into the document: an answer that holds it beside other words is no answer. Whether an answer in ordinary words says "no text" or is the text of the picture cannot be told (`NONE` heads a legend, "no text" stands in a form), so it is not guessed.
- Text read in the second answer is the text. When the two answers disagree otherwise (text or a claim of emptiness in one and no text in the other, or "illegible" twice), the picture is a failed one: its placeholder stays, a warning is added and the next call asks again.
- A sentence the model writes against the instruction ("The image is blank.") is written as the picture's text when it comes twice. `gemini-4-hydrogen` wrote none for the 122 pictures of the benchmark.
- An uploaded picture without text is the whole document: it keeps its `[Image]` placeholder and gets the warning of a failed picture.
- A picture whose whole text is one word of emptiness (`NONE`, `Blank`, `Skip`, `Illegible`) is a failed picture on every call: it is not told from a model's claim, and is not removed on it.
- A picture whose whole text is marks without a letter or a digit (a tick, an arrow, `?`) is removed as one without content, as it is when described.
- The output has the same shape as a description (below): `> [Image] first line`, then the other lines.

## Output shape

- A picture is inserted as a `> [Image] summary` block quote.
- A picture inside a table cell is folded onto one line (`[Image] …<br>…`).
- A scanned page is inserted as body text, marked with `<!-- Text read from image -->`.

## Failure and retry

**Conversion succeeds even when description fails.** An image whose vision-model call failed is left as its placeholder text and a warning is added (`DocumentImage.failed` is set). Calling `await describe_images(result, describer)` again on the returned result retries **only the failed images**, and the warning disappears once they succeed.

**An answer that was cut off is kept, with a warning.** When the model ends its answer before it is complete — its limit on the
length of an answer, or a filter in the middle of it — the text it gave stays in the document, `DocumentImage.cut_short` is
set and the result has a warning (code `descriptions_cut`). Such a picture is not asked about again: the same limit would
cut the same answer. An answer cut by a limit you set on a LangChain model of your own (`max_tokens`) is whole with a higher
one: convert again with it, or set `description` to `None` on that image and call `describe_images` with it.
`AnthropicImageDescriber` always allows 16,000 tokens and `GeminiImageDescriber` what its model allows by default; another
model or provider is the way there, and for an answer stopped by a filter. What ended the answer is read from what the
provider reports, for a LangChain model from `response_metadata`; a describer of your own has no way to report it.

Description also respects the character limit: after each image finishes the length is counted again, and the remaining calls are cancelled once the limit is certainly exceeded. See [server.md](server.md#character-limit).

**Other OpenAI-compatible endpoints.** `OpenAIImageDescriber()` builds a `langchain_openai.ChatOpenAI`, which reads
`OPENAI_API_KEY` and `OPENAI_BASE_URL`. Pointing `OPENAI_BASE_URL` at an Azure OpenAI `https://<resource>.openai.azure.com/openai/v1/`
endpoint with the Azure key works without code changes (that is how the live tests were run); `model_name` is then the Azure
deployment name. For anything else, build the chat model yourself and pass it in: `OpenAIImageDescriber(model)`.

**Anthropic and Google.** `AnthropicImageDescriber()` calls Claude through Anthropic's own SDK and `GeminiImageDescriber()`
calls Gemini through Google's `google-genai`; neither goes through LangChain. Each takes a client you built yourself as its
first argument (`anthropic.AsyncAnthropic`, or the client of a cloud platform with the same `messages.create`;
`google.genai.Client`) and then uses it as it is and does not close it. An answer Claude declined to give, and an answer of
Gemini without text, are failures of that picture (a warning, asked again on the next call), not pictures without content.
So is a picture the provider refuses for its size: a prepared picture is at most 2048 px on its long side, which is a
few hundred kilobytes for most, but a PNG with transparency is passed on as it is and can exceed a provider's limit for
one picture. `max_retries` counts the attempts after an answer of the server (429, 5xx); Google's SDK does not try
again after a timeout, the other two do. With an Anthropic client of your own left at the SDK's default timeout, the
SDK refuses to send a request without streaming to a model it limits to 8,192 tokens of answer (`claude-opus-4-0`, and
Opus 4.1 by its Bedrock and Vertex names): give that client a timeout.

**Setup problems look like failures too.** Because every failed call is reported as a warning on that image, a missing
`opendockit[openai]` extra or a missing `OPENAI_API_KEY` also shows up only as "could not be described". Call
`OpenAIImageDescriber().check()` once at startup (inside a running event loop) to make such a problem raise immediately;
the other two describers have the same method.
The `opendockit --describe` command does this and exits with an error message.

## Using another vision model

Implement the `ImageDescriber` protocol and pass it as `describer`:

```python
from opendockit import DocumentImage, aconvert

class MyDescriber:
    async def describe(self, image: DocumentImage) -> str:
        ...  # image.data, image.mime_type, image.kind, image.alt, image.context, image.tiles

result = await aconvert(data, "report.pdf", describer=MyDescriber())
```

## Privacy

> Images inside documents — including scanned ID cards and signatures — are sent to OpenAI (or to whichever model your describer calls). If your service handles sensitive documents, check your operating policy first.
