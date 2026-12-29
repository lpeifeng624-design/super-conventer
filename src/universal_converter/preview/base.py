"""统一文件预览引擎架构：PreviewAdapter 抽象基类、PreviewEngine 注册调度器、有界缩略图缓存与资源释放管理。"""

from __future__ import annotations

import hashlib
import shutil
import tempfile
import threading
from abc import ABC, abstractmethod
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class PreviewMetadata:
    """文件预览基础属性与元数据。"""

    file_path: str
    file_name: str
    detected_format: str
    adapter_id: str
    file_size_bytes: int
    preview_mode: str  # "image" | "pdf" | "office" | "text" | "media" | "archive" | "model3d" | "unsupported"
    editable: bool = False
    is_exact_layout: bool = True
    page_count: int = 1
    attributes: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PreviewPayload:
    """单次预览生成结果（按需返回图片字节/文本片段/表格/列表/统计信息）。"""

    success: bool
    preview_mode: str
    adapter_id: str
    title: str = ""
    image_bytes: bytes | None = None
    image_format: str = "PNG"
    text_content: str = ""
    html_content: str = ""
    structured_data: dict[str, Any] = field(default_factory=dict)
    metadata: PreviewMetadata | None = None
    warnings: list[str] = field(default_factory=list)
    error_message: str = ""
    cancelled: bool = False


@dataclass
class PreviewSession:
    """已打开的预览会话句柄（记录资源状态，支持及时释放）。"""

    session_id: str
    file_path: Path
    adapter_id: str
    metadata: PreviewMetadata
    initial_mtime_ns: int
    initial_size: int
    released: bool = False


