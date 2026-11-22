"""Workspace-scoped OWL/Turtle extraction profiles.

The ontology files are configuration data, not documents to index.  This
module parses the small, deliberately conservative Turtle subset used by the
runtime ontology platform and compiles it into prompt guidance for entity and
relationship extraction.  Keeping the compiled JSON next to the original
files makes startup independent from a third-party RDF parser and gives the UI
a stable status payload.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lightrag.utils import validate_workspace


MAX_ONTOLOGY_FILE_BYTES = 2 * 1024 * 1024
PROFILE_SCHEMA_VERSION = "1.0"

RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
RDFS_LABEL = "http://www.w3.org/2000/01/rdf-schema#label"
RDFS_COMMENT = "http://www.w3.org/2000/01/rdf-schema#comment"
RDFS_DOMAIN = "http://www.w3.org/2000/01/rdf-schema#domain"
RDFS_RANGE = "http://www.w3.org/2000/01/rdf-schema#range"
OWL_CLASS = "http://www.w3.org/2002/07/owl#Class"
OWL_DATATYPE_PROPERTY = "http://www.w3.org/2002/07/owl#DatatypeProperty"
OWL_OBJECT_PROPERTY = "http://www.w3.org/2002/07/owl#ObjectProperty"
SH_NODE_SHAPE = "http://www.w3.org/ns/shacl#NodeShape"
SH_TARGET_CLASS = "http://www.w3.org/ns/shacl#targetClass"
SH_PROPERTY = "http://www.w3.org/ns/shacl#property"
SH_PATH = "http://www.w3.org/ns/shacl#path"


class TurtleProfileError(ValueError):
    """Raised when an uploaded ontology profile cannot be compiled."""


def _workspace_name(workspace: str | None) -> str:
    value = str(workspace or "default").strip() or "default"
    return validate_workspace(value)


def get_ontology_profile_dir(working_dir: str | Path, workspace: str | None) -> Path:
    return (
        Path(working_dir).resolve() / "ontology_profiles" / _workspace_name(workspace)
    )


def _strip_comments(text: str) -> str:
    output: list[str] = []
    quote: str | None = None
    triple = False
    escaped = False
    in_iri = False
    index = 0
    while index < len(text):
        char = text[index]
        next_three = text[index : index + 3]
        if quote:
            output.append(char)
            if triple:
                if next_three == quote * 3:
                    output.extend(text[index + 1 : index + 3])
                    index += 3
                    quote = None
                    triple = False
                    continue
            elif escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char in {'"', "'"}:
            if next_three == char * 3:
                output.extend(next_three)
                quote = char
                triple = True
                index += 3
            else:
                output.append(char)
                quote = char
                index += 1
            continue
        if char == "<":
            in_iri = True
        elif char == ">":
            in_iri = False
        if char == "#" and not in_iri:
            while index < len(text) and text[index] not in "\r\n":
                index += 1
            continue
        output.append(char)
        index += 1
    if quote:
        raise TurtleProfileError("Unterminated string literal in Turtle input")
    return "".join(output)


def _split_top_level(text: str, delimiter: str) -> list[str]:
    parts: list[str] = []
    start = 0
    square = 0
    paren = 0
    angle = 0
    quote: str | None = None
    triple = False
    escaped = False
    index = 0
    while index < len(text):
        char = text[index]
        next_three = text[index : index + 3]
        if quote:
            if triple and next_three == quote * 3:
                index += 3
                quote = None
                triple = False
                continue
            if not triple:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == quote:
                    quote = None
            index += 1
            continue
        if char in {'"', "'"}:
            quote = char
            if next_three == char * 3:
                triple = True
                index += 3
            else:
                index += 1
            continue
        if char == "<":
            angle += 1
        elif char == ">" and angle:
            angle -= 1
        elif not angle:
            if char == "[":
                square += 1
            elif char == "]":
                square -= 1
            elif char == "(":
                paren += 1
            elif char == ")":
                paren -= 1
            elif char == delimiter and square == 0 and paren == 0:
                if delimiter == ".":
                    previous = text[index - 1] if index else ""
                    following = text[index + 1] if index + 1 < len(text) else ""
                    if previous.isdigit() and following.isdigit():
                        index += 1
                        continue
                parts.append(text[start:index].strip())
                start = index + 1
        if square < 0 or paren < 0:
            raise TurtleProfileError("Unbalanced Turtle brackets")
        index += 1
    if quote or square or paren or angle:
        raise TurtleProfileError("Unbalanced Turtle expression")
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _split_first_terms(text: str, count: int) -> tuple[list[str], str]:
    terms: list[str] = []
    remaining = text.strip()
    for _ in range(count):
        match = re.match(r"(\S+)\s+([\s\S]+)$", remaining)
        if not match:
            raise TurtleProfileError(f"Incomplete Turtle predicate list: {text[:120]}")
        terms.append(match.group(1))
        remaining = match.group(2).strip()
    return terms, remaining


def _expand_term(value: str, prefixes: dict[str, str]) -> str:
    value = value.strip()
    if value == "a":
        return RDF_TYPE
    if value.startswith("<") and value.endswith(">"):
        return value[1:-1]
    if ":" in value and not value.startswith(('"', "'")):
        prefix, local = value.split(":", 1)
        if prefix in prefixes:
            return prefixes[prefix] + local
    return value


def _decode_literal(value: str) -> Any:
    value = value.strip()
    if value.startswith('"""') and '"""' in value[3:]:
        return value[3 : value.rfind('"""')]
    if value.startswith("'''") and "'''" in value[3:]:
        return value[3 : value.rfind("'''")]
    if value[:1] in {'"', "'"}:
        quote = value[0]
        escaped = False
        end = None
        for index in range(1, len(value)):
            char = value[index]
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                end = index
                break
        if end is None:
            raise TurtleProfileError("Unterminated Turtle literal")
        raw = value[1:end]
        try:
            return (
                json.loads(f'"{raw}"')
                if quote == '"'
                else bytes(raw, "utf-8").decode("unicode_escape")
            )
        except (ValueError, UnicodeDecodeError):
            return raw
    lowered = value.lower()
    if lowered in {"true", "false"}:
        return lowered == "true"
    if re.fullmatch(r"[-+]?\d+", value):
        return int(value)
    if re.fullmatch(r"[-+]?(?:\d+\.\d*|\d*\.\d+)(?:[eE][-+]?\d+)?", value):
        return float(value)
    return value


