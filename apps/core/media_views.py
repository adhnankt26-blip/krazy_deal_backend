import mimetypes
import os
import re

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse
from django.views.static import serve

_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


def _file_chunk_iterator(path: str, offset: int, length: int, chunk_size: int = 8192):
    with open(path, "rb") as f:
        f.seek(offset)
        remaining = length
        while remaining > 0:
            read_size = min(chunk_size, remaining)
            data = f.read(read_size)
            if not data:
                break
            remaining -= len(data)
            yield data


def serve_media_with_range(request, path: str):
    """Serve media files with HTTP Range (206 Partial Content) support for mobile video playback."""
    media_root = os.path.abspath(str(settings.MEDIA_ROOT))
    safe_path = os.path.abspath(os.path.join(media_root, path.lstrip("/")))
    if not safe_path.startswith(media_root + os.sep) and safe_path != media_root:
        raise Http404("Invalid media path.")

    if not os.path.isfile(safe_path):
        return serve(request, path, document_root=settings.MEDIA_ROOT)

    content_type, _ = mimetypes.guess_type(safe_path)
    content_type = content_type or "application/octet-stream"
    file_size = os.path.getsize(safe_path)
    range_header = request.META.get("HTTP_RANGE", "").strip()

    if range_header:
        match = _RANGE_RE.match(range_header)
        if match:
            start_str, end_str = match.groups()
            start = int(start_str) if start_str else 0
            end = int(end_str) if end_str else file_size - 1
            if start >= file_size or end < start:
                resp = HttpResponse(status=416)
                resp["Content-Range"] = f"bytes */{file_size}"
                return resp
            end = min(end, file_size - 1)
            length = end - start + 1
            resp = StreamingHttpResponse(
                _file_chunk_iterator(safe_path, start, length),
                status=206,
                content_type=content_type,
            )
            resp["Content-Length"] = str(length)
            resp["Content-Range"] = f"bytes {start}-{end}/{file_size}"
            resp["Accept-Ranges"] = "bytes"
            return resp

    resp = FileResponse(open(safe_path, "rb"), content_type=content_type)
    resp["Content-Length"] = str(file_size)
    resp["Accept-Ranges"] = "bytes"
    return resp
