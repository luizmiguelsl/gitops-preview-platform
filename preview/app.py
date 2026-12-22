"""Tiny stateless HTTP app, shared by the local workers and Kubernetes image."""
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from urllib.parse import urlsplit

STYLE = """body{margin:0;background:#f1f5f9;color:#172b4d;font:16px system-ui,sans-serif}
main{max-width:840px;margin:8vh auto;padding:32px;border:1px solid #d4dfec;border-radius:18px;background:white}
h1{font-size:36px;letter-spacing:-1px;margin:12px 0}.eyebrow{color:#0369a1;font-size:13px;font-weight:700;letter-spacing:2px}
code{background:#e2e8f0;padding:4px 7px;border-radius:4px;color:#223653;overflow-wrap:anywhere}
a{color:#0369a1}p{line-height:1.65}td,th{text-align:left;padding:12px;border-bottom:1px solid #d4dfec}
table{width:100%;border-collapse:collapse} @media(max-width:600px){main{margin:16px;padding:16px}td,th{padding:6px}h1{font-size:27px}}"""

def page(eyebrow, title, content):
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(title)}</title><style>{STYLE}</style></head><body>'
            f'<main><div class="eyebrow">{escape(eyebrow)}</div>'
            f'<h1>{escape(title)}</h1>{content}</main></body></html>').encode()

class Handler(BaseHTTPRequestHandler):
    def write(self, code, payload, kind="application/json"):
        if kind == "application/json":
            payload = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/health":
            return self.write(200, {"status": "ok"})
        if path != "/":
            return self.write(404, {"error": "not found"})
        revision, preview_id = self.server.revision, self.server.preview_id
        self.write(200, page("EPHEMERAL PREVIEW", f"Pull request {preview_id}",
            f"<p>This independently running application instance represents a specific "
            f"candidate revision.</p><p>Revision: <code>{escape(revision)}</code></p>"
            f"<p><a href=''>Reload</a></p>"), "text/html")

def create_server(host, port, preview_id, revision):
    server = ThreadingHTTPServer((host, port), Handler)
    server.preview_id, server.revision = str(preview_id), revision
    return server

def worker(pipe, pr, sha):
    with create_server("127.0.0.1", 0, pr, sha) as server:
        pipe.send(server.server_port)
        pipe.close()
        server.serve_forever()

if __name__ == "__main__":
    with create_server("0.0.0.0", int(os.getenv("PORT", "8080")),
                       os.getenv("PREVIEW_ID", "local"), os.getenv("REVISION", "dev")) as server:
        server.serve_forever()