def _parse_object(value: str, prefixes: dict[str, str]) -> Any:
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        return _parse_predicate_list(value[1:-1], prefixes)
    if value.startswith("(") and value.endswith(")"):
        inner = value[1:-1].strip()
        if not inner:
            return []
        tokens = re.findall(
            r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|<[^>]*>|\S+', inner
        )
        return [_parse_object(token, prefixes) for token in tokens]
    if (
        value[:1] in {'"', "'"}
        or re.fullmatch(r"[-+]?(?:\d+|\d*\.\d+)(?:[eE][-+]?\d+)?", value)
        or value.lower() in {"true", "false"}
    ):
        return _decode_literal(value)
    return _expand_term(value, prefixes)


def _parse_predicate_list(text: str, prefixes: dict[str, str]) -> dict[str, list[Any]]:
    result: dict[str, list[Any]] = {}
    segments = [segment for segment in _split_top_level(text, ";") if segment]
    for index, segment in enumerate(segments):
        if index == 0:
            terms, objects_text = _split_first_terms(segment, 1)
            predicate = terms[0]
        else:
            match = re.match(r"(\S+)\s+([\s\S]+)$", segment.strip())
            if not match:
                raise TurtleProfileError(f"Invalid Turtle predicate: {segment[:120]}")
            predicate, objects_text = match.group(1), match.group(2)
        predicate_uri = _expand_term(predicate, prefixes)
        values = [
            _parse_object(item, prefixes)
            for item in _split_top_level(objects_text, ",")
            if item
        ]
        result.setdefault(predicate_uri, []).extend(values)
    return result


