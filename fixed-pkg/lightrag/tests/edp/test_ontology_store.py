import asyncio
import json
from types import SimpleNamespace
from lightrag.edp.ontology_store import OntologyStore, stable
from lightrag.edp.ontology_extract import entity_identity, checked_properties, extract_document


def test_identity_and_property_evidence():
    profile = {"profileId":"p"}
    schema = {"uri":"urn:Device","primaryKey":"id"}
    assert entity_identity(profile,schema,{"id":"D-1"},"a","x","1") == entity_identity(profile,schema,{"id":"D-1"},"b","y","2")
    assert entity_identity(profile,schema,{"id":"D-1"},"a","x","1") != entity_identity(profile,schema,{"id":"D-2"},"a","x","1")
    assert entity_identity(profile,schema,{},"a","x","1") != entity_identity(profile,schema,{},"b","x","1")
    props, claims, rejected = checked_properties({"properties":{"battery":{"value":88,"evidence":"battery 88"},"temperature":{"value":35,"evidence":"battery 88"}}},
        {"battery":{"datatype":"integer"},"temperature":{"datatype":"integer"}}, "battery 88")
    assert props == {"battery":88} and rejected == 1


def test_transactional_snapshot_and_removal(tmp_path):
    store = OntologyStore(tmp_path,"demo")
    def doc(doc_id, predicate):
        chunk = {"chunkId":doc_id,"content":"test"}
        def item(key):
            claim={"sourceAssertionId":stable("c-",doc_id,key),"properties":{"id":key},"sourceChunkIds":[doc_id],"filePaths":[doc_id]}
            return {"sourceEntityId":key,"type":"Device","name":key,"assertions":[claim]}
        rel={"sourceRelationId":stable("r-","a",predicate,"b"),"sourceEntityId":"a","targetEntityId":"b","predicate":predicate}
        rel["assertions"]=[{"sourceAssertionId":doc_id,"properties":{},"sourceChunkIds":[doc_id],"filePaths":[doc_id]}]
        return {"entities":[item("a"),item("b")],"relations":[rel],"evidence":[chunk]}
    store.replace("d1","p",doc("d1","P"))
    store.replace("d2","p",doc("d2","Q"))
    assert len(store.snapshot()["relations"])==2
    assert store.snapshot() == store.snapshot()
    assert len(store.graph()["edges"])==2
    store.delete("d1")
    reopened=OntologyStore(tmp_path,"demo")
    assert [r["predicate"] for r in reopened.snapshot()["relations"]]==["Q"]
    assert len(reopened.snapshot()["evidence"])==1
    reopened.clear()
    assert not reopened.snapshot()["entities"]


def test_two_pass_extract_uses_explicit_candidate_ids(tmp_path):
    p={"profileId":"profile","promptText":"extract all facts","extractionGuidance":"test schema",
       "classes":[{"name":"Device","uri":"urn:Device","primaryKey":"id","properties":[{"name":"id","datatype":"string"},{"name":"battery","datatype":"integer"}]}],
       "relations":[{"name":"links","uri":"urn:links","domains":["Device"],"ranges":["Device"]}]}
    text="Camera D1 battery 88 links to Camera D2"
    e1={"ref":"1","name":"Camera","type":"Device","evidence":"Camera D1 battery 88",
        "properties":{"id":{"value":"D1","evidence":"Camera D1"},"battery":{"value":88,"evidence":"battery 88"}}}
    e2={"ref":"2","name":"Camera","type":"Device","evidence":"Camera D2","properties":{"id":{"value":"D2","evidence":"Camera D2"}}}
    a=entity_identity(p,p["classes"][0],{"id":"D1"},"d","c","1")
    b=entity_identity(p,p["classes"][0],{"id":"D2"},"d","c","2")
    responses=iter([{"entities":[e1,e2]},{"relationships":[{"source":a,"target":b,"predicate":"links","evidence":"links to Camera D2"}],"attributes":[]}])
    async def llm(*args,**kwargs):
        return json.dumps(next(responses))
    async def cancel():
        pass
    rag=SimpleNamespace(_build_entity_extraction_global_config=lambda mode:{"ontology_profile":p,"role_llm_funcs":{"extract":llm}})
    payload,revision=asyncio.run(extract_document(rag,"d","file",{"c":{"content":text}},cancel))
    store=OntologyStore(tmp_path,"demo")
    store.replace("d",revision,payload)
    result=store.snapshot()
    assert len(result["entities"])==2
    assert result["relations"][0]["sourceEntityId"]==a
    assert result["relations"][0]["targetEntityId"]==b


