#!/usr/bin/env python3
"""
Static site generator for vmargato.com.

Converts markdown files to HTML using Tufte CSS styling with support for
sidenotes, margin notes, and newthought spans.

Usage:
    python build.py          # Build the site
    python build.py serve    # Build and start local server
    python build.py clean    # Remove output directory
"""

from __future__ import annotations

import argparse
import html
import http.server
import re
import shutil
import socketserver
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as etree
from xml.sax.saxutils import escape as xml_escape

import markdown
from markdown.extensions import Extension
from markdown.inlinepatterns import InlineProcessor
from markdown.treeprocessors import Treeprocessor

# =============================================================================
# Exceptions
# =============================================================================


class BuildError(Exception):
    """Base exception for build errors with user-friendly messages."""

    pass


class FrontmatterError(BuildError):
    """Error in post frontmatter."""

    pass


@dataclass(frozen=True)
class RenderResult:
    """Values computed during content rendering."""

    title: str
    description: str
    output_name: str


# =============================================================================
# Configuration
# =============================================================================

ROOT_DIR = Path(__file__).parent
POSTS_DIR = ROOT_DIR / "posts"
PAGES_DIR = ROOT_DIR / "pages"
TEMPLATES_DIR = ROOT_DIR / "templates"
OUTPUT_DIR = ROOT_DIR / "output"
STATIC_DIR = ROOT_DIR / "static"

# Site metadata
SITE_TITLE = "Vitor Margato"
SITE_URL = "https://vmargato.com"

# Internationalization
LANGUAGES = ["en", "pt"]

I18N = {
    "en": {
        "site_description": f"Personal site of {SITE_TITLE}",
    },
    "pt": {
        "site_description": f"Site pessoal de {SITE_TITLE}",
    },
}

PT_MONTHS = {
    "January": "janeiro",
    "February": "fevereiro",
    "March": "março",
    "April": "abril",
    "May": "maio",
    "June": "junho",
    "July": "julho",
    "August": "agosto",
    "September": "setembro",
    "October": "outubro",
    "November": "novembro",
    "December": "dezembro",
}

# Inline SVG flags for language selector (simplified circular flags)
LANG_FLAGS = {
    "en": (
        '<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
        '<clipPath id="fc"><circle cx="50" cy="50" r="50"/></clipPath>'
        '<g clip-path="url(#fc)">'
        '<rect width="100" height="100" fill="#bf0a30"/>'
        '<rect y="8" width="100" height="7.7" fill="#fff"/>'
        '<rect y="23" width="100" height="7.7" fill="#fff"/>'
        '<rect y="38" width="100" height="7.7" fill="#fff"/>'
        '<rect y="54" width="100" height="7.7" fill="#fff"/>'
        '<rect y="69" width="100" height="7.7" fill="#fff"/>'
        '<rect y="84" width="100" height="7.7" fill="#fff"/>'
        '<rect width="42" height="54" fill="#002868"/>'
        "</g></svg>"
    ),
    "pt": (
        '<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
        '<clipPath id="fc"><circle cx="50" cy="50" r="50"/></clipPath>'
        '<g clip-path="url(#fc)">'
        '<rect width="100" height="100" fill="#009c3b"/>'
        '<polygon points="5,50 50,10 95,50 50,90" fill="#ffdf00"/>'
        '<circle cx="50" cy="50" r="20" fill="#002776"/>'
        '<circle cx="50" cy="50" r="17" fill="none" stroke="#fff" stroke-width="1.5"/>'
        "</g></svg>"
    ),
}

# Minimum number of headings required to show table of contents
MIN_HEADINGS_FOR_TOC = 3

# Default port for local development server
DEFAULT_SERVER_PORT = 8000

# Date format for display
DATE_FORMAT_INPUT = "%Y-%m-%d"
DATE_FORMAT_OUTPUT = "%B %Y"  # e.g., "January 2026"


# =============================================================================
# Frontmatter Parsing
# =============================================================================


