"""Ingestion report: counts only, never document text."""

from dataclasses import dataclass, field


@dataclass
class Report:
    mode: str = "full"
    documents: int = 0  # rows in sources.csv
    parsed: int = 0  # Document Intelligence calls this run
    pages: int = 0
    unique_chunks: int = 0  # after dropping duplicates; what gets uploaded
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
        def row(label: str, value: object) -> str:
            return f"  {label:<22} {value}"

        lines = [
            f"Ingestion report ({self.mode})",
            row("documents", self.documents),
            row("parsed", f"{self.parsed} (Document Intelligence calls this run)"),
            row("pages", self.pages),
            row("skipped", f"{len(self.skipped)} documents"),
            *(f"    - {file}: {reason}" for file, reason in self.skipped),
            row("chunks (before dedup)", self.unique_chunks + len(self.duplicates)),
            row("duplicates", len(self.duplicates)),
            *(
                f"    - {dropped} (same text as {kept})"
                for dropped, kept in self.duplicates
            ),
            row("unique chunks", self.unique_chunks),
        ]
        if self.mode == "full":
            lines += [
                row("unchanged", f"{self.unchanged} documents (not re-embedded)"),
                row("embedded", f"{self.embedded} chunks, {self.embed_tokens} tokens"),
                row("uploaded", f"{self.uploaded} chunks"),
                row("deleted", f"{self.deleted} stale chunks"),
            ]
        lines.append(row("failed", len(self.failed)))
        lines += [f"    - {file}: {error}" for file, error in self.failed]
        lines.append(row("warnings", len(self.warnings)))
        lines += [f"    - {w}" for w in self.warnings]
        if self.seconds:
            timings = ", ".join(f"{k} {v:.1f}s" for k, v in self.seconds.items())
            lines.append(row("time", timings))
        return "\n".join(lines)
