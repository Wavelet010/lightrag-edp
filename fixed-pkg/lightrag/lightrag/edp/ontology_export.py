"""Export a committed NetworkX GraphML snapshot for ontology review.

GraphML edges are aggregated and undirected.  They are deliberately never
presented as verified, directed ontology assertions.
"""

import argparse
import hashlib
import json
from pathlib import Path

import networkx as nx

from lightrag.constants import GRAPH_FIELD_SEP


def _parts(value):
    return sorted({part.strip() for part in str(value or "").split(GRAPH_FIELD_SEP)
                   if part.strip()})


def _stable(prefix, *parts):
    payload = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return prefix + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def export_graphml(graph_path: Path, workspace: str = "default") -> dict:
    """Read one atomically committed GraphML file and return exchange v1.

    The source ID of a legacy edge is stable across repeated exports, but it
    identifies the *aggregate edge*, not each original extraction event.
    """
    graph_path = Path(graph_path)
    raw = graph_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    # Parse the same bytes used for snapshotId, even if a writer atomically
    # replaces the file after this read.
    graph = nx.parse_graphml(raw.decode("utf-8"))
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
    args = parser.parse_args()
    payload = export_graphml(args.graphml, args.workspace)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Exported {len(payload['entities'])} entities and {len(payload['relations'])} unverified edges")


if __name__ == "__main__":
    main()