def parse_frontmatter(content: str, filepath: Path | None = None) -> tuple[dict[str, str], str]:
    """
    Parse YAML-like frontmatter from markdown content.

    Frontmatter is delimited by --- at the start of the file:

        ---
        title: My Post
        date: 2026-01-10
        ---

        Content here...

    Args:
        content: Raw markdown file content.
        filepath: Optional path for error messages.

    Returns:
        Tuple of (frontmatter dict, body content).

    Raises:
        FrontmatterError: If frontmatter is malformed.
    """
    frontmatter: dict[str, str] = {}
    body = content
    location = f" in {filepath}" if filepath else ""

    if content.startswith("---"):
        parts = content.split("---", 2)
        if len(parts) < 3:
            raise FrontmatterError(f"Malformed frontmatter{location}: missing closing '---'")

        fm_text = parts[1].strip()
        body = parts[2].strip()

        for line_num, line in enumerate(fm_text.split("\n"), start=2):
            line = line.strip()
            if not line:
                continue
            if ":" not in line:
                raise FrontmatterError(
                    f"Invalid frontmatter{location} at line {line_num}: "
                    f"expected 'key: value', got '{line}'"
                )
            key, value = line.split(":", 1)
            frontmatter[key.strip()] = value.strip().strip('"').strip("'")

    return frontmatter, body


def validate_frontmatter(frontmatter: dict[str, str], filepath: Path | None = None) -> list[str]:
    """
    Validate frontmatter and return list of warnings.

    Args:
        frontmatter: Parsed frontmatter dictionary.
        filepath: Optional path for warning messages.

    Returns:
        List of warning messages (empty if all is well).
    """
    warnings: list[str] = []
    location = filepath.name if filepath else "post"

    # Check for recommended fields
    if "title" not in frontmatter:
        warnings.append(f"{location}: missing 'title' in frontmatter (using filename)")

    if "date" not in frontmatter:
        warnings.append(f"{location}: missing 'date' in frontmatter (using file mtime)")

    if "excerpt" not in frontmatter:
        warnings.append(f"{location}: missing 'excerpt' (index page will show no description)")

    # Validate date format if present
    if "date" in frontmatter:
        try:
            datetime.strptime(frontmatter["date"], DATE_FORMAT_INPUT)
        except ValueError:
            warnings.append(
                f"{location}: invalid date format '{frontmatter['date']}' (expected YYYY-MM-DD)"
            )

    return warnings


# =============================================================================
# Tufte-Specific Conversions
# =============================================================================


# The Tufte syntax is parsed by Python-Markdown itself, as an inline pattern, so
# code spans and fenced blocks (which the library stashes before inline patterns
# run) keep {sn}, {mn} and {nt} literal.
TUFTE_RE = r"\{(sn|mn|nt)\}(.*?)\{/\1\}"
TUFTE_CLASSES = {"sn": "sidenote", "mn": "marginnote", "nt": "newthought"}


class TufteInlineProcessor(InlineProcessor):
    """
    Turn {sn}...{/sn}, {mn}...{/mn} and {nt}...{/nt} into spans.

    Sidenotes and margin notes get a temporary data-tufte attribute so
    TufteNoteTreeprocessor can add their label and checkbox afterwards.
    """

    def handleMatch(  # type: ignore[override]
        self, m: re.Match[str], data: str
    ) -> tuple[etree.Element, int, int]:
        kind = m.group(1)
        el = etree.Element("span", {"class": TUFTE_CLASSES[kind]})
        el.text = m.group(2)
        if kind != "nt":
            el.set("data-tufte", kind)
        return el, m.start(0), m.end(0)


class TufteNoteTreeprocessor(Treeprocessor):
    """
    Put the margin-toggle label and checkbox right before each note span.

    Sidenotes and margin notes share one counter, in document order.
    """

    def run(self, root: etree.Element) -> None:
        parents = {child: parent for parent in root.iter() for child in parent}
        notes = [el for el in root.iter("span") if el.get("data-tufte")]
        for counter, note in enumerate(notes, start=1):
            kind = note.attrib.pop("data-tufte")
            note_id = f"{kind}-{counter}"
            if kind == "sn":
                label = f'<label for="{note_id}" class="margin-toggle sidenote-number"></label>'
            else:
                label = f'<label for="{note_id}" class="margin-toggle">&#8853;</label>'
            toggle = f'<input type="checkbox" id="{note_id}" class="margin-toggle"/>'
            # Stashed as raw HTML (not elements) to keep the attribute order.
            placeholder = self.md.htmlStash.store(label + toggle)
            parent = parents[note]
            index = list(parent).index(note)
            if index == 0:
                parent.text = (parent.text or "") + placeholder
            else:
                prev = parent[index - 1]
                prev.tail = (prev.tail or "") + placeholder


