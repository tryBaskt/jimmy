"""Opens a link from an email, and downloads the PDF behind it.

Anyone can send an email, so this only talks to public websites, never to anything inside AWS or the Lambda itself.
"""

import ipaddress
import socket
import time
from contextlib import AbstractContextManager

import httpx

from api.research_papers.storage import MAX_BYTES

MAX_REDIRECTS = 10
SECONDS = 60  # for one link, in all


class NoPdf(Exception):
    """The link doesn't lead to a PDF we can get. The message is the reason."""


class SiteDown(Exception):
    """The site isn't working just now. The message is the reason."""


def download_pdf(url: str) -> bytes:
    give_up_at = time.monotonic() + SECONDS
    try:
        with httpx.Client(timeout=30, trust_env=False) as client:
            for _ in range(MAX_REDIRECTS + 1):
                with _open(client, httpx.URL(url)) as response:
                    if response.has_redirect_location:
                        # Not response.next_request, which starts from the IP address
                        url = str(httpx.URL(url).join(response.headers["location"]))
                        continue
                    if response.status_code == 429 or response.status_code >= 500:
                        raise SiteDown(f"The site answered {response.status_code}.")
                    if response.status_code != 200:
                        raise NoPdf(f"The site answered {response.status_code}.")
                    return _read(response, give_up_at)
    except httpx.InvalidURL as error:
        raise NoPdf("The link is broken.") from error
    except httpx.HTTPError as error:
        raise SiteDown("The site didn't answer.") from error
    raise NoPdf("The link keeps leading to other links.")


def _open(client: httpx.Client, url: httpx.URL) -> AbstractContextManager[httpx.Response]:
    """Connects to the exact IP address that was checked, so the site can't switch to a private one in between."""
    if url.scheme not in ("http", "https") or not url.host:
        raise NoPdf("The link isn't to a website.")
    try:
        found = socket.getaddrinfo(url.host, url.port or 443, family=socket.AF_INET, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as error:
        raise SiteDown("The site's address wasn't found.") from error
    address = found[0][4][0]
    if not _is_public(address):
        raise NoPdf("The link isn't to a public website.")
    return client.stream(
        "GET",
        url.copy_with(host=address),
        headers={"host": url.netloc.decode()},
        extensions={"sni_hostname": url.raw_host.decode()},
    )


def _is_public(address: str) -> bool:
    return ipaddress.ip_address(address).is_global


def _read(response: httpx.Response, give_up_at: float) -> bytes:
    file = bytearray()
    for piece in response.iter_bytes():
        file += piece
        # The PDF standard allows other text first, but not much
        if len(file) >= 1024 and b"%PDF-" not in file[:1024]:
            break
        if len(file) > MAX_BYTES:
            raise NoPdf("The file is over 25 MB.")
        if time.monotonic() > give_up_at:
            raise SiteDown("The download took too long.")
    if b"%PDF-" not in file[:1024]:
        raise NoPdf("It leads to a web page or a login, not a PDF.")
    return bytes(file)