def parse_turtle_profile(
    text: str,
) -> tuple[dict[str, str], dict[str, dict[str, list[Any]]]]:
    """Parse real RDF Turtle syntax with RDFLib; no remote imports/reasoning."""
    if not isinstance(text, str) or not text.strip():
        raise TurtleProfileError("Turtle file is empty")
    try:
        from rdflib import BNode, Graph, Literal, RDF, URIRef
        from rdflib.collection import Collection
    except ImportError as exc:
        raise TurtleProfileError("RDFLib is required; rebuild the ontology deployment image or install rdflib offline") from exc
    try:
        graph = Graph().parse(data=text.replace("\ufeff", ""), format="turtle")
    except Exception as exc:
        raise TurtleProfileError(f"Invalid Turtle: {exc}") from exc
    if not graph:
        raise TurtleProfileError("Turtle file contains no RDF statements")
    def value(term, visiting=frozenset()):
        if isinstance(term, URIRef):
            return str(term)
        if isinstance(term, Literal):
            result = term.toPython()
            if isinstance(result, (str, bool, int, float)):
                return result
            return str(term)
        if isinstance(term, BNode):
            if term in visiting or len(visiting) >= 32:
                raise TurtleProfileError("Cyclic or deeply nested blank-node expression is unsupported")
            if (term, RDF.first, None) in graph:
                try:
                    return [value(item, visiting | {term}) for item in Collection(graph, term)]
                except Exception as exc:
                    raise TurtleProfileError("Invalid RDF list") from exc
            return predicates(term, visiting | {term})
        return str(term)
    def predicates(subject, visiting=frozenset()):
        result = {}
        for predicate, obj in sorted(graph.predicate_objects(subject), key=lambda pair: (str(pair[0]), str(pair[1]))):
            result.setdefault(str(predicate), []).append(value(obj, visiting))
        return result
    subjects = {str(subject): predicates(subject) for subject in sorted(set(graph.subjects()), key=str) if isinstance(subject, URIRef)}
    return {str(prefix or ""): str(uri) for prefix, uri in graph.namespaces()}, subjects


def _local_name(uri: Any) -> str:
    text = str(uri or "")
    return text.rsplit("#", 1)[-1].rsplit("/", 1)[-1] or text


def _first(values: list[Any] | None, default: Any = None) -> Any:
    return values[0] if values else default


def _constraint_from_shape(shape_property: dict[str, list[Any]]) -> dict[str, Any]:
    path = _first(shape_property.get(SH_PATH))
    result: dict[str, Any] = {"path": _local_name(path), "pathUri": str(path or "")}
    names = {
        "http://www.w3.org/ns/shacl#datatype": "datatype",
        "http://www.w3.org/ns/shacl#minCount": "minCount",
        "http://www.w3.org/ns/shacl#maxCount": "maxCount",
        "http://www.w3.org/ns/shacl#minInclusive": "minInclusive",
        "http://www.w3.org/ns/shacl#maxInclusive": "maxInclusive",
        "http://www.w3.org/ns/shacl#in": "in",
    }
    for uri, name in names.items():
        values = shape_property.get(uri)
        if not values:
            continue
        value = values[0]
        if name == "datatype":
            value = _local_name(value)
        result[name] = value
    return result