class TufteExtension(Extension):
    """Python-Markdown extension for sidenotes, margin notes and newthoughts."""

    def extendMarkdown(self, md: markdown.Markdown) -> None:
        # Right after backticks (190): code spans are already stashed, while
        # links, emphasis and the other inline patterns still run inside notes.
        md.inlinePatterns.register(TufteInlineProcessor(TUFTE_RE, md), "tufte", 185)
        # After the inline patterns (20), before prettify (10).
        md.treeprocessors.register(TufteNoteTreeprocessor(md), "tufte_notes", 15)


# =============================================================================
# Table of Contents
# =============================================================================


def extract_headings(html: str) -> list[dict[str, str | int]]:
    """
    Extract h2 and h3 headings from HTML for table of contents.

    Args:
        html: HTML content to scan.

    Returns:
        List of heading dicts with 'level', 'id', and 'text' keys.
    """
    headings: list[dict[str, str | int]] = []
    pattern = r'<h([23])(?:\s+id="([^"]*)")?[^>]*>(.*?)</h\1>'

    for match in re.finditer(pattern, html, re.DOTALL):
        level = int(match.group(1))
        existing_id = match.group(2)
        text = match.group(3)

        # Strip HTML tags from heading text
        clean_text = re.sub(r"<[^>]+>", "", text).strip()

        # Generate ID if needed
        if existing_id:
            heading_id = existing_id
        else:
            heading_id = re.sub(r"[^\w\s-]", "", clean_text.lower())
            heading_id = re.sub(r"[\s]+", "-", heading_id)

        # Deduplicate IDs
        base_id = heading_id
        counter = 1
        while any(h["id"] == heading_id for h in headings):
            heading_id = f"{base_id}-{counter}"
            counter += 1

        headings.append({"level": level, "id": heading_id, "text": clean_text})

    return headings


def add_heading_ids(html: str, headings: list[dict[str, str | int]]) -> str:
    """
    Add IDs to h2 and h3 tags that don't have them.

    Args:
        html: HTML content.
        headings: List of heading metadata from extract_headings().

    Returns:
        HTML with IDs added to headings.
    """
    heading_index = 0

    def add_id(match: re.Match[str]) -> str:
        nonlocal heading_index
        if heading_index >= len(headings):
            return match.group(0)

        tag = match.group(1)
        existing_id = match.group(2)
        attrs = match.group(3) or ""
        content = match.group(4)

        heading = headings[heading_index]
        heading_index += 1

        if existing_id:
            return match.group(0)
        return f'<h{tag} id="{heading["id"]}"{attrs}>{content}</h{tag}>'

    pattern = r'<h([23])(?:\s+id="([^"]*)")?(\s[^>]*)?>(.+?)</h\1>'
    return re.sub(pattern, add_id, html, flags=re.DOTALL)


def generate_toc_html(headings: list[dict[str, str | int]]) -> str:
    """
    Generate HTML for the table of contents.

    Args:
        headings: List of heading metadata from extract_headings().

    Returns:
        HTML string for the ToC navigation.
    """
    if not headings:
        return ""

    lines = ['<nav class="toc" aria-label="Table of contents">', '<ul class="toc-list">']

    for heading in headings:
        level_class = "toc-h2" if heading["level"] == 2 else "toc-h3"
        lines.append(
            f'<li class="{level_class}"><a href="#{heading["id"]}">{heading["text"]}</a></li>'
        )

    lines.append("</ul>")
    lines.append("</nav>")

    return "\n".join(lines)


# =============================================================================
# Markdown to HTML Conversion
# =============================================================================


def markdown_to_html(text: str) -> tuple[str, list[dict[str, str | int]]]:
    """
    Convert markdown to HTML with Tufte extensions.

    Args:
        text: Markdown content.

    Returns:
        Tuple of (HTML string, list of headings).
    """
    md = markdown.Markdown(extensions=["fenced_code", "tables", "toc", TufteExtension()])
    html = md.convert(text)

    # Extract headings for ToC
    headings = extract_headings(html)

    # Add IDs to headings that don't have them
    html = add_heading_ids(html, headings)

    return html, headings


