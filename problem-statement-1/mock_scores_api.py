"""A small local REST API that serves the student test scores dataset.

There is no public API for student test scores, so this stands in for one.
Start it in one terminal and run scores_report.py in another:

    python mock_scores_api.py        # serves http://127.0.0.1:8000/api/students
"""

import argparse
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

DATA_FILE = Path(__file__).parent / "data" / "students.json"


class ScoresHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if urlsplit(self.path).path.rstrip("/") == "/api/students":
            self.send_json(HTTPStatus.OK, self.server.payload)
        else:
            self.send_json(HTTPStatus.NOT_FOUND, b'{"error": "not found"}')

    def send_json(self, status: HTTPStatus, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class ScoresServer(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], payload: bytes):
        super().__init__(address, ScoresHandler)
        self.payload = payload


def make_server(host: str = "127.0.0.1", port: int = 8000, data_file: Path = DATA_FILE) -> ScoresServer:
    # Parse the file once at startup, so a broken dataset fails here and not on the first request.
    data = json.loads(data_file.read_text(encoding="utf-8"))
    return ScoresServer((host, port), json.dumps(data).encode("utf-8"))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Serve the student scores dataset as a JSON API.")
    parser.add_argument("--host", default="127.0.0.1",
                        help="address to bind (default: %(default)s, reachable from this machine only)")
    parser.add_argument("--port", type=int, default=8000, help="port (default: %(default)s)")
    parser.add_argument("--data", type=Path, default=DATA_FILE, help="JSON file to serve")
    args = parser.parse_args(argv)

    server = make_server(args.host, args.port, args.data)
    print(f"Serving {args.data.name} at http://{args.host}:{server.server_port}/api/students"
          " (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
