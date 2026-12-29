"""Unified local search & FTS5 full-text search engine with structured query syntax.

Supports:
  type:pdf | type:image | type:video | type:audio | type:document | type:archive | type:data | type:3d | type:font
  ext:docx
  size:>100MB | size:<10KB | size:>=1GB | size:<=500B
  modified:7d | modified:24h | modified:2w
  created:30d
  name:合同
  path:Documents
  plus combined free-text content/filename keywords (including CJK substring accuracy).
"""

from __future__ import annotations

import re
import shlex
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from universal_converter.file_manager.database import FileIndexDatabase

SIZE_UNITS = {
    "b": 1,
    "kb": 1024,
    "k": 1024,
    "mb": 1024 ** 2,
    "m": 1024 ** 2,
    "gb": 1024 ** 3,
    "g": 1024 ** 3,
    "tb": 1024 ** 4,
}

TIME_UNITS_SEC = {
    "h": 3600,
    "d": 86400,
    "w": 7 * 86400,
    "m": 30 * 86400,
    "y": 365 * 86400,
}

TYPE_ALIAS_TO_CATEGORY: dict[str, str] = {
    "doc": "Documents",
    "document": "Documents",
    "documents": "Documents",
    "img": "Images",
    "image": "Images",
    "images": "Images",
    "video": "Videos",
    "videos": "Videos",
    "audio": "Audio",
    "music": "Audio",
    "archive": "Archives",
    "archives": "Archives",
    "zip": "Archives",
    "3d": "3D Models",
    "model": "3D Models",
    "model3d": "3D Models",
    "data": "Data",
    "font": "Fonts",
    "fonts": "Fonts",
    "exe": "Executables",
    "executable": "Executables",
    "other": "Others",
    "others": "Others",
}


@dataclass
class ParsedQuery:
    """Structured representation of a user search query."""

    raw_query: str = ""
    keywords: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    extensions: list[str] = field(default_factory=list)
    name_terms: list[str] = field(default_factory=list)
    path_terms: list[str] = field(default_factory=list)
    size_filters: list[tuple[str, int]] = field(default_factory=list)  # (op, bytes)
    modified_after_ts: Optional[float] = None
    created_after_ts: Optional[float] = None


@dataclass
class SearchResultItem:
    """Single search hit returned to UI or caller."""

    file_name: str
    file_path: str
    extension: str
    category: str
    size_bytes: int
    modified_ts: float
    created_ts: float
    mime_type: str
    snippet: str = ""
    match_source: str = "metadata"  # fts5 | content | metadata


def _parse_size_expr(expr: str) -> Optional[tuple[str, int]]:
    m = re.match(r"^(>=|<=|>|<|=)?\s*(\d+(?:\.\d+)?)\s*([a-zA-Z]*)$", expr.strip())
    if not m:
        return None
    op = m.group(1) or ">="
    val = float(m.group(2))
    unit = (m.group(3) or "b").lower()
    mult = SIZE_UNITS.get(unit)
    if mult is None:
        return None
    return op, int(val * mult)


def _parse_duration_cutoff(expr: str, now_ts: Optional[float] = None) -> Optional[float]:
    m = re.match(r"^(\d+)\s*([hdwmyHDWMY])$", expr.strip())
    if not m:
        return None
    amount = int(m.group(1))
    unit = m.group(2).lower()
    now = now_ts if now_ts is not None else time.time()
    return now - amount * TIME_UNITS_SEC[unit]


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def _build_excerpt(text: str, terms: list[str], radius: int = 55) -> str:
    if not text:
        return ""
    lower = text.lower()
    for term in terms:
        pos = lower.find(term.lower())
        if pos != -1:
            start = max(0, pos - radius)
            end = min(len(text), pos + len(term) + radius)
            prefix = "..." if start > 0 else ""
            suffix = "..." if end < len(text) else ""
            excerpt = text[start:end].replace("\n", " ").strip()
            return f"{prefix}{excerpt}{suffix}"
    return text[:110].replace("\n", " ").strip()


class SearchQueryParser:
    """Parses combined filter tokens and free-text terms."""

    @staticmethod
    def parse(query: str, *, now_ts: Optional[float] = None) -> ParsedQuery:
        parsed = ParsedQuery(raw_query=query)
        if not query or not query.strip():
            return parsed
        try:
            tokens = shlex.split(query)
        except ValueError:
            tokens = query.split()

        for tok in tokens:
            if ":" in tok and not tok.startswith(":"):
                key, val = tok.split(":", 1)
                k = key.strip().lower()
                v = val.strip()
                if not v:
                    continue
                if k == "type":
                    vl = v.lower()
                    if vl in TYPE_ALIAS_TO_CATEGORY:
                        parsed.categories.append(TYPE_ALIAS_TO_CATEGORY[vl])
                    else:
                        # e.g. type:pdf -> treat as extension match
                        parsed.extensions.append(vl.lstrip("."))
                    continue
                if k == "ext":
                    parsed.extensions.append(v.lower().lstrip("."))
                    continue
                if k == "size":
                    sf = _parse_size_expr(v)
                    if sf:
                        parsed.size_filters.append(sf)
                    continue
                if k == "modified":
                    ts = _parse_duration_cutoff(v, now_ts=now_ts)
                    if ts is not None:
                        parsed.modified_after_ts = ts
                    continue
                if k == "created":
                    ts = _parse_duration_cutoff(v, now_ts=now_ts)
                    if ts is not None:
                        parsed.created_after_ts = ts
                    continue
                if k == "name":
                    parsed.name_terms.append(v)
                    continue
                if k == "path":
                    parsed.path_terms.append(v)
                    continue
            parsed.keywords.append(tok)
        return parsed


