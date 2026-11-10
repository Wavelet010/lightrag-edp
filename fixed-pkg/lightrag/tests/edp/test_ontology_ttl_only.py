"""TTL-only ontology mode regression tests (no model or network required)."""
import asyncio
import json

import pytest

pytestmark = pytest.mark.offline

from lightrag.edp.ontology_export import (
    to_detailed_graph_json,
    to_simple_graph_json,
)
from lightrag.edp.ontology_prompt import (
    load_ontology_prompt_templates,
    load_ontology_turtle,
    render_ontology_prompt,
)
from lightrag.edp.ontology_validation import filter_ontology_extraction
from lightrag.ontology_schema import (
    compile_ontology_profile,
    load_ontology_profile,
    save_ontology_profile,
)
from lightrag.operate import _process_json_extraction_result


TTL = """
@prefix : <http://example.test/demo#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix onto: <http://example.test/runtime#> .

:Device a owl:Class ; rdfs:label "设备" .
:Zone a owl:Class ; rdfs:label "区域" .
:Device_deviceId a owl:DatatypeProperty ;
  rdfs:domain :Device ; onto:propertyKey "deviceId" ; rdfs:range xsd:string .
:Device_batteryPercent a owl:DatatypeProperty ;
  rdfs:domain :Device ; onto:propertyKey "batteryPercent" ; rdfs:range xsd:integer .
:LOCATED_IN a owl:ObjectProperty ;
  rdfs:domain :Device ; rdfs:range :Zone .
"""


def test_ttl_only_compiles_property_keys_and_workspace_storage(tmp_path):
    profile = compile_ontology_profile(TTL)
    assert profile["stats"]["classCount"] == 2
    assert profile["stats"]["relationCount"] == 1
    device = next(c for c in profile["classes"] if c["name"] == "Device")
    assert {p["name"] for p in device["properties"]} == {
        "deviceId", "batteryPercent"
    }
    saved = save_ontology_profile(tmp_path, "demo", TTL)
    assert saved["files"] == {"ontology": "ontology.ttl"}
    assert load_ontology_profile(tmp_path, "demo") == saved
    assert (tmp_path / "ontology_profiles/demo/ontology.ttl").is_file()
    assert not (tmp_path / "ontology_profiles/demo/shapes.ttl").exists()
    assert "deviceId" in load_ontology_turtle(str(tmp_path), "demo")


def test_rejects_non_schema_properties_predicates_and_wrong_directions():
    profile = compile_ontology_profile(TTL)
    text = "摄像机D-1的电量88%，编号D-1，位于东门监控区。"
    payload = {
        "entities": [
            {
                "name": "摄像机D-1", "type": "Device", "description": text,
                "properties": {
                    "deviceId": "D-1", "batteryPercent": 88,
                    "unknown": "should be removed"
                },
                "evidence": text, "confidence": 0.96,
            },
            {"name": "东门监控区", "type": "Zone", "description": "区域",
             "properties": {}, "evidence": text, "confidence": 0.88},
            {"name": "虚构实体", "type": "ImaginaryClass", "description": "unknown"}
        ],
        "relationships": [
            {"source": "摄像机D-1", "target": "东门监控区",
             "predicate": "LOCATED_IN", "evidence": text,
             "description": "摄像机D-1位于东门监控区", "confidence": 0.93},
            {"source": "东门监控区", "target": "摄像机D-1",
             "predicate": "LOCATED_IN", "description": "wrong direction",
             "evidence": text},
            {"source": "摄像机D-1", "target": "东门监控区",
             "predicate": "UNDEFINED", "evidence": text},
        ]
    }
    filtered = filter_ontology_extraction(payload, profile, text)
    assert len(filtered["entities"]) == 2
    assert filtered["entities"][0]["properties"] == {
        "deviceId": "D-1", "batteryPercent": 88
    }
    assert len(filtered["relationships"]) == 1
    assert filtered["relationships"][0]["predicate"] == "LOCATED_IN"
    nodes, edges = asyncio.run(
        _process_json_extraction_result(
            json.dumps(payload, ensure_ascii=False), "c1", 123,
            ontology_profile=profile, source_text=text
        )
    )
    assert len(nodes) == 2
    assert len(edges) == 1