def compile_ontology_profile(ontology_text: str, shapes_text: str = "") -> dict[str, Any]:
    """Compile an OWL/Turtle ontology; legacy SHACL input is optional."""

    ontology_prefixes, ontology = parse_turtle_profile(ontology_text)
    shape_prefixes, shapes = parse_turtle_profile(shapes_text) if shapes_text.strip() else ({}, {})
    prefixes = {**ontology_prefixes, **shape_prefixes}
    # Accept the supported named-class profile only. Do not silently ignore
    # unsupported OWL expressions and advertise their constraints as enforced.
    owl = "http://www.w3.org/2002/07/owl#"
    subclass = "http://www.w3.org/2000/01/rdf-schema#subClassOf"
    unsupported = {owl + key for key in ("equivalentClass", "unionOf", "intersectionOf", "complementOf", "oneOf", "disjointWith", "imports", "propertyChainAxiom", "inverseOf", "equivalentProperty", "hasKey")}
    for uri, preds in ontology.items():
        if unsupported.intersection(preds) or any(not isinstance(v, str) for v in preds.get(subclass, [])):
            raise TurtleProfileError(f"Unsupported OWL constraint at {uri}; use declared named classes/domain/range and explicit property constraints")
        if any(not isinstance(v, str) for key in (RDFS_DOMAIN, RDFS_RANGE) for v in preds.get(key, [])):
            raise TurtleProfileError(f"Anonymous domain/range is unsupported at {uri}")

    constraints_by_class: dict[str, list[dict[str, Any]]] = {}
    for predicates in shapes.values():
        if SH_NODE_SHAPE not in predicates.get(RDF_TYPE, []):
            continue
        target = _first(predicates.get(SH_TARGET_CLASS))
        if not target:
            continue
        constraints = []
        for item in predicates.get(SH_PROPERTY, []):
            if isinstance(item, dict):
                constraint = _constraint_from_shape(item)
                if constraint.get("path"):
                    constraints.append(constraint)
        constraints_by_class[_local_name(target)] = constraints

    data_properties: list[dict[str, Any]] = []
    for uri, predicates in ontology.items():
        if OWL_DATATYPE_PROPERTY not in predicates.get(RDF_TYPE, []):
            continue
        ranges = [_local_name(item) for item in predicates.get(RDFS_RANGE, [])]
        data_type_uri = next(
            (key for key in predicates if _local_name(key) == "dataType"), None
        )
        custom = {_local_name(key): values for key, values in predicates.items()}
        data_properties.append(
            {
                "name": str(_first(custom.get("propertyKey"), _local_name(uri))),
                "uri": uri,
                "label": str(_first(predicates.get(RDFS_LABEL), "")),
                "description": str(_first(predicates.get(RDFS_COMMENT), "")),
                "domains": [
                    _local_name(item) for item in predicates.get(RDFS_DOMAIN, [])
                ],
                "datatype": (
                    ranges[0] if ranges else str(_first(predicates.get(data_type_uri), ""))
                ),
                **{k: _first(custom[k]) for k in ("minCount", "maxCount", "minInclusive", "maxInclusive") if k in custom},
                **({"in": _first(custom["enumValues"]) if isinstance(_first(custom["enumValues"]), list) else custom["enumValues"]} if "enumValues" in custom else {}),
                **({"minCount": 1} if _first(custom.get("required")) is True else {}),
            }
        )

    # Named-class inheritance. Reject ambiguous local identifiers below.
    parent_predicate = "http://www.w3.org/2000/01/rdf-schema#subClassOf"
    parents = { _local_name(uri): {_local_name(v) for v in preds.get(parent_predicate, []) if isinstance(v, str)}
                for uri, preds in ontology.items() if OWL_CLASS in preds.get(RDF_TYPE, []) }
    def ancestors(name):
        seen, pending = {name}, list(parents.get(name, []))
        while pending:
            parent = pending.pop()
            if parent in seen:
                continue
            seen.add(parent)
            pending.extend(parents.get(parent, []))
        return seen
    property_by_domain: dict[str, list[dict[str, Any]]] = {}
    for item in data_properties:
        for domain in item["domains"]:
            property_by_domain.setdefault(domain, []).append(item)

    classes: list[dict[str, Any]] = []
    for uri, predicates in ontology.items():
        if OWL_CLASS not in predicates.get(RDF_TYPE, []):
            continue
        name = _local_name(uri)
        constraint_map = {
            item["path"]: item for item in constraints_by_class.get(name, [])
        }
        properties = []
        inherited = {}
        for domain in sorted(ancestors(name)):
            for item in property_by_domain.get(domain, []):
                # Repeated rdfs:domain statements are conjunctive in RDF/OWL.
                if not set(item["domains"]).issubset(ancestors(name)):
                    continue
                if item["name"] in inherited and inherited[item["name"]]["uri"] != item["uri"]:
                    raise TurtleProfileError(f"Ambiguous property key {item['name']} in class {name}")
                inherited[item["name"]] = item
        for item in inherited.values():
            declared = next((c for c in constraint_map.values() if c.get("pathUri") == item["uri"]), constraint_map.get(item["name"], {}))
            properties.append({**item, **declared})
        known = {item["name"] for item in properties} | {_local_name(item.get("uri")) for item in properties}
        properties.extend(
            item
            for item in constraints_by_class.get(name, [])
            if item["path"] not in known
        )
        custom = {_local_name(key): values for key, values in predicates.items()}
        classes.append(
            {
                "name": name,
                "uri": uri,
                "label": str(_first(predicates.get(RDFS_LABEL), "")),
                "description": str(_first(predicates.get(RDFS_COMMENT), "")),
                "primaryKey": str(_first(custom.get("primaryKey"), "")),
                "titleProperty": str(_first(custom.get("titleProperty"), "")),
                "properties": sorted(
                    properties, key=lambda item: item.get("name", item.get("path", ""))
                ),
            }
        )

    relations: list[dict[str, Any]] = []
    for uri, predicates in ontology.items():
        if OWL_OBJECT_PROPERTY not in predicates.get(RDF_TYPE, []):
            continue
        custom = {_local_name(key): values for key, values in predicates.items()}
        relations.append(
            {
                "name": _local_name(uri),
                "uri": uri,
                "label": str(_first(predicates.get(RDFS_LABEL), "")),
                "description": str(_first(predicates.get(RDFS_COMMENT), "")),
                "domains": [
                    _local_name(item) for item in predicates.get(RDFS_DOMAIN, [])
                ],
                "ranges": [
                    _local_name(item) for item in predicates.get(RDFS_RANGE, [])
                ],
                "cardinality": str(_first(custom.get("cardinality"), "")),
            }
        )

    if not classes:
        raise TurtleProfileError("Ontology does not define any owl:Class resources")

    classes.sort(key=lambda item: item["name"])
    for item in classes:
        declared_keys = {p.get("name") for p in item["properties"]}
        for key in item["primaryKey"].split(",") if item.get("primaryKey") else []:
            if key.strip() not in declared_keys:
                raise TurtleProfileError(f"Primary key {key} is not a declared property of {item['name']}")
    for rel in relations:
        for field in ("domains", "ranges"):
            declared = set(rel[field])
            if declared:
                rel[field] = sorted(name for name in parents if declared.issubset(ancestors(name)))
                if not rel[field]:
                    raise TurtleProfileError(f"Unknown class in {rel['name']} {field}")
    for records in (classes, relations):
        if len({r["name"].casefold() for r in records}) != len(records):
            raise TurtleProfileError("Ambiguous local ontology names; use unique class and predicate names")
    relations.sort(key=lambda item: item["name"])
    data_properties.sort(key=lambda item: item["name"])
    profile = {
        "schemaVersion": PROFILE_SCHEMA_VERSION,
        "prefixes": prefixes,
        "classes": classes,
        "relations": relations,
        "dataProperties": data_properties,
        "stats": {
            "classCount": len(classes),
            "relationCount": len(relations),
            "dataPropertyCount": len(data_properties),
            "constraintCount": sum(
                len(items) for items in constraints_by_class.values()
            ),
        },
    }
    profile["extractionGuidance"] = build_extraction_guidance(profile)
    return profile