class PreviewAdapter(ABC):
    """各类文件预览适配器统一接口（严格与转换引擎解耦）。"""

    adapter_id: str = "base"
    display_name: str = "Base Preview Adapter"
    supported_extensions: frozenset[str] = frozenset()

    @abstractmethod
    def can_preview(self, file_path: Path) -> bool:
        """判断当前适配器是否真实支持预览该文件。"""

    @abstractmethod
    def get_preview_metadata(self, file_path: Path) -> PreviewMetadata:
        """读取文件基本属性与元数据（不将超大文件一次性加载至内存）。"""

    @abstractmethod
    def generate_preview(
        self,
        file_path: Path,
        *,
        options: dict[str, Any] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> PreviewPayload:
        """按需生成预览内容（支持页码、缩放、旋转、编码、分段加载等参数）。"""

    def open_preview(self, file_path: Path) -> PreviewSession:
        """打开预览会话并返回带文件快照信息的会话句柄。"""
        resolved = Path(file_path).expanduser().resolve()
        if not resolved.exists() or not resolved.is_file():
            raise FileNotFoundError(f"文件不存在：{resolved}")
        st = resolved.stat()
        meta = self.get_preview_metadata(resolved)
        sid = hashlib.sha256(f"{resolved}|{st.st_mtime_ns}|{self.adapter_id}".encode("utf-8")).hexdigest()[:12]
        return PreviewSession(
            session_id=sid,
            file_path=resolved,
            adapter_id=self.adapter_id,
            metadata=meta,
            initial_mtime_ns=st.st_mtime_ns,
            initial_size=st.st_size,
        )

    @abstractmethod
    def release_resources(self, file_path: Path | None = None) -> None:
        """释放指定文件或全部已打开的文档/图像/3D句柄与内存缓存。"""


class PreviewEngine:
    """统一预览调度中心：管理适配器注册、有界缩略图缓存、会话追踪与资源清理。"""

    def __init__(self, *, max_cache_items: int = 64, cache_dir: Path | None = None) -> None:
        self._adapters: list[PreviewAdapter] = []
        self._lock = threading.RLock()
        self._max_cache_items = max(8, max_cache_items)
        self._thumb_cache: OrderedDict[str, bytes] = OrderedDict()
        self._sessions: dict[str, PreviewSession] = {}
        self._cache_dir = Path(cache_dir) if cache_dir else (Path(tempfile.gettempdir()) / "uc_preview_cache")
        self._cache_dir.mkdir(parents=True, exist_ok=True)

    def register_adapter(self, adapter: PreviewAdapter) -> None:
        with self._lock:
            if all(a.adapter_id != adapter.adapter_id for a in self._adapters):
                self._adapters.append(adapter)

    def list_adapters(self) -> list[PreviewAdapter]:
        with self._lock:
            return list(self._adapters)

    def find_adapter(self, file_path: Path | str) -> PreviewAdapter | None:
        p = Path(file_path).expanduser().resolve()
        with self._lock:
            adapters = list(self._adapters)
        for adapter in adapters:
            try:
                if adapter.can_preview(p):
                    return adapter
            except Exception:
                continue
        return None

    def can_preview(self, file_path: Path | str) -> bool:
        return self.find_adapter(file_path) is not None

    def get_preview_metadata(self, file_path: Path | str) -> PreviewMetadata:
        p = Path(file_path).expanduser().resolve()
        if not p.exists() or not p.is_file():
            raise FileNotFoundError(f"文件不存在或不可访问：{p}")
        adapter = self.find_adapter(p)
        if adapter is None:
            return PreviewMetadata(
                file_path=str(p),
                file_name=p.name,
                detected_format=p.suffix.lower().lstrip(".") or "unknown",
                adapter_id="unsupported",
                file_size_bytes=p.stat().st_size,
                preview_mode="unsupported",
                editable=False,
                is_exact_layout=False,
                warnings=[f"当前不支持预览格式 {p.suffix or '(无扩展名)'}，不会生成虚假预览。"],
            )
        return adapter.get_preview_metadata(p)

    def open_preview(self, file_path: Path | str) -> PreviewSession:
        p = Path(file_path).expanduser().resolve()
        if not p.exists() or not p.is_file():
            raise FileNotFoundError(f"文件不存在：{p}")
        adapter = self.find_adapter(p)
        if adapter is None:
            meta = self.get_preview_metadata(p)
            st = p.stat()
            return PreviewSession(
                session_id=f"unsup_{hashlib.md5(str(p).encode('utf-8')).hexdigest()[:8]}",
                file_path=p,
                adapter_id="unsupported",
                metadata=meta,
                initial_mtime_ns=st.st_mtime_ns,
                initial_size=st.st_size,
            )
        session = adapter.open_preview(p)
        with self._lock:
            self._sessions[session.session_id] = session
        return session

    def generate_preview(
        self,
        file_path: Path | str,
        *,
        options: dict[str, Any] | None = None,
        cancel_event: threading.Event | None = None,
        use_cache: bool = True,
    ) -> PreviewPayload:
        p = Path(file_path).expanduser().resolve()
        if cancel_event is not None and cancel_event.is_set():
            return PreviewPayload(
                success=False,
                preview_mode="unsupported",
                adapter_id="cancelled",
                error_message="预览已取消",
                cancelled=True,
            )
        if not p.exists() or not p.is_file():
            return PreviewPayload(
                success=False,
                preview_mode="unsupported",
                adapter_id="missing",
                error_message=f"文件不存在：{p}",
            )
        try:
            st = p.stat()
        except PermissionError as exc:
            return PreviewPayload(
                success=False,
                preview_mode="unsupported",
                adapter_id="permission_error",
                error_message=f"文件权限不足，无法读取：{exc}",
            )

        adapter = self.find_adapter(p)
        if adapter is None:
            meta = self.get_preview_metadata(p)
            return PreviewPayload(
                success=False,
                preview_mode="unsupported",
                adapter_id="unsupported",
                metadata=meta,
                error_message=f"不支持预览该文件格式（{p.suffix or '未知'}），系统不会伪造预览结果。",
            )

        opts = dict(options or {})
        cache_key = hashlib.sha256(
            f"{p}|{st.st_mtime_ns}|{st.st_size}|{adapter.adapter_id}|{sorted(opts.items())}".encode("utf-8")
        ).hexdigest()

        if use_cache and opts.get("thumbnail_only"):
            with self._lock:
                if cache_key in self._thumb_cache:
                    self._thumb_cache.move_to_end(cache_key)
                    return PreviewPayload(
                        success=True,
                        preview_mode=adapter.adapter_id,
                        adapter_id=adapter.adapter_id,
                        title=p.name,
                        image_bytes=self._thumb_cache[cache_key],
                    )

        try:
            payload = adapter.generate_preview(p, options=opts, cancel_event=cancel_event)
        except PermissionError as exc:
            return PreviewPayload(
                success=False,
                preview_mode=adapter.adapter_id,
                adapter_id=adapter.adapter_id,
                error_message=f"文件权限不足或被其他程序独占锁定：{exc}",
            )
        except Exception as exc:
            return PreviewPayload(
                success=False,
                preview_mode=adapter.adapter_id,
                adapter_id=adapter.adapter_id,
                error_message=f"文件预览失败（文件可能损坏或格式异常）：{exc}",
            )

        if use_cache and opts.get("thumbnail_only") and payload.success and payload.image_bytes:
            with self._lock:
                self._thumb_cache[cache_key] = payload.image_bytes
                self._thumb_cache.move_to_end(cache_key)
                while len(self._thumb_cache) > self._max_cache_items:
                    self._thumb_cache.popitem(last=False)
        return payload

    def release_resources(self, file_path: Path | str | None = None) -> None:
        target = Path(file_path).expanduser().resolve() if file_path else None
        with self._lock:
            adapters = list(self._adapters)
            for sid, sess in list(self._sessions.items()):
                if target is None or sess.file_path == target:
                    sess.released = True
                    self._sessions.pop(sid, None)
        for adapter in adapters:
            try:
                adapter.release_resources(target)
            except Exception:
                pass

    def clear_cache(self) -> int:
        """清空内存缩略图缓存及磁盘临时预览缓存，返回清理条目数。"""
        with self._lock:
            count = len(self._thumb_cache)
            self._thumb_cache.clear()
        if self._cache_dir.exists():
            for item in self._cache_dir.iterdir():
                try:
                    if item.is_file():
                        item.unlink()
                        count += 1
                    elif item.is_dir():
                        shutil.rmtree(item, ignore_errors=True)
                        count += 1
                except OSError:
                    pass
        return count

    def get_cache_stats(self) -> dict[str, int]:
        with self._lock:
            mem_bytes = sum(len(v) for v in self._thumb_cache.values())
            return {
                "cached_thumbnails": len(self._thumb_cache),
                "memory_bytes": mem_bytes,
                "active_sessions": len(self._sessions),
            }


def create_default_preview_engine() -> PreviewEngine:
    """构建并注册全部内置 7 大预览适配器。"""
    from .archive_adapter import ArchivePreviewAdapter
    from .image_adapter import ImagePreviewAdapter
    from .media_adapter import MediaPreviewAdapter
    from .model3d_adapter import Model3DPreviewAdapter
    from .office_adapter import OfficePreviewAdapter
    from .pdf_adapter import PdfPreviewAdapter
    from .text_adapter import TextPreviewAdapter

    engine = PreviewEngine()
    engine.register_adapter(ImagePreviewAdapter())
    engine.register_adapter(PdfPreviewAdapter())
    engine.register_adapter(OfficePreviewAdapter())
    engine.register_adapter(TextPreviewAdapter())
    engine.register_adapter(MediaPreviewAdapter())
    engine.register_adapter(ArchivePreviewAdapter())
    engine.register_adapter(Model3DPreviewAdapter())
    return engine
