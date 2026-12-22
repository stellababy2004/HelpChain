"""Loopback-only test harness; not imported by the application.
Never deploy. Temporary synthetic receipt DB only. No external API or email.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from wsgiref.simple_server import make_server, WSGIRequestHandler
from receiver import HOST, Receiver

class QuietHandler(WSGIRequestHandler):
    def log_message(self, *_):
        pass

def application(receiver):
    html = Path(__file__).with_name("demo.html").read_bytes()
    def app(env, start_response):
        if env.get("HTTP_HOST") == HOST and env.get("REMOTE_ADDR") == "127.0.0.1" and env["PATH_INFO"] == "/" and env["REQUEST_METHOD"] == "GET":
            start_response("200 OK", [
                ("Content-Type", "text/html; charset=utf-8"),
                ("Content-Length", str(len(html))),
                ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"),
                ("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"),
            ])
            return [html]
        return receiver(env, start_response)
    return app

if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        receiver = Receiver(directory, enabled=True, limit=100)
        with make_server("127.0.0.1", 8765, application(receiver), handler_class=QuietHandler) as server:
            print("TEST ONLY: loopback server ready", flush=True)
            server.serve_forever()
