"""Export a committed NetworkX GraphML snapshot for ontology review.

GraphML edges are aggregated and undirected.  They are deliberately never
presented as verified, directed ontology assertions.
"""

import argparse
import asyncio
import hashlib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import networkx as nx

from lightrag.constants import GRAPH_FIELD_SEP


def _parts(value):
    if isinstance(value, (list, tuple, set)):
        return sorted({str(part).strip() for part in value if str(part).strip()})
    return sorted(
        {
            part.strip()
            for part in str(value or "").split(GRAPH_FIELD_SEP)
            if part.strip()
        }
    )


def _stable(prefix, *parts):
    payload = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return prefix + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def _cache_claims(
    chunks_path: Path, cache_path: Path, graph, workspace: str
) -> list[dict]:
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
            if (
                not isinstance(entry, dict)
                or entry.get("cache_type") != "extract"
                or entry.get("chunk_id") != chunk_id
            ):
                continue
            raw = entry.get("return")
            if not isinstance(raw, str):
                continue
            records = []
            try:
                parsed = json.loads(
                    raw.strip().removeprefix("```json").removesuffix("```").strip()
                )
                if isinstance(parsed, dict):
                    records = [
                        (
                            item.get("source"),
                            item.get("target"),
                            item.get("keywords"),
                            item.get("description"),
                        )
                        for item in parsed.get("relationships", [])
                        if isinstance(item, dict)
                    ]
            except (ValueError, TypeError):
                # Traditional delimiter output: keep only complete relation
                # records. Corrupt records remain represented by the safe
                # aggregate GraphML fallback.
                for line in raw.splitlines():
                    fields = [
                        part.strip().strip("\"'() ") for part in line.split("<|#|>")
                    ]
                    if len(fields) == 5 and fields[0].lower() in (
                        "relation",
                        "relationship",
                    ):
                        records.append(tuple(fields[1:]))
            for ordinal, (source, target, keywords, description) in enumerate(records):
                source, target = str(source or "").strip(), str(target or "").strip()
                if not source or not target or source == target or not description:
                    continue
                if (
                    source not in graph
                    or target not in graph
                    or not graph.has_edge(source, target)
                ):
                    continue
                edge = graph.get_edge_data(source, target)
                if chunk_id not in _parts(edge.get("source_id")):
                    continue
                claim_id = _stable(
                    "claim-",
                    workspace,
                    chunk_id,
                    cache_id,
                    ordinal,
                    source,
                    target,
                    keywords,
                    description,
                )
                claims.append(
                    {
                        "sourceRelationId": claim_id,
                        "sourceEntityId": source,
                        "targetEntityId": target,
                        "keywords": [
                            word.strip()
                            for word in str(keywords or "")
                            .replace("，", ",")
                            .split(",")
                            if word.strip()
                        ],
                        "description": str(description),
                        "sourceChunkIds": [chunk_id],
                        "filePaths": (
                            [str(chunk.get("file_path"))]
                            if chunk.get("file_path")
                            else []
                        ),
                        "directionStatus": "UNVERIFIED",
                        "assertionKind": "EXTRACTED_RELATION_CANDIDATE",
                        "rawAttributes": {
                            "cacheId": cache_id,
                            "recordOrdinal": ordinal,
                            "extractedSource": source,
                            "extractedTarget": target,
                        },
                    }
                )
    return sorted(claims, key=lambda item: item["sourceRelationId"])


