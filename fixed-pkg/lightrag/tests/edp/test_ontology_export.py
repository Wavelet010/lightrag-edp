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