# =============================================================================
# Template Rendering
# =============================================================================

_template_cache: dict[str, str] = {}


def render_template(template_name: str, context: dict[str, object]) -> str:
    """
    Simple template rendering with mustache-like syntax.

    Supports:
        {{variable}} - Variable substitution, HTML-escaped
        {{{variable}}} - Variable substitution, inserted raw (for values that are HTML)
        {{#key}}...{{/key}} - Conditionals and loops

    Args:
        template_name: Name of template file in templates directory.
        context: Dictionary of template variables.

    Returns:
        Rendered HTML string.

    Raises:
        BuildError: If the template uses a variable missing from the context.
    """
    template_path = TEMPLATES_DIR / template_name
    cache_key = str(template_path)
    if cache_key not in _template_cache:
        _template_cache[cache_key] = template_path.read_text()
    template = _template_cache[cache_key]

    # Blocks and variables are matched in a single left-to-right pass, so text
    # that was just inserted (a post body, a title) is never scanned again.
    def render_content(content: str, ctx: dict[str, object]) -> str:
        def replace(match: re.Match[str]) -> str:
            key = match.group(1)
            if key is not None:
                inner = match.group(2)
                value = ctx.get(key)
                if isinstance(value, list):
                    # Loop items see the outer context too, item keys first
                    return "".join(
                        render_content(inner, {**ctx, **item} if isinstance(item, dict) else ctx)
                        for item in value
                    )
                elif value:
                    return render_content(inner, ctx)
                return ""

            raw_key = match.group(3)
            key = raw_key or match.group(4)
            if key not in ctx:
                raise BuildError(f"Template {template_name}: unknown variable '{key}'")
            value = ctx[key]
            text = str(value) if value else ""
            return text if raw_key else html.escape(text, quote=True)

        return re.sub(
            r"\{\{#(\w+)\}\}(.*?)\{\{/\1\}\}|\{\{\{(\w+)\}\}\}|\{\{(\w+)\}\}",
            replace,
            content,
            flags=re.DOTALL,
        )

    return render_content(template, context)


# =============================================================================
# Date Formatting
# =============================================================================


def format_date(date_str: str, lang: str = "en") -> str:
    """
    Format a date string as month and year for display.

    The day is left out on purpose; the full date stays in the datetime attribute.

    Args:
        date_str: Date in YYYY-MM-DD format.
        lang: Language code ("en" or "pt").

    Returns:
        Formatted date string (e.g., "January 2026" or "Janeiro de 2026").
    """
    try:
        dt = datetime.strptime(date_str, DATE_FORMAT_INPUT)
        if lang == "pt":
            month_en = dt.strftime("%B")
            month_pt = PT_MONTHS.get(month_en, month_en)
            return f"{month_pt.capitalize()} de {dt.year}"
        return dt.strftime(DATE_FORMAT_OUTPUT)
    except ValueError:
        return date_str


def get_other_lang(lang: str) -> str:
    """Return the alternate language code."""
    return "en" if lang == "pt" else "pt"


def find_content_pairs(content_dir: Path) -> dict[str, dict[str, Path]]:
    """
    Find content files across languages and pair them by slug.

    Args:
        content_dir: Base content directory (e.g., POSTS_DIR or PAGES_DIR).

    Returns:
        Dict mapping slug to {lang: Path}, e.g. {"hello-world": {"en": Path, "pt": Path}}.
    """
    pairs: dict[str, dict[str, Path]] = {}
    for lang in LANGUAGES:
        lang_dir = content_dir / lang
        if lang_dir.exists():
            for md in sorted(lang_dir.glob("*.md")):
                slug = md.stem
                if slug not in pairs:
                    pairs[slug] = {}
                pairs[slug][lang] = md
    return pairs


# =============================================================================
# Build Functions
# =============================================================================


