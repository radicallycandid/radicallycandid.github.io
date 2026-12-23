# CLAUDE.md

## Project

vmargato.com, a personal blog built on a custom static site generator. No framework. No CMS. One Python script (`build.py`, ~1150 lines) that converts Markdown to HTML.

Live at **vmargato.com**, deployed via GitHub Pages.

Vitor is the sole developer. Commit and push straight to `main`, no PR flow. A push to `main` deploys, so run the checks first and confirm CI is green on the pushed SHA afterwards.

## Commands

```bash
make install-dev         # uv sync --extra dev (pinned by uv.lock)
uv run python build.py                  # Build the site (output/ directory)
uv run python build.py build --strict   # Build, failing on frontmatter warnings (what CI runs)
uv run python build.py serve            # Build + local server on :8000
uv run python build.py clean            # Remove output/
make test                               # Run pytest
make lint                               # Run ruff check + format check
make typecheck                          # Run mypy --strict
```

Dependencies live only in `pyproject.toml`; `uv.lock` pins them. Run tools through `uv run`. A failed build exits with status 1.

After any content or template change, run `uv run python build.py` and check `output/` before committing. The `output/` directory is gitignored. Deployment is GitHub Actions (`.github/workflows/`): a test job runs on every push and pull request (`uv sync --locked`, ruff check, ruff format --check, mypy on `build.py` and `tests`, pytest), and on pushes to `main` a deploy job then runs `build.py build --strict` and uploads `output/` to GitHub Pages.

## Repository structure

```
posts/{en,pt}/*.md          Blog posts (bilingual, paired by filename slug)
pages/{en,pt}/*.md          Standalone pages (about)
templates/*.html            Mustache-like templates (base, post, page, index)
static/css/                 tufte.css (foundation, @font-face) + custom.css (theme, layout) + embed-fonts.css
static/js/                  theme.js, lang.js, toc.js
static/embeds/              Interactive D3.js visualizations (standalone HTML)
static/vendor/              Vendored D3 (d3-7.9.0.min.js)
static/css/eb-garamond/     EB Garamond 400, 400 italic and 700 (woff2, ' and " redrawn straight)
static/css/source-code-pro/ Source Code Pro 400 (woff2)
static/css/inter/           Inter, used by the embeds
tests/                      pytest suite for build.py
build.py                    The entire build system
```

## Content conventions

- Every post and page lives in both `en/` and `pt/`. Filenames must match across languages for the bilingual toggle to work.
- Frontmatter is YAML-like between `---` fences. Required fields: `title`, `date` (YYYY-MM-DD), `excerpt`. Optional: `draft: true` (accessible by direct URL but hidden from index and feed).
- Tufte extensions in markdown: `{mn}margin note{/mn}`, `{sn}sidenote{/sn}`, `{nt}new thought{/nt}`.
- Raw HTML in markdown passes through untouched. Interactive embeds use `<div class="graph-embed">` with an iframe pointing to `static/embeds/`.
- Each embed is one file for both languages: `?lang=pt|en` (default `en`) picks strings from its `STRINGS` dictionary, and `?embed` hides standalone chrome (theme toggle, instructions). Iframes use `?embed&amp;lang=en` or `?embed&amp;lang=pt`. Theme sync is a `storage` listener on `theme-preference`: the parent's theme.js writes localStorage, which fires the event in same-origin iframes.

## Writing style

- Direct, honest tone. No marketing language, no corporate jargon, no clichés.
- Straight quotes only (`'` and `"`), never curly ones.
- No em dashes. Use commas, periods, or parentheses instead.
- Follow each language's own capitalization conventions (EN and PT rules differ).
- EN and PT versions should be structurally equivalent (same paragraphs, same progression of ideas) but each must read as if natively written by an American or a Brazilian. Idiomaticity over literal accuracy.
- Margin notes over footnotes. The information is there if you want it, without forcing the reader to decide whether to interrupt their flow.

## Visual and design principles

- Tufte CSS: information density, minimize the superfluous, let the content speak.
- Grayscale palette with CSS variables for light/dark mode. No accent colors.
- Speed is non-negotiable. No unnecessary JavaScript. No external requests: fonts and D3 are self-hosted.
- EB Garamond typeface for body text, Source Code Pro for code.
- Interactive embeds (D3.js) should educate, not decorate. Each one should teach the reader something concrete.

## Technical patterns

