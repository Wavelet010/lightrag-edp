"""Durable, document-scoped ontology extraction snapshots.

SQLite is the authority for both the graph and v2 exports, independently of
the retrieval graph, embeddings and LLM cache.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone

from lightrag.ontology_schema import get_ontology_profile_dir


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def stable(prefix, *values):
    return prefix + hashlib.sha256(canonical(values).encode("utf-8")).hexdigest()[:40]


class OntologyStore:
    def __init__(self, working_dir, workspace):
        profile_dir = get_ontology_profile_dir(working_dir, workspace)
        self.workspace = profile_dir.name
        directory = profile_dir.parent / "ontology_instances" / self.workspace
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "instances.sqlite3"

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=30)
        try:
            db.execute("PRAGMA busy_timeout=30000")
            db.execute("CREATE TABLE IF NOT EXISTS documents (doc_id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, payload TEXT NOT NULL)")
            db.commit()
            with db:
                yield db
        finally:
            db.close()

    def count(self):
        with self.connection() as db:
            return db.execute("SELECT COUNT(*) FROM documents").fetchone()[0]

    def replace(self, doc_id, profile_id, payload):
        payload = {**payload, "publishedAt": datetime.now(timezone.utc).isoformat()}
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            profiles = db.execute("SELECT DISTINCT profile_id FROM documents WHERE doc_id != ?", (doc_id,)).fetchall()
            if any(p[0] != profile_id for p in profiles):
                raise ValueError("Clear all old documents before changing ontology/prompt")
            db.execute("INSERT INTO documents VALUES (?, ?, ?) ON CONFLICT(doc_id) DO UPDATE SET profile_id=excluded.profile_id,payload=excluded.payload",
                       (doc_id, profile_id, canonical(payload)))

    def delete(self, doc_id):
        with self.connection() as db:
            db.execute("DELETE FROM documents WHERE doc_id=?", (doc_id,))

    def clear(self):
        with self.connection() as db:
            db.execute("DELETE FROM documents")

    def snapshot(self):
        with self.connection() as db:
            db.execute("BEGIN")
            rows = db.execute("SELECT payload FROM documents ORDER BY doc_id").fetchall()
        entities, relations, evidence = {}, {}, {}
        timestamps = []
        for (raw,) in rows:
            payload = json.loads(raw)
            if payload.get("publishedAt"):
                timestamps.append(payload["publishedAt"])
            for item in payload["entities"]:
                key = item["sourceEntityId"]
                if key not in entities:
                    entities[key] = {**item, "assertions": [], "aliases": []}
                entity = entities[key]
                entity["assertions"].extend(item["assertions"])
                entity["aliases"] = sorted(set(entity["aliases"] + [item["name"]]))
            for item in payload["relations"]:
                key = item["sourceRelationId"]
                if key not in relations:
                    relations[key] = {**item, "assertions": []}
                relations[key]["assertions"].extend(item["assertions"])
            for item in payload["evidence"]:
                evidence[item["chunkId"]] = item

        def aggregate(item):
            unique = {a["sourceAssertionId"]: a for a in item["assertions"]}
            assertions = sorted(unique.values(), key=lambda a: (-(a.get("confidence") or 0), a["sourceAssertionId"]))
            values, conflicts = {}, defaultdict(list)
            priorities = {}
            for a in assertions:
                for key, value in a.get("properties", {}).items():
                    score = (a.get("propertyClaims", {}).get(key, {}).get("confidence") or 0, a["sourceAssertionId"])
                    if key not in values or score > priorities[key]:
                        values[key], priorities[key] = value, score
                    if value not in conflicts[key]:
                        conflicts[key].append(value)
            item.update(assertions=assertions, properties=values,
                        propertyConflicts={k: v for k, v in conflicts.items() if len(v) > 1},
                        sourceChunkIds=sorted({c for a in assertions for c in a["sourceChunkIds"]}),
                        filePaths=sorted({p for a in assertions for p in a["filePaths"]}))
            if assertions:
                item["confidence"] = assertions[0].get("confidence")
                item["evidenceQuote"] = assertions[0].get("evidenceQuote", "")
                item["description"] = assertions[0].get("description", item.get("description", ""))
            return item

        entities = [aggregate(entities[k]) for k in sorted(entities)]
        for item in entities:
            item["missingRequired"] = sorted(set(item.get("requiredProperties", [])) - set(item["properties"]))
            item["complete"] = not item["missingRequired"]
        names = {e["sourceEntityId"] for e in entities}
        relations = [aggregate(relations[k]) for k in sorted(relations)
                     if relations[k]["sourceEntityId"] in names and relations[k]["targetEntityId"] in names]
        used = {c for item in entities + relations for c in item["sourceChunkIds"]}
        data = {"entities": entities, "relations": relations, "evidence": [evidence[k] for k in sorted(used)]}
        # Same snapshot downloads must be byte-stable for downstream import
        # idempotency. Timestamp identifies the persisted revision, not download time.
        revision_time = max(timestamps, default="1970-01-01T00:00:00+00:00")
        return {"schemaVersion": "2.0", "source": {
            "system": "lightrag-edp", "workspace": self.workspace,
            "format": "LIGHTRAG_ONTOLOGY_CANDIDATES_JSON",
            "snapshotId": stable("snapshot-", data, revision_time), "exportedAt": revision_time,
        }, "ontology": None, **data}

    def graph(self, label="*", depth=3, limit=100):
        data = self.snapshot()
        nodes = {n["sourceEntityId"]: n for n in data["entities"]}
        adjacency = defaultdict(set)
        for r in data["relations"]:
            a, b = r["sourceEntityId"], r["targetEntityId"]
            adjacency[a].add(b)
            adjacency[b].add(a)
        if label == "*":
            ordered = sorted(nodes, key=lambda k: (-len(adjacency[k]), k))
        else:
            roots = [label] if label in nodes else [k for k,n in nodes.items() if label.casefold() in (n["name"] + " " + canonical(n.get("aliases", [])) + " " + canonical(n["properties"])).casefold()]
            ordered, seen, frontier = [], set(), roots
            for _ in range(depth + 1):
                next_frontier = []
                for key in frontier:
                    if key in seen:
                        continue
                    seen.add(key)
                    ordered.append(key)
                    next_frontier.extend(sorted(adjacency[key] - seen))
                frontier = next_frontier
                if not frontier or len(ordered) >= limit:
                    break
        selected = set(ordered[:limit])
        return {"nodes": [{
            "id": key, "labels": [nodes[key]["name"]], "properties": nodes[key],
        } for key in ordered[:limit]], "edges": [{
            "id": r["sourceRelationId"], "source": r["sourceEntityId"], "target": r["targetEntityId"],
            "type": r["predicate"], "properties": r,
        } for r in data["relations"] if r["sourceEntityId"] in selected and r["targetEntityId"] in selected],
            "is_truncated": len(ordered) > limit}