def _render_content(
    md_path: Path,
    lang: str,
    has_alternate: bool,
    frontmatter: dict[str, str],
    body: str,
    root: str,
    output_dir: Path,
    content_template: str,
    url_prefix: str,
    og_type: str = "website",
    extra_template_vars: dict[str, object] | None = None,
) -> RenderResult:
    """
    Shared rendering logic for posts and pages.

    Converts markdown to HTML, generates ToC, renders templates, writes output.

    Args:
        md_path: Path to markdown source file (for deriving output name).
        lang: Language code ("en" or "pt").
        has_alternate: Whether an alternate language version exists.
        frontmatter: Parsed frontmatter dictionary.
        body: Markdown body content.
        root: Relative path to site root (e.g., "../../" or "../").
        output_dir: Directory to write the output file into.
        content_template: Name of the inner template (e.g., "post.html").
        url_prefix: Path segment between /{lang}/ and {output_name} in URLs
            (e.g., "posts/" for posts, "" for pages).
        og_type: Open Graph type ("article" or "website").
        extra_template_vars: Additional variables for the content template.

    Returns:
        RenderResult with computed title, description, and output filename.
    """
    title = frontmatter.get("title", md_path.stem.replace("-", " ").title())
    subtitle = frontmatter.get("subtitle", "")
    description = frontmatter.get("description", frontmatter.get("excerpt", ""))

    body_html, headings = markdown_to_html(body)
    toc_html = generate_toc_html(headings)
    has_toc = len(headings) >= MIN_HEADINGS_FOR_TOC

    other = get_other_lang(lang)
    output_name = md_path.stem + ".html"

    # Build content template context
    content_vars: dict[str, object] = {
        "title": title,
        "subtitle": subtitle,
        "body": body_html,
        "toc": toc_html,
        "has_toc": has_toc,
        "root": root,
    }
    if extra_template_vars:
        content_vars.update(extra_template_vars)

    inner_html = render_template(content_template, content_vars)

    # Compute URLs
    other_lang_url = f"{root}{other}/{url_prefix}{output_name}"
    canonical_url = f"{SITE_URL}/{lang}/{url_prefix}{output_name}"
    # hreflang needs absolute URLs; the visible toggle stays relative for local serving
    other_lang_canonical_url = f"{SITE_URL}/{other}/{url_prefix}{output_name}"

    full_html = render_template(
        "base.html",
        {
            "title": title,
            "content": inner_html,
            "description": description,
            "og_type": og_type,
            "root": root,
            "lang": lang,
            "other_lang": other,
            "has_alternate": has_alternate,
            "other_lang_url": other_lang_url,
            "lang_flag": LANG_FLAGS[other],
            "home_url": f"{root}{lang}/index.html",
            "canonical_url": canonical_url,
            "other_lang_canonical_url": other_lang_canonical_url,
        },
    )

    output_path = output_dir / output_name
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(full_html)
    print(f"  Built: {output_path.relative_to(ROOT_DIR)}")

    return RenderResult(title=title, description=description, output_name=output_name)


def build_post(
    md_path: Path,
    lang: str,
    has_alternate: bool = False,
    warnings: list[str] | None = None,
) -> dict[str, object]:
    """
    Build a single post and return its metadata.

    Args:
        md_path: Path to markdown source file.
        lang: Language code ("en" or "pt").
        has_alternate: Whether an alternate language version exists.
        warnings: Optional list to collect validation warnings.

    Returns:
        Dictionary of post metadata for index page.

    Raises:
        BuildError: If the post cannot be built.
    """
    try:
        content = md_path.read_text()
    except OSError as e:
        raise BuildError(f"Cannot read {md_path}: {e}") from e

    frontmatter, body = parse_frontmatter(content, md_path)

    # Validate and collect warnings
    if warnings is not None:
        warnings.extend(validate_frontmatter(frontmatter, md_path))

    # Date handling with mtime fallback
    published_date = frontmatter.get("date", "")
    if not published_date:
        file_mtime = datetime.fromtimestamp(md_path.stat().st_mtime)
        published_date = file_mtime.strftime(DATE_FORMAT_INPUT)

    result = _render_content(
        md_path=md_path,
        lang=lang,
        has_alternate=has_alternate,
        frontmatter=frontmatter,
        body=body,
        root="../../",
        output_dir=OUTPUT_DIR / lang / "posts",
        content_template="post.html",
        url_prefix="posts/",
        og_type="article",
        extra_template_vars={
            "published_date": format_date(published_date, lang),
            "published_date_iso": published_date,
        },
    )

    return {
        "title": result.title,
        "published_date": published_date,
        "published_date_formatted": format_date(published_date, lang),
        "excerpt": result.description,
        "url": f"posts/{result.output_name}",
        "path": md_path,
        "draft": frontmatter.get("draft", "").lower() == "true",
    }


