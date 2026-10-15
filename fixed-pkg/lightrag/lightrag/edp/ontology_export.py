"""Export a committed NetworkX GraphML snapshot for ontology review.

GraphML edges are aggregated and undirected.  They are deliberately never
presented as verified, directed ontology assertions.
"""

import argparse
import hashlib
import json
import re
from pathlib import Path

import networkx as nx

from lightrag.constants import GRAPH_FIELD_SEP


def _parts(value):
    return sorted({part.strip() for part in str(value or "").split(GRAPH_FIELD_SEP)
                   if part.strip()})


def _stable(prefix, *parts):
    payload = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return prefix + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def _cache_claims(chunks_path: Path, cache_path: Path, graph, workspace: str) -> list[dict]:
    """Recover individual extraction candidates from active JSON-KV chunks.

    A claim is exported only when its endpoints and source chunk still occur
    on the committed GraphML edge. This avoids resurrecting deleted chunks.
    The LLM's source/target order is retained for review, not verified as an
    ontology direction.
    """
    chunks = json.loads(Path(chunks_path).read_text(encoding="utf-8"))
    cache = json.loads(Path(cache_path).read_text(encoding="utf-8"))
    if not isinstance(chunks, dict) or not isinstance(cache, dict):
        raise ValueError("JSON-KV chunk/cache files must contain objects")
    claims = []
    for chunk_id, chunk in sorted(chunks.items()):
        if not isinstance(chunk, dict):
            continue
        for cache_id in chunk.get("llm_cache_list", []):
            entry = cache.get(cache_id)
            if not isinstance(entry, dict) or entry.get("cache_type") != "extract" \
                    or entry.get("chunk_id") != chunk_id:
                continue
            raw = entry.get("return")
            if not isinstance(raw, str):
                continue
            records = []
            try:
                parsed = json.loads(raw.strip().removeprefix("```json").removesuffix("```").strip())
                if isinstance(parsed, dict):
                    records = [(item.get("source"), item.get("target"),
                                item.get("keywords"), item.get("description"))
                               for item in parsed.get("relationships", [])
                               if isinstance(item, dict)]
            except (ValueError, TypeError):
                # Traditional delimiter output: keep only complete relation
                # records. Corrupt records remain represented by the safe
                # aggregate GraphML fallback.
                for line in raw.splitlines():
                    fields = [part.strip().strip('"\'() ') for part in
                              line.split("<|#|>")]
                    if len(fields) == 5 and fields[0].lower() in ("relation", "relationship"):
                        records.append(tuple(fields[1:]))
            for ordinal, (source, target, keywords, description) in enumerate(records):
                source, target = str(source or "").strip(), str(target or "").strip()
                if not source or not target or source == target or not description:
                    continue
                if source not in graph or target not in graph or not graph.has_edge(source, target):
                    continue
                edge = graph.get_edge_data(source, target)
                if chunk_id not in _parts(edge.get("source_id")):
                    continue
                claim_id = _stable("claim-", workspace, chunk_id, cache_id, ordinal,
                                   source, target, keywords, description)
                claims.append({
                    "sourceRelationId": claim_id,
                    "sourceEntityId": source, "targetEntityId": target,
                    "keywords": [word.strip() for word in str(keywords or "").replace("，", ",").split(",")
                                 if word.strip()],
                    "description": str(description), "sourceChunkIds": [chunk_id],
                    "filePaths": [str(chunk.get("file_path"))] if chunk.get("file_path") else [],
                    "directionStatus": "UNVERIFIED",
                    "assertionKind": "EXTRACTED_RELATION_CANDIDATE",
                    "rawAttributes": {"cacheId": cache_id, "recordOrdinal": ordinal,
                                      "extractedSource": source, "extractedTarget": target},
                })
    return sorted(claims, key=lambda item: item["sourceRelationId"])


