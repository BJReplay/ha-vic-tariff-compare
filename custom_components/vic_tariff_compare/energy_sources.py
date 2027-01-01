"""Helpers for reading the Energy Dashboard's configured grid statistics."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any


def configured_grid_connections(data: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Return grid connections with their import/export statistic IDs paired."""
    connections: dict[str, dict[str, Any]] = {}
    fallback_index = 0

    def add(import_id: Any, export_id: Any, name: Any, fallback_name: str) -> None:
        nonlocal fallback_index
        import_id = import_id if isinstance(import_id, str) and import_id else None
        export_id = export_id if isinstance(export_id, str) and export_id else None
        if import_id is None and export_id is None:
            return
        fallback_index += 1
        connection_id = json.dumps([import_id, export_id], separators=(",", ":"))
        connections.setdefault(
            connection_id,
            {
                "name": name if isinstance(name, str) and name else fallback_name,
                "grid_import": import_id,
                "grid_export": export_id,
            },
        )

    for source in data.get("sources", []):
        if source.get("resource") != "electricity" or source.get("type") != "meter":
            continue
        add(source.get("stat_energy_from"), source.get("stat_energy_to"), source.get("name"), f"Grid connection {fallback_index + 1}")

    for source in data.get("energy_sources", []):
        if source.get("type") != "grid":
            continue
        if "flow_from" not in source and "flow_to" not in source:
            add(
                source.get("stat_energy_from"),
                source.get("stat_energy_to"),
                source.get("name"),
                f"Grid connection {fallback_index + 1}",
            )
            continue
        imports = source.get("flow_from", [])
        exports = source.get("flow_to", [])
        count = max(len(imports), len(exports))
        for index in range(count):
            import_id = imports[index].get("stat_energy_from") if index < len(imports) else None
            export_id = exports[index].get("stat_energy_to") if index < len(exports) else None
            fallback_name = f"Grid connection {fallback_index + 1}"
            if count > 1:
                fallback_name = f"{fallback_name} meter {index + 1}"
            add(import_id, export_id, source.get("name"), fallback_name)

    labels = [connection["name"] for connection in connections.values()]
    for connection_id, connection in connections.items():
        if labels.count(connection["name"]) > 1:
            statistic_ids = " / ".join(item for item in (connection["grid_import"], connection["grid_export"]) if item)
            connection["name"] = f"{connection['name']} ({statistic_ids})"
    return connections


def statistics_for_connections(
    connections: Mapping[str, Mapping[str, Any]],
    selected_ids: Iterable[str],
) -> tuple[list[str], list[str]]:
    """Derive the import/export statistics while preserving connection pairs."""
    selected = [connections[connection_id] for connection_id in selected_ids]
    return (
        [connection["grid_import"] for connection in selected if connection["grid_import"]],
        [connection["grid_export"] for connection in selected if connection["grid_export"]],
    )


def selected_grid_connection_ids(
    connections: Mapping[str, Mapping[str, Any]],
    saved_ids: Iterable[str] = (),
    previous_imports: Iterable[str] = (),
    previous_exports: Iterable[str] = (),
    migrate_previous: bool = False,
) -> list[str]:
    """Keep valid saved connections or migrate the previous flat selection."""
    selected = [connection_id for connection_id in saved_ids if connection_id in connections]
    if migrate_previous:
        imports, exports = set(previous_imports), set(previous_exports)
        migrated = [
            connection_id
            for connection_id, connection in connections.items()
            if connection["grid_import"] in imports or connection["grid_export"] in exports
        ]
        selected.extend(connection_id for connection_id in migrated if connection_id not in selected)
    return selected or list(connections)


def configured_statistics(
    config: Mapping[str, Any],
    key: str,
    registry_entities: Mapping[str, str],
) -> tuple[str, ...]:
    """Resolve saved statistics, following entity-registry IDs across renames."""
    configured = config.get(key)
    if isinstance(configured, str):
        configured = [configured]
    if not isinstance(configured, list):
        return ()
    registry_ids = config.get("sensor_registry_ids", {}).get(key)
    if isinstance(registry_ids, str):
        registry_ids = [registry_ids]
    registry_ids = registry_ids if isinstance(registry_ids, list) else []
    result = []
    for index, statistic_id in enumerate(configured):
        registry_id = registry_ids[index] if index < len(registry_ids) else None
        if registry_id:
            if registry_id not in registry_entities:
                return ()
            statistic_id = registry_entities[registry_id]
        result.append(statistic_id)
    return tuple(result)


def statistics_result_unit(metadata_unit: str | None, entity_unit: str | None) -> str | None:
    """Return the unit Recorder uses for rows when it converts to the entity unit."""
    return entity_unit or metadata_unit


def aggregate_hourly_energy(
    readings: Iterable[tuple[str | None, list[dict[str, Any]]]],
    start: int,
    end: int,
) -> list[tuple[int, Decimal]]:
    """Sum source deltas only for hours with valid data from every source."""
    from .import_pricing import hourly_import

    series = [dict(hourly_import(rows, unit, start, end)) for unit, rows in readings]
    if not series:
        return []
    common = set.intersection(*(set(values) for values in series))
    return [(stamp, sum((values[stamp] for values in series), Decimal(0))) for stamp in sorted(common)]
