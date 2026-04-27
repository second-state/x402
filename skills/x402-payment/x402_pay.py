#!/usr/bin/env python3
"""x402 payment skill — call an x402-compatible URL, open browser for MetaMask signing, retry with payment.

Zero external dependencies — uses only Python stdlib.
"""

import argparse
import base64
import json
import socket
import ssl
import sys
import threading
import webbrowser
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

SKILL_DIR = Path(__file__).parent


# ---------------------------------------------------------------------------
# x402 detection (adapted from backend/x402_handler.py)
# ---------------------------------------------------------------------------

def is_x402_response(status_code: int, headers: dict, body: str = "") -> bool:
    if status_code != 402:
        return False
    h = {k.lower(): v for k, v in headers.items()}
    if "payment-required" in h or "x-payment" in h:
        return True
    try:
        data = json.loads(body)
        return "accepts" in data or "x402Version" in data
    except (json.JSONDecodeError, TypeError):
        return False


def parse_payment_requirements(headers: dict, body: str = "") -> dict:
    h = {k.lower(): v for k, v in headers.items()}
    encoded = h.get("payment-required") or h.get("x-payment")
    if encoded:
        decoded = base64.b64decode(encoded).decode()
        return json.loads(decoded)
    return json.loads(body)


# ---------------------------------------------------------------------------
# HTTP client
# ---------------------------------------------------------------------------

def make_request(
    method: str,
    url: str,
    headers: dict | None = None,
    body: str | None = None,
    payment_header: str | None = None,
) -> tuple[int, dict, str]:
    req_headers = dict(headers or {})
    req_headers.setdefault("Content-Type", "application/json")
    req_headers.setdefault("User-Agent", "Mozilla/5.0 (compatible; x402-client/1.0)")

    if payment_header:
        req_headers["X-PAYMENT"] = payment_header
        req_headers["PAYMENT-SIGNATURE"] = payment_header

    data = body.encode() if body else None
    req = Request(url, data=data, headers=req_headers, method=method.upper())
    ctx = ssl.create_default_context()

    try:
        with urlopen(req, timeout=90, context=ctx) as resp:
            return resp.status, dict(resp.headers), resp.read().decode()
    except HTTPError as e:
        return e.code, dict(e.headers), e.read().decode()


# ---------------------------------------------------------------------------
# Local payment server
# ---------------------------------------------------------------------------

class PaymentServer:
    """Holds shared state for the payment HTTP handler."""

    def __init__(self, payment_data: str, target_url: str, port: int):
        self.payment_data = payment_data
        self.target_url = target_url
        self.port = port
        self.payment_header: str | None = None
        self.event = threading.Event()


class PaymentHandler(BaseHTTPRequestHandler):
    server_state: PaymentServer  # set before creating HTTPServer

    def do_GET(self):
        if self.path == "/":
            self._serve_payment_page()
        elif self.path == "/wallet.bundle.js":
            self._serve_file(SKILL_DIR / "dist" / "wallet.bundle.js", "application/javascript")
        elif self.path == "/wallet.bundle.js.map":
            self._serve_file(SKILL_DIR / "dist" / "wallet.bundle.js.map", "application/json")
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path == "/callback":
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length))
            self.server_state.payment_header = data.get("payment_header")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')
            self.server_state.event.set()
        else:
            self.send_error(404)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def _serve_payment_page(self):
        html = (SKILL_DIR / "payment_page.html").read_text()
        html = html.replace("__PAYMENT_DATA__", self.server_state.payment_data)
        html = html.replace("__PORT__", str(self.server_state.port))
        html = html.replace("__TARGET_URL__", self.server_state.target_url)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(html.encode())

    def _serve_file(self, path: Path, content_type: str):
        if not path.exists():
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.end_headers()
        self.wfile.write(path.read_bytes())

    def log_message(self, format, *args):
        pass  # suppress default logging


# ---------------------------------------------------------------------------
# Port finding
# ---------------------------------------------------------------------------

