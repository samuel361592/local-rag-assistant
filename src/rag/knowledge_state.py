"""Commit a fully built knowledge base without retaining stale answer state."""

from typing import MutableMapping, Any, Callable, Sequence

from .config import Settings
from .chunk_identity import build_registry, validate_candidates
from .retrieval_errors import KnowledgeStateError
from .document_loader import DocumentBatch
from .release_policy import runtime_verification_status


def commit_knowledge_base(
    state: MutableMapping[str, Any], batch: DocumentBatch, vector_store: Any,
    filenames: Sequence[str], settings: Settings,
    before_commit: Callable[[dict[str, Any]], None] | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    """驗證並提交知識庫。

    before_commit 會在全部驗證與 BM25 建立完成後、替換 session state 前呼叫，
    參數為最終統計數字；例如寫入資料庫。它拋出例外時 session state 完全不變。
    extra 為額外一併寫入的 session 欄位（須列在 KB_BOUND_STATE_KEYS），例如 knowledge_base_id。
    """
    registry = build_registry(batch.chunks)
    if hasattr(vector_store, "index_to_docstore_id"):
        indexed = [vector_store.docstore.search(key) for key in vector_store.index_to_docstore_id.values()]
        if len(indexed) != len(registry):
            raise KnowledgeStateError("向量索引與 Chunk Registry 數量不同。")
        validate_candidates(indexed, registry)
    stats = batch.extraction_stats
    metrics = {
        "hybrid_verification_status": runtime_verification_status(settings),
        "documents": batch.document_count, "pages": batch.page_count,
        "chunks": len(batch.chunks), "native_pages": stats.native_page_count,
        "ocr_pages": stats.ocr_page_count, "image_pages": stats.image_page_count,
        "average_ocr_confidence": stats.average_ocr_confidence,
        "vlm_pages": stats.vlm_page_count, "vlm_failures": stats.vlm_failure_count,
        "visual_chunks": stats.visual_chunk_count, "vlm_model": settings.vlm_model,
        **{name: getattr(stats, name) for name in stats.__dataclass_fields__ if name.startswith("excel_")},
    }
    replacement = _replacement(
        vector_store, metrics, batch.chunks, registry, filenames, settings,
        parsed=batch.parsed_text_by_source, ocr=batch.ocr_text_by_source,
        visual=batch.visual_text_by_source, vlm_failures=batch.vlm_failures_by_source,
    )
    replacement.update(extra or {})
    if before_commit is not None:
        before_commit(metrics)
    transactional_commit(state, replacement)


def restore_knowledge_base(
    state: MutableMapping[str, Any], *, vector_store: Any, chunks: Sequence[Any],
    filenames: Sequence[str], stats: dict[str, Any], settings: Settings,
    parsed: dict[str, str], ocr: dict[str, str], visual: dict[str, str],
    vlm_failures: dict[str, str], extra: dict[str, Any] | None = None,
) -> None:
    """把資料庫讀回的知識庫放進 session state，走與建庫相同的驗證與 BM25 建立。

    統計數字沿用建庫當下保存的值；與執行環境有關的欄位（Hybrid 驗收狀態、BM25）重新計算。
    任一步驟失敗時 session state 完全不變。
    """
    registry = build_registry(chunks)
    metrics = dict(stats)
    metrics["hybrid_verification_status"] = runtime_verification_status(settings)
    replacement = _replacement(
        vector_store, metrics, chunks, registry, filenames, settings,
        parsed=parsed, ocr=ocr, visual=visual, vlm_failures=vlm_failures,
    )
    replacement.update(extra or {})
    transactional_commit(state, replacement)


def _replacement(
    vector_store: Any, metrics: dict[str, Any], chunks: Sequence[Any], registry: dict,
    filenames: Sequence[str], settings: Settings, *,
    parsed: dict[str, str], ocr: dict[str, str], visual: dict[str, str], vlm_failures: dict[str, str],
) -> dict[str, Any]:
    """組出要寫入 session state 的知識庫內容；需要時建立 BM25 並更新 metrics。"""

    bm25 = None
    if settings.hybrid_search_enabled:
        if len(registry) != len(chunks):
            raise KnowledgeStateError("知識庫缺少 Chunk ID。")
        from .bm25_store import BM25Store
        bm25 = BM25Store.from_documents(chunks, k1=settings.bm25_k1, b=settings.bm25_b, epsilon=settings.bm25_epsilon)
    replacement = {
        "vector_store": vector_store, "knowledge_stats": metrics,
        "knowledge_chunks": list(chunks), "parsed_text_by_source": parsed,
        "ocr_text_by_source": ocr, "visual_text_by_source": visual,
        "vlm_failures_by_source": vlm_failures,
        "active_knowledge_files": list(filenames), "chunk_preview_page": 1,
        "chunk_registry": registry,
    }
    metrics.update(bm25_source_document_count=None, bm25_searchable_document_count=None,
                   bm25_excluded_empty_token_count=None, bm25_identifier_overflow_count=None,
                   bm25_status="disabled")
    if bm25 is not None:
        replacement["bm25_store"] = bm25
        metrics.update(bm25_source_document_count=bm25.source_document_count,
                       bm25_searchable_document_count=bm25.searchable_document_count,
                       bm25_excluded_empty_token_count=bm25.source_document_count-bm25.searchable_document_count,
                       bm25_identifier_overflow_count=bm25.identifier_overflow_count,
                       bm25_status=bm25.status)
    return replacement


QUERY_BOUND_STATE_KEYS = (
        "chunk_preview_filename", "chunk_preview_page_filter", "chunk_preview_search",
        "chunk_preview_source_type", "chunk_preview_sheet", "ocr_preview_source",
        "vlm_preview_source", "rag_result", "rag_progress_events", "rag_job",
        "messages", "chat_history", "chat_messages",
    "retrieval_counts", "retrieval_warnings", "last_answer", "source_filter",
)
KB_BOUND_STATE_KEYS = ("vector_store", "bm25_store", "chunk_registry", "knowledge_stats",
    "knowledge_chunks", "parsed_text_by_source", "ocr_text_by_source", "visual_text_by_source",
    "vlm_failures_by_source", "active_knowledge_files", "chunk_preview_page",
    "knowledge_base_id", "knowledge_base_warning")


def transactional_commit(state, replacement):
    keys = set(KB_BOUND_STATE_KEYS) | set(QUERY_BOUND_STATE_KEYS) | set(replacement)
    old = {key: state[key] for key in keys if key in state}
    try:
        for key in keys:
            if key in replacement:
                state[key] = replacement[key]
            else:
                state.pop(key, None)
    except Exception as exc:
        for key in keys:
            if key in old:
                state[key] = old[key]
            else:
                state.pop(key, None)
        raise KnowledgeStateError("知識庫提交失敗，已保留舊知識庫。", cause=exc) from exc
