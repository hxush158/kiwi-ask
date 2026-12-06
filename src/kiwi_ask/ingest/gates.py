"""Quality gates (spec step 5): short documents and duplicate chunks."""

import hashlib
import re

MIN_DOC_WORDS = 200

_TAG_OR_COMMENT = re.compile(r"<!--.*?-->|<[^>]+>", re.DOTALL)
_WORD = re.compile(r"[A-Za-z0-9]+(?:['’][A-Za-z]+)?")


def word_count(text: str) -> int:
    return len(_WORD.findall(_TAG_OR_COMMENT.sub(" ", text)))


def is_too_short(cleaned_markdown: str) -> bool:
    """Under MIN_DOC_WORDS after cleaning: most likely an index or landing page."""
    return word_count(cleaned_markdown) < MIN_DOC_WORDS


def normalise(text: str) -> str:
    """Case, punctuation, markup and whitespace differences do not make a chunk new."""
    text = _TAG_OR_COMMENT.sub(" ", text).lower()
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


def text_hash(text: str) -> str:
    return hashlib.sha256(normalise(text).encode("utf-8")).hexdigest()
