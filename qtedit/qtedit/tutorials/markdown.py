"""A tutorial text to HTML (tutorials.js parseMarkdown): its EJS, the
tutorial's own Markdown (element pictures, callback and callout links),
then GitHub flavored Markdown, which Qt's QTextDocument reads (with the
inline HTML tutorials use: spans, <i class="icon icon-x"></i>, links).

Links get schemes the panel handles: tutorial-callback:name and
tutorial-callout:name for [label][callback:name] / [label][callout:name]
(and the javascript: links to logicCallback / logicCallout /
openUrlInDefaultBrowser tutorials wrote by hand); http(s) links open in
the default browser (Komodo rewrote them to do that).

Pictures are image resources the caller adds to the document that shows
the HTML: ![element:#id] (a grab of a Komodo element, with the
tutorial-element-ss-padding pref around it) and Komodo's icon font icons
(<i class="icon icon-bars"></i>), which a QTextDocument can't draw from
CSS classes.

Komodo bugs not copied:
- an element picture whose element was not there became <img src="">,
  a broken picture; it is left out.
"""
import html
import logging
import re

from PySide6.QtCore import QUrl
from PySide6.QtGui import QTextDocument

from qtedit.tutorials import ejs

log = logging.getLogger("qtedit.tutorials")

__all__ = ["Rendered", "parse_markdown", "markdown_to_html"]

ELEMENT_RE = re.compile(r"!\[(element):([\w\s_'#:/,.-]+)\]")
LINK_RE = re.compile(r"\[([^\n\r\t<>]*?)\]\[(callback|callout):([\w\s_-]+)\]")
ICON_RE = re.compile(r"<i\s+class=\"icon\s+icon-([\w-]+)\"\s*>\s*</i>")
JS_LINK_RE = re.compile(
    r"""javascript:topWindow\.(?:require\(\s*['"]tutorials(?:/tutorials)?['"]\s*\)\.logic(Callback|Callout)"""
    r"""|ko\.browse\.(openUrlInDefaultBrowser))\(\s*['"]([^'"]*)['"]\s*\)""")
ICON_SIZE = 14


class Rendered:
    """parse_markdown's result: the HTML and the pictures it shows
    (url string -> QPixmap or QImage)."""

    def __init__(self, html_text="", resources=None):
        self.html = html_text
        self.resources = resources or {}


def _js_link(match):
    kind, url, arg = match.group(1), match.group(2), match.group(3)
    if url:
        return arg
    return f"tutorial-{kind.lower()}:{arg}"


def rewrite_links(text):
    """Hand written javascript: links to the panel's schemes."""
    return JS_LINK_RE.sub(_js_link, text)


def markdown_to_html(text, resources=None):
    """GitHub flavored Markdown as an HTML fragment (the <body>'s
    content of QTextDocument's HTML)."""
    doc = QTextDocument()
    for url, image in (resources or {}).items():
        doc.addResource(QTextDocument.ResourceType.ImageResource, QUrl(url), image)
    doc.setMarkdown(text, QTextDocument.MarkdownFeature.MarkdownDialectGitHub)
    out = doc.toHtml()
    start = out.find("<body")
    if start != -1:
        start = out.find(">", start) + 1
        end = out.rfind("</body>")
        out = out[start:end if end != -1 else len(out)]
    return out.strip()


def parse_markdown(text, grab_element=None, icon_image=None, platform=None):
    """parseMarkdown: `text` as HTML. grab_element(selector) gives a
    picture of an element (or None), icon_image(name) one of an icon."""
    text = str(text or "")
    try:
        text = ejs.render(text, platform)
    except ejs.EjsError:
        log.debug("Parsing of EJS failed")
    resources = {}
    counter = [0]

    def element(match):
        picture = grab_element(match.group(2).strip()) if grab_element is not None else None
        if picture is None or picture.isNull():
            log.warning("Element could not be found: %s", match.group(2))
            return ""
        counter[0] += 1
        url = f"tutorial-element:{counter[0]}"
        resources[url] = picture
        return f"![element]({url})"
    text = ELEMENT_RE.sub(element, text)

    def link(match):
        label, kind, name = match.group(1), match.group(2), match.group(3).strip()
        return f"[{label}](tutorial-{kind}:{name})"
    text = LINK_RE.sub(link, text)
    text = rewrite_links(text)

    def icon(match):
        name = match.group(1)
        picture = icon_image(name) if icon_image is not None else None
        if picture is None or picture.isNull():
            return ""
        url = f"tutorial-icon:{name}"
        resources[url] = picture
        return f'<img src="{url}" width="{ICON_SIZE}" height="{ICON_SIZE}" />'
    text = ICON_RE.sub(icon, text)
    return Rendered(markdown_to_html(text, resources), resources)


def escape(text):
    return html.escape(str(text if text is not None else ""), quote=False)
