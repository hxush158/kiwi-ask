"""Local record of what is in the index, so unchanged documents are not re-embedded.

`data/parsed/manifest.json`:
    {"documents": {"<file>": {"sha256": "...", "chunker_version": 1,
                              "chunk_ids": ["<stem>-0", ...]}}}

The chunker version is stored per document, so a run that fails half-way only redoes the
documents it did not finish.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class DocEntry:
    sha256: str
    chunker_version: int
    chunk_ids: list[str]


@dataclass
class Manifest:
    documents: dict[str, DocEntry] = field(default_factory=dict)

    def is_current(self, file: str, entry: DocEntry) -> bool:
        """True when the index already holds exactly these chunks of this file version."""
        return self.documents.get(file) == entry


def load_manifest(path: Path) -> Manifest:
    if not path.exists():
        return Manifest()
    raw = json.loads(path.read_text(encoding="utf-8"))
    return Manifest(
        documents={
            file: DocEntry(
                sha256=d["sha256"],
                chunker_version=int(d["chunker_version"]),
                chunk_ids=list(d["chunk_ids"]),
            )
            for file, d in raw.get("documents", {}).items()
        }
    )


def save_manifest(path: Path, manifest: Manifest) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = {
        "documents": {
            file: {
                "sha256": e.sha256,
                "chunker_version": e.chunker_version,
                "chunk_ids": e.chunk_ids,
            }
            for file, e in sorted(manifest.documents.items())
        }
    }
    path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
