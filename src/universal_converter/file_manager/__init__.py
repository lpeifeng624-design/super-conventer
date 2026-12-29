"""Local Smart File Management & Full-Text Search package (Phase 12)."""

from .classifier import ClassificationRule, DEFAULT_CATEGORIES, SmartFileClassifier
from .database import FileIndexDatabase, IndexedFileRecord
from .deduplicator import (
    DuplicateDetector,
    DuplicateGroup,
    DuplicateReport,
    LocalRecycleBin,
    SimilarImagePair,
    is_system_protected_path,
)
from .indexer import (
    FULLTEXT_SUPPORTED_EXTS,
    IndexRunStats,
    LocalFileIndexer,
    TextContentExtractor,
    classify_extension_and_mime,
    is_network_path,
)
from .organizer import OrganizationPlanItem, OrganizationRule, SmartFileOrganizer
from .relations_and_storage import FileRelationAnalyzer, StorageAnalyzer
from .search import FileSearchService, ParsedQuery, SearchQueryParser, SearchResultItem

__all__ = [
    "ClassificationRule",
    "DEFAULT_CATEGORIES",
    "DuplicateDetector",
    "DuplicateGroup",
    "DuplicateReport",
    "FULLTEXT_SUPPORTED_EXTS",
    "FileIndexDatabase",
    "FileRelationAnalyzer",
    "FileSearchService",
    "IndexRunStats",
    "IndexedFileRecord",
    "LocalFileIndexer",
    "LocalRecycleBin",
    "OrganizationPlanItem",
    "OrganizationRule",
    "ParsedQuery",
    "SearchQueryParser",
    "SearchResultItem",
    "SimilarImagePair",
    "SmartFileClassifier",
    "SmartFileOrganizer",
    "StorageAnalyzer",
    "TextContentExtractor",
    "classify_extension_and_mime",
    "is_network_path",
    "is_system_protected_path",
]
