"""Takes an email apart into its text, links, and PDFs."""

import re
from dataclasses import dataclass, field
from email import message_from_bytes, policy
from email.message import EmailMessage
from html.parser import HTMLParser
from pathlib import PurePath

MAX_LINKS = 300

URL = re.compile(r"https?://[^\s<>\"']+")
# Opening one of these could change something for the user
NEVER_OPEN = re.compile(r"unsubscribe|opt[-_ ]?out|manage[-_ ]?(your[-_ ]?)?(preferences|subscription)", re.IGNORECASE)

BLOCKS = {"p", "div", "br", "tr", "li", "table", "h1", "h2", "h3", "h4", "h5", "h6"}
HIDDEN = {"style", "script", "head", "title"}


@dataclass
class Email:
    subject: str
    sender: str
    text: str = ""  # each link is shown as its number in [ ]
    links: list[str] = field(default_factory=list)  # link 1 is the first
    pdfs: dict[str, bytes] = field(default_factory=dict)  # by file name

    def add_link(self, url: str, text: str = "") -> str:
        """Returns what to show for it."""
        url = url.strip()
        if not url.lower().startswith(("http://", "https://")) or NEVER_OPEN.search(url) or NEVER_OPEN.search(text):
            return ""
        if url not in self.links:
            if len(self.links) == MAX_LINKS:
                return ""
            self.links.append(url)
        return f" [{self.links.index(url) + 1}] "


def parse(raw: bytes) -> Email:
    message = message_from_bytes(raw, policy=policy.default)
    email = Email(subject=str(message.get("subject", "")), sender=str(message.get("from", "")))
    texts = []
    # Goes into forwarded emails that are attached, too
    for part in message.walk():
        if part.is_multipart():
            continue
        name = part.get_filename() or ""
        if part.get_content_type() == "application/pdf" or name.lower().endswith(".pdf"):
            file = part.get_payload(decode=True)
            if file:
                email.pdfs[_unused_name(name or "Attached.pdf", email.pdfs)] = file
        elif part.get_content_disposition() != "attachment":
            if part.get_content_type() == "text/html":
                texts.append(_read_html(_content(part), email))
            elif part.get_content_type() == "text/plain" and not _has_html_version(part, message):
                texts.append(URL.sub(lambda match: email.add_link(match[0].rstrip(".,;:!?)]")), _content(part)))
    email.text = "\n\n".join(text for text in texts if text).replace("\0", "")
    return email


def _content(part: EmailMessage) -> str:
    try:
        return part.get_content()
    except LookupError:  # an encoding Python doesn't know
        return (part.get_payload(decode=True) or b"").decode("utf-8", "replace")


def _has_html_version(part: EmailMessage, message: EmailMessage) -> bool:
    for parent in message.walk():
        if parent.get_content_type() == "multipart/alternative" and part in parent.get_payload():
            return any(child.get_content_type() == "text/html" for child in parent.walk())
    return False


def _unused_name(name: str, used: dict) -> str:
    # An email can hold two files with the same name
    path = PurePath(name.replace("\0", "").replace("/", "-"))
    stem, number = path.stem[:200], 2
    unused = f"{stem}{path.suffix}"
    while unused in used:
        unused, number = f"{stem} ({number}){path.suffix}", number + 1
    return unused


def _read_html(html: str, email: Email) -> str:
    reader = _Html(email)
    reader.feed(html)
    reader.close()
    lines = (" ".join(line.split()) for line in "".join(reader.text).splitlines())
    return "\n".join(line for line in lines if line)


class _Html(HTMLParser):
    def __init__(self, email: Email):
        super().__init__()
        self.email, self.text = email, []
        self.hidden = 0
        self.link, self.link_start = None, 0

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        if tag in HIDDEN:
            self.hidden += 1
        elif tag in BLOCKS:
            self.text.append("\n")
        elif tag == "a":
            self._end_link()
            self.link, self.link_start = attributes.get("href"), len(self.text)
        elif tag == "img" and attributes.get("alt"):
            self.text.append(f" {attributes['alt']} ")

    def handle_endtag(self, tag):
        if tag in HIDDEN:
            self.hidden = max(self.hidden - 1, 0)
        elif tag in BLOCKS:
            self.text.append("\n")
        elif tag == "a":
            self._end_link()

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)

    def close(self):
        super().close()
        self._end_link()

    def _end_link(self):
        if self.link:
            self.text.append(self.email.add_link(self.link, "".join(self.text[self.link_start :])))
        self.link = None
