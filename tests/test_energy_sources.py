"""Tests for Energy Dashboard grid statistic discovery and aggregation."""

import sys
import unittest
from decimal import Decimal
from importlib import import_module
from pathlib import Path
from types import ModuleType

NAME = "_test_vic_tariff_energy_sources"
package = ModuleType(NAME)
package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/vic_tariff_compare")]
sys.modules[NAME] = package
sources = import_module(f"{NAME}.energy_sources")


class EnergySourceTests(unittest.TestCase):
    def test_keeps_current_grid_connection_components_paired(self):
        connections = sources.configured_grid_connections(
            {
                "sources": [
                    {
                        "resource": "electricity",
                        "type": "meter",
                        "stat_energy_from": "utility_import",
                        "stat_energy_to": "utility_export",
                        "stat_rate": "sensor.grid_power",
                        "stat_cost": "sensor.grid_cost",
                        "name": "Off Peak",
                    },
                    {
                        "resource": "electricity",
                        "type": "meter",
                        "stat_energy_from": "sensor.shoulder_import",
                        "stat_energy_to": "sensor.shoulder_export",
                        "name": "Shoulder",
                    },
                    {"resource": "gas", "type": "meter", "stat_energy_from": "gas_meter"},
                    {"resource": "electricity", "type": "production", "stat_energy_from": "sensor.solar"},
                ],
            }
        )

        selected = list(connections.values())
        self.assertEqual(len(selected), 2)
        self.assertEqual(
            {(item["name"], item["grid_import"], item["grid_export"]) for item in selected},
            {("Off Peak", "utility_import", "utility_export"), ("Shoulder", "sensor.shoulder_import", "sensor.shoulder_export")},
        )
        off_peak_id = next(connection_id for connection_id, item in connections.items() if item["name"] == "Off Peak")
        self.assertEqual(
            sources.statistics_for_connections(connections, [off_peak_id]),
            (["utility_import"], ["utility_export"]),
        )
        self.assertEqual(
            sources.selected_grid_connection_ids(connections),
            list(connections),
        )
        self.assertEqual(
            sources.selected_grid_connection_ids(connections, [off_peak_id]),
            [off_peak_id],
        )
        migrated = sources.selected_grid_connection_ids(
            connections,
            previous_imports=["utility_import"],
            previous_exports=["sensor.shoulder_export"],
            migrate_previous=True,
        )
        self.assertEqual(set(migrated), set(connections))
        shoulder_id = next(connection_id for connection_id, item in connections.items() if item["name"] == "Shoulder")
        self.assertEqual(
            sources.selected_grid_connection_ids(
                connections,
                [off_peak_id],
                previous_imports=["sensor.shoulder_import"],
                migrate_previous=True,
            ),
            [off_peak_id, shoulder_id],
        )

    def test_legacy_grid_flows_are_paired_by_index(self):
        connections = sources.configured_grid_connections(
            {
                "energy_sources": [
                    {
                        "type": "grid",
                        "flow_from": [
                            {"stat_energy_from": "off_import"},
                            {"stat_energy_from": "shoulder_import"},
                        ],
                        "flow_to": [
                            {"stat_energy_to": "off_export"},
                            {"stat_energy_to": "shoulder_export"},
                        ],
                        "power": [{"stat_rate": "sensor.single_power"}],
                    }
                ],
            }
        )

        self.assertEqual(
            {(item["grid_import"], item["grid_export"]) for item in connections.values()},
            {("off_import", "off_export"), ("shoulder_import", "shoulder_export")},
        )

    def test_legacy_unified_grid_sources_are_discovered(self):
        connections = sources.configured_grid_connections(
            {
                "energy_sources": [
                    {"type": "grid", "stat_energy_from": "off_import", "stat_energy_to": "off_export", "name": "Off Peak"},
                    {"type": "grid", "stat_energy_from": "shoulder_import", "stat_energy_to": "shoulder_export", "name": "Shoulder"},
                    {"type": "grid", "stat_energy_from": "peak_import", "stat_energy_to": "peak_export", "name": "Peak"},
                    {"type": "grid", "stat_energy_from": "daily_import", "stat_energy_to": "super_export", "name": "Daily Charge / Super"},
                ]
            }
        )

        self.assertEqual(
            {(item["name"], item["grid_import"], item["grid_export"]) for item in connections.values()},
            {
                ("Off Peak", "off_import", "off_export"),
                ("Shoulder", "shoulder_import", "shoulder_export"),
                ("Peak", "peak_import", "peak_export"),
                ("Daily Charge / Super", "daily_import", "super_export"),
            },
        )

    def test_deduplicates_identical_grid_connections(self):
        connections = sources.configured_grid_connections(
            {
                "sources": [
                    {"resource": "electricity", "type": "meter", "stat_energy_from": "sensor.import", "stat_energy_to": "sensor.export"},
                    {"resource": "electricity", "type": "meter", "stat_energy_from": "sensor.import", "stat_energy_to": "sensor.export"},
                ],
            }
        )

        self.assertEqual(len(connections), 1)

    def test_resolves_manual_and_aggregated_sources_through_entity_registry(self):
        manual = {"grid_import": "sensor.old_import", "sensor_registry_ids": {"grid_import": "registry-import"}}
        aggregate = {
            "grid_import": ["sensor.old_import", "external_meter"],
            "sensor_registry_ids": {"grid_import": ["registry-import", None]},
        }

        self.assertEqual(
            sources.configured_statistics(
                manual,
                "grid_import",
                {"registry-import": "sensor.current_import"},
            ),
            ("sensor.current_import",),
        )
        self.assertEqual(
            sources.configured_statistics(
                aggregate,
                "grid_import",
                {"registry-import": "sensor.current_import"},
            ),
            ("sensor.current_import", "external_meter"),
        )
        self.assertEqual(
            sources.configured_statistics(
                manual,
                "grid_import",
                {},
            ),
            (),
        )

    def test_aggregates_unit_converted_deltas_only_on_common_hours(self):
        readings = [
            ("kWh", [{"start": stamp, "sum": value} for stamp, value in ((0, 0), (3600, 1), (7200, 2), (10800, 3))]),
            ("Wh", [{"start": stamp, "sum": value} for stamp, value in ((0, 0), (3600, 500), (10800, 1500))]),
        ]

        result = sources.aggregate_hourly_energy(readings, 3600, 14400)

        self.assertEqual(result, [(3600, Decimal("1.5"))])

    def test_recorder_display_units_override_statistics_metadata_units(self):
        unit = sources.statistics_result_unit("kWh", "Wh")
        readings = [(unit, [{"start": 0, "sum": 0}, {"start": 3600, "sum": 1000}])]

        self.assertEqual(
            sources.aggregate_hourly_energy(readings, 3600, 7200),
            [(3600, Decimal(1))],
        )
        self.assertEqual(sources.statistics_result_unit("kWh", None), "kWh")

    def test_sums_four_exclusive_utility_meter_buckets_and_keeps_inactive_ones_zero(self):
        readings = [
            ("kWh", [{"start": stamp, "sum": value} for stamp, value in values])
            for values in (
                ((0, 0), (3600, 1), (7200, 1), (10800, 1)),
                ((0, 0), (3600, 0), (7200, 2), (10800, 2)),
                ((0, 0), (3600, 0), (7200, 0), (10800, 3)),
                ((0, 0), (3600, 0), (7200, 0), (10800, 0)),
            )
        ]

        self.assertEqual(
            sources.aggregate_hourly_energy(readings, 3600, 14400),
            [(3600, Decimal(1)), (7200, Decimal(2)), (10800, Decimal(3))],
        )

    def test_does_not_invent_zero_for_source_without_history(self):
        readings = [
            ("kWh", [{"start": 0, "sum": 0}, {"start": 3600, "sum": 1}]),
            ("kWh", []),
        ]

        self.assertEqual(sources.aggregate_hourly_energy(readings, 3600, 7200), [])


if __name__ == "__main__":
    unittest.main()