def test_standard_turtle_and_inherited_constraints():
    from lightrag.ontology_schema import compile_ontology_profile
    from lightrag.edp.ontology_validation import _property_value
    ttl = """
    PREFIX ex: <http://example.test/>
    PREFIX owl: <http://www.w3.org/2002/07/owl#>
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
    ex:Device a owl:Class .
    ex:Camera a owl:Class ; rdfs:subClassOf ex:Device .
    ex:serial a owl:DatatypeProperty ; rdfs:domain ex:Device ; rdfs:range xsd:long .
    ex:attached a owl:ObjectProperty ; rdfs:domain ex:Device ; rdfs:range ex:Device .
    """
    profile = compile_ontology_profile(ttl)
    camera = next(c for c in profile["classes"] if c["name"] == "Camera")
    assert camera["properties"][0]["name"] == "serial"
    assert "Camera" in profile["relations"][0]["domains"]
    assert _property_value(2**63, {"datatype":"long"}) == (False, None)


def test_invalid_json_fails_not_empty_success():
    import pytest
    profile = {"profileId":"p","promptText":"rules","extractionGuidance":"schema","classes":[],"relations":[]}
    calls = []
    async def llm(*args, **kwargs):
        calls.append(1)
        return "{}"
    async def cancel():
        pass
    rag = SimpleNamespace(_build_entity_extraction_global_config=lambda mode: {"ontology_profile":profile,"role_llm_funcs":{"extract":llm}})
    with pytest.raises(ValueError, match="invalid extraction JSON"):
        asyncio.run(extract_document(rag,"d","f",{"c":{"content":"some text"}},cancel))
    assert len(calls) == 3


def test_bounded_map_limits_workers_and_preserves_order():
    from lightrag.edp.ontology_extract import bounded_map
    active, peak = 0, 0
    async def worker(i):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01 * (5 - i) / 5)
        active -= 1
        return i * i
    assert asyncio.run(bounded_map(list(range(5)), worker, 3)) == [0, 1, 4, 9, 16]
    assert peak == 3

def test_bounded_map_cancels_siblings_on_error():
    from lightrag.edp.ontology_extract import bounded_map
    import pytest
    seen = []
    async def worker(i):
        try:
            if i == 0:
                await asyncio.sleep(0)
                raise ValueError("intentional")
            await asyncio.sleep(0.2)
            seen.append(i)
        finally:
            seen.append(f"done-{i}")
    with pytest.raises(ValueError, match="intentional"):
        asyncio.run(bounded_map([0, 1, 2, 3], worker, 2))
    assert 1 not in seen and 2 not in seen

def test_null_storage_rejects_legacy_writes():
    from lightrag.kg import verify_storage_implementation
    from lightrag.kg.ontology_null_impl import OntologyNullVectorStorage, OntologyNullGraphStorage
    import pytest
    verify_storage_implementation("VECTOR_STORAGE", "OntologyNullVectorStorage")
    verify_storage_implementation("GRAPH_STORAGE", "OntologyNullGraphStorage")
    v = OntologyNullVectorStorage(namespace="v", workspace="test", global_config={}, embedding_func=lambda *a: None)
    g = OntologyNullGraphStorage(namespace="g", workspace="test", global_config={}, embedding_func=lambda *a: None)
    async def check():
        assert (await v.drop())["status"] == "success"
        assert (await g.drop())["status"] == "success"
        assert (await g.get_all_nodes()) == []
        with pytest.raises(RuntimeError, match="disabled"):
            await v.upsert({"x": {"content": "no embedding"}})
        with pytest.raises(RuntimeError, match="disabled"):
            await g.upsert_node("x", {})
    asyncio.run(check())


def test_ontology_graph_filters_and_page_are_global(tmp_path):
    store = OntologyStore(tmp_path, "paged")
    def doc(doc_id, relname):
        def node(key):
            assertion = {"sourceAssertionId": stable("claim-", doc_id, key),
                         "properties": {"id": key}, "sourceChunkIds": [doc_id],
                         "filePaths": [doc_id]}
            return {"sourceEntityId": key, "name": key, "type": "Device",
                    "properties": {"id": key}, "assertions": [assertion]}
        relation = {
            "sourceRelationId": stable("rel-", doc_id, relname),
            "sourceEntityId": "device-A", "targetEntityId": "device-B",
            "predicate": relname,
            "assertions": [{"sourceAssertionId": stable("ra-", doc_id),
                            "properties": {}, "sourceChunkIds": [doc_id],
                            "filePaths": [doc_id]}]
        }
        return {
            "entities": [node("device-A"), node("device-B")],
            "relations": [relation],
            "evidence": [{"chunkId": doc_id, "content": "data", "filePath": doc_id}],
        }
    store.replace("first", "profile", doc("first", "connected"))
    store.replace("second", "profile", doc("second", "manages"))
    facets = store.facets()
    assert next(f for f in facets["types"] if f["name"] == "Device")["count"] == 2
    assert {r["name"] for r in facets["predicates"]} == {"connected", "manages"}
    all_graph = store.graph("*", limit=10, predicates=["connected"], sources=["first"])
    assert len(all_graph["nodes"]) == 2
    assert [edge["type"] for edge in all_graph["edges"]] == ["connected"]
    assert store.graph("*", limit=1, page=2)["total_nodes"] == 2
    assert store.graph("*", limit=1, page=2)["page"] == 2
    assert store.graph("*", limit=10, types=["Zone"])["nodes"] == []
    assert len(store.graph("device-A", limit=10)["edges"]) == 2
