"""Offline regression coverage for uploaded prompts and stored assertions."""
import asyncio
import io
import json
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from lightrag.edp.ontology_upload import decode_prompt_upload
from lightrag.edp.ontology_records import (
    export_ontology_instances, graph_claim_fields, read_claims,
)
from lightrag.ontology_schema import save_ontology_profile, load_ontology_profile
from lightrag.operate import _process_json_extraction_result

pytestmark = pytest.mark.offline

TTL = """
@prefix : <http://example.test/demo#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
:Device a owl:Class .
:Zone a owl:Class .
:battery a owl:DatatypeProperty ; rdfs:domain :Device ; rdfs:range xsd:integer .
:locatedIn a owl:ObjectProperty ; rdfs:domain :Device ; rdfs:range :Zone .
"""


def test_prompt_formats_and_revision(tmp_path):
    prompt = "提取全部文档中明确出现的设备属性"
    assert decode_prompt_upload("rules.txt", prompt.encode("utf-8")) == prompt
    assert decode_prompt_upload("rules.txt", prompt.encode("gb18030")) == prompt
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:body><w:p><w:r><w:t>' + prompt + '</w:t></w:r></w:p></w:body></w:document>')
    assert decode_prompt_upload("rules.docx", stream.getvalue()) == prompt
    before = save_ontology_profile(tmp_path, "demo", TTL, prompt_text=prompt, prompt_filename="rules.docx")
    after = save_ontology_profile(tmp_path, "demo", TTL, prompt_text="new prompt", prompt_filename="rules.txt")
    assert before["profileId"] != after["profileId"]
    assert load_ontology_profile(tmp_path, "demo")["promptText"] == "new prompt"
    with pytest.raises(ValueError):
        decode_prompt_upload("rules.doc", b"legacy")


def test_validated_claims_persist_and_export_without_llm_cache(tmp_path):
    profile = save_ontology_profile(tmp_path, "demo", TTL, prompt_text="extract properties")
    text = "D-1 battery 88 at ZoneA"
    payload = {
        "entities": [
            {"name": "D-1", "type": "Device", "description": text, "properties": {"battery": 88, "unknown": 1}, "evidence": text, "confidence": 0.9},
            {"name": "ZoneA", "type": "Zone", "description": text, "properties": {}, "evidence": text},
            {"name": "hallucinated", "type": "Device", "description": "bad", "evidence": "not present"},
        ],
        "relationships": [
            {"source": "D-1", "target": "ZoneA", "predicate": "locatedIn", "description": text, "evidence": text},
            {"source": "ZoneA", "target": "D-1", "predicate": "locatedIn", "description": text, "evidence": text},
        ],
    }
    nodes, edges = asyncio.run(_process_json_extraction_result(
        json.dumps(payload), "chunk-1", 123, "report.txt", ontology_profile=profile, source_text=text))
    assert len(nodes) == 2 and len(edges) == 1
    stored_nodes = [{"id": name, **graph_claim_fields(None, records, ["chunk-1"])}
                    for name, records in nodes.items()]
    stored_edges = [{"source": src, "target": dst, **graph_claim_fields(None, records, ["chunk-1"])}
                    for (src, dst), records in edges.items()]
    device = next(n for n in stored_nodes if read_claims(n)[0]["ontologyClass"] == "Device")
    assert json.loads(device["ontology_properties"]) == {"battery": 88}
    assert read_claims(graph_claim_fields(device, [], [])) == []

    async def all_nodes():
        return stored_nodes

    async def all_edges():
        return stored_edges

    async def get_by_ids(ids):
        return [{"content": text, "file_path": "report.txt"} for _ in ids]

    rag = SimpleNamespace(workspace="demo", chunk_entity_relation_graph=SimpleNamespace(
        get_all_nodes=all_nodes, get_all_edges=all_edges),
        text_chunks=SimpleNamespace(get_by_ids=get_by_ids))
    result = asyncio.run(export_ontology_instances(rag))
    assert result["ontology"] is None
    assert result["evidence"] == [{"chunkId": "chunk-1", "content": text,
        "embeddingText": "", "filePath": "report.txt", "fullDocId": None,
        "chunkOrderIndex": None, "rawAttributes": {}}]
    assert len(result["entities"]) == 2 and len(result["relations"]) == 1
    assert result["relations"][0]["predicate"] == "locatedIn"
    assert result["relations"][0]["directionStatus"] == "SCHEMA_ALIGNED"
    assert next(a for a in result["entities"] if a["type"] == "Device")["properties"] == {"battery": 88}

    # NetworkX GraphML stores only scalar attributes. Verify the same JSON
    # assertions survive its actual on-disk serialization format.
    import networkx as nx
    graph = nx.Graph()
    graph.add_node("device", ontology_claims=device["ontology_claims"],
                   ontology_properties=device["ontology_properties"])
    target = tmp_path / "graph.graphml"
    nx.write_graphml(graph, target)
    reloaded = nx.read_graphml(target)
    assert read_claims(reloaded.nodes["device"]) == read_claims(device)
    assert json.loads(reloaded.nodes["device"]["ontology_properties"]) == {"battery": 88}
