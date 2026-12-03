"""Reads public web pages for competitor monitoring.

Only what an ordinary visitor could see is read. Rules, all enforced here:
- http and https only; no usernames or passwords in the address.
- Hosts that resolve to private, loopback, link-local or reserved addresses are refused, including after redirects.
- robots.txt is obeyed. Like search engines: a 4xx answer for robots.txt means "allowed"; a 5xx or no answer
  means "do not fetch".
- Every request has a timeout, redirects are followed by hand (max 3) and each hop is checked, and the body is
  capped in size.
- Only HTML and plain text pages are read. No login, no forms, no scripts are run.
"""
import ipaddress
import re
import socket
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib import robotparser
from urllib.parse import urljoin, urlparse
import hashlib

import requests

USER_AGENT = "DovixIdeaBankMonitor/1.0 (public page check; no login)"
MAX_REDIRECTS = 3
REDIRECT_CODES = (301, 302, 303, 307, 308)
PRICE_RE = re.compile(r"(?:₹|\$|€|£|Rs\.?\s?|INR\s?|USD\s?|EUR\s?|GBP\s?)\s?\d[\d,]*(?:\.\d{1,2})?")
OFFER_RE = re.compile(r"\b(discount|offer|sale|coupon|promo|deal|free shipping)\b|\d+\s?% off", re.IGNORECASE)
MAX_PRICES = 20
MAX_OFFERS = 10
MAX_HEADINGS = 15


class FetchError(Exception):
    """A page could not be read. The message is safe to show to the user."""


class RobotsBlocked(FetchError):
    """robots.txt asks crawlers not to read this page."""


@dataclass
class Page:
    status_code: int
    final_url: str
    html: str


def validate_url(raw):
    """Return a normalised http or https address, or raise FetchError."""
    raw = (raw or "").strip()
    if not raw:
        raise FetchError("Enter the competitor's website address.")
    if len(raw) > 300:
        raise FetchError("That address is too long.")
    if "://" not in raw:
        raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        raise FetchError("Only http and https addresses can be checked.")
    if parsed.username or parsed.password:
        raise FetchError("Addresses with a username or password are not allowed.")
    host = parsed.hostname or ""
    if "." not in host:
        raise FetchError("Enter a full website address, for example example.com.")
    return parsed._replace(fragment="").geturl()


def _is_public_host(host):
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return False
    for info in infos:
        try:
            address = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError:
            return False
        if (address.is_private or address.is_loopback or address.is_link_local or address.is_reserved
                or address.is_multicast or address.is_unspecified):
            return False
    return True


def ensure_public(url):
    if not _is_public_host(urlparse(url).hostname or ""):
        raise FetchError("That website address could not be checked. It may not exist, or it may not point "
                         "to a public website.")


def _get(url, timeout, max_bytes):
    """One request with manual redirects. Returns (status, final_url, content_type, body)."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        current = validate_url(current)
        ensure_public(current)
        response = requests.get(
            current,
            headers={"User-Agent": USER_AGENT, "Accept": "text/html,text/plain;q=0.9,*/*;q=0.1"},
            timeout=timeout, stream=True, allow_redirects=False,
        )
        try:
            if response.status_code in REDIRECT_CODES:
                location = response.headers.get("Location", "")
                if not location:
                    return response.status_code, current, "", b""
                current = urljoin(current, location)
                continue
            body = bytearray()
            for chunk in response.iter_content(chunk_size=65536):
                body.extend(chunk)
                if len(body) > max_bytes:
                    break
            return response.status_code, current, response.headers.get("Content-Type", ""), bytes(body[:max_bytes])
        finally:
            response.close()
    raise FetchError("The website redirected too many times.")


def robots_allowed(url, timeout, max_bytes):
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        status, _final, _ctype, body = _get(robots_url, timeout, max_bytes)
    except (FetchError, requests.RequestException):
        return False
    if status == 429 or status >= 500:
        return False
    if status >= 400:
        return True
    parser = robotparser.RobotFileParser()
    parser.parse(body.decode("utf-8", errors="replace").splitlines())
    return parser.can_fetch(USER_AGENT, url)


def fetch_page(url, timeout=10, max_bytes=1024 * 1024):
    """Read one public page. Raises FetchError or RobotsBlocked; returns the Page otherwise."""
    url = validate_url(url)
    ensure_public(url)
    if not robots_allowed(url, timeout, max_bytes):
        raise RobotsBlocked("The website's robots.txt asks that this page is not read.")
    status, final_url, content_type, body = _get(url, timeout, max_bytes)
    if status >= 400:
        return Page(status_code=status, final_url=final_url, html="")
    if content_type and "html" not in content_type.lower() and "text/plain" not in content_type.lower():
        raise FetchError("The address is not an HTML page.")
    return Page(status_code=status, final_url=final_url, html=body.decode("utf-8", errors="replace"))


class _Reader(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.description = ""
        self.headings = []
        self.text = []
        self._skip = 0
        self._in_title = False
        self._heading = None

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "template"):
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag == "meta":
            attributes = dict(attrs)
            if (attributes.get("name") or "").lower() == "description" and not self.description:
                self.description = attributes.get("content") or ""
        elif tag in ("h1", "h2", "h3"):
            self._heading = []

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "template") and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False
        elif tag in ("h1", "h2", "h3") and self._heading is not None:
            heading = _clean(" ".join(self._heading))
            if heading and len(self.headings) < MAX_HEADINGS:
                self.headings.append(heading[:120])
            self._heading = None

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title += data
        if self._heading is not None:
            self._heading.append(data)
        self.text.append(data)


def _clean(value):
    return " ".join((value or "").split())


def extract(html):
    """Facts from one page: title, description, headings, prices, offers and a content fingerprint."""
    reader = _Reader()
    reader.feed(html or "")
    reader.close()
    text = _clean(" ".join(reader.text))
    prices = []
    for match in PRICE_RE.findall(text):
        price = _clean(match)
        if price not in prices and len(prices) < MAX_PRICES:
            prices.append(price)
    offers = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n", text):
        sentence = _clean(sentence)
        if 12 <= len(sentence) <= 200 and OFFER_RE.search(sentence) and sentence not in offers:
            offers.append(sentence)
        if len(offers) == MAX_OFFERS:
            break
    return {
        "title": _clean(reader.title)[:200],
        "meta_description": _clean(reader.description)[:400],
        "headings": reader.headings,
        "prices": prices,
        "offers": offers,
        "excerpt": text[:400],
        "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }
