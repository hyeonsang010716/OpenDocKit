"""Convert an uploaded document into a Markdown string ready for LLM input.

    from opendockit import OpenAIImageDescriber, aconvert
    result = await aconvert(data, "report.hwp", describer=OpenAIImageDescriber())
    result.text        # Markdown to feed to the LLM (images are filled in with vision-model descriptions)
    result.sections    # per page / slide / sheet (for chunking and source attribution)
    result.chunks()    # the text cut for search, each piece under its headings; result.outline() lists the headings and tables
    result.images      # the extracted images and their descriptions
    result.char_count  # number of characters (picture descriptions included); the basis for upload limits
    result.exceeded    # whether the conversion stopped because the text went over the character limit (500,000 by default)
    result.warnings    # limit exceeded, scanned pages, extension mismatch, and so on (warning_details: with code and pages)

On a server, convert in a worker process with `IsolatedConverter` (so one file's runaway memory or time does not spread to
the server). With `convert` (synchronous) alone, the images are collected in `result.images` and the body keeps only placeholder text.
"""

from importlib.metadata import PackageNotFoundError, version

from opendockit.converter import aconvert, convert, convert_file, render
from opendockit.describe import (
    AnthropicImageDescriber,
    GeminiImageDescriber,
    ImageDescriber,
    OpenAIImageDescriber,
    describe_images,
    image_describer,
)
from opendockit.detect import IMAGE_EXTENSIONS, SUPPORTED_EXTENSIONS, detect_format
from opendockit.exceptions import (
    ConversionError,
    CorruptedDocumentError,
    DocumentTooLargeError,
    EncryptedDocumentError,
    UnsupportedFormatError,
)
from opendockit.isolated import TOO_COMPLEX_MESSAGE, IsolatedConverter, convert_file_isolated, convert_isolated
from opendockit.models import (
    Chunk,
    ConversionResult,
    ConvertOptions,
    DocumentFormat,
    DocumentImage,
    ImageKind,
    OutlineItem,
    Section,
    SectionKind,
    WarningDetail,
)


try:
    __version__ = version("opendockit")
except PackageNotFoundError:  # running from a source tree that was never installed
    __version__ = "0.0.0"

__all__ = [
    "AnthropicImageDescriber",
    "Chunk",
    "ConversionError",
    "ConversionResult",
    "ConvertOptions",
    "CorruptedDocumentError",
    "DocumentFormat",
    "DocumentImage",
    "DocumentTooLargeError",
    "EncryptedDocumentError",
    "GeminiImageDescriber",
    "IMAGE_EXTENSIONS",
    "ImageDescriber",
    "ImageKind",
    "IsolatedConverter",
    "OpenAIImageDescriber",
    "OutlineItem",
    "SUPPORTED_EXTENSIONS",
    "Section",
    "SectionKind",
    "WarningDetail",
    "TOO_COMPLEX_MESSAGE",
    "UnsupportedFormatError",
    "__version__",
    "aconvert",
    "convert",
    "convert_file",
    "convert_file_isolated",
    "convert_isolated",
    "describe_images",
    "detect_format",
    "image_describer",
    "render",
]