def export_graphml(graph_path: Path, workspace: str = "default",
                   chunks_path: Path | None = None,
                   cache_path: Path | None = None) -> dict:
    """Read one atomically committed GraphML file and return exchange v1.

    The source ID of a legacy edge is stable across repeated exports, but it
    identifies the *aggregate edge*, not each original extraction event.
    """
    graph_path = Path(graph_path)
    raw = graph_path.read_bytes()
    if (chunks_path is None) != (cache_path is None):
        raise ValueError("chunks_path and cache_path must be provided together")
    # Parse the same bytes used for snapshotId, even if a writer atomically
    # replaces the file after this read.
    graph = nx.parse_graphml(raw.decode("utf-8"))
    claims = (_cache_claims(chunks_path, cache_path, graph, workspace)
              if chunks_path is not None else [])
    digest_source = raw if chunks_path is None else (
        raw + json.dumps(claims, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8"))
    digest = hashlib.sha256(digest_source).hexdigest()
    entities = []
    for node_id, attrs in sorted(graph.nodes(data=True), key=lambda row: str(row[0])):
        name = str(node_id)
        entities.append({
            "sourceEntityId": name, "name": name,
            "sourceType": str(attrs.get("entity_type") or "UNKNOWN"),
            "description": str(attrs.get("description") or ""),
            "sourceChunkIds": _parts(attrs.get("source_id")),
            "filePaths": _parts(attrs.get("file_path")),
            "rawAttributes": dict(attrs),
        })
    relations = []
    for source, target, attrs in graph.edges(data=True):
        first, second = sorted((str(source), str(target)))
        relations.append({
            "sourceRelationId": _stable("edge-", workspace, first, second),
            "sourceEntityId": first, "targetEntityId": second,
            "keywords": [word.strip() for word in str(attrs.get("keywords") or "").split(",") if word.strip()],
            "description": str(attrs.get("description") or ""),
            "sourceChunkIds": _parts(attrs.get("source_id")),
            "filePaths": _parts(attrs.get("file_path")),
            "directionStatus": "UNVERIFIED", "assertionKind": "AGGREGATED_UNDIRECTED_EDGE",
            "rawAttributes": dict(attrs),
        })
    # Individual candidates supersede an aggregate edge only for chunks they
    # cover. Keep the aggregate for any other contributing chunks.
    covered = {(frozenset((claim["sourceEntityId"], claim["targetEntityId"])), chunk)
               for claim in claims for chunk in claim["sourceChunkIds"]}
    for aggregate in relations:
        edge_key = frozenset((aggregate["sourceEntityId"], aggregate["targetEntityId"]))
        aggregate["sourceChunkIds"] = [chunk for chunk in aggregate["sourceChunkIds"]
                                       if (edge_key, chunk) not in covered]
    relations = [item for item in relations
                 if item["sourceChunkIds"] or
                 not any(frozenset((item["sourceEntityId"], item["targetEntityId"])) == edge
                         for edge, _ in covered)]
    relations.extend(claims)
    relations.sort(key=lambda item: item["sourceRelationId"])
    return {
        "schemaVersion": "1.0",
        "source": {"system": "lightrag-edp", "workspace": workspace,
                   "snapshotId": digest, "format": "NETWORKX_GRAPHML",
                   "graphFile": graph_path.name},
        "entities": entities, "relations": relations,
    }


def main():
    parser = argparse.ArgumentParser(description="Export committed LightRAG GraphML for onto")
    parser.add_argument("graphml", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workspace", default="default")
    parser.add_argument("--chunks", type=Path, help="active kv_store_text_chunks.json")
    parser.add_argument("--cache", type=Path, help="kv_store_llm_response_cache.json")
    args = parser.parse_args()
    payload = export_graphml(args.graphml, args.workspace, args.chunks, args.cache)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Exported {len(payload['entities'])} entities and {len(payload['relations'])} unverified relation candidates")


if __name__ == "__main__":
    main()
