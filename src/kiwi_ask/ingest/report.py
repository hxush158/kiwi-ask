"""Ingestion report: counts only, never document text."""

from dataclasses import dataclass, field


@dataclass
class Report:
    mode: str = "full"
    documents: int = 0  # rows in sources.csv
    parsed: int = 0  # Document Intelligence calls this run
    pages: int = 0
    chunks: int = 0  # after dropping duplicates
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (file, reason)
    duplicates: list[tuple[str, str]] = field(default_factory=list)  # (dropped, kept)
    unchanged: int = 0  # documents whose chunks are already in the index
    embedded: int = 0
    uploaded: int = 0
    deleted: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)  # (file, error)
    warnings: list[str] = field(default_factory=list)
    embed_tokens: int = 0
    seconds: dict[str, float] = field(default_factory=dict)

    def render(self) -> str:
        lines = [
            f"Ingestion report ({self.mode})",
            f"  documents   {self.documents}",
            f"  parsed      {self.parsed} (Document Intelligence calls this run)",
            f"  pages       {self.pages}",
            f"  chunks      {self.chunks}",
            f"  skipped     {len(self.skipped)}",
            *(f"    - {file}: {reason}" for file, reason in self.skipped),
            f"  duplicates  {len(self.duplicates)}",
            *(
                f"    - {dropped} (same text as {kept})"
                for dropped, kept in self.duplicates
            ),
        ]
        if self.mode == "full":
            lines += [
                f"  unchanged   {self.unchanged} documents (not re-embedded)",
                f"  embedded    {self.embedded} chunks, {self.embed_tokens} tokens",
                f"  uploaded    {self.uploaded} chunks",
                f"  deleted     {self.deleted} stale chunks",
            ]
        lines.append(f"  failed      {len(self.failed)}")
        lines += [f"    - {file}: {error}" for file, error in self.failed]
        lines.append(f"  warnings    {len(self.warnings)}")
        lines += [f"    - {w}" for w in self.warnings]
        if self.seconds:
            timings = ", ".join(f"{k} {v:.1f}s" for k, v in self.seconds.items())
            lines.append(f"  time        {timings}")
        return "\n".join(lines)
