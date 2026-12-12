"""HTML sanitizer for rich-text policy content to prevent XSS attacks."""

from html import escape
from html.parser import HTMLParser
from urllib.parse import urlparse

ALLOWED_TAGS = frozenset(
    {
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "p",
        "br",
        "hr",
        "strong",
        "b",
        "em",
        "i",
        "u",
        "s",
        "strike",
        "blockquote",
        "code",
        "pre",
        "ul",
        "ol",
        "li",
        "a",
        "img",
        "table",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "th",
        "td",
        "div",
        "span",
    }
)

VOID_TAGS = frozenset({"br", "hr", "img"})
DROP_CONTENT_TAGS = frozenset({"script", "style", "iframe", "object", "embed", "noscript"})

ALLOWED_ATTRS = {
    "a": frozenset({"href", "title", "target", "rel", "class"}),
    "img": frozenset({"src", "alt", "title", "width", "height", "class"}),
    "th": frozenset({"colspan", "rowspan", "scope", "class"}),
    "td": frozenset({"colspan", "rowspan", "class"}),
    "*": frozenset({"class"}),
}

SAFE_URL_SCHEMES = frozenset({"http", "https", "mailto", "tel", ""})


def _is_safe_url(value: str, allow_data_image: bool = False) -> bool:
    cleaned = value.strip().replace("\x00", "")
    lower = cleaned.lower()
    if allow_data_image and lower.startswith("data:image/"):
        return not lower.startswith("data:image/svg+xml")
    parsed = urlparse(cleaned)
    return parsed.scheme.lower() in SAFE_URL_SCHEMES


class _SafeHTMLParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.chunks: list[str] = []
        self._drop_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        tag_lower = tag.lower()
        if tag_lower in DROP_CONTENT_TAGS:
            self._drop_depth += 1
            return
        if self._drop_depth > 0 or tag_lower not in ALLOWED_TAGS:
            return

        allowed = ALLOWED_ATTRS.get(tag_lower, frozenset()) | ALLOWED_ATTRS["*"]
        safe_attrs: list[str] = []
        has_blank_target = False

        for attr_name, attr_val in attrs:
            name_lower = attr_name.lower()
            if name_lower.startswith("on") or name_lower not in allowed:
                continue
            val = attr_val or ""
            if name_lower == "href" and not _is_safe_url(val, allow_data_image=False):
                continue
            if name_lower == "src" and not _is_safe_url(val, allow_data_image=True):
                continue
            if name_lower == "target" and val == "_blank":
                has_blank_target = True
            safe_attrs.append(f'{name_lower}="{escape(val, quote=True)}"')

        if tag_lower == "a" and has_blank_target:
            if not any(a.startswith("rel=") for a in safe_attrs):
                safe_attrs.append('rel="noopener noreferrer"')

        attr_str = f" {' '.join(safe_attrs)}" if safe_attrs else ""
        if tag_lower in VOID_TAGS:
            self.chunks.append(f"<{tag_lower}{attr_str} />")
        else:
            self.chunks.append(f"<{tag_lower}{attr_str}>")

    def handle_endtag(self, tag: str):
        tag_lower = tag.lower()
        if tag_lower in DROP_CONTENT_TAGS:
            if self._drop_depth > 0:
                self._drop_depth -= 1
            return
        if self._drop_depth > 0 or tag_lower not in ALLOWED_TAGS or tag_lower in VOID_TAGS:
            return
        self.chunks.append(f"</{tag_lower}>")

    def handle_data(self, data: str):
        if self._drop_depth == 0:
            self.chunks.append(escape(data, quote=False))

    def handle_entityref(self, name: str):
        if self._drop_depth == 0:
            self.chunks.append(f"&{name};")

    def handle_charref(self, name: str):
        if self._drop_depth == 0:
            self.chunks.append(f"&#{name};")


def sanitize_html(raw_html: str) -> str:
    """Return sanitized HTML with unsafe tags, event handlers, and URLs stripped."""
    if not raw_html:
        return ""
    parser = _SafeHTMLParser()
    parser.feed(raw_html)
    parser.close()
    return "".join(parser.chunks)
