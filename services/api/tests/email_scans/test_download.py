from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from api.email_scans import download
from api.email_scans.download import NoPdf, SiteDown, download_pdf

PDF = b"%PDF-1.4\n" + b"x" * 5000


@pytest.fixture
def site(monkeypatch):
    """A website on this computer, which counts as public in these tests."""
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append((self.headers["host"], self.path))
            pages = {
                "/pdf": (200, {}, PDF),
                "/late": (200, {}, b"\n" * 20 + PDF),
                "/moved": (302, {"location": "/pdf"}, b""),
                "/loop": (302, {"location": "/loop"}, b""),
                "/inside": (302, {"location": "http://169.254.169.254/secrets"}, b""),
                "/login": (200, {}, b"<html>Sign in"),
                "/down": (503, {}, b""),
                "/big": (200, {}, PDF * 10),
            }
            status, headers, body = pages.get(self.path, (404, {}, b""))
            self.send_response(status)
            for name, value in {**headers, "content-length": str(len(body))}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    real = download._is_public
    monkeypatch.setattr(download, "_is_public", lambda address: address == "127.0.0.1" or real(address))
    site = lambda path: f"http://localhost:{server.server_port}{path}"
    site.asked = asked
    yield site
    server.shutdown()
    server.server_close()


def test_downloads_a_pdf_and_follows_links_to_it(site):
    assert download_pdf(site("/pdf")) == PDF
    assert download_pdf(site("/late")).endswith(PDF)
    assert download_pdf(site("/moved")) == PDF
    assert {host.split(":")[0] for host, _ in site.asked} == {"localhost"}


@pytest.mark.parametrize("path", ["/login", "/missing", "/loop", "/inside", "/big"])
def test_skips_what_is_not_a_pdf_we_can_get(site, monkeypatch, path):
    monkeypatch.setattr(download, "MAX_BYTES", 10_000)
    with pytest.raises(NoPdf):
        download_pdf(site(path))


def test_says_when_the_site_is_down(site):
    for url in (site("/down"), "http://localhost:1/", "https://no-such-site.invalid/"):
        with pytest.raises(SiteDown):
            download_pdf(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:9001/",
        "http://localhost/",
        "http://169.254.169.254/",
        "http://10.0.0.1/",
        "file:///etc/passwd",
    ],
)
def test_never_opens_anything_private(url):
    with pytest.raises(NoPdf):
        download_pdf(url)
