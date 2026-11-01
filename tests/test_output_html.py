"""Tests on the HTML the real templates produce, parsed the way a browser would."""

from collections.abc import Iterator
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

import pytest

import build

SITE = build.SITE_URL

TITLE = 'Tom & Jerry <3 "quoted"'
EXCERPT = 'The "Product Builder" narrative & a <b> tag that is just text.'


class PageParser(HTMLParser):
    """Collect the parts of a page these tests look at."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.hreflang: dict[str, str] = {}
        self.title = ""
        self.h1 = ""
        self.excerpts: list[str] = []
        self.links: list[str] = []
        self.tags: list[tuple[str, dict[str, str]]] = []
        self._capture: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        self.tags.append((tag, a))
        if tag == "meta":
            key = a.get("name") or a.get("property")
            if key:
                self.meta[key] = a.get("content", "")
        elif tag == "link" and a.get("rel") == "alternate" and "hreflang" in a:
            self.hreflang[a["hreflang"]] = a.get("href", "")
        elif tag == "title":
            self._capture = "title"
        elif tag == "h1":
            self._capture = "h1"
        elif tag == "a":
            self._capture = "a"
            self.links.append("")
        elif tag == "p" and a.get("class") == "post-excerpt":
            self._capture = "excerpt"
            self.excerpts.append("")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("title", "h1", "p", "a"):
            self._capture = None

    def handle_data(self, data: str) -> None:
        if self._capture == "title":
            self.title += data
        elif self._capture == "h1":
            self.h1 += data
        elif self._capture == "a":
            self.links[-1] += data
        elif self._capture == "excerpt":
            self.excerpts[-1] += data

    def has(self, tag: str, **attrs: str) -> bool:
        return any(t == tag and all(a.get(k) == v for k, v in attrs.items()) for t, a in self.tags)


def parse(path: Path) -> PageParser:
    p = PageParser()
    p.feed(path.read_text())
    p.close()
    return p


POST_BODY = """
## First section

Some **bold** text.

## Second section

More.

## Third section

End.
"""


@pytest.fixture
def site(tmp_path: Path) -> Iterator[Path]:
    """Run the full build with the real templates on a small content tree."""
    names = ["ROOT_DIR", "POSTS_DIR", "PAGES_DIR", "OUTPUT_DIR", "STATIC_DIR"]
    saved = {n: getattr(build, n) for n in names}
    build.ROOT_DIR = tmp_path
    build.POSTS_DIR = tmp_path / "posts"
    build.PAGES_DIR = tmp_path / "pages"
    build.OUTPUT_DIR = tmp_path / "output"
    build.STATIC_DIR = tmp_path / "static"
    build.STATIC_DIR.mkdir()

    for lang in build.LANGUAGES:
        d = build.POSTS_DIR / lang
        d.mkdir(parents=True)
        (d / "quoted.md").write_text(
            f"---\ntitle: '{TITLE}'\ndate: 2026-03-01\nexcerpt: {EXCERPT}\n---\n{POST_BODY}"
        )
        p = build.PAGES_DIR / lang
        p.mkdir(parents=True)
        (p / "about.md").write_text("---\ntitle: About\n---\n\nAbout *me*.")
        (p / "colophon.md").write_text(
            "---\ntitle: Colophon\ndescription: How it's made.\n---\n\nText."
        )
    (build.POSTS_DIR / "en" / "solo.md").write_text(
        "---\ntitle: Solo\ndate: 2026-01-01\nexcerpt: Only in English.\n---\n\nText."
    )

    assert build.build()
    yield build.OUTPUT_DIR

    for n, v in saved.items():
        setattr(build, n, v)
    build._template_cache.clear()


class TestTextValuesAreEscaped:
    """Plain-text frontmatter values survive quotes, < and & intact."""

    def test_post_head_and_heading(self, site: Path) -> None:
        page = parse(site / "en" / "posts" / "quoted.html")
        assert page.meta["description"] == EXCERPT
        assert page.meta["og:description"] == EXCERPT
        assert page.meta["og:title"] == f"{TITLE} - Vitor Margato"
        assert page.title == f"{TITLE} - Vitor Margato"
        assert page.h1 == TITLE

    def test_index_lists_title_and_excerpt(self, site: Path) -> None:
        for path in (site / "en" / "index.html", site / "index.html"):
            page = parse(path)
            assert EXCERPT in page.excerpts, path
            assert TITLE in page.links, path
            assert not page.has("b"), f"excerpt markup leaked into {path}"

    def test_feed_is_not_double_escaped(self, site: Path) -> None:
        ns = {"a": "http://www.w3.org/2005/Atom"}
        feed = ElementTree.parse(site / "en" / "feed.xml").getroot()
        titles = [e.findtext("a:title", namespaces=ns) for e in feed.findall("a:entry", ns)]
        summaries = [e.findtext("a:summary", namespaces=ns) for e in feed.findall("a:entry", ns)]
        assert TITLE in titles
        assert EXCERPT in summaries

    def test_html_values_stay_html(self, site: Path) -> None:
        """Body, ToC, flag and the about text are markup and must not be escaped."""
        post = parse(site / "en" / "posts" / "quoted.html")
        assert post.has("strong")
        assert post.has("nav", **{"class": "toc"})
        assert post.has("svg")
        home = parse(site / "en" / "index.html")
        assert home.has("em")
        raw = (site / "en" / "posts" / "quoted.html").read_text()
        assert "&lt;strong&gt;" not in raw
        assert "&lt;svg" not in raw


class TestHreflang:
    """hreflang links are absolute and include the page's own language."""

    def test_post(self, site: Path) -> None:
        for lang in build.LANGUAGES:
            page = parse(site / lang / "posts" / "quoted.html")
            assert page.hreflang == {
                "en": f"{SITE}/en/posts/quoted.html",
                "pt": f"{SITE}/pt/posts/quoted.html",
            }

    def test_page(self, site: Path) -> None:
        page = parse(site / "pt" / "colophon.html")
        assert page.hreflang == {
            "en": f"{SITE}/en/colophon.html",
            "pt": f"{SITE}/pt/colophon.html",
        }

    def test_language_index(self, site: Path) -> None:
        page = parse(site / "en" / "index.html")
        assert page.hreflang == {"en": f"{SITE}/en/", "pt": f"{SITE}/pt/"}

    def test_root_index(self, site: Path) -> None:
        page = parse(site / "index.html")
        assert page.hreflang == {
            "en": f"{SITE}/en/",
            "pt": f"{SITE}/pt/",
            "x-default": f"{SITE}/",
        }

    def test_untranslated_post_has_none(self, site: Path) -> None:
        page = parse(site / "en" / "posts" / "solo.html")
        assert page.hreflang == {}
