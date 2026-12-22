"""Local lifecycle demonstration: process isolation, not a Kubernetes emulator."""
from dataclasses import dataclass
from html import escape
from http.client import HTTPConnection, HTTPException
from http.server import ThreadingHTTPServer
import json
import multiprocessing
import os
import re
import signal
import threading
from urllib.parse import urlsplit

from preview.app import Handler, page, worker

SHA = re.compile(r"^[0-9a-f]{7,40}$")
ROUTE = re.compile(r"^/preview/([1-9][0-9]{0,8})/?$")
LOCAL_HOST = re.compile(r"^(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?$")
MAX_ACTIVE = 10

@dataclass
class Preview:
    pr: int
    sha: str
    port: int
    process: object

    def data(self):
        return {"pr": self.pr, "sha": self.sha, "url": f"/preview/{self.pr}",
                "worker": self.process.pid, "status": "running" if self.process.is_alive() else "failed"}

def stop(process):
    if process.is_alive():
        process.terminate()
        process.join(timeout=3)
    if process.is_alive():
        process.kill()
    process.join(timeout=3)

class Registry:
    def __init__(self):
        self.active = {}
        self.lock = threading.RLock()
        self.ctx = multiprocessing.get_context("spawn")

    def apply(self, action, pr, sha):
        with self.lock:
            existing = self.active.get(pr)
            if action == "closed":
                if existing is None:
                    return 200, {"pr": pr, "status": "absent"}
                del self.active[pr]
                stop(existing.process)
                return 200, {"pr": pr, "status": "closed"}
            if existing and existing.sha == sha and existing.process.is_alive():
                return 200, existing.data()
            if not existing and len(self.active) >= MAX_ACTIVE:
                return 429, {"error": "preview limit reached"}
            parent, child = self.ctx.Pipe(duplex=False)
            process = self.ctx.Process(target=worker, args=(child, pr, sha), daemon=True)
            try:
                process.start()
                child.close()
                if not parent.poll(8):
                    raise TimeoutError("worker did not start")
                port = parent.recv()
            except (OSError, EOFError, TimeoutError):
                if process.pid is not None:
                    stop(process)
                return 503, {"error": "worker did not start"}
            finally:
                parent.close()
                child.close()
            new = Preview(pr, sha, port, process)
            self.active[pr] = new
            if existing:
                stop(existing.process)
            return (200 if existing else 201), new.data()

    def list(self):
        with self.lock:
            return [self.active[key].data() for key in sorted(self.active)]

    def get(self, pr):
        with self.lock:
            return self.active.get(pr)

    def close(self):
        with self.lock:
            for preview in self.active.values():
                stop(preview.process)
            self.active.clear()

class Controller(Handler):
    @property
    def registry(self):
        return self.server.registry

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/health":
            return self.write(200, {"status": "ok"})
        if path == "/api/previews":
            return self.write(200, {"previews": self.registry.list()})
        if path == "/":
            previews = self.registry.list()
            rows = "".join(
                f"<tr><td><a href='{item['url']}'>PR #{item['pr']}</a></td>"
                f"<td><code>{escape(item['sha'])}</code></td>"
                f"<td>{escape(item['status'])}</td></tr>" for item in previews)
            if not rows:
                rows = '<tr><td colspan="3">No open previews. Send an opened event.</td></tr>'
            return self.write(200, page("GITOPS LIFECYCLE LAB", "Preview environments",
                "<p>Each active pull request has a stable URL and a separately running "
                "application process. The local controller models PR reconciliation.</p>"
                "<table><thead><tr><th>Preview</th><th>Revision</th><th>Status</th></tr></thead>"
                f"<tbody>{rows}</tbody></table><p>Open or close PRs using the JSON event API "
                "described in the README. This is a local simulation, not Argo CD itself.</p>"), "text/html")
        match = ROUTE.fullmatch(path)
        if not match:
            return self.write(404, {"error": "not found"})
        preview = self.registry.get(int(match.group(1)))
        if preview is None:
            return self.write(404, {"error": "preview not found"})
        conn = HTTPConnection("127.0.0.1", preview.port, timeout=3)
        try:
            conn.request("GET", "/")
            response = conn.getresponse()
            payload = response.read(65536)
            return self.write(response.status, payload, "text/html")
        except (OSError, HTTPException):
            return self.write(503, {"error": "worker unavailable; retry"})
        finally:
            conn.close()

    def do_POST(self):
        if self.path != "/api/events":
            return self.write(404, {"error": "not found"})
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        if not LOCAL_HOST.fullmatch(host) or (origin and origin != f"http://{host}"):
            return self.write(403, {"error": "local origin required"})
        if self.headers.get_content_type() != "application/json":
            return self.write(415, {"error": "JSON required"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 1 <= size <= 4096:
                raise ValueError("invalid length")
            self.connection.settimeout(5)
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError("object required")
            action, pr, sha = payload.get("action"), payload.get("pr"), payload.get("sha")
            if action not in ("opened", "synchronize", "reopened", "closed"):
                raise ValueError("invalid action")
            if type(pr) is not int or not 1 <= pr <= 999999999:
                raise ValueError("invalid PR")
            if action != "closed" and (not isinstance(sha, str) or not SHA.fullmatch(sha)):
                raise ValueError("invalid SHA")
        except (ValueError, UnicodeDecodeError, TimeoutError):
            return self.write(400, {"error": "invalid event"})
        status, result = self.registry.apply(action, pr, sha)
        return self.write(status, result)

def main():
    registry = Registry()
    try:
        if os.getenv("SEED_DEMO", "1") == "1":
            registry.apply("opened", 101, "a1b2c3d")
            registry.apply("opened", 102, "d4e5f6a")
        with ThreadingHTTPServer((os.getenv("HOST", "0.0.0.0"), int(os.getenv("PORT", "8080"))), Controller) as server:
            server.registry = registry
            def shutdown(*_):
                # shutdown must be called from another thread.
                threading.Thread(target=server.shutdown, daemon=True).start()
            signal.signal(signal.SIGTERM, shutdown)
            signal.signal(signal.SIGINT, shutdown)
            print(f"Listening on {server.server_address[0]}:{server.server_port}", flush=True)
            server.serve_forever()
    finally:
        registry.close()

if __name__ == "__main__":
    main()