def _render_index_page(
    posts: list[dict[str, object]],
    lang: str,
    *,
    root: str,
    other_lang_url: str,
    home_url: str,
    canonical_url: str,
) -> str:
    """
    Render a language's homepage HTML.

    Shared by build_index (under /{lang}/) and build_root_index (at /), which
    differ only in how their relative paths resolve.
    """
    strings = I18N[lang]
    other = get_other_lang(lang)

    posts = sorted(posts, key=lambda p: str(p["published_date"]), reverse=True)

    # Load about page content for the homepage
    about_path = PAGES_DIR / lang / "about.md"
    about_html = ""
    if about_path.exists():
        about_raw = about_path.read_text()
        _, about_body = parse_frontmatter(about_raw, about_path)
        about_html, _ = markdown_to_html(about_body)

    index_content = render_template("index.html", {"posts": posts, "about_html": about_html})

    return render_template(
        "base.html",
        {
            "title": "Home",
            "content": index_content,
            "description": strings["site_description"],
            "og_type": "website",
            "root": root,
            "lang": lang,
            "other_lang": other,
            "has_alternate": True,
            "other_lang_url": other_lang_url,
            "lang_flag": LANG_FLAGS[other],
            "home_url": home_url,
            "canonical_url": canonical_url,
            "other_lang_canonical_url": f"{SITE_URL}/{other}/",
        },
    )


def build_index(posts: list[dict[str, object]], lang: str) -> None:
    """
    Build the index page for a given language.

    Args:
        posts: List of post metadata dictionaries.
        lang: Language code ("en" or "pt").
    """
    other = get_other_lang(lang)
    full_html = _render_index_page(
        posts,
        lang,
        root="../",
        other_lang_url=f"../{other}/index.html",
        home_url=f"../{lang}/index.html",
        canonical_url=f"{SITE_URL}/{lang}/",
    )

    output_path = OUTPUT_DIR / lang / "index.html"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(full_html)
    print(f"  Built: {output_path.relative_to(ROOT_DIR)}")


def build_page(
    md_path: Path,
    lang: str,
    has_alternate: bool = False,
    warnings: list[str] | None = None,
) -> None:
    """
    Build a single standalone page (e.g. About).

    Pages are simpler than posts: no date required, no listing.
    Output goes to output/{lang}/slug.html.

    Args:
        md_path: Path to markdown source file.
        lang: Language code ("en" or "pt").
        has_alternate: Whether an alternate language version exists.
        warnings: Optional list to collect validation warnings.
    """
    try:
        content = md_path.read_text()
    except OSError as e:
        raise BuildError(f"Cannot read {md_path}: {e}") from e

    frontmatter, body = parse_frontmatter(content, md_path)

    if warnings is not None:
        warnings.extend(validate_frontmatter(frontmatter, md_path))

    _render_content(
        md_path=md_path,
        lang=lang,
        has_alternate=has_alternate,
        frontmatter=frontmatter,
        body=body,
        root="../",
        output_dir=OUTPUT_DIR / lang,
        content_template="page.html",
        url_prefix="",
    )


def build_feed(posts: list[dict[str, object]], lang: str) -> None:
    """
    Generate an Atom feed from published posts.

    Args:
        posts: List of post metadata dictionaries.
        lang: Language code ("en" or "pt").
    """
    posts = sorted(posts, key=lambda p: str(p["published_date"]), reverse=True)

    entries: list[str] = []
    for post in posts[:20]:
        entries.append(
            f"  <entry>\n"
            f"    <title>{xml_escape(str(post['title']))}</title>\n"
            f'    <link href="{SITE_URL}/{lang}/{post["url"]}"/>\n'
            f"    <id>{SITE_URL}/{lang}/{post['url']}</id>\n"
            f"    <updated>{post['published_date']}T00:00:00Z</updated>\n"
            f"    <summary>{xml_escape(str(post.get('excerpt', '')))}</summary>\n"
            f"  </entry>"
        )

    now = datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")
    feed = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="{lang}">\n'
        f"  <title>{SITE_TITLE}</title>\n"
        f'  <link href="{SITE_URL}/{lang}/feed.xml" rel="self"/>\n'
        f'  <link href="{SITE_URL}/{lang}/"/>\n'
        f"  <updated>{now}</updated>\n"
        f"  <id>{SITE_URL}/{lang}/</id>\n"
        f"  <author>\n"
        f"    <name>{SITE_TITLE}</name>\n"
        f"  </author>\n" + "\n".join(entries) + "\n"
        "</feed>\n"
    )

    output_path = OUTPUT_DIR / lang / "feed.xml"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(feed)
    print(f"  Built: {output_path.relative_to(ROOT_DIR)}")


