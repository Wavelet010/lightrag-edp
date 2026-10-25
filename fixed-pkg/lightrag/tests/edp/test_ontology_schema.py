import asyncio
import json
from types import SimpleNamespace

from lightrag.edp.ontology_export import export_runtime_graph
from lightrag.lightrag import LightRAG
from lightrag.operate import _process_json_extraction_result
from lightrag.ontology_schema import (
    compile_ontology_profile,
    load_ontology_profile,
    ontology_profile_status,
    save_ontology_profile,
)


ONTOLOGY = """
@prefix : <http://example.test/air#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

:AirTarget a owl:Class ; rdfs:label "空中目标" ; rdfs:comment "被观测目标" .
:IntelReport a owl:Class ; rdfs:label "情报报文" .
:targetId a owl:DatatypeProperty ; rdfs:domain :AirTarget ; rdfs:range xsd:string .
:confidence a owl:DatatypeProperty ; rdfs:domain :IntelReport ; rdfs:range xsd:float .
:SUPPORTED_BY_REPORT a owl:ObjectProperty ;
    rdfs:domain :AirTarget ; rdfs:range :IntelReport ; rdfs:label "被报文支撑" .
"""

SHAPES = """
@prefix : <http://example.test/air#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

:AirTargetShape a sh:NodeShape ; sh:targetClass :AirTarget ;
    sh:property [ sh:path :targetId ; sh:datatype xsd:string ; sh:minCount 1 ; sh:maxCount 1 ] .
:IntelReportShape a sh:NodeShape ; sh:targetClass :IntelReport ;
    sh:property [ sh:path :confidence ; sh:datatype xsd:float ;
        sh:minInclusive 0.0 ; sh:maxInclusive 1.0 ] .
"""


def test_compile_ontology_profile_builds_prompt_guidance():
    profile = compile_ontology_profile(ONTOLOGY, SHAPES)

    assert profile["stats"] == {
        "classCount": 2,
        "relationCount": 1,
        "dataPropertyCount": 2,
        "constraintCount": 2,
    }
    assert profile["relations"][0]["name"] == "SUPPORTED_BY_REPORT"
    assert profile["relations"][0]["domains"] == ["AirTarget"]
    target = next(item for item in profile["classes"] if item["name"] == "AirTarget")
    target_id = next(
        item for item in target["properties"] if item["name"] == "targetId"
    )
    assert target_id["minCount"] == 1
    assert target_id["maxCount"] == 1
    assert "source class -> target class" in profile["extractionGuidance"]
    assert (
        "SUPPORTED_BY_REPORT: AirTarget -> IntelReport" in profile["extractionGuidance"]
    )


def test_saved_profile_is_workspace_scoped_and_reloadable(tmp_path):
    saved = save_ontology_profile(
        tmp_path, "air_ops", ONTOLOGY, SHAPES, ontology_filename="air.ttl"
    )

    loaded = load_ontology_profile(tmp_path, "air_ops")

    assert loaded == saved
    assert load_ontology_profile(tmp_path, "another_workspace") is None
    status = ontology_profile_status(loaded)
    assert status["active"] is True
    assert status["stats"]["classCount"] == 2
    assert (
        json.loads(
            (tmp_path / "ontology_profiles" / "air_ops" / "profile.json").read_text(
                encoding="utf-8"
            )
        )["profileId"]
        == saved["profileId"]
    )


def test_ontology_extraction_is_opt_in_per_document(tmp_path):
    save_ontology_profile(tmp_path, "air_ops", ONTOLOGY, SHAPES)
    base_config = {
        "addon_params": {"language": "English"},
        "entity_extraction_use_json": False,
        "_entity_extraction_prompt_profile": {"mode": "default"},
    }
    rag = SimpleNamespace(
        working_dir=str(tmp_path),
        workspace="air_ops",
        _build_global_config=lambda: {
            **base_config,
            "addon_params": dict(base_config["addon_params"]),
        },
    )

    default_config = LightRAG._build_entity_extraction_global_config(rag, "default")
    ontology_config = LightRAG._build_entity_extraction_global_config(
        rag, "ontology"
    )

    assert default_config["entity_extraction_use_json"] is False
    assert default_config["_entity_extraction_prompt_profile"] == {
        "mode": "default"
    }
    assert ontology_config["entity_extraction_use_json"] is True
    assert "AirTarget" in ontology_config["_entity_extraction_prompt_profile"][
        "entity_types_guidance"
    ]
    assert "entity_types_guidance" not in base_config["addon_params"]


