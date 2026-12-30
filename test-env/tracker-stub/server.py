"""A stand-in for a UNIT3D tracker, for trying AutoUploadrr without a real one. Standard library only.

It answers the calls AutoUploadrr makes (GET /api/torrents/filter, POST /api/torrents/upload), accepts any API key, remembers every upload in memory
and lists them on its home page. Announce requests get an empty peer list. Nothing here is a real tracker: do not put real keys or passkeys in it.
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import threading
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

PORT = int(os.environ.get("PORT", "8099"))
PUBLIC = os.environ.get("PUBLIC_URL", f"http://localhost:{PORT}").rstrip("/")

LOCK = threading.Lock()
UPLOADS: list[dict] = []          # newest last


def _multipart(content_type: str, body: bytes) -> tuple[dict[str, str], dict | None]:
    """The text fields and the first file of a multipart/form-data body."""
    message = BytesParser().parsebytes(b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + body)
    fields: dict[str, str] = {}
    file: dict | None = None
    for part in message.get_payload() if message.is_multipart() else []:
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        filename = part.get_filename()
        data = part.get_payload(decode=True) or b""
        if filename:
            file = file or {"field": name, "filename": filename, "size": len(data)}
        else:
            fields[str(name)] = data.decode("utf-8", "replace")
    return fields, file


def _item(index: int, upload: dict) -> dict:
    f = upload["fields"]
    return {"id": index, "attributes": {
        "name": f.get("name", ""), "size": upload["size"], "details_link": f"{PUBLIC}/torrents/{index}", "tmdb_id": int(f.get("tmdb") or 0),
        "season_number": int(f.get("season_number") or 0), "episode_number": int(f.get("episode_number") or 0),
        "seeders": 0, "leechers": 0, "resolution": None, "type": None, "category": None,
    }}


class Handler(BaseHTTPRequestHandler):
    server_version = "UNIT3D-stub"

    def log_message(self, fmt, *args):                                   # keep keys and passkeys out of the log: path only, no query
        sys.stdout.write("%s %s\n" % (self.command, urlsplit(self.path).path))

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: object) -> None:
        self._send(status, json.dumps(payload).encode(), "application/json")

    def do_GET(self):                                                    # noqa: N802
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        if url.path == "/favicon.ico":                                   # an icon, so the panel has something to show next to the tracker
            self._send(200, b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><rect width="16" height="16" rx="3" fill="#f0975a"/><text x="8" y="12" font-size="10" text-anchor="middle" fill="#1a1208" font-family="sans-serif">S</text></svg>', "image/svg+xml")
            return
        if url.path == "/api/torrents/filter":
            with LOCK:
                tmdb = (query.get("tmdbId") or [""])[0]
                name = (query.get("name") or [""])[0].lower()
                ids = {"categories[]": "category_id", "types[]": "type_id", "resolutions[]": "resolution_id"}
                # a bare category/type/resolution probe (no title) gets nothing: the stub has no id tables, so AutoUploadrr says "not confirmed"
                if not tmdb and not name and any(k in query for k in ids):
                    return self._json(200, {"data": []})
                found = [_item(i, u) for i, u in enumerate(UPLOADS, 1)
                         if (not tmdb or u["fields"].get("tmdb") == tmdb) and (not name or name in u["fields"].get("name", "").lower())
                         and all(u["fields"].get(field) in (query[param][0], None) for param, field in ids.items() if param in query)]
            return self._json(200, {"data": found, "links": {}, "meta": {}})
        if url.path.startswith("/announce/"):
            return self._send(200, b"d8:intervali1800e5:peers0:e", "text/plain")
        match = re.fullmatch(r"/torrents/(\d+)", url.path)
        if match:
            with LOCK:
                index = int(match.group(1))
                upload = UPLOADS[index - 1] if 0 < index <= len(UPLOADS) else None
            if upload is None:
                return self._send(404, b"not found", "text/plain")
            rows = "".join(f"<tr><th>{html.escape(k)}</th><td><pre>{html.escape(v)[:2000]}</pre></td></tr>" for k, v in upload["fields"].items())
            return self._send(200, f"<h1>{html.escape(upload['fields'].get('name', ''))}</h1><p>{upload['size']} bytes</p><table>{rows}</table>".encode(), "text/html; charset=utf-8")
        if url.path == "/":
            with LOCK:
                items = "".join(f'<li><a href="/torrents/{i}">{html.escape(u["fields"].get("name", "?"))}</a> ({u["size"]} bytes)</li>' for i, u in enumerate(UPLOADS, 1))
            return self._send(200, f"<h1>Fake UNIT3D tracker</h1><p>{len(UPLOADS)} upload(s)</p><ul>{items}</ul>".encode(), "text/html; charset=utf-8")
        self._send(404, b"not found", "text/plain")

    def do_POST(self):                                                   # noqa: N802
        url = urlsplit(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        if url.path != "/api/torrents/upload":
            return self._send(404, b"not found", "text/plain")
        fields, file = _multipart(self.headers.get("Content-Type", ""), body)
        if file is None or not fields.get("name"):
            return self._json(422, {"success": False, "message": "el torrent o el nombre faltan"})
        with LOCK:
            UPLOADS.append({"fields": fields, "size": file["size"], "file": file["filename"]})
            index = len(UPLOADS)
        self._json(200, {"success": True, "message": "Torrent uploaded successfully.", "data": f"{PUBLIC}/torrents/{index}"})


def make_server(port: int = PORT) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("0.0.0.0", port), Handler)


if __name__ == "__main__":
    print(f"Fake UNIT3D tracker on :{PORT}")
    make_server().serve_forever()
