"""Structure-aware chunking (spec step 3, decision D3). Pure: markdown in, chunks out.

- Sections start at H1-H3; each chunk keeps its heading path ("Rent increases > Notice").
- Sections under MIN_TOKENS are merged into the next section.
- Sections over MAX_TOKENS are split at paragraph boundaries, with ~10% overlap.
- A paragraph that alone is over MAX_TOKENS is split at sentence ends, never mid-sentence.
  Tables are never split.
"""

import math
import re
from dataclasses import dataclass, field

from kiwi_ask.ingest.clean import PAGE_BREAK

# Bump when cleaning or chunking output changes: the manifest then re-embeds everything.
CHUNKER_VERSION = 1

MIN_TOKENS = 50
MAX_TOKENS = 600
OVERLAP_TOKENS = MAX_TOKENS // 10

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_LIST_ITEM = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")
# Sentence end: . ! ? (optionally followed by a closing quote/bracket), then space and a
# capital letter, digit or opening quote/bracket.
_SENTENCE_END = re.compile(r"(?<=[.!?])[\"')\]”’]?\s+(?=[\"'(\[“‘A-Z0-9])")
_ABBREVIATIONS = {"e.g.", "i.e.", "s.", "ss.", "no.", "approx.", "mr.", "ms.", "dr."}


def estimate_tokens(text: str) -> int:
    """About 4 characters per token for English; close enough for ~50 / ~600 limits."""
    stripped = text.strip()
    return math.ceil(len(stripped) / 4) if stripped else 0


@dataclass(frozen=True)
class Chunk:
    section: str  # heading path, " > " separated; "" before the first heading
    content: str
    page: int  # first page of the chunk, 1-based


@dataclass(frozen=True)
class _Unit:
    """A piece of text that is never split further."""

    text: str
    page: int
    sep: str = "\n\n"  # joins this unit to the previous one
    prose: bool = True  # False for tables: never used as overlap


@dataclass
class _Section:
    path: tuple[str, ...]
    heading: str  # the markdown heading line, "" for text before the first heading
    heading_page: int
    blocks: list[_Unit] = field(default_factory=list)

    def tokens(self) -> int:
        return sum(estimate_tokens(b.text) for b in self.blocks)


def split_sentences(text: str) -> list[str]:
    """Split prose at sentence ends, keeping common abbreviations ("e.g.", "s. 24") intact."""
    parts = _SENTENCE_END.split(text.strip())
    sentences: list[str] = []
    for part in parts:
        if sentences and sentences[-1].split()[-1].lower() in _ABBREVIATIONS:
            sentences[-1] = f"{sentences[-1]} {part}"
        else:
            sentences.append(part)
    return [s for s in sentences if s.strip()]


def _parse_sections(markdown: str) -> list[_Section]:
    sections = [_Section(path=(), heading="", heading_page=1)]
    stack: list[str] = ["", "", ""]  # H1, H2, H3
    page = 1
    para: list[str] = []
    para_page = 1
    in_table = False

    def flush() -> None:
        nonlocal para
        text = "\n".join(para).strip()
        if text:
            is_table = text.startswith(("<table", "|"))
            sections[-1].blocks.append(_Unit(text, para_page, prose=not is_table))
        para = []

    for line in markdown.splitlines():
        stripped = line.strip()
        if stripped == PAGE_BREAK:
            if not in_table:
                flush()
            page += 1
            continue
        if in_table:
            para.append(line)
            if "</table>" in stripped:
                in_table = False
                flush()
            continue
        heading = _HEADING.match(stripped)
        if heading and len(heading.group(1)) <= 3:
            flush()
            level = len(heading.group(1))
            stack[level - 1] = heading.group(2).strip()
            for deeper in range(level, 3):
                stack[deeper] = ""
            path = tuple(h for h in stack if h)
            sections.append(_Section(path=path, heading=stripped, heading_page=page))
            continue
        if not stripped:
            flush()
            continue
        if not para:
            para_page = page
        if stripped.startswith("<table"):
            flush()
            para_page = page
            in_table = "</table>" not in stripped
            para.append(line)
            if not in_table:
                flush()
            continue
        para.append(line)
    flush()
    return [s for s in sections if s.blocks or s.heading]