def test_default_prompt_is_isolated_from_ontology_yaml(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMPT_DIR", str(tmp_path))
    monkeypatch.delenv("ONTOLOGY_EXTRACTION_PROMPT_FILE", raising=False)
    fallback = load_ontology_prompt_templates()
    assert "{{ontology_guidance}}" in fallback["system_prompt"]
    path = tmp_path / "ontology_extraction.yml"
    path.write_text(
        'system_prompt: "schema={{ontology_guidance}}; ttl={{ontology_turtle}}"\n'
        'user_prompt: "text={{input_text}}"\n'
        'continue_prompt: "again"\n', encoding="utf-8"
    )
    custom = load_ontology_prompt_templates()
    assert custom["system_prompt"] != fallback["system_prompt"]
    assert render_ontology_prompt(custom["user_prompt"], {
        "input_text": "编号为D-1"
    }) == "text=编号为D-1"
    monkeypatch.setenv("ONTOLOGY_EXTRACTION_PROMPT_FILE", "missing.yml")
    with pytest.raises(FileNotFoundError):
        load_ontology_prompt_templates()


def test_graph_download_contains_only_extracted_entities_and_relations():
    """Export cannot leak schema definitions or drop valid graph edges."""

    data = {
        "schemaVersion": "2.0",
        "source": {"workspace": "demo"},
        # A deliberately different profile must not filter runtime graph nodes.
        "ontology": {"classes": [{"name": "AirTarget"}]},
        "evidence": [{"content": "ontology input and source chunks"}],
        "entities": [
            {
                "name": "摄像机D-1", "type": "Device", "description": "园区设备",
                "properties": {"deviceId": "D-1", "batteryPercent": 88},
                "evidence": "摄像机D-1的电量88%", "confidence": 0.96,
                "sourceChunkIds": ["chunk-1"], "filePaths": ["report.txt"],
                "assertions": [{
                    "ontologyClass": "Device", "properties": {"batteryPercent": 88},
                    "evidenceQuote": "摄像机D-1的电量88%", "confidence": 0.96,
                }],
            },
            {"name": "东门监控区", "type": "Zone", "properties": {}},
            {"name": "北门网关", "type": "Gateway", "properties": {}},
        ],
        "relations": [
            {
                "sourceEntityId": "摄像机D-1", "targetEntityId": "东门监控区",
                "predicate": "LOCATED_IN", "description": "位于",
                "schemaConforms": True, "directionStatus": "SCHEMA_ALIGNED",
            },
            {
                "sourceEntityId": "北门网关", "targetEntityId": "摄像机D-1",
                "predicate": "", "description": "负责管理",
                "keywords": ["manages"], "schemaConforms": None,
                "directionStatus": "UNVERIFIED",
            },
            {
                "sourceEntityId": "摄像机D-1", "targetEntityId": "北门网关",
                "predicate": "GATEWAY_SERVES", "schemaConforms": False,
            },
            {
                "sourceEntityId": "not-in-graph", "targetEntityId": "东门监控区",
                "predicate": "", "schemaConforms": None,
            },
        ],
    }

    simple = to_simple_graph_json(data)
    assert set(simple) == {"entities", "relations"}
    assert len(simple["entities"]) == 3
    assert simple["entities"][0]["properties"] == {
        "deviceId": "D-1", "batteryPercent": 88,
    }
    assert simple["entities"][0]["confidence"] == 0.96
    assert len(simple["relations"]) == 3
    assert {r["schemaConforms"] for r in data["relations"]} == {True, False, None}
    assert simple["relations"][1]["predicate"] == ""
    assert simple["relations"][1]["directionStatus"] == "UNVERIFIED"
    assert "ontology" not in simple and "evidence" not in simple

    detailed = to_detailed_graph_json(data)
    assert set(detailed) == {"entities", "relations"}
    assert len(detailed["relations"]) == 3
    assert detailed["entities"][0]["filePaths"] == ["report.txt"]
    assert detailed["entities"][0]["assertions"][0]["properties"] == {
        "batteryPercent": 88,
    }
    assert "ontology" not in detailed and "evidence" not in detailed


def test_empty_extraction_still_has_only_two_keys():
    assert to_simple_graph_json({
        "ontology": {"classes": [{"name": "Device"}]},
        "entities": [],
        "relations": [],
        "evidence": [],
    }) == {"entities": [], "relations": []}
