"""Validate model-generated ontology JSON before committing it into LightRAG.

This guard is used only in the ontology extraction mode.  Prompt instructions
alone cannot prevent a model from inventing schema fields or illegal edges.
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any


def _property_value(value: Any, spec: dict[str, Any]) -> tuple[bool, Any]:
    dtype = str(spec.get("datatype") or "").casefold()
    if value is None or isinstance(value, (list, dict)):
        return False, None
    if dtype in {"integer", "int", "nonnegativeinteger", "positiveinteger"}:
        if isinstance(value, bool):
            return False, None
        try:
            parsed = int(value)
            if str(value).strip() not in {str(parsed), f"{parsed}.0"}:
                return False, None
        except (ValueError, TypeError, OverflowError):
            return False, None
        if dtype == "nonnegativeinteger" and parsed < 0:
            return False, None
        if dtype == "positiveinteger" and parsed <= 0:
            return False, None
        value = parsed
    elif dtype in {"float", "double", "decimal", "number"}:
        if isinstance(value, bool):
            return False, None
        try:
            value = float(value)
        except (ValueError, TypeError, OverflowError):
            return False, None
        if not math.isfinite(value):
            return False, None
    elif dtype in {"boolean", "bool"}:
        if not isinstance(value, bool):
            return False, None
    elif dtype in {"datetime", "date"}:
        if not isinstance(value, str):
            return False, None
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return False, None
    else:
        if not isinstance(value, str):
            return False, None
    if "in" in spec and isinstance(spec["in"], list) and value not in spec["in"]:
        return False, None
    for key, comparison in (("minInclusive", lambda x, y: x >= y), ("maxInclusive", lambda x, y: x <= y)):
        if key in spec:
            try:
                if not comparison(float(value), float(spec[key])):
                    return False, None
            except (ValueError, TypeError):
                return False, None
    return True, value


def filter_ontology_extraction(
    payload: dict[str, Any],
    profile: dict[str, Any],
    source_text: str | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Retain only schema-valid, well-typed entity assertions and directed edges.

    Unverifiable claims are not invented or repaired. Model confidence is
    preserved as a subjective estimate, never presented as a calibrated score.
    """
    classes = {
        str(c["name"]).casefold(): c
        for c in profile.get("classes", [])
        if isinstance(c, dict) and c.get("name")
    }
    relations = {
        str(r["name"]).casefold(): r
        for r in profile.get("relations", [])
        if isinstance(r, dict) and r.get("name")
    }
    entities: list[dict[str, Any]] = []
    types_by_name: dict[str, set[str]] = {}
    records = payload.get("entities")
    for record in records if isinstance(records, list) else []:
        if not isinstance(record, dict):
            continue
        name = str(record.get("name") or "").strip()
        schema = classes.get(str(record.get("type") or "").casefold())
        if not name or schema is None:
            continue
        properties = record.get("properties")
        if not isinstance(properties, dict):
            properties = {}
        property_specs = {
            str(p.get("name")): p for p in schema.get("properties", [])
            if isinstance(p, dict) and p.get("name")
        }
        clean: dict[str, Any] = {}
        for key, value in properties.items():
            spec = property_specs.get(key)
            if spec is None:
                continue
            valid, converted = _property_value(value, spec)
            if valid:
                clean[key] = converted
        evidence = str(record.get("evidence") or "")
        if source_text is not None and (not evidence.strip() or evidence not in source_text):
            continue
        confidence = record.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            confidence = None
        normalized = {
            **record,
            "name": name,
            "type": schema["name"],
            "properties": clean,
            "evidence": evidence,
            "confidence": confidence,
        }
        entities.append(normalized)
        types_by_name.setdefault(name, set()).add(schema["name"])

    edges: list[dict[str, Any]] = []
    records = payload.get("relationships")
    for record in records if isinstance(records, list) else []:
        if not isinstance(record, dict):
            continue
        source = str(record.get("source") or "").strip()
        target = str(record.get("target") or "").strip()
        predicate = relations.get(str(record.get("predicate") or "").casefold())
        if source == target or source not in types_by_name or target not in types_by_name or predicate is None:
            continue
        domains = set(predicate.get("domains") or [])
        ranges = set(predicate.get("ranges") or [])
        source_types = types_by_name[source] & domains if domains else types_by_name[source]
        target_types = types_by_name[target] & ranges if ranges else types_by_name[target]
        if len(source_types) != 1 or len(target_types) != 1:
            continue
        evidence = str(record.get("evidence") or "")
        if source_text is not None and (not evidence or evidence not in source_text):
            continue
        confidence = record.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            confidence = None
        description = str(record.get("description") or evidence).strip()
        if not description:
            continue
        # Object properties do not declare independent edge attributes in OWL.
        # Only allow data properties explicitly scoped to this predicate resource.
        specs = {p["name"]: p for p in profile.get("dataProperties", [])
                 if predicate["name"] in (p.get("domains") or [])}
        clean_properties = {}
        raw_properties = record.get("properties")
        if isinstance(raw_properties, dict):
            for key, value in raw_properties.items():
                if key in specs:
                    valid, converted = _property_value(value, specs[key])
                    if valid:
                        clean_properties[key] = converted
        edges.append({
            **record,
            "properties": clean_properties,
            "source": source,
            "target": target,
            "predicate": predicate["name"],
            "sourceType": next(iter(source_types)),
            "targetType": next(iter(target_types)),
            "keywords": predicate["name"],
            "description": description,
            "evidence": evidence,
            "confidence": confidence,
        })
    return {"entities": entities, "relationships": edges}