- CSS theme: custom properties on `:root` (light) and `[data-theme="dark"]` (dark). `theme.js` handles toggle + localStorage persistence + system preference fallback.
- Sticky header uses `::before` pseudo-element with `-100vw` left/right offsets for full-viewport background without breaking the Tufte layout width.
- Table of contents appears as a fixed sidebar on screens >= 1440px. Uses IntersectionObserver for scroll tracking.
- Three layouts: phones (<= 760px, notes collapse behind their number), the middle range (761 to 1439px, text at 58% of the column so the notes fit in the margin, header with a 12.5vw right gutter), and wide screens (>= 1440px, text at 75% of a column capped at 1000px). The middle range lives in one `@media (min-width: 761px) and (max-width: 1439px)` block near the end of `custom.css`, after the base rules it overrides.
- Embeds are self-contained HTML files in `static/embeds/`. Each has its own CSS variables, D3.js vendored at `static/vendor/d3-7.9.0.min.js`, fonts self-hosted via `static/css/embed-fonts.css`, and embed/standalone dual mode.
- Template engine is simple string replacement: `{{variable}}` (HTML-escaped, quotes included, so it is safe inside attributes), `{{{variable}}}` (raw, for values that are already HTML: `body`, `content`, `toc`, `about_html`, `lang_flag`), `{{#key}}...{{/key}}` for conditionals/loops. One regex pass, so inserted values are never rescanned. An unknown `{{key}}` raises `BuildError`. Loop items see the outer context, item keys first.
- Tufte syntax is a Python-Markdown extension (`TufteExtension`: an inline pattern plus a treeprocessor that adds the label and checkbox), so `{sn}`, `{mn}` and `{nt}` stay literal inside code.

## Testing and quality

- `pytest` for build.py (frontmatter parsing, markdown conversion, Tufte extensions, template rendering, i18n).
- `ruff` for linting, `mypy` for type checking (strict mode).
- Python >= 3.10, single runtime dependency (`markdown>=3.4`).

## Known limitations

Things to be aware of when modifying the codebase. All have been reviewed and intentionally accepted as-is for a single-site personal blog.

### Regex and template engine

- **No nesting.** The Tufte inline pattern (`TUFTE_RE`, `{sn}...{/sn}`) and the template block regex (`{{#key}}...{{/key}}`) both use non-greedy `.*?`. Nesting the same tag type will match incorrectly. No content or template uses nesting, so this is fine.
- **Escaping is opt-out.** `{{x}}` escapes and `{{{x}}}` doesn't, so a new HTML value needs three braces or it shows up as text. The Atom feed builds its XML by hand with `xml_escape` on the raw values. `tests/test_output_html.py` parses the built pages and checks titles and excerpts with quotes, `<` and `&` come back intact.
- **Loop items must be dicts.** A non-dict item renders with the outer context only, so its own placeholders raise `BuildError` as unknown variables.

### URL construction

Filesystem paths use `Path` objects and are centralized at the top of `build.py`. URL-relative paths (`root="../../"`, `root="../"`, `root=""`, `url_prefix="posts/"`) are hardcoded in 4 call sites (`build_post`, `build_page`, `build_index`, `build_root_index`). Works correctly, but adding a new content type would mean adding another hardcoded root.

### Test coverage

159 tests pass locally; CI runs 128, because `tests/test_embeds_resize.py` (the D3 embeds follow a resize) and `tests/test_layout.py` (header gutter, sidenotes inside the window and clear of the text, blocks inside the text column, at seven widths) drive headless Chromium through Node's Playwright, which isn't a dependency of the repo, and skip themselves where Playwright is missing. Run them locally before pushing a change to an embed or to the layout CSS. `tests/test_js_storage.py` runs `theme.js` and `lang.js` in Node's `vm` with a `localStorage` that throws (skipped without `node`). `tests/test_output_html.py` covers the HTML the real templates produce: escaping and absolute `hreflang`. `tests/test_contrast.py` reads the theme tokens from `custom.css` and checks every text color reaches WCAG AA (4.5:1) on its background in both themes. Well-covered: frontmatter parsing, markdown conversion, Tufte extensions, template rendering, i18n, heading extraction, all build functions, the full pipeline, and `main()` exit codes (including `--strict`). Still untested: `clean()`, and `serve()` beyond its exit on a failed build (simple wrappers with minimal logic).

### Frontend

- No `og:image` meta tag. Social shares show title/description but no preview image.
- SVG graphs in embeds have no ARIA labels or keyboard navigation.
