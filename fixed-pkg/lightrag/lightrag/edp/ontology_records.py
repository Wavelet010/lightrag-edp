"""Validated ontology assertions persisted as scalar JSON graph attributes.

The graph still uses LightRAG's existing aggregated nodes and undirected edges
for retrieval. The assertion records retain exact ontology types, multi-value
claims, directed predicates and provenance independently of the LLM cache.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime, timezone
from typing import Any

CLAIMS = "ontology_claims"
PROPERTIES = "ontology_properties"


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _id(prefix: str, value: Any) -> str:
    return prefix + hashlib.sha256(_json(value).encode("utf-8")).hexdigest()[:32]


def _common(record, profile, chunk_id, file_path):
    return {
        "profileId": profile.get("profileId"),
        "ontologyProfileId": profile.get("profileId"),
        "extractionMode": "ontology",
        "description": str(record.get("description") or ""),
        "properties": record.get("properties") or {},
        "evidenceQuote": str(record.get("evidence") or ""),
        "confidence": record.get("confidence"),
        "sourceChunkIds": [chunk_id],
        "filePaths": [file_path] if file_path else [],
        "schemaConforms": True,
    }


def make_entity_claim(record, profile, name, chunk_id, file_path):
    schema = next((item for item in profile.get("classes", [])
                   if item["name"] == record["type"]), {})
    claim = {
        **_common(record, profile, chunk_id, file_path),
        "sourceEntityId": name,
        "ontologyClass": record["type"],
        "ontologyClassUri": schema.get("uri"),
    }
    claim["sourceAssertionId"] = _id("entity-claim-", claim)
    return claim


def make_relation_claim(record, profile, source, target, chunk_id, file_path):
    schema = next((item for item in profile.get("relations", [])
                   if item["name"] == record["predicate"]), {})
    claim = {
        **_common(record, profile, chunk_id, file_path),
        "sourceEntityId": source,
        "targetEntityId": target,
        "sourceType": record.get("sourceType"),
        "targetType": record.get("targetType"),
        "predicate": record["predicate"],
        "predicateUri": schema.get("uri"),
        "keywords": [record["predicate"]],
        "directionStatus": "SCHEMA_ALIGNED",
        "schemaViolations": [],
        "assertionKind": "ONTOLOGY_RELATION_CANDIDATE",
    }
    claim["sourceRelationId"] = _id("relation-claim-", claim)
    return claim


def read_claims(attrs):
    raw = (attrs or {}).get(CLAIMS, "[]")
    try:
        values = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    return [item for item in values if isinstance(item, dict)] if isinstance(values, list) else []


def selected_properties(claims):
    """Highest-confidence claim wins per key; assertions retain alternatives."""
    result = {}
    for claim in sorted(claims, key=lambda item: (item.get("confidence") or 0,
                                                 item.get("sourceAssertionId") or item.get("sourceRelationId") or ""),
                        reverse=True):
        for key, value in (claim.get("properties") or {}).items():
            result.setdefault(key, value)
    return result


def graph_claim_fields(existing, records, live_chunk_ids):
    """Merge and deduplicate claims, pruning deleted document sources."""
    claims = read_claims(existing)
    incoming = [r["ontology_claim"] for r in records if isinstance(r.get("ontology_claim"), dict)]
    if not claims and not incoming and CLAIMS not in (existing or {}):
        return {}
    live = set(live_chunk_ids)
    dedup = {}
    for claim in claims + incoming:
        if not live.intersection(claim.get("sourceChunkIds") or []):
            continue
        key = claim.get("sourceAssertionId") or claim.get("sourceRelationId")
        if key:
            dedup[key] = claim
    merged = [dedup[key] for key in sorted(dedup)]
    return {CLAIMS: _json(merged), PROPERTIES: _json(selected_properties(merged))}


async def export_ontology_instances(rag):
    """Export persisted, validated ontology instances, not the input schema.

    Match the candidate identifiers, assertions and directed edge structure
    of the new branch while including flattened properties and no schema body.
    Group same-named instances by ontology class so distinct types are not
    incorrectly combined in the exported candidate bundle.
    """
    nodes, edges = await asyncio.gather(
        rag.chunk_entity_relation_graph.get_all_nodes(),
        rag.chunk_entity_relation_graph.get_all_edges(),
    )
    entities, relations = [], []
    ids_by_name = {}
    for node in nodes:
        if not isinstance(node, dict):
            continue
        name = str(node.get("id") or node.get("entity_id") or node.get("_id") or "")
        groups = {}
        for claim in read_claims(node):
            if claim.get("ontologyClass"):
                groups.setdefault(claim["ontologyClass"], []).append(claim)
        for entity_type, claims in sorted(groups.items()):
            entity_id = name if len(groups) == 1 else _id("entity-", [name, entity_type])
            ids_by_name.setdefault(name, {})[entity_type] = entity_id
            ranked = sorted(claims, key=lambda i: i.get("confidence") or 0, reverse=True)
            lead = ranked[0]
            entities.append({
                "sourceEntityId": entity_id, "name": name, "type": entity_type,
                "sourceType": entity_type, "ontologyClassUri": lead.get("ontologyClassUri"),
                "description": lead.get("description") or node.get("description") or "",
                "properties": selected_properties(claims),
                "evidence": lead.get("evidenceQuote") or "", "confidence": lead.get("confidence"),
                "sourceChunkIds": sorted({c for a in claims for c in a.get("sourceChunkIds", [])}),
                "filePaths": sorted({p for a in claims for p in a.get("filePaths", [])}),
                "assertions": ranked,
                "extractionModes": ["ontology"],
                "ontologyProfileIds": sorted({a["profileId"] for a in ranked if a.get("profileId")}),
                "rawAttributes": {},
            })
    seen = set()
    for edge in edges:
        if not isinstance(edge, dict):
            continue
        for claim in read_claims(edge):
            key = claim.get("sourceRelationId")
            source = ids_by_name.get(claim.get("sourceEntityId"), {})
            target = ids_by_name.get(claim.get("targetEntityId"), {})
            source_id = source.get(claim.get("sourceType"))
            target_id = target.get(claim.get("targetType"))
            # Legacy persisted claims may lack types. Never guess if ambiguous.
            if source_id is None and len(source) == 1 and not claim.get("sourceType"):
                source_id = next(iter(source.values()))
            if target_id is None and len(target) == 1 and not claim.get("targetType"):
                target_id = next(iter(target.values()))
            if not key or key in seen or not source_id or not target_id:
                continue
            seen.add(key)
            relations.append({**claim,
                              "sourceEntityId": source_id,
                              "targetEntityId": target_id,
                              "source": source_id,
                              "target": target_id,
                              "rawAttributes": {}})
    entities.sort(key=lambda item: item["sourceEntityId"])
    relations.sort(key=lambda item: item["sourceRelationId"])
    # The ontology-platform importer validates all referenced chunk IDs.
    # Export only the evidence actually referenced by validated claims, not
    # the entire document store or the input ontology/prompt.
    chunk_ids = sorted({c for record in [*entities, *relations]
                        for c in record.get("sourceChunkIds", [])})
    evidence = []
    if chunk_ids:
        # Batch calls avoid large read requests against storage backends.
        for offset in range(0, len(chunk_ids), 200):
            ids = chunk_ids[offset:offset + 200]
            chunks = await rag.text_chunks.get_by_ids(ids)
            for chunk_id, chunk in zip(ids, chunks):
                if not isinstance(chunk, dict):
                    raise ValueError(f"Missing referenced source chunk: {chunk_id}; repair or reprocess affected document")
                evidence.append({
                    "chunkId": chunk_id,
                    "content": str(chunk.get("content") or ""),
                    "embeddingText": "",
                    "filePath": str(chunk.get("file_path") or ""),
                    "fullDocId": chunk.get("full_doc_id"),
                    "chunkOrderIndex": chunk.get("chunk_order_index"),
                    "rawAttributes": {},
                })
        if len(evidence) != len(chunk_ids):
            raise ValueError("Text chunk storage returned an incomplete evidence batch")
    return {
        "schemaVersion": "2.0",
        "source": {"system": "lightrag-edp", "workspace": str(rag.workspace or "default"),
                   "format": "LIGHTRAG_ONTOLOGY_CANDIDATES_JSON",
                   "snapshotId": hashlib.sha256(_json([entities, relations, evidence]).encode("utf-8")).hexdigest(),
                   "exportedAt": datetime.now(timezone.utc).isoformat()},
        # Required nullable field in the v2 candidate import contract.
        "ontology": None,
        "entities": entities, "relations": relations, "evidence": evidence,
    }
