"""Turn an ad's HTML into the ``CleanPosting`` the scorer and pre-filter read.

What: a small stdlib HTML reader that keeps headings, paragraphs and list items as text lines
and splits the ad into sections (NAV marks them as ``<section id="arb-...">``; other pages are
split at headings). The requirements section is picked by id or heading.
Why: the scorer needs the requirements, not the whole ad (token economy).
Errors: ``ValueError`` if the HTML contains no usable text.
"""

import re
from datetime import date
from html.parser import HTMLParser

from jobbsorterer.domain.models import CleanPosting

MAX_REQUIREMENTS = 4000
MAX_ABOUT = 600
_BLOCK = {"p", "div", "br", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "section", "tr"}
_HEADING = {"h1", "h2", "h3", "h4", "h5", "h6"}
_REQ = re.compile(
    r"seretter|ser etter|krav|kvalifikasjon|du har|din bakgrunn|din profil|requirement|"
    r"qualification|about you|you have|what you bring|vi søker|vi soker|erfaring",
    re.IGNORECASE,
)
_ABOUT = re.compile(r"aapningstekst|om stillingen|om oss|about|intro|stillingen", re.IGNORECASE)
_NORWEGIAN = re.compile(r"\b(og|som|vi|du|er|for|med|til|å|en|et|har|på|av)\b", re.IGNORECASE)
_ENGLISH = re.compile(r"\b(and|the|we|you|are|for|with|to|have|of|in|will)\b", re.IGNORECASE)


class _Sections(HTMLParser):
    """Collects ``(section name, lines)``; sections come from ``<section id>`` or, if the page
    has none, from headings."""

    def __init__(self, by_headings: bool) -> None:
        super().__init__(convert_charrefs=True)
        self.sections: list[tuple[str, list[str]]] = [("", [])]
        self._by_headings = by_headings
        self._line = ""
        self._skip = 0

    def _flush(self) -> None:
        text = " ".join(self._line.split())
        if text:
            self.sections[-1][1].append(text)
        self._line = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style"):
            self._skip += 1
        if tag in _BLOCK or tag == "li":
            self._flush()
        if tag == "li":
            self._line = "- "
        if tag == "section" and not self._by_headings and (sid := dict(attrs).get("id")):
            self.sections.append((sid, []))

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        if tag in _HEADING:
            heading = " ".join(self._line.split())
            self._flush()
            if self._by_headings and heading:
                self.sections.append((heading, [heading]))
        elif tag in _BLOCK or tag == "li":
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._line += data


def _parse(html: str) -> _Sections:
    parser = _Sections(by_headings="<section" not in html.lower())
    parser.feed(html)
    parser.close()
    parser._flush()
    return parser


def html_to_text(html: str) -> str:
    """Plain text with one line per paragraph, heading or list item."""
    return "\n".join(ln for _name, lines in _parse(html).sections for ln in lines)


def _language(text: str) -> str:
    return "nb" if len(_NORWEGIAN.findall(text)) >= len(_ENGLISH.findall(text)) else "en"


def to_clean_posting(html: str, deadline: date | None = None) -> CleanPosting:
    """Build a ``CleanPosting`` from an ad's HTML.

    Requirements = the section whose id/heading names them; about = the intro. When no section
    is recognised the whole text is the requirements (nothing relevant is lost).
    Raises ``ValueError`` if the ad has no text.
    """
    sections = _parse(html).sections
    full = "\n".join(ln for _n, lines in sections for ln in lines)
    if len(full.strip()) < 40:
        raise ValueError("ad has no usable text")
    req = [ln for name, lines in sections if name and _REQ.search(name) for ln in lines]
    about = [ln for name, lines in sections if name and _ABOUT.search(name) for ln in lines]
    requirements = "\n".join(req) if req else full
    return CleanPosting(
        requirements=requirements[:MAX_REQUIREMENTS],
        about=" ".join(about)[:MAX_ABOUT] if req else "",
        deadline=deadline,
        language=_language(full),
    )