def copy_static() -> None:
    """Copy static assets to output directory."""
    output_static = OUTPUT_DIR / "static"
    if output_static.exists():
        shutil.rmtree(output_static)
    shutil.copytree(STATIC_DIR, output_static)
    print("  Copied: static/")


def build_root_index(posts: list[dict[str, object]]) -> None:
    """
    Build the root index.html: the PT homepage served directly at /.

    The apex URL shows real content instead of a blank JS redirect page, so
    no-JS visitors and link previews get the PT homepage. A small head script
    still sends readers to /en/ when they chose EN earlier (localStorage) or
    their browser explicitly reports English; everyone else reads PT with
    zero extra hops. The canonical points at /pt/, which this page duplicates.
    """
    rooted_posts = [dict(p, url=f"pt/{p['url']}") for p in posts]
    full_html = _render_index_page(
        rooted_posts,
        "pt",
        root="",
        other_lang_url="en/index.html",
        home_url="./",
        canonical_url=f"{SITE_URL}/pt/",
    )

    head_extra = f"""
    <link rel="alternate" hreflang="x-default" href="{SITE_URL}/">
    <script>
    (function () {{
        var pref = null;
        try {{ pref = localStorage.getItem('lang-preference'); }} catch (e) {{ /* private mode */ }}
        var wantsEn = pref === 'en' ||
            (!pref && (navigator.language || '').toLowerCase().indexOf('en') === 0);
        if (wantsEn) {{ window.location.replace('/en/index.html'); }}
    }})();
    </script>"""
    full_html = full_html.replace("<head>", "<head>" + head_extra, 1)

    output_path = OUTPUT_DIR / "index.html"
    output_path.write_text(full_html)
    print(f"  Built: {output_path.relative_to(ROOT_DIR)} (root: PT homepage + EN redirect)")


def clean() -> None:
    """Remove the output directory."""
    if OUTPUT_DIR.exists():
        shutil.rmtree(OUTPUT_DIR)
        print(f"Cleaned: {OUTPUT_DIR}")
    else:
        print("Nothing to clean.")


def _validate_build_dirs() -> bool:
    """Check that required source directories exist."""
    if not TEMPLATES_DIR.exists():
        print(f"Error: Templates directory not found: {TEMPLATES_DIR}")
        return False
    if not STATIC_DIR.exists():
        print(f"Error: Static directory not found: {STATIC_DIR}")
        return False
    return True


def _prepare_output_dir() -> None:
    """Clean and recreate output directory, then copy static assets."""
    if OUTPUT_DIR.exists():
        shutil.rmtree(OUTPUT_DIR)
    OUTPUT_DIR.mkdir()
    copy_static()


def _build_language(
    lang: str,
    post_pairs: dict[str, dict[str, Path]],
    page_pairs: dict[str, dict[str, Path]],
    warnings: list[str],
    errors: list[str],
) -> tuple[int, int, list[dict[str, object]]]:
    """
    Build all content for a single language.

    Returns (post_count, page_count, public_posts). The public (non-draft)
    posts go to build_root_index after the per-language loop.
    """
    print(f"  [{lang.upper()}]")

    # Build posts
    posts: list[dict[str, object]] = []
    for _slug, lang_paths in sorted(post_pairs.items()):
        if lang not in lang_paths:
            continue
        has_alternate = get_other_lang(lang) in lang_paths
        try:
            post_meta = build_post(lang_paths[lang], lang, has_alternate, warnings)
            posts.append(post_meta)
        except BuildError as e:
            errors.append(str(e))
            print(f"    Error: {e}")

    # Filter drafts and build index
    public_posts = [p for p in posts if not p.get("draft")]
    build_index(public_posts, lang)

    # Build standalone pages (about is inlined on the homepage)
    page_count = 0
    for slug, lang_paths in sorted(page_pairs.items()):
        if slug == "about":
            continue
        if lang not in lang_paths:
            continue
        has_alternate = get_other_lang(lang) in lang_paths
        try:
            build_page(lang_paths[lang], lang, has_alternate, warnings)
            page_count += 1
        except BuildError as e:
            errors.append(str(e))
            print(f"    Error: {e}")

    # Build Atom feed
    if public_posts:
        build_feed(public_posts, lang)

    return len(posts), page_count, public_posts