def _merge(first: _Section, second: _Section, path: tuple[str, ...]) -> _Section:
    """Append `second` to `first`; its heading stays in the text so nothing is lost."""
    blocks = list(first.blocks)
    if blocks and second.heading:
        blocks.append(_Unit(second.heading, second.heading_page))
    blocks.extend(second.blocks)
    return _Section(
        path=path, heading=first.heading, heading_page=first.heading_page, blocks=blocks
    )


def _merge_small(sections: list[_Section]) -> list[_Section]:
    merged: list[_Section] = []
    pending: _Section | None = None
    for section in sections:
        if pending is not None:
            # A heading with no text gives way to the next section entirely. Otherwise
            # keep the deeper path when the next section is a child of the small one.
            child = section.path[: len(pending.path)] == pending.path
            use_next = child or not pending.blocks
            section = _merge(
                pending, section, section.path if use_next else pending.path
            )
            pending = None
        if section.tokens() < MIN_TOKENS:
            pending = section
        else:
            merged.append(section)
    if pending is not None and pending.blocks:
        if merged:
            merged[-1] = _merge(merged[-1], pending, merged[-1].path)
        else:
            merged.append(pending)
    return merged


def _units(block: _Unit) -> list[_Unit]:
    """Split a block that is too long on its own into sentence (or list item) units."""
    if estimate_tokens(block.text) <= MAX_TOKENS or not block.prose:
        return [block]
    lines = block.text.splitlines()
    if all(_LIST_ITEM.match(line) or not line.strip() for line in lines):
        pieces, sep = [line for line in lines if line.strip()], "\n"
    else:
        pieces, sep = split_sentences(" ".join(lines)), " "
    return [
        _Unit(text, block.page, sep=block.sep if i == 0 else sep)
        for i, text in enumerate(pieces)
    ]


def _join(units: list[_Unit]) -> str:
    if not units:
        return ""
    return (units[0].text + "".join(u.sep + u.text for u in units[1:])).strip()


def _overlap(units: list[_Unit]) -> list[_Unit]:
    """Whole sentences from the end of a chunk, up to OVERLAP_TOKENS, to start the next."""
    taken: list[_Unit] = []
    budget = OVERLAP_TOKENS
    for unit in reversed(units):
        if not unit.prose:
            break
        sentences = split_sentences(unit.text)
        for i in range(len(sentences) - 1, -1, -1):
            cost = estimate_tokens(sentences[i])
            if cost > budget:
                return taken
            budget -= cost
            sep = unit.sep if i == 0 else " "
            taken.insert(0, _Unit(sentences[i], unit.page, sep=sep))
    return taken


def _split(section: _Section) -> list[list[_Unit]]:
    units = [u for block in section.blocks for u in _units(block)]
    if sum(estimate_tokens(u.text) for u in units) <= MAX_TOKENS:
        return [units]
    groups: list[list[_Unit]] = []
    current: list[_Unit] = []
    n_overlap = 0  # units at the start of `current` copied from the previous chunk
    for unit in units:
        candidate = _join([*current, unit])
        if len(current) > n_overlap and estimate_tokens(candidate) > MAX_TOKENS:
            groups.append(current)
            current = _overlap(current)
            n_overlap = len(current)
            if estimate_tokens(_join([*current, unit])) > MAX_TOKENS:
                current, n_overlap = [], 0
        current.append(unit)
    if len(current) > n_overlap:
        groups.append(current)
    return groups


def chunk(markdown: str) -> list[Chunk]:
    """Cleaned markdown in, chunks out, in document order."""
    chunks: list[Chunk] = []
    for section in _merge_small(_parse_sections(markdown)):
        for group in _split(section):
            content = _join(group)
            if content:
                chunks.append(
                    Chunk(
                        section=" > ".join(section.path),
                        content=content,
                        page=group[0].page,
                    )
                )
    return chunks