def _format_constraint(prop: dict[str, Any]) -> str:
    details: list[str] = []
    if prop.get("datatype"):
        details.append(str(prop["datatype"]))
    if prop.get("in"):
        details.append(
            "enum=" + json.dumps(prop["in"], ensure_ascii=False, separators=(",", ":"))
        )
    if prop.get("minCount") is not None:
        details.append(f"minCount={prop['minCount']}")
    if prop.get("maxCount") is not None:
        details.append(f"maxCount={prop['maxCount']}")
    if prop.get("minInclusive") is not None:
        details.append(f">={prop['minInclusive']}")
    if prop.get("maxInclusive") is not None:
        details.append(f"<={prop['maxInclusive']}")
    if prop.get("label"):
        details.append(str(prop["label"]))
    if prop.get("description"):
        details.append(str(prop["description"]))
    return f"{prop.get('name') or prop.get('path')}({', '.join(details) or 'value'})"


def build_extraction_guidance(profile: dict[str, Any]) -> str:
    """Render a compact, authoritative schema section for the LLM prompt."""

    lines = [
        "Use only the following OWL/Turtle vocabulary. This is schema data, not source text.",
        "Entity classes (the JSON `type` must be the exact class name):",
    ]
    for item in profile.get("classes", []):
        label = f" / {item['label']}" if item.get("label") else ""
        description = f": {item['description']}" if item.get("description") else ""
        properties = item.get("properties") or []
        primary_key = f"; primary key: {item['primaryKey']}" if item.get("primaryKey") else ""
        title_key = f"; title property: {item['titleProperty']}" if item.get("titleProperty") else ""
        property_text = (
            "; properties: "
            + ", ".join(_format_constraint(prop) for prop in properties)
            if properties
            else ""
        )
        lines.append(f"- {item['name']}{label}{description}{primary_key}{title_key}{property_text}")
    lines.append(
        "Object predicates (source class -> target class; use the exact predicate name):"
    )
    for item in profile.get("relations", []):
        domains = "|".join(item.get("domains") or ["*"])
        ranges = "|".join(item.get("ranges") or ["*"])
        label = f" ({item['label']})" if item.get("label") else ""
        cardinality = f" [{item['cardinality']}]" if item.get("cardinality") else ""
        description = f": {item['description']}" if item.get("description") else ""
        lines.append(f"- {item['name']}: {domains} -> {ranges}{label}{cardinality}{description}")
    lines.extend(
        [
            "Ontology extraction rules:",
            "1. Do not invent classes, predicates, or property names outside this vocabulary.",
            "2. Each entity may include a `properties` JSON object containing only explicitly stated data-property values.",
            "3. Each relationship must include `predicate` with one exact object-predicate name; its source/target direction must follow the declared domain/range.",
            "4. Put the exact predicate name first in `keywords`, followed by optional human-readable keywords.",
            "5. Respect declared datatype, enum values (when defined), domain/range and constraints. Omit an unknown value rather than guessing it.",
            "6. Each entity and relationship may include `evidence` as a short verbatim span from the input and `confidence` from 0 to 1.",
        ]
    )
    return "\n".join(lines)


