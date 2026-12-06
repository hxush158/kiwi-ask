"""Clean Document Intelligence markdown of browser-printed web pages (spec step 2).

Pure functions: text in, text out. `<!-- PageBreak -->` markers are kept so the chunker
can work out page numbers; everything else in HTML comments is dropped.
"""

import re
from collections import Counter

PAGE_BREAK = "<!-- PageBreak -->"

# Document Intelligence often reads "https://" in printed PDFs as "https:/ /".
_SCHEME = r"https?:/\s?/"

# `[text](https://...)` -> `text`
_MD_LINK = re.compile(rf"\[([^\]]+)\]\((?:{_SCHEME}|www\.)[^)]*\)")
# ` (https://www.tenancy.govt.nz/...)` printed after link text. The URL may wrap
# across lines in the PDF, so newlines are allowed inside; parentheses are not.
_PAREN_URL = re.compile(rf"[ \t]*\((?:{_SCHEME}|www\.)[^()]{{0,400}}?\)")
# Every comment except the page break marker (PageHeader, PageFooter, PageNumber, ...).
_COMMENT = re.compile(r"<!--(?!\s*PageBreak\s*-->).*?-->", re.DOTALL)
_FIGURE_TAG = re.compile(r"</?fig(?:ure|caption)>")

# Browser print header ("23/11/2026, 10:15  Increasing rent » Tenancy Services") and
# footer ("https://www.tenancy.govt.nz/... 1/4") when Document Intelligence does not tag them.
_PRINT_HEADER = re.compile(
    r"^\d{1,2}/\d{1,2}/\d{2,4},?\s+\d{1,2}:\d{2}(\s*[ap]m)?\b", re.IGNORECASE
)
_PRINT_FOOTER = re.compile(rf"^(?:{_SCHEME}\S+\s*)?\d{{1,3}}\s*/\s*\d{{1,3}}$")
_BARE_URL = re.compile(rf"^(?:{_SCHEME}|www\.)\S+$")
_BREADCRUMB = re.compile(r"^home\s*(?:[>›»/|]\s*\S.*)?$", re.IGNORECASE)
# Site logos that Document Intelligence reads as a heading ("# Tenancy Services" tops
# every printed tenancy.govt.nz page). Only headings with exactly this text are dropped.
_SITE_NAME_HEADINGS = {"tenancy services"}
_HEADING_TEXT = re.compile(r"^#{1,6}\s+(.+?)\s*#*$")
_BOILERPLATE = {
    "skip to main content",
    "skip to content",
    "back to top",
    "print",
    "share",
    "print this page",
    "was this page helpful?",
}

# Headings that introduce a list of links to other pages, not content.
_NAV_HEADINGS = re.compile(
    r"^(?:#{1,6}\s*)?(?:\*\*)?(in this section|on this page|related (?:pages|links|content|information))(?:\*\*)?:?$",
    re.IGNORECASE,
)
_LIST_ITEM = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")

# A line seen on at least this share of pages (and at least 3 pages) is a header/footer.
# Only short lines count: headers and footers are short, while a repeated paragraph
# (e.g. a disclaimer on every page of a guide) is content.
_REPEATED_MIN_PAGES = 3
_REPEATED_SHARE = 0.5
_REPEATED_MAX_CHARS = 80


def _drop_nav_lists(lines: list[str]) -> list[str]:
    """Remove an "In this section" style heading and the link list after it."""
    out: list[str] = []
    skipping = False
    for line in lines:
        stripped = line.strip()
        if _NAV_HEADINGS.match(stripped):
            skipping = True
            continue
        if skipping:
            if not stripped or _LIST_ITEM.match(line):
                continue
            skipping = False
        out.append(line)
    return out


def _is_structural(line: str) -> bool:
    """Headings, table markup and markers are never treated as repeated boilerplate."""
    s = line.strip()
    return s.startswith(("#", "<", "|")) or s == PAGE_BREAK


def _drop_repeated_lines(lines: list[str]) -> list[str]:
    pages: list[set[str]] = [set()]
    for line in lines:
        if line.strip() == PAGE_BREAK:
            pages.append(set())
        elif (
            line.strip()
            and len(line.strip()) <= _REPEATED_MAX_CHARS
            and not _is_structural(line)
        ):
            pages[-1].add(line.strip())
    if len(pages) < _REPEATED_MIN_PAGES:  # 1-2 page documents: nothing to compare
        return lines
    counts = Counter(text for page in pages for text in page)
    threshold = max(_REPEATED_MIN_PAGES, len(pages) * _REPEATED_SHARE)
    repeated = {text for text, n in counts.items() if n >= threshold}
    return [line for line in lines if line.strip() not in repeated]


def _is_site_name_heading(line: str) -> bool:
    heading = _HEADING_TEXT.match(line.strip())
    return bool(heading and heading.group(1).lower() in _SITE_NAME_HEADINGS)


def _is_noise_line(line: str) -> bool:
    s = line.strip()
    if _is_site_name_heading(s):
        return True
    if not s or _is_structural(s):
        return False
    return bool(
        _PRINT_HEADER.match(s)
        or _PRINT_FOOTER.match(s)
        or _BARE_URL.match(s)
        or _BREADCRUMB.match(s)
        or s.lower() in _BOILERPLATE
    )


def clean(markdown: str) -> str:
    text = _MD_LINK.sub(r"\1", markdown)
    text = _PAREN_URL.sub("", text)
    text = _COMMENT.sub("", text)
    text = _FIGURE_TAG.sub("", text)
    text = text.replace(":selected:", "").replace(":unselected:", "")

    lines = [line.rstrip() for line in text.splitlines()]
    lines = [line for line in lines if not _is_noise_line(line)]
    lines = _drop_nav_lists(lines)
    lines = _drop_repeated_lines(lines)

    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"
