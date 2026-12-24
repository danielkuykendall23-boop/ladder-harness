#!/usr/bin/env python3
"""compare/meter_proxy.py --port P --upstream URL --log FILE: meter model usage outside the harness."""
import http.server
import json
import sys
import urllib.error
import urllib.request


def parse(argv):
    opts = {}
    i = 1
    while i < len(argv):
        if argv[i] in ("--port", "--upstream", "--log") and i + 1 < len(argv):
            opts[argv[i]] = argv[i + 1]
            i += 2
        else:
            return None
    if not all(key in opts for key in ("--port", "--upstream", "--log")):
        return None
    return int(opts["--port"]), opts["--upstream"].rstrip("/"), opts["--log"]


def make_handler(upstream, log_path):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def call(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            url = upstream + self.path
            headers = {k: v for k, v in self.headers.items()
                       if k.lower() not in ("host", "content-length", "connection")}
            request = urllib.request.Request(url, data=body if body else None, headers=headers,
                                             method=self.command)
            status, data, usage, ctype = 502, b"", {}, "application/json"
            try:
                with urllib.request.urlopen(request, timeout=600) as response:
                    status, data = response.status, response.read()
                    ctype = response.headers.get("Content-Type", "application/json")
            except urllib.error.HTTPError as error:
                status, data = error.code, error.read()
                ctype = error.headers.get("Content-Type", "application/json")
            except (OSError, ValueError):
                pass
            try:
                parsed = json.loads(data.decode("utf-8", "replace"))
                if isinstance(parsed, dict) and isinstance(parsed.get("usage"), dict):
                    usage = parsed["usage"]
            except ValueError:
                pass
            try:
                with open(log_path, "a", encoding="utf-8") as handle:
                    handle.write(json.dumps({"url": url, "usage": usage}, separators=(",", ":")) + "\n")
                    handle.flush()
            except OSError:
                pass
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if data:
                self.wfile.write(data)

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = call
    return Handler


def main(argv):
    parsed = parse(argv)
    if parsed is None:
        sys.stderr.write("usage: meter_proxy.py --port P --upstream URL --log FILE\n")
        return 2
    port, upstream, log_path = parsed
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), make_handler(upstream, log_path))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
