import json

import networkx as nx

from lightrag.edp.ontology_export import export_graphml


def test_graphml_export_is_stable_and_keeps_edges_unverified(tmp_path):
    graph = nx.Graph()
    graph.add_node("舰艇", entity_type="platform", source_id="chunk-2<SEP>chunk-1",
                   file_path="report.docx", description="舰艇")
    graph.add_node("雷达", entity_type="equipment", source_id="chunk-1")
    graph.add_edge("舰艇", "雷达", keywords="搭载,装备",
                   source_id="chunk-2<SEP>chunk-1", weight=2.0)
    path = tmp_path / "graph_chunk_entity_relation.graphml"
    nx.write_graphml(graph, path)

    first = export_graphml(path, "intelligence")
    second = export_graphml(path, "intelligence")
    assert first == second
    assert len(first["entities"]) == 2
    assert first["entities"][0]["sourceChunkIds"] == ["chunk-1", "chunk-2"]
    edge = first["relations"][0]
    assert edge["directionStatus"] == "UNVERIFIED"
    assert edge["assertionKind"] == "AGGREGATED_UNDIRECTED_EDGE"
    assert edge["keywords"] == ["搭载", "装备"]
    assert edge["rawAttributes"]["weight"] == 2.0
    json.dumps(first, ensure_ascii=False)


def test_cache_export_keeps_individual_assertions_and_graph_fallback(tmp_path):
    graph = nx.Graph()
    for name in ("舰艇", "雷达", "飞机"):
        graph.add_node(name, entity_type="equipment")
    graph.add_edge("舰艇", "雷达", source_id="chunk-1<SEP>chunk-2")
    graph.add_edge("飞机", "雷达", source_id="chunk-3")
    graph_path = tmp_path / "graph.graphml"
    nx.write_graphml(graph, graph_path)
    chunks_path = tmp_path / "kv_store_text_chunks.json"
    chunks_path.write_text(json.dumps({
        "chunk-1": {"file_path": "report.txt", "llm_cache_list": ["cache-1"]},
        "deleted-chunk": {"llm_cache_list": ["cache-deleted"]},
    }), encoding="utf-8")
    cache_path = tmp_path / "kv_store_llm_response_cache.json"
    cache_path.write_text(json.dumps({
        "cache-1": {"cache_type": "extract", "chunk_id": "chunk-1",
                    "return": json.dumps({"relationships": [
                        {"source": "舰艇", "target": "雷达", "keywords": "搭载",
                         "description": "舰艇搭载雷达"},
                        {"source": "雷达", "target": "舰艇", "keywords": "位于",
                         "description": "雷达位于舰艇"}]})},
        "cache-deleted": {"cache_type": "extract", "chunk_id": "deleted-chunk",
                          "return": json.dumps({"relationships": [
                              {"source": "舰艇", "target": "雷达",
                               "description": "已删除的旧证据"}]})},
    }), encoding="utf-8")
    result = export_graphml(graph_path, "naval", chunks_path, cache_path)
    assert result == export_graphml(graph_path, "naval", chunks_path, cache_path)
    claims = [item for item in result["relations"]
              if item["assertionKind"] == "EXTRACTED_RELATION_CANDIDATE"]
    assert len(claims) == 2
    assert {item["description"] for item in claims} == {"舰艇搭载雷达", "雷达位于舰艇"}
    assert all(item["directionStatus"] == "UNVERIFIED" for item in claims)
    assert all(item["sourceChunkIds"] == ["chunk-1"] for item in claims)
    aggregate = [item for item in result["relations"]
                 if item["assertionKind"] == "AGGREGATED_UNDIRECTED_EDGE"]
    assert len(aggregate) == 2
    assert any(item["sourceChunkIds"] == ["chunk-2"] for item in aggregate)
    assert any(item["sourceChunkIds"] == ["chunk-3"] for item in aggregate)


def test_text_cache_relation_record_is_exported(tmp_path):
    graph = nx.Graph()
    graph.add_edge("A", "B", source_id="chunk-1")
    graph_path = tmp_path / "graph.graphml"
    nx.write_graphml(graph, graph_path)
    chunks = tmp_path / "chunks.json"
    chunks.write_text(json.dumps({"chunk-1": {"llm_cache_list": ["c"]}}), encoding="utf-8")
    cache = tmp_path / "cache.json"
    cache.write_text(json.dumps({"c": {"cache_type": "extract", "chunk_id": "chunk-1",
                                      "return": "relation<|#|>A<|#|>B<|#|>supports<|#|>A supports B"}}),
                     encoding="utf-8")
    result = export_graphml(graph_path, "default", chunks, cache)
    assert len(result["relations"]) == 1
    assert result["relations"][0]["assertionKind"] == "EXTRACTED_RELATION_CANDIDATE"