def export_graphml(
    graph_path: Path,
    workspace: str = "default",
    chunks_path: Path | None = None,
    cache_path: Path | None = None,
) -> dict:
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
    claims = (
        _cache_claims(chunks_path, cache_path, graph, workspace)
        if chunks_path is not None
        else []
    )
    digest_source = (
        raw
        if chunks_path is None
        else (
            raw
            + json.dumps(
                claims, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        )
    )
    digest = hashlib.sha256(digest_source).hexdigest()
    entities = []
    for node_id, attrs in sorted(graph.nodes(data=True), key=lambda row: str(row[0])):
        name = str(node_id)
        entities.append(
            {
                "sourceEntityId": name,
                "name": name,
                "sourceType": str(attrs.get("entity_type") or "UNKNOWN"),
                "description": str(attrs.get("description") or ""),
                "sourceChunkIds": _parts(attrs.get("source_id")),
                "filePaths": _parts(attrs.get("file_path")),
                "rawAttributes": dict(attrs),
            }
        )
    relations = []
    for source, target, attrs in graph.edges(data=True):
        first, second = sorted((str(source), str(target)))
        relations.append(
            {
                "sourceRelationId": _stable("edge-", workspace, first, second),
                "sourceEntityId": first,
                "targetEntityId": second,
                "keywords": [
                    word.strip()
                    for word in str(attrs.get("keywords") or "").split(",")
                    if word.strip()
                ],
                "description": str(attrs.get("description") or ""),
                "sourceChunkIds": _parts(attrs.get("source_id")),
                "filePaths": _parts(attrs.get("file_path")),
                "directionStatus": "UNVERIFIED",
                "assertionKind": "AGGREGATED_UNDIRECTED_EDGE",
                "rawAttributes": dict(attrs),
            }
        )
    # Individual candidates supersede an aggregate edge only for chunks they
    # cover. Keep the aggregate for any other contributing chunks.
    covered = {
        (frozenset((claim["sourceEntityId"], claim["targetEntityId"])), chunk)
        for claim in claims
        for chunk in claim["sourceChunkIds"]
    }
    for aggregate in relations:
        edge_key = frozenset((aggregate["sourceEntityId"], aggregate["targetEntityId"]))
        aggregate["sourceChunkIds"] = [
            chunk
            for chunk in aggregate["sourceChunkIds"]
            if (edge_key, chunk) not in covered
        ]
    relations = [
        item
        for item in relations
        if item["sourceChunkIds"]
        or not any(
            frozenset((item["sourceEntityId"], item["targetEntityId"])) == edge
            for edge, _ in covered
        )
    ]
    relations.extend(claims)
    relations.sort(key=lambda item: item["sourceRelationId"])
    return {
        "schemaVersion": "1.0",
        "source": {
            "system": "lightrag-edp",
            "workspace": workspace,
            "snapshotId": digest,
            "format": "NETWORKX_GRAPHML",
            "graphFile": graph_path.name,
        },
        "entities": entities,
        "relations": relations,
    }


def _json_safe(value: Any) -> Any:
    """Convert backend-specific values into deterministic JSON values."""

    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    return str(value)


async def _get_records_by_ids(storage, ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    records = await storage.get_by_ids(ids)
    result: dict[str, dict] = {}
    for requested_id, record in zip(ids, records):
        if not isinstance(record, dict):
            continue
        record_id = str(record.get("_id") or record.get("id") or requested_id)
        result[record_id] = record
        result.setdefault(requested_id, record)
    return result


def _parse_cached_json(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _ontology_lookup(profile: dict[str, Any] | None) -> tuple[dict, dict]:
    profile = profile or {}
    classes = {
        str(item.get("name", "")).casefold(): item
        for item in profile.get("classes", [])
        if item.get("name")
    }
    relations = {
        str(item.get("name", "")): item
        for item in profile.get("relations", [])
        if item.get("name")
    }
    return classes, relations


def _relation_predicate(item: dict[str, Any], relations: dict[str, dict]) -> str:
    explicit = str(item.get("predicate") or "").strip()
    if explicit:
        return explicit
    keywords = str(item.get("keywords") or "").replace("，", ",").split(",")
    relation_names = {name.casefold(): name for name in relations}
    for keyword in keywords:
        match = relation_names.get(keyword.strip().casefold())
        if match:
            return match
    return ""


def _schema_alignment(
    predicate: str,
    source_type: str,
    target_type: str,
    relations: dict[str, dict],
) -> tuple[bool, list[str], dict[str, Any] | None]:
    schema_relation = relations.get(predicate)
    if not schema_relation:
        return (
            False,
            (
                ["predicate is not declared by the active ontology"]
                if predicate
                else ["predicate is missing"]
            ),
            None,
        )
    violations: list[str] = []
    domains = {str(value).casefold() for value in schema_relation.get("domains", [])}
    ranges = {str(value).casefold() for value in schema_relation.get("ranges", [])}
    if domains and source_type.casefold() not in domains:
        violations.append(
            f"source type {source_type or 'UNKNOWN'} is outside predicate domain"
        )
    if ranges and target_type.casefold() not in ranges:
        violations.append(
            f"target type {target_type or 'UNKNOWN'} is outside predicate range"
        )
    return not violations, violations, schema_relation


async def export_runtime_graph(
    rag, ontology_profile: dict[str, Any] | None = None
) -> dict:
    """Export the complete runtime graph plus extraction evidence as JSON.

    Graph backends expose aggregated, often undirected edges.  Cached JSON
    extraction responses are therefore recovered as directional candidate
    assertions, while aggregate edges remain as a safe fallback for chunks
    whose original response is unavailable.
    """

    raw_nodes, raw_edges = await asyncio.gather(
        rag.chunk_entity_relation_graph.get_all_nodes(),
        rag.chunk_entity_relation_graph.get_all_edges(),
    )
    raw_nodes = [_json_safe(item) for item in raw_nodes if isinstance(item, dict)]
    raw_edges = [_json_safe(item) for item in raw_edges if isinstance(item, dict)]

    nodes_by_id: dict[str, dict] = {}
    node_chunks: dict[str, list[str]] = {}
    all_chunk_ids: set[str] = set()
    for node in raw_nodes:
        node_id = str(node.get("id") or node.get("entity_id") or node.get("_id") or "")
        if not node_id:
            continue
        nodes_by_id[node_id] = node
        chunks = _parts(node.get("source_id") or node.get("source_ids"))
        node_chunks[node_id] = chunks
        all_chunk_ids.update(chunks)

    edge_chunks: dict[frozenset[str], set[str]] = {}
    normalized_edges: list[tuple[str, str, dict]] = []
    seen_edges: set[tuple[str, str, str]] = set()
    for edge in raw_edges:
        source = str(edge.get("source") or edge.get("source_node_id") or "")
        target = str(edge.get("target") or edge.get("target_node_id") or "")
        if not source or not target:
            continue
        chunks = _parts(edge.get("source_id") or edge.get("source_ids"))
        all_chunk_ids.update(chunks)
        pair = frozenset((source, target))
        edge_chunks.setdefault(pair, set()).update(chunks)
        edge_properties = {
            key: value
            for key, value in edge.items()
            if key not in {"source", "target", "source_node_id", "target_node_id"}
        }
        signature = tuple(sorted((source, target))) + (
            json.dumps(edge_properties, ensure_ascii=False, sort_keys=True),
        )
        if signature in seen_edges:
            continue
        seen_edges.add(signature)
        normalized_edges.append((source, target, edge))

    ordered_chunk_ids = sorted(all_chunk_ids)
    chunks_by_id = await _get_records_by_ids(rag.text_chunks, ordered_chunk_ids)
    # Keep default-mode extraction candidates untouched when an ontology is
    # active for the same workspace: only validate cached ontology documents.
    full_docs_storage = getattr(rag, "full_docs", None)
    doc_modes: dict[str, str] = {}
    if full_docs_storage is not None:
        full_doc_ids = sorted({
            str(chunk.get("full_doc_id"))
            for chunk in chunks_by_id.values()
            if isinstance(chunk, dict) and chunk.get("full_doc_id")
        })
        doc_records = await _get_records_by_ids(full_docs_storage, full_doc_ids)
        doc_modes = {
            key: str(value.get("extraction_mode") or "default")
            for key, value in doc_records.items() if isinstance(value, dict)
        }
    cache_ids: list[str] = []
    for chunk_id in ordered_chunk_ids:
        chunk = chunks_by_id.get(chunk_id, {})
        for cache_id in chunk.get("llm_cache_list", []) or []:
            cache_id = str(cache_id)
            if cache_id and cache_id not in cache_ids:
                cache_ids.append(cache_id)
    cache_by_id = await _get_records_by_ids(rag.llm_response_cache, cache_ids)

    class_lookup, relation_lookup = _ontology_lookup(ontology_profile)
    entity_assertions: dict[str, list[dict]] = {}
    relation_assertions: list[dict] = []
    covered_relation_chunks: set[tuple[frozenset[str], str]] = set()
    from lightrag.edp.ontology_records import read_claims

    # Prefer the validated graph assertions. The cache remains a backward
    # compatibility path for graphs created before attribute persistence.
    stored_entity_chunks = set()
    for name, node in nodes_by_id.items():
        claims = [c for c in read_claims(node) if c.get("sourceAssertionId")]
        if claims:
            entity_assertions[name] = claims
            for claim in claims:
                stored_entity_chunks.update((name, c) for c in claim.get("sourceChunkIds", []))
    stored_relation_chunks = set()
    for source, target, attrs in normalized_edges:
        pair = frozenset((source, target))
        for claim in read_claims(attrs):
            if not claim.get("sourceRelationId"):
                continue
            relation_assertions.append(claim)
            for chunk in claim.get("sourceChunkIds", []):
                covered_relation_chunks.add((pair, chunk))
                stored_relation_chunks.add((pair, chunk))

    for chunk_id in ordered_chunk_ids:
        chunk = chunks_by_id.get(chunk_id, {})
        file_path = str(chunk.get("file_path") or "")
        for cache_id in chunk.get("llm_cache_list", []) or []:
            cache = cache_by_id.get(str(cache_id))
            if not cache or cache.get("cache_type") not in (None, "extract"):
                continue
            if cache.get("chunk_id") not in (None, chunk_id):
                continue
            parsed = _parse_cached_json(cache.get("return"))
            if not parsed:
                continue
            should_validate = (
                ontology_profile is not None
                and (full_docs_storage is None or doc_modes.get(
                    str(chunk.get("full_doc_id")), "default"
                ) == "ontology")
            )
            if should_validate:
                from lightrag.edp.ontology_validation import filter_ontology_extraction

                parsed = filter_ontology_extraction(
                    parsed, ontology_profile, str(chunk.get("content") or "")
                )
            for ordinal, item in enumerate(parsed.get("entities", []) or []):
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or item.get("entity_name") or "").strip()
                if (name, chunk_id) in stored_entity_chunks:
                    continue
                if name not in nodes_by_id or chunk_id not in node_chunks.get(name, []):
                    continue
                entity_type = str(item.get("type") or item.get("entity_type") or "")
                ontology_class = class_lookup.get(entity_type.casefold())
                assertion = {
                    "sourceAssertionId": _stable(
                        "entity-claim-", chunk_id, str(cache_id), ordinal, name
                    ),
                    "ontologyClass": entity_type,
                    "ontologyClassUri": (
                        ontology_class.get("uri") if ontology_class else None
                    ),
                    "description": str(item.get("description") or ""),
                    "properties": _json_safe(item.get("properties") or {}),
                    "evidenceQuote": str(item.get("evidence") or ""),
                    "confidence": item.get("confidence"),
                    "sourceChunkIds": [chunk_id],
                    "filePaths": [file_path] if file_path else [],
                    "schemaConforms": (
                        ontology_class is not None if ontology_profile else None
                    ),
                    "rawAttributes": {
                        "cacheId": str(cache_id),
                        "recordOrdinal": ordinal,
                        "extraction": _json_safe(item),
                    },
                }
                entity_assertions.setdefault(name, []).append(assertion)

            for ordinal, item in enumerate(parsed.get("relationships", []) or []):
                if not isinstance(item, dict):
                    continue
                source = str(
                    item.get("source") or item.get("source_entity") or ""
                ).strip()
                target = str(
                    item.get("target") or item.get("target_entity") or ""
                ).strip()
                pair = frozenset((source, target))
                if (pair, chunk_id) in stored_relation_chunks:
                    continue
                if (
                    not source
                    or not target
                    or chunk_id not in edge_chunks.get(pair, set())
                ):
                    continue
                predicate = _relation_predicate(item, relation_lookup)
                source_type = str(nodes_by_id.get(source, {}).get("entity_type") or "")
                target_type = str(nodes_by_id.get(target, {}).get("entity_type") or "")
                conforms, violations, schema_relation = (
                    _schema_alignment(
                        predicate, source_type, target_type, relation_lookup
                    )
                    if ontology_profile
                    else (False, [], None)
                )
                assertion = {
                    "sourceRelationId": _stable(
                        "relation-claim-",
                        chunk_id,
                        str(cache_id),
                        ordinal,
                        source,
                        target,
                        predicate,
                        item.get("description"),
                    ),
                    "sourceEntityId": source,
                    "targetEntityId": target,
                    "predicate": predicate,
                    "predicateUri": (
                        schema_relation.get("uri") if schema_relation else None
                    ),
                    "keywords": [
                        word.strip()
                        for word in str(item.get("keywords") or "")
                        .replace("，", ",")
                        .split(",")
                        if word.strip()
                    ],
                    "description": str(item.get("description") or ""),
                    "properties": _json_safe(item.get("properties") or {}),
                    "evidenceQuote": str(item.get("evidence") or ""),
                    "confidence": item.get("confidence"),
                    "sourceChunkIds": [chunk_id],
                    "filePaths": [file_path] if file_path else [],
                    "directionStatus": "SCHEMA_ALIGNED" if conforms else "UNVERIFIED",
                    "schemaConforms": conforms if ontology_profile else None,
                    "schemaViolations": violations,
                    "assertionKind": (
                        "ONTOLOGY_RELATION_CANDIDATE"
                        if predicate
                        else "EXTRACTED_RELATION_CANDIDATE"
                    ),
                    "rawAttributes": {
                        "cacheId": str(cache_id),
                        "recordOrdinal": ordinal,
                        "extraction": _json_safe(item),
                    },
                }
                relation_assertions.append(assertion)
                covered_relation_chunks.add((pair, chunk_id))

    entities = []
    for name in sorted(nodes_by_id):
        attrs = nodes_by_id[name]
        entity_type = str(attrs.get("entity_type") or "UNKNOWN")
        ontology_class = class_lookup.get(entity_type.casefold())
        claims = sorted(
            entity_assertions.get(name, []),
            key=lambda item: (item.get("confidence") or 0),
            reverse=True,
        )
        # The flattened values are convenient for downstream JSON consumers;
        # all per-chunk conflicting claims remain in assertions for review.
        selected_properties: dict[str, Any] = {}
        for claim in claims:
            for key, value in (claim.get("properties") or {}).items():
                selected_properties.setdefault(key, value)
        leading = next((a for a in claims if a.get("evidenceQuote")), {})
        entities.append(
            {
                "sourceEntityId": name,
                "name": name,
                "type": ontology_class["name"] if ontology_class else entity_type,
                "sourceType": entity_type,
                "properties": selected_properties,
                "evidence": leading.get("evidenceQuote") or "",
                "confidence": leading.get("confidence"),
                "ontologyClassUri": (
                    ontology_class.get("uri") if ontology_class else None
                ),
                "description": str(attrs.get("description") or ""),
                "sourceChunkIds": node_chunks.get(name, []),
                "filePaths": _parts(attrs.get("file_path")),
                "assertions": sorted(
                    claims, key=lambda item: item["sourceAssertionId"]
                ),
                "rawAttributes": attrs,
            }
        )

    relations = list(relation_assertions)
    workspace = str(getattr(rag, "workspace", None) or "default")
    for source, target, attrs in normalized_edges:
        pair = frozenset((source, target))
        uncovered = [
            chunk_id
            for chunk_id in _parts(attrs.get("source_id") or attrs.get("source_ids"))
            if (pair, chunk_id) not in covered_relation_chunks
        ]
        if not uncovered and any(
            item["sourceEntityId"] in pair and item["targetEntityId"] in pair
            for item in relation_assertions
        ):
            continue
        first, second = sorted((source, target))
        relations.append(
            {
                "sourceRelationId": _stable(
                    "edge-", workspace, first, second, attrs.get("keywords")
                ),
                "sourceEntityId": first,
                "targetEntityId": second,
                "predicate": "",
                "predicateUri": None,
                "keywords": [
                    word.strip()
                    for word in str(attrs.get("keywords") or "")
                    .replace("，", ",")
                    .split(",")
                    if word.strip()
                ],
                "description": str(attrs.get("description") or ""),
                "properties": {},
                "evidenceQuote": "",
                "confidence": None,
                "sourceChunkIds": uncovered,
                "filePaths": _parts(attrs.get("file_path")),
                "directionStatus": "UNVERIFIED",
                "schemaConforms": None,
                "schemaViolations": ["original directional extraction is unavailable"],
                "assertionKind": "AGGREGATED_UNDIRECTED_EDGE",
                "rawAttributes": attrs,
            }
        )
    relations.sort(key=lambda item: item["sourceRelationId"])

    evidence = []
    for chunk_id in ordered_chunk_ids:
        chunk = _json_safe(chunks_by_id.get(chunk_id, {}))
        evidence.append(
            {
                "chunkId": chunk_id,
                "content": str(chunk.get("content") or ""),
                "embeddingText": str(chunk.get("embedding_text") or ""),
                "filePath": str(chunk.get("file_path") or ""),
                "fullDocId": chunk.get("full_doc_id"),
                "chunkOrderIndex": chunk.get("chunk_order_index"),
                "rawAttributes": chunk,
            }
        )

    snapshot_material = json.dumps(
        {"entities": entities, "relations": relations, "evidence": evidence},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return {
        "schemaVersion": "2.0",
        "source": {
            "system": "lightrag-edp",
            "workspace": workspace,
            "snapshotId": hashlib.sha256(snapshot_material.encode("utf-8")).hexdigest(),
            "exportedAt": datetime.now(timezone.utc).isoformat(),
            "format": "LIGHTRAG_ONTOLOGY_CANDIDATES_JSON",
        },
        "ontology": _json_safe(ontology_profile) if ontology_profile else None,
        "entities": entities,
        "relations": relations,
        "evidence": evidence,
    }


def _extracted_graph_json(payload: dict, *, detailed: bool = False) -> dict:
    """Return ONLY actual extracted entities and relations.

    The active ontology is input configuration, not an extraction result.
    Never embed ontology classes, predicates, guidance or text chunks in a
    graph download.  Keep unverified relationships: they are visible in the
    runtime graph and filtering them by schemaConforms would silently drop
    legitimate default-mode extraction results.
    """

    entities = []
    for item in payload.get("entities", []) or []:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        entity = {
            "name": item["name"],
            "type": item.get("type") or item.get("sourceType") or "UNKNOWN",
            "description": item.get("description") or "",
            "properties": item.get("properties") or {},
            "evidence": item.get("evidence") or "",
            "confidence": item.get("confidence"),
        }
        if detailed:
            entity["sourceChunkIds"] = item.get("sourceChunkIds") or []
            entity["filePaths"] = item.get("filePaths") or []
            entity["assertions"] = [
                {
                    "type": claim.get("ontologyClass"),
                    "description": claim.get("description") or "",
                    "properties": claim.get("properties") or {},
                    "evidence": claim.get("evidenceQuote") or "",
                    "confidence": claim.get("confidence"),
                }
                for claim in item.get("assertions", []) or []
                if isinstance(claim, dict)
            ]
        entities.append(entity)

    names = {entity["name"] for entity in entities}
    relations = []
    for item in payload.get("relations", []) or []:
        if not isinstance(item, dict):
            continue
        source = item.get("sourceEntityId") or item.get("source")
        target = item.get("targetEntityId") or item.get("target")
        if source not in names or target not in names:
            continue
        relation = {
            "source": source,
            "target": target,
            "predicate": item.get("predicate") or "",
            "description": item.get("description") or "",
            "properties": item.get("properties") or {},
            "keywords": item.get("keywords") or [],
            "evidence": item.get("evidenceQuote") or item.get("evidence") or "",
            "confidence": item.get("confidence"),
            "directionStatus": item.get("directionStatus") or "UNVERIFIED",
        }
        if detailed:
            relation["sourceChunkIds"] = item.get("sourceChunkIds") or []
            relation["filePaths"] = item.get("filePaths") or []
            relation["schemaConforms"] = item.get("schemaConforms")
            relation["schemaViolations"] = item.get("schemaViolations") or []
        relations.append(relation)

    return {"entities": entities, "relations": relations}


def to_simple_graph_json(payload: dict) -> dict:
    """Compact download: current workspace entities, properties, and all edges."""

    return _extracted_graph_json(payload)


def to_detailed_graph_json(payload: dict) -> dict:
    """Detailed download: same entities and edges with per-claim provenance."""

    return _extracted_graph_json(payload, detailed=True)


def main():
    parser = argparse.ArgumentParser(
        description="Export committed LightRAG GraphML for onto"
    )
    parser.add_argument("graphml", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workspace", default="default")
    parser.add_argument("--chunks", type=Path, help="active kv_store_text_chunks.json")
    parser.add_argument("--cache", type=Path, help="kv_store_llm_response_cache.json")
    args = parser.parse_args()
    payload = export_graphml(args.graphml, args.workspace, args.chunks, args.cache)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"Exported {len(payload['entities'])} entities and {len(payload['relations'])} unverified relation candidates"
    )


if __name__ == "__main__":
    main()
