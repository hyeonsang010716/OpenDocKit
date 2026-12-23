from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from tools.conversion import chunk_length, convert_upload, upload_name


class ConvertDocumentTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:
        file = tool_parameters["file"]
        # Before the file is fetched and converted; absent in a workflow saved before the setting existed
        max_length = chunk_length(tool_parameters.get("chunk_length"))
        name = upload_name(file.filename, file.extension)
        converted = convert_upload(file.blob, name, max_length)

        yield self.create_text_message(converted.text)
        yield self.create_variable_message("documents", converted.documents)
        yield self.create_variable_message("warnings", converted.warnings)
        yield self.create_variable_message("partial", converted.partial)
