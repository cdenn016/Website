"""Static blog builder for physicsdojo.com.

Write posts as Markdown in posts/, then run:

    "C:/anaconda/python.exe" build.py            # build dist/ (the site)
    "C:/anaconda/python.exe" build.py new "Title" # create a post skeleton in posts/

Each post is posts/<anything>.md with a YAML header:

    ---
    title: My title
    date: 2026-09-29
    summary: One sentence shown on the blog index and in link previews.
    draft: true        # optional; drafts are not built
    ---

LaTeX math ($...$, $$...$$, \\(...\\), \\[...\\]) is rendered in the browser by KaTeX.
Images and other files placed in posts/ are copied next to the built pages.
"""
from __future__ import annotations

import datetime as dt
import html
import re
import shutil
import sys
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import markdown
import yaml

ROOT = Path(__file__).resolve().parent
POSTS = ROOT / "posts"
DIST = ROOT / "dist"          # the deployable site; nothing outside it is public
OUT = DIST / "blog"
SOURCE_ONLY = {"build.py", "publish.bat", "requirements.txt", "wrangler.jsonc", "posts", "dist", ".git", ".gitignore", "README.md", "photo.jpg", ".wrangler", "httpswww.preprints.orgmanuscript202505.1773.txt"}
SITE = "https://physicsdojo.com"
AUTHOR = "RC Dennis"

HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<link rel="canonical" href="{url}">
<link rel="alternate" type="application/rss+xml" title="{author}" href="{site}/feed.xml">
<meta property="og:type" content="{og_type}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{site}/Physicsguy.png">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>∑</text></svg>">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=EB+Garamond:ital,wght@0,400;0,600;1,400&display=swap" rel="stylesheet">
{katex_head}<style>
body{{
  max-width:640px;margin:0 auto;padding:56px 20px 80px;
  font-family:"EB Garamond",Georgia,serif;font-size:20px;line-height:1.55;
  color:#222;background:#fbfaf6;
}}
a{{color:#1f4e8c}}
h1{{font-size:2rem;font-weight:600;margin:0 0 8px;line-height:1.2}}
h2{{font-size:1.35rem;font-weight:600;margin:40px 0 8px}}
h3{{font-size:1.05rem;font-weight:600;margin:24px 0 4px}}
p{{margin:0 0 16px}}
ul,ol{{margin:0 0 16px;padding-left:24px}}
li{{margin-bottom:6px}}
img{{max-width:100%;height:auto}}
blockquote{{margin:0 0 16px;padding-left:16px;border-left:3px solid #ccc;color:#555}}
code{{font-size:.85em;background:#efece3;padding:1px 4px;border-radius:3px}}
pre{{background:#efece3;padding:12px;border-radius:3px;overflow-x:auto;font-size:.85em;line-height:1.4}}
pre code{{background:none;padding:0}}
table{{border-collapse:collapse;margin:0 0 16px}}
th,td{{border:1px solid #ccc;padding:4px 10px}}
.katex-display{{overflow-x:auto;overflow-y:hidden;scrollbar-width:thin;padding:2px 0}}
.small{{color:#777;font-size:17px}}
.posts{{list-style:none;padding:0}}
.posts li{{margin-bottom:22px}}
.posts .t{{font-size:1.15rem;font-weight:600}}
.footnote{{font-size:17px}}
footer{{margin-top:64px;font-size:16px;color:#888}}
@media(max-width:480px){{body{{font-size:18px}}}}
</style>
</head>
<body>
"""

KATEX_HEAD = r"""<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css">
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js"></script>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/contrib/auto-render.min.js"
  onload="renderMathInElement(document.body,{delimiters:[{left:'\\[',right:'\\]',display:true},{left:'\\(',right:'\\)',display:false}]})"></script>
"""

FOOT = """
<footer>© {year} {author} · <a href="{site}/feed.xml">RSS</a></footer>
</body>
</html>
"""

CODE_RE = re.compile(r"```.*?```|`[^`\n]+`", re.S)
MATH_RE = re.compile(
    r"\$\$.+?\$\$"                        # $$ display $$
    r"|\\\[.+?\\\]"                       # \[ display \]
    r"|\\\(.+?\\\)"                       # \( inline \)
    r"|(?<![\\$])\$(?!\s)[^$\n]*?[^\s$\\]\$(?!\d)",  # $inline$ (not "$75 and $15")
    re.S,
)


class Post:
    def __init__(self, path: Path):
        text = path.read_text(encoding="utf-8")
        m = re.match(r"---\s*\n(.*?)\n---\s*\n(.*)", text, re.S)
        meta = (yaml.safe_load(m.group(1)) or {}) if m else {}
        self.body_md = m.group(2) if m else text
        title = meta.get("title")
        if not title:                          # no header: use a leading "# Heading", else the filename
            h = re.match(r"\s*#\s+(.+?)\s*\n", self.body_md)
            if h:
                title, self.body_md = h.group(1), self.body_md[h.end():]
            else:
                title = re.sub(r"^\d{4}-\d{2}-\d{2}-?", "", path.stem).replace("-", " ").strip() or path.stem
        self.title = str(title)
        d = meta.get("date")
        fd = re.match(r"(\d{4}-\d{2}-\d{2})", path.stem)
        if d is None:                          # no date: filename prefix, else file creation date
            d = fd.group(1) if fd else dt.date.fromtimestamp(path.stat().st_ctime)
        self.date = d if isinstance(d, dt.date) else dt.date.fromisoformat(str(d))
        self.summary = str(meta.get("summary") or "").strip()
        self.draft = bool(meta.get("draft", False))
        stem = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", path.stem)
        self.slug = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-") or "post"
        self.url = f"{SITE}/blog/{self.slug}.html"
        self.has_math = bool(MATH_RE.search(CODE_RE.sub("", self.body_md)))
        self.html = render_markdown(self.body_md)
        if not self.summary:
            plain = re.sub(r"\\\[.*?\\\]|\\\(.*?\\\)", "", re.sub(r"<[^>]+>", "", self.html), flags=re.S)
            self.summary = html.unescape(plain).strip().replace("\n", " ")[:200]

    @property
    def date_str(self) -> str:
        return f"{self.date:%B} {self.date.day}, {self.date.year}"


def normalize_math(v: str) -> str:
    r"""Rewrite $..$ / $$..$$ as \(..\) / \[..\] so the browser never guesses at bare dollar signs."""
    if v.startswith("$$"):
        return r"\[" + v[2:-2] + r"\]"
    if v.startswith("$"):
        return r"\(" + v[1:-1] + r"\)"
    return v


def render_markdown(md: str) -> str:
    """Markdown -> HTML with code and math spans shielded from the Markdown parser."""
    stash: dict[str, str] = {}

    def keep(prefix: str):
        def f(m: re.Match) -> str:
            key = f"{prefix}{len(stash)}END"
            stash[key] = m.group(0)
            return key
        return f

    md = CODE_RE.sub(keep("CODEPH"), md)
    md = MATH_RE.sub(keep("MATHPH"), md)
    for k, v in list(stash.items()):           # restore code before parsing
        if k.startswith("CODEPH"):
            md = md.replace(k, v)
    out = markdown.markdown(
        md, extensions=["extra", "sane_lists", "smarty", "footnotes", "toc"],
        extension_configs={"toc": {"permalink": False}},
    )
    for k, v in stash.items():
        if k.startswith("MATHPH"):
            out = out.replace(k, html.escape(normalize_math(v), quote=False))
    return out


def page(title: str, desc: str, url: str, body: str, math: bool = False, og: str = "website") -> str:
    return HEAD.format(
        title=html.escape(title), desc=html.escape(desc, quote=True), url=url, site=SITE,
        author=AUTHOR, og_type=og, katex_head=KATEX_HEAD if math else "",
    ) + body + FOOT.format(year=dt.date.today().year, author=AUTHOR, site=SITE)


def build() -> None:
    posts = sorted(
        (p for p in (Post(f) for f in POSTS.glob("*.md")) if not p.draft),
        key=lambda p: p.date, reverse=True,
    )
    slugs = [p.slug for p in posts]
    if len(slugs) != len(set(slugs)):
        raise SystemExit("duplicate post slugs")

    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir()
    for f in ROOT.iterdir():                   # static pages, notes/, photo, robots.txt, ...
        if f.name in SOURCE_ONLY or f.name in {"feed.xml", "sitemap.xml"}:
            continue
        if f.is_dir():
            shutil.copytree(f, DIST / f.name)
        else:
            shutil.copy2(f, DIST / f.name)
    OUT.mkdir()
    for f in POSTS.iterdir():                  # images and other assets
        if f.is_file() and f.suffix != ".md":
            shutil.copy2(f, OUT / f.name)

    for p in posts:
        body = (
            f'<p><a href="./">← Blog</a> · <a href="../">{AUTHOR}</a></p>\n'
            f"<h1>{html.escape(p.title)}</h1>\n"
            f'<p class="small">{p.date_str}</p>\n{p.html}\n'
        )
        (OUT / f"{p.slug}.html").write_text(
            page(f"{p.title} — {AUTHOR}", p.summary, p.url, body, p.has_math, "article"),
            encoding="utf-8",
        )

    items = "\n".join(
        f'  <li><a class="t" href="{p.slug}.html">{html.escape(p.title)}</a><br>'
        f'<span class="small">{p.date_str}</span>'
        + (f"<br>{html.escape(p.summary)}" if p.summary else "")
        + "</li>"
        for p in posts
    ) or "  <li>No posts yet.</li>"
    body = (
        f'<p><a href="../">← {AUTHOR}</a></p>\n<h1>Blog</h1>\n'
        "<p>Notes on my research, and on physics and math generally.</p>\n"
        f'<ul class="posts">\n{items}\n</ul>\n'
    )
    (OUT / "index.html").write_text(
        page(f"Blog — {AUTHOR}", "Notes on gauge theory, information geometry, variational inference, and physics.",
             f"{SITE}/blog/", body),
        encoding="utf-8",
    )

    rss = "\n".join(
        "  <item>\n"
        f"    <title>{xml_escape(p.title)}</title>\n    <link>{p.url}</link>\n    <guid>{p.url}</guid>\n"
        f"    <pubDate>{dt.datetime.combine(p.date, dt.time(12), dt.timezone.utc):%a, %d %b %Y %H:%M:%S +0000}</pubDate>\n"
        f"    <description>{xml_escape(p.summary)}</description>\n  </item>"
        for p in posts[:20]
    )
    (DIST / "feed.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0">\n<channel>\n'
        f"  <title>{AUTHOR}</title>\n  <link>{SITE}/blog/</link>\n"
        "  <description>Research notes and physics writing.</description>\n"
        f"{rss}\n</channel>\n</rss>\n",
        encoding="utf-8",
    )

    urls = [f"{SITE}/", f"{SITE}/notes",f"{SITE}/blog/"] + [p.url for p in posts]
    lastmod = {p.url: p.date.isoformat() for p in posts}
    (DIST / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(
            f"  <url>\n    <loc>{u}</loc>\n"
            + (f"    <lastmod>{lastmod[u]}</lastmod>\n" if u in lastmod else "")
            + "  </url>\n"
            for u in urls
        )
        + "</urlset>\n",
        encoding="utf-8",
    )
    print(f"Built {len(posts)} post(s) -> dist/")


def new(title: str) -> None:
    today = dt.date.today()
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    POSTS.mkdir(exist_ok=True)
    path = POSTS / f"{today}-{slug}.md"
    if path.exists():
        raise SystemExit(f"{path} already exists")
    path.write_text(
        f"---\ntitle: {title}\ndate: {today}\nsummary: \ndraft: true\n---\n\nWrite here. Inline math $x^2$, display math:\n\n$$\\int_0^1 x\\,dx = \\tfrac12$$\n",
        encoding="utf-8",
    )
    print(f"Created {path} (draft: true; remove that line to publish)")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "new":
        new(" ".join(sys.argv[2:]))
    else:
        build()