def save_ontology_profile(
    working_dir: str | Path,
    workspace: str | None,
    ontology_text: str,
    shapes_text: str = "",
    *,
    ontology_filename: str = "ontology.ttl",
    prompt_text: str = "",
    prompt_filename: str = "",
) -> dict[str, Any]:
    """Compile and atomically persist one workspace ontology profile."""

    if len(ontology_text.encode("utf-8")) > MAX_ONTOLOGY_FILE_BYTES:
        raise TurtleProfileError(
            f"ontology file exceeds {MAX_ONTOLOGY_FILE_BYTES // (1024 * 1024)} MiB limit"
        )
    profile = compile_ontology_profile(ontology_text, shapes_text)
    material = ontology_text + ("\0" + prompt_text if prompt_text else "")
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    profile.update(
        {
            "profileId": digest,
            "workspace": _workspace_name(workspace),
            "importedAt": datetime.now(timezone.utc).isoformat(),
            "files": {"ontology": Path(ontology_filename).name},
        }
    )
    if prompt_text:
        profile["files"]["prompt"] = Path(prompt_filename or "prompt.txt").name
        profile["promptText"] = prompt_text
        # Keep the exact TTL and guidance in the same committed snapshot.
        profile["ontologyText"] = ontology_text
    directory = get_ontology_profile_dir(working_dir, workspace)
    directory.mkdir(parents=True, exist_ok=True)
    payloads = {
        "ontology.ttl": ontology_text,
        "profile.json": json.dumps(profile, ensure_ascii=False, indent=2),
    }
    if prompt_text:
        payloads = {"ontology.ttl": ontology_text, "prompt.txt": prompt_text, "profile.json": payloads["profile.json"]}
    for filename, content in payloads.items():
        target = directory / filename
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(content, encoding="utf-8")
        temporary.replace(target)
    return profile


def load_ontology_profile(
    working_dir: str | Path, workspace: str | None
) -> dict[str, Any] | None:
    path = get_ontology_profile_dir(working_dir, workspace) / "profile.json"
    if not path.is_file():
        return None
    try:
        profile = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TurtleProfileError(f"Failed to load ontology profile: {exc}") from exc
    if not isinstance(profile, dict) or not profile.get("extractionGuidance"):
        raise TurtleProfileError("Stored ontology profile is invalid")
    return profile


def delete_ontology_profile(working_dir: str | Path, workspace: str | None) -> bool:
    directory = get_ontology_profile_dir(working_dir, workspace)
    removed = False
    for filename in ("ontology.ttl", "shapes.ttl", "prompt.txt", "profile.json"):
        path = directory / filename
        if path.is_file():
            path.unlink()
            removed = True
    try:
        directory.rmdir()
    except OSError:
        pass
    return removed


def ontology_profile_status(profile: dict[str, Any] | None) -> dict[str, Any]:
    if not profile:
        return {"active": False}
    return {
        "active": True,
        "profileId": profile.get("profileId"),
        "workspace": profile.get("workspace"),
        "importedAt": profile.get("importedAt"),
        "files": profile.get("files", {}),
        "stats": profile.get("stats", {}),
        "classes": [item.get("name") for item in profile.get("classes", [])],
        "relations": [item.get("name") for item in profile.get("relations", [])],
        "promptUploaded": bool(profile.get("promptText")),
    }
