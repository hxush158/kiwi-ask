"""Read the list of source documents from `data/sources.csv`."""

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import cast, get_args

from kiwi_ask.models import Agency


@dataclass(frozen=True)
class Source:
    file: str
    agency: Agency
    title: str
    url: str
    licence: str
    retrieved: str

    @property
    def stem(self) -> str:
        return Path(self.file).stem


def load_sources(path: Path) -> list[Source]:
    """Rows in file order; that order decides which copy of a duplicate chunk wins."""
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    sources: list[Source] = []
    for row in rows:
        agency = row["agency"].strip()
        if agency not in get_args(Agency):
            raise ValueError(f"{row['file']}: unknown agency {agency!r}")
        sources.append(
            Source(
                file=row["file"].strip(),
                agency=cast(Agency, agency),
                title=row["title"].strip(),
                url=row["url"].strip(),
                licence=row["licence"].strip(),
                retrieved=row["retrieved"].strip(),
            )
        )
    return sources