class FileSearchService:
    """Fast local search engine backed by SQLite + FTS5 with CJK & LIKE fallback."""

    def __init__(self, db: FileIndexDatabase) -> None:
        self.db = db

    def search(
        self,
        query: str = "",
        *,
        limit: int = 200,
        sort_by: str = "modified_ts",
        descending: bool = True,
    ) -> list[SearchResultItem]:
        parsed = SearchQueryParser.parse(query)
        allowed_sorts = {"modified_ts", "created_ts", "size_bytes", "file_name", "category"}
        sort_col = sort_by if sort_by in allowed_sorts else "modified_ts"
        sort_dir = "DESC" if descending else "ASC"

        where_clauses: list[str] = []
        params: list[Any] = []

        if parsed.categories:
            ph = ",".join("?" for _ in parsed.categories)
            where_clauses.append(f"f.category IN ({ph})")
            params.extend(parsed.categories)

        if parsed.extensions:
            ph = ",".join("?" for _ in parsed.extensions)
            where_clauses.append(f"f.extension IN ({ph})")
            params.extend(parsed.extensions)

        for term in parsed.name_terms:
            where_clauses.append("f.file_name LIKE ?")
            params.append(f"%{term}%")

        for term in parsed.path_terms:
            where_clauses.append("f.file_path LIKE ?")
            params.append(f"%{term}%")

        for op, num_bytes in parsed.size_filters:
            if op in {">", ">=", "<", "<=", "="}:
                where_clauses.append(f"f.size_bytes {op} ?")
                params.append(num_bytes)

        if parsed.modified_after_ts is not None:
            where_clauses.append("f.modified_ts >= ?")
            params.append(parsed.modified_after_ts)

        if parsed.created_after_ts is not None:
            where_clauses.append("f.created_ts >= ?")
            params.append(parsed.created_after_ts)

        # Decide between FTS5 fast path vs LIKE substring path (for CJK or FTS5-disabled)
        use_fts5 = (
            self.db.fts5_enabled
            and bool(parsed.keywords)
            and not any(_has_cjk(kw) for kw in parsed.keywords)
        )

        with self.db._lock, self.db._connect() as conn:
            if use_fts5:
                fts_expr = " AND ".join(
                    f'"{kw.replace(chr(34), "")}"*' for kw in parsed.keywords if kw.strip()
                )
                extra_where = (" AND " + " AND ".join(where_clauses)) if where_clauses else ""
                sql = f"""
                    SELECT f.file_name, f.file_path, f.extension, f.category,
                           f.size_bytes, f.modified_ts, f.created_ts, f.mime_type,
                           f.content_text,
                           snippet(files_fts, 2, '[', ']', '...', 14) AS hit_snippet
                    FROM files_fts
                    JOIN indexed_files f ON f.id = files_fts.rowid
                    WHERE files_fts MATCH ? {extra_where}
                    ORDER BY f.{sort_col} {sort_dir}
                    LIMIT ?
                """
                rows = conn.execute(sql, [fts_expr, *params, limit]).fetchall()
                return [
                    SearchResultItem(
                        file_name=r["file_name"],
                        file_path=r["file_path"],
                        extension=r["extension"],
                        category=r["category"],
                        size_bytes=int(r["size_bytes"]),
                        modified_ts=float(r["modified_ts"]),
                        created_ts=float(r["created_ts"]),
                        mime_type=r["mime_type"],
                        snippet=(r["hit_snippet"] or _build_excerpt(r["content_text"], parsed.keywords)),
                        match_source="fts5",
                    )
                    for r in rows
                ]

            # Fallback / CJK / metadata-only filter query
            for kw in parsed.keywords:
                where_clauses.append(
                    "(f.file_name LIKE ? OR f.file_path LIKE ? OR f.content_text LIKE ? OR f.metadata_json LIKE ?)"
                )
                like_pat = f"%{kw}%"
                params.extend([like_pat, like_pat, like_pat, like_pat])

            where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
            sql = f"""
                SELECT f.file_name, f.file_path, f.extension, f.category,
                       f.size_bytes, f.modified_ts, f.created_ts, f.mime_type, f.content_text
                FROM indexed_files f
                {where_sql}
                ORDER BY f.{sort_col} {sort_dir}
                LIMIT ?
            """
            rows = conn.execute(sql, [*params, limit]).fetchall()
            match_src = "content" if parsed.keywords else "metadata"
            return [
                SearchResultItem(
                    file_name=r["file_name"],
                    file_path=r["file_path"],
                    extension=r["extension"],
                    category=r["category"],
                    size_bytes=int(r["size_bytes"]),
                    modified_ts=float(r["modified_ts"]),
                    created_ts=float(r["created_ts"]),
                    mime_type=r["mime_type"],
                    snippet=_build_excerpt(r["content_text"], parsed.keywords or parsed.name_terms),
                    match_source=match_src,
                )
                for r in rows
            ]
