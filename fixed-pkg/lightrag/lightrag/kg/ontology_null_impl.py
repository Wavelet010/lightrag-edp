"""Stateless adapters for the ontology-only extraction server.

RAG vector/graph storage is retired; OntologyStore/SQLite is authoritative.
"""
from dataclasses import dataclass
from typing import Any
from lightrag.base import BaseVectorStorage, BaseGraphStorage
from lightrag.types import KnowledgeGraph

def _disabled():
    raise RuntimeError("Legacy RAG vector/graph writes are disabled; use OntologyStore")

@dataclass
class OntologyNullVectorStorage(BaseVectorStorage):
    async def index_done_callback(self) -> None: pass
    async def drop(self) -> dict[str, str]:
        return {"status": "success", "message": "No vector data"}
    async def query(self, query: str, top_k: int, query_embedding: list[float] = None,
                    filter_expr: str | None = None) -> list[dict[str, Any]]: _disabled()
    async def upsert(self, data: dict[str, dict[str, Any]]) -> None: _disabled()
    async def delete_entity(self, entity_name: str) -> None: pass
    async def delete_entity_relation(self, entity_name: str) -> None: pass
    async def get_by_id(self, id: str) -> dict[str, Any] | None: return None
    async def get_by_ids(self, ids: list[str]) -> list[dict[str, Any]]: return []
    async def delete(self, ids: list[str]): pass
    async def get_vectors_by_ids(self, ids: list[str]) -> dict[str, list[float]]: return {}

@dataclass
class OntologyNullGraphStorage(BaseGraphStorage):
    async def index_done_callback(self) -> None: pass
    async def drop(self) -> dict[str, str]:
        return {"status": "success", "message": "No legacy RAG graph"}
    async def has_node(self, node_id: str) -> bool: return False
    async def has_edge(self, source_node_id: str, target_node_id: str) -> bool: return False
    async def node_degree(self, node_id: str) -> int: return 0
    async def edge_degree(self, src_id: str, tgt_id: str) -> int: return 0
    async def get_node(self, node_id: str) -> dict[str, str] | None: return None
    async def get_edge(self, source_node_id: str, target_node_id: str) -> dict[str, str] | None: return None
    async def get_node_edges(self, source_node_id: str) -> list[tuple[str, str]] | None: return []
    async def upsert_node(self, node_id: str, node_data: dict[str, str]) -> None: _disabled()
    async def upsert_edge(self, source_node_id: str, target_node_id: str, edge_data: dict[str, str]) -> None: _disabled()
    async def delete_node(self, node_id: str) -> None: pass
    async def remove_nodes(self, nodes: list[str]): pass
    async def remove_edges(self, edges: list[tuple[str, str]]): pass
    async def get_all_labels(self) -> list[str]: return []
    async def get_knowledge_graph(self, node_label: str, max_depth: int = 3,
                                  max_nodes: int = 1000) -> KnowledgeGraph: return KnowledgeGraph()
    async def get_all_nodes(self) -> list[dict]: return []
    async def get_all_edges(self) -> list[dict]: return []
    async def get_popular_labels(self, limit: int = 300) -> list[str]: return []
    async def search_labels(self, query: str, limit: int = 50) -> list[str]: return []