def _copy_cname() -> None:
    """Copy CNAME file for GitHub Pages if it exists."""
    cname_path = ROOT_DIR / "CNAME"
    if cname_path.exists():
        shutil.copy2(cname_path, OUTPUT_DIR / "CNAME")
        print("  Copied: CNAME")


def build(strict: bool = False) -> bool:
    """
    Build the entire site in all configured languages.

    Args:
        strict: Treat frontmatter validation warnings as errors.

    Returns:
        True if build succeeded, False if there were errors.
    """
    print("Building site...")
    print()

    _template_cache.clear()

    if not _validate_build_dirs():
        return False

    warnings: list[str] = []
    errors: list[str] = []

    _prepare_output_dir()

    post_pairs = find_content_pairs(POSTS_DIR)
    page_pairs = find_content_pairs(PAGES_DIR)

    total_posts = 0
    total_pages = 0
    pt_public_posts: list[dict[str, object]] = []
    for lang in LANGUAGES:
        posts, pages, public_posts = _build_language(lang, post_pairs, page_pairs, warnings, errors)
        if lang == "pt":
            pt_public_posts = public_posts
        total_posts += posts
        total_pages += pages

    build_root_index(pt_public_posts)
    _copy_cname()

    if warnings:
        print()
        print("Warnings:")
        for warning in warnings:
            print(f"  - {warning}")

    print()
    if errors:
        print(f"Build completed with {len(errors)} error(s).")
        return False

    if strict and warnings:
        print(f"Build failed in strict mode with {len(warnings)} warning(s).")
        return False

    print(
        f"Done! Built {total_posts} post(s) and {total_pages} page(s) "
        f"across {len(LANGUAGES)} language(s)."
    )
    print(f"Open {OUTPUT_DIR / 'index.html'} in your browser.")
    return True


def serve(port: int = DEFAULT_SERVER_PORT) -> None:
    """
    Build the site and start a local development server.

    Args:
        port: Port number for the server.
    """
    if not build():
        print("Server not started due to build errors.")
        sys.exit(1)

    print()
    print(f"Starting server at http://localhost:{port}")
    print("Press Ctrl+C to stop.")
    print()

    import os

    os.chdir(OUTPUT_DIR)

    handler = http.server.SimpleHTTPRequestHandler
    with socketserver.TCPServer(("", port), handler) as httpd:
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nServer stopped.")


# =============================================================================
# CLI Entry Point
# =============================================================================


def main() -> None:
    """Main entry point with CLI argument parsing."""
    parser = argparse.ArgumentParser(
        description="Static site generator for vmargato.com.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    python build.py          Build the site
    python build.py build --strict
                             Build, failing on frontmatter warnings
    python build.py serve    Build and start local server
    python build.py clean    Remove output directory
        """,
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # Build command (default)
    build_parser = subparsers.add_parser("build", help="Build the site (default)")
    build_parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat frontmatter warnings as errors",
    )

    # Serve command
    serve_parser = subparsers.add_parser("serve", help="Build and start local server")
    serve_parser.add_argument(
        "-p",
        "--port",
        type=int,
        default=DEFAULT_SERVER_PORT,
        help=f"Port for the server (default: {DEFAULT_SERVER_PORT})",
    )

    # Clean command
    subparsers.add_parser("clean", help="Remove output directory")

    args = parser.parse_args()

    if args.command == "serve":
        serve(args.port)
    elif args.command == "clean":
        clean()
    else:
        # Default to build
        sys.exit(0 if build(strict=getattr(args, "strict", False)) else 1)


if __name__ == "__main__":
    main()
