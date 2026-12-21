"""Ollama Embedding 與記憶體內 FAISS 索引。"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langchain_ollama import OllamaEmbeddings

from .config import Settings
from .retrieval_errors import DenseRetrievalError
import httpx
from ollama import ResponseError


def create_embeddings(settings: Settings) -> OllamaEmbeddings:
    return OllamaEmbeddings(
        model=settings.embedding_model,
        base_url=settings.ollama_base_url,
    )


def create_vector_store(
    chunks: Sequence[Document], settings: Settings, embeddings: Any | None = None
) -> FAISS:
    if not chunks:
        raise ValueError("沒有可建立向量索引的文字區塊。")
    embedding_client = embeddings or create_embeddings(settings)
    return FAISS.from_documents(list(chunks), embedding_client)


def embed_chunks(
    chunks: Sequence[Document], settings: Settings, embeddings: Any | None = None
) -> np.ndarray:
    """為全部 Chunk 計算向量，並驗證數量與維度；回傳 float32 矩陣（列 = Chunk）。"""

    if not chunks:
        raise ValueError("沒有可建立向量索引的文字區塊。")
    embedding_client = embeddings or create_embeddings(settings)
    vectors = np.asarray(
        embedding_client.embed_documents([chunk.page_content for chunk in chunks]),
        dtype=np.float32,
    )
    if vectors.ndim != 2 or vectors.shape[0] != len(chunks):
        raise ValueError(f"Embedding 數量 {vectors.shape[0] if vectors.ndim else 0} 與 Chunk 數量 {len(chunks)} 不符。")
    if vectors.shape[1] != settings.embedding_dimension:
        raise ValueError(
            f"Embedding 維度為 {vectors.shape[1]}，但 EMBEDDING_DIMENSION={settings.embedding_dimension}。"
        )
    if not np.isfinite(vectors).all():
        raise ValueError("Embedding 含有非數值（NaN 或無限大）。")
    return vectors


def create_vector_store_from_vectors(
    chunks: Sequence[Document], vectors: np.ndarray, settings: Settings,
    embeddings: Any | None = None,
) -> FAISS:
    """以已算好的向量建立 FAISS，避免重複呼叫 Embedding 模型。"""

    embedding_client = embeddings or create_embeddings(settings)
    return FAISS.from_embeddings(
        [(chunk.page_content, vector.tolist()) for chunk, vector in zip(chunks, vectors, strict=True)],
        embedding_client,
        metadatas=[chunk.metadata for chunk in chunks],
    )


def similarity_search(vector_store: Any, question: str, top_k: int = 4) -> list[Document]:
    if not question.strip():
        raise ValueError("問題不可為空白。")
    try:
        return list(vector_store.similarity_search(question, k=top_k))
    except (httpx.HTTPError, ResponseError, ConnectionError, TimeoutError) as exc:
        raise DenseRetrievalError("語意檢索服務暫時無法使用。", cause=exc) from exc
