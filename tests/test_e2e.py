"""Offline end-to-end CLI test against a small local HTTP server."""

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


@pytest.fixture
def local_shop():
    class Shop(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/robots.txt":
                content = b"User-agent: *\nDisallow: /product/private\n"
                content_type = "text/plain"
            elif self.path == "/category":
                content = b'<a href="/product/a">A</a><a href="/product/private">B</a>'
                content_type = "text/html"
            elif self.path == "/product/a":
                content = b'<script type="application/ld+json">{"@type":"Product","name":"Demo item","offers":{"price":"9.99","priceCurrency":"USD"}}</script>'
                content_type = "text/html"
            elif self.path == "/category/dynamic":
                content = b"""<div id="root"></div><script>
                  document.getElementById('root').innerHTML = '<article class="product-card" data-sku="demo"><h2>Dynamic item</h2><span class="price">8.50 USD</span></article>';
                  </script>"""
                content_type = "text/html"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Shop)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def run_cli(url, tmp_path, *options):
    # Local fixture traffic must not depend on host-wide proxy settings.
    env = {
        key: value
        for key, value in os.environ.items()
        if key.lower() not in {"http_proxy", "https_proxy", "all_proxy", "no_proxy"}
    }
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "product_scraper",
            url,
            "--out",
            str(tmp_path),
            "--delay-ms",
            "0",
            "--no-images",
            *options,
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=env,
    )


def test_cli_end_to_end(local_shop, tmp_path):
    result = run_cli(local_shop + "/category", tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    (export,) = tmp_path.glob("*/products.ndjson")
    record = json.loads(export.read_text())
    assert record["title"] == "Demo item"
    assert record["price"] == "9.99"
    assert "private" in (export.parent / "crawl_manifest.json").read_text()
    second = run_cli(local_shop + "/category", tmp_path)
    assert second.returncode == 0
    assert len(export.read_text().splitlines()) == 1


def test_browser_render(local_shop, tmp_path):
    pytest.importorskip("playwright")
    from pathlib import Path

    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        if not Path(playwright.chromium.executable_path).exists() and not os.getenv(
            "PRODUCT_SCRAPER_CHROMIUM_PATH"
        ):
            pytest.skip("Install Chromium with python -m playwright install chromium")
    result = run_cli(local_shop + "/category/dynamic", tmp_path, "--render")
    assert result.returncode == 0, result.stdout + result.stderr
    (export,) = tmp_path.glob("*/products.ndjson")
    assert json.loads(export.read_text())["title"] == "Dynamic item"
