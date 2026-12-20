from io import BytesIO

from rest_framework.exceptions import ParseError
from rest_framework.parsers import JSONParser


class RequestJSONParser(JSONParser):
    # Even 4,000 Unicode code points escaped as surrogate pairs fit within 64 KiB.
    max_bytes = 64 * 1024

    def parse(self, stream, media_type=None, parser_context=None):
        data = stream.read(self.max_bytes + 1)
        if len(data) > self.max_bytes:
            raise ParseError("The request body exceeds 64 KiB.")
        try:
            return super().parse(BytesIO(data), media_type, parser_context)
        except RecursionError:
            raise ParseError("The JSON is nested too deeply.") from None
