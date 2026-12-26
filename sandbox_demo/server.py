"""Static, read-only container entry point. Only two routes are exposed."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        routes = {
            "/": ("index.html", "text/html"),
            "/api/order": ("order.json", "application/json"),
        }
        if self.path not in routes:
            return self.send_error(404)
        name, media = routes[self.path]
        self.send_response(200)
        self.send_header("Content-Type", media)
        self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
        self.end_headers()
        self.wfile.write((Path("/data") / name).read_bytes())

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
