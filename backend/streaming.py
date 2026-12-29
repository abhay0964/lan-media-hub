from __future__ import annotations

import mimetypes
from email.message import Message
from pathlib import Path
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from flask import Response, abort, request, send_file, stream_with_context
from werkzeug.utils import secure_filename

from backend.media_manager import category_for, get_media
from backend.remote_fetch import RemoteFetchError, open_public_url


def stream_media(media_id: int):
    row = get_media(media_id)
    if not row:
        abort(404, description="Media item not found.")
    path = Path(row["path"]).resolve()
    if not path.is_file():
        abort(404, description="The media file is missing from storage.")
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    response = send_file(
        path,
        mimetype=mime,
        as_attachment=False,
        download_name=path.name,
        conditional=True,
        etag=True,
        max_age=0,
    )
    response.headers["Accept-Ranges"] = "bytes"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def stream_remote(url: str):
    range_header = request.headers.get("Range")
    if_range = request.headers.get("If-Range")
    response, connection, final_url = open_public_url(url, range_header, if_range)
    if response.status not in {200, 206}:
        status = response.status
        response.close()
        connection.close()
        raise RemoteFetchError(f"The remote server returned HTTP {status}.")

    disposition = Message()
    disposition["content-disposition"] = response.getheader("Content-Disposition", "")
    filename = disposition.get_filename()
    if not filename:
        filename = PurePosixPath(unquote(urlsplit(final_url).path)).name
    try:
        category = category_for(filename)
    except ValueError as exc:
        response.close()
        connection.close()
        raise RemoteFetchError(
            "The URL must point directly to a supported media or document file."
        ) from exc
    safe_name = secure_filename(filename) or "media"
    mime = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
    headers = {
        "Content-Type": mime,
        "Content-Disposition": (
            f'attachment; filename="{safe_name}"'
            if category == "archives"
            else f'inline; filename="{safe_name}"'
        ),
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }
    content_length = response.getheader("Content-Length")
    content_range = response.getheader("Content-Range")
    accept_ranges = response.getheader("Accept-Ranges", "").lower()
    if content_length:
        headers["Content-Length"] = content_length
    if content_range:
        headers["Content-Range"] = content_range
    if response.status == 206 or "bytes" in accept_ranges:
        headers["Accept-Ranges"] = "bytes"
    etag = response.getheader("ETag")
    last_modified = response.getheader("Last-Modified")
    if etag:
        headers["ETag"] = etag
    if last_modified:
        headers["Last-Modified"] = last_modified

    def generate():
        try:
            while True:
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                yield chunk
        finally:
            response.close()
            connection.close()

    return Response(
        stream_with_context(generate()),
        status=response.status,
        headers=headers,
        direct_passthrough=True,
    )