class _GraphStorage:
    async def get_all_nodes(self):
        return [
            {
                "id": "目标A",
                "entity_id": "目标A",
                "entity_type": "airtarget",
                "description": "目标A",
                "source_id": "chunk-1",
                "file_path": "report.txt",
            },
            {
                "id": "报文R1",
                "entity_id": "报文R1",
                "entity_type": "intelreport",
                "description": "报文R1",
                "source_id": "chunk-1",
                "file_path": "report.txt",
            },
        ]

    async def get_all_edges(self):
        return [
            {
                "source": "目标A",
                "target": "报文R1",
                "source_id": "chunk-1",
                "file_path": "report.txt",
                "keywords": "SUPPORTED_BY_REPORT,支撑",
                "description": "目标由报文支撑",
            }
        ]


class _KVStorage:
    def __init__(self, records):
        self.records = records

    async def get_by_ids(self, ids):
        return [self.records.get(item) for item in ids]


class _Rag:
    workspace = "air_ops"
    chunk_entity_relation_graph = _GraphStorage()
    text_chunks = _KVStorage(
        {
            "chunk-1": {
                "content": "目标A由报文R1支撑，目标编号为A-1。",
                "file_path": "report.txt",
                "full_doc_id": "doc-1",
                "chunk_order_index": 0,
                "llm_cache_list": ["cache-1"],
            }
        }
    )
    llm_response_cache = _KVStorage(
        {
            "cache-1": {
                "cache_type": "extract",
                "chunk_id": "chunk-1",
                "return": json.dumps(
                    {
                        "entities": [
                            {
                                "name": "目标A",
                                "type": "AirTarget",
                                "description": "被观测目标",
                                "properties": {"targetId": "A-1"},
                                "evidence": "目标编号为A-1",
                                "confidence": 0.98,
                            },
                            {
                                "name": "报文R1",
                                "type": "IntelReport",
                                "description": "支撑报文",
                            },
                        ],
                        "relationships": [
                            {
                                "source": "目标A",
                                "target": "报文R1",
                                "predicate": "SUPPORTED_BY_REPORT",
                                "keywords": "SUPPORTED_BY_REPORT,支撑",
                                "description": "目标由报文支撑",
                                "evidence": "目标A由报文R1支撑",
                                "confidence": 0.95,
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
            }
        }
    )


def test_runtime_export_keeps_predicate_direction_properties_and_evidence():
    profile = compile_ontology_profile(ONTOLOGY, SHAPES)
    payload = asyncio.run(export_runtime_graph(_Rag(), profile))

    assert payload["schemaVersion"] == "2.0"
    assert payload["evidence"][0]["content"].startswith("目标A")
    target = next(item for item in payload["entities"] if item["name"] == "目标A")
    assert target["assertions"][0]["properties"] == {"targetId": "A-1"}
    relation = payload["relations"][0]
    assert relation["predicate"] == "SUPPORTED_BY_REPORT"
    assert relation["sourceEntityId"] == "目标A"
    assert relation["targetEntityId"] == "报文R1"
    assert relation["directionStatus"] == "SCHEMA_ALIGNED"
    assert relation["evidenceQuote"] == "目标A由报文R1支撑"


def test_json_extraction_keeps_ontology_predicate_in_edge_keywords():
    result = json.dumps(
        {
            "entities": [],
            "relationships": [
                {
                    "source": "目标A",
                    "target": "报文R1",
                    "predicate": "SUPPORTED_BY_REPORT",
                    "keywords": "支撑",
                    "description": "目标由报文支撑",
                }
            ],
        },
        ensure_ascii=False,
    )

    _, edges = asyncio.run(
        _process_json_extraction_result(result, "chunk-1", 1, "report.txt")
    )

    edge = edges[("目标A", "报文R1")][0]
    assert edge["keywords"] == "SUPPORTED_BY_REPORT,支撑"