def find_available_port(start: int = 18402, max_tries: int = 10) -> int:
    for port in range(start, start + max_tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("localhost", port)) != 0:
                return port
    raise RuntimeError(f"No available port found in range {start}-{start + max_tries - 1}")


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------

def output_result(**kwargs):
    print(json.dumps(kwargs, ensure_ascii=False))


def log(msg: str):
    print(f"→ {msg}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def parse_args():
    p = argparse.ArgumentParser(description="x402 payment: call URL, handle 402 via browser signing")
    p.add_argument("url", help="Target URL to call")
    p.add_argument("--method", default="GET", help="HTTP method (default: GET)")
    p.add_argument("--body", default=None, help="Request body (JSON string)")
    p.add_argument("--headers", default=None, help="Additional headers (JSON string)")
    p.add_argument("--timeout", type=int, default=120, help="Payment signing timeout in seconds (default: 120)")
    p.add_argument("--port", type=int, default=18402, help="Preferred local server port (default: 18402)")
    p.add_argument("--network", default=None, help="Filter accepts by network (e.g. eip155:84532)")
    p.add_argument("--cheapest", action="store_true", help="Pick the cheapest standard payment option")
    return p.parse_args()


def main():
    args = parse_args()

    extra_headers = json.loads(args.headers) if args.headers else None

    # Step 1: Initial request
    log(f"Calling {args.url} ...")
    status, resp_headers, body = make_request(args.method, args.url, headers=extra_headers, body=args.body)

    # Step 2: Check for 402
    if not is_x402_response(status, resp_headers, body):
        log(f"Response: {status} (no payment required)")
        output_result(success=True, status_code=status, url=args.url, body=body)
        return

    log("402 Payment Required detected")
    payment_req = parse_payment_requirements(resp_headers, body)

    # Filter accepts by network and/or cheapest
    if "accepts" in payment_req and (args.network or args.cheapest):
        accepts = payment_req["accepts"]
        if args.network:
            accepts = [a for a in accepts if a.get("network") == args.network]
            log(f"Filtered to network {args.network}: {len(accepts)} option(s)")
        if args.cheapest:
            accepts = [a for a in accepts if a.get("extra", {}).get("name") != "GatewayWalletBatched"]
            accepts.sort(key=lambda a: int(a.get("amount", 0)))
            if accepts:
                accepts = [accepts[0]]
                log(f"Selected cheapest: {accepts[0].get('amount')} units")
        if not accepts:
            log("No matching payment options after filtering")
            output_result(success=False, error="No matching payment options for the specified filters", url=args.url)
            sys.exit(1)
        payment_req["accepts"] = accepts

    # Step 3: Start local server
    port = find_available_port(args.port)
    state = PaymentServer(
        payment_data=json.dumps(payment_req),
        target_url=args.url,
        port=port,
    )
    PaymentHandler.server_state = state

    server = HTTPServer(("localhost", port), PaymentHandler)
    server_thread = threading.Thread(target=server.serve_forever)
    server_thread.daemon = True
    server_thread.start()
    log(f"Starting payment server on http://localhost:{port}")

    # Step 4: Open browser
    log("Opening browser...")
    webbrowser.open(f"http://localhost:{port}")

    # Step 5: Wait for callback
    log("Waiting for MetaMask signature...")
    if not state.event.wait(timeout=args.timeout):
        server.shutdown()
        log("Timed out waiting for signature")
        output_result(success=False, error=f"Payment signing timed out after {args.timeout} seconds", url=args.url)
        sys.exit(1)

    server.shutdown()

    if not state.payment_header:
        log("No payment header received")
        output_result(success=False, error="Payment callback received but no payment header", url=args.url)
        sys.exit(1)

    # Step 6: Retry with payment
    log("Payment signed! Retrying API call...")
    status, resp_headers, body = make_request(
        args.method, args.url, headers=extra_headers, body=args.body, payment_header=state.payment_header,
    )

    log("Done.")
    output_result(
        success=status < 400,
        status_code=status,
        url=args.url,
        body=body,
        payment_header=state.payment_header,
    )

    if status >= 400:
        sys.exit(1)


if __name__ == "__main__":
    main()
