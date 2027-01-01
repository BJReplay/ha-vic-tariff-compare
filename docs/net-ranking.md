# Net tariff ranking and dashboard

Run `vic_tariff_compare.rank_net_costs` in **Developer Tools → Actions** as an administrator after the catalogue is ready. The existing [`rank_import_costs`](import-ranking.md) action remains available for usage charges only.

**Net cost = grid import charges + daily supply charges − grid export credits.** Current advertised rates are replayed over up to 12 months of recorded usage. The comparison uses complete Victorian local calendar days, including 23- and 25-hour daylight-saving days. When export is configured, both meters must cover the same hours; a gap omits the whole day. Only explicit no-export mode substitutes zero for export. The response reports the priced days and omitted full days; partial days at the edges are not counted. Nothing is annualised.

Import and supply include GST. The export credit uses the published AUD/kWh rate without added GST for ordinary residential exporters not registered for GST. Supported credits are an unambiguous current retailer flat or hourly-aligned time-varying tariff. Feed-in eligibility dates select the currently advertised tariff, which is applied to the historical usage. Missing feed-in rates with nonzero export, legacy/government or multiple active feed-in options, caps, banded supply, demand and unresolvable schedules are not estimated. Fees, discounts, concessions and incentives are excluded. Each monetary component rounds for display; sorting uses the unrounded net amount.

## Install the native dashboard

This is an optional dashboard, not an automatic part of installing the integration. It uses built-in Home Assistant cards. Install the integration version containing `rank_net_costs` first. Both source files below are bundled in `custom_components/vic_tariff_compare/dashboard/` in the repository and the installed integration.

| Source file | What it does | Copy to |
| --- | --- | --- |
| [`ranking_package.yaml`](../custom_components/vic_tariff_compare/dashboard/ranking_package.yaml) | **Home Assistant configuration package.** Defines `input_button.vic_tariff_compare_refresh_ranking`, the recalculation triggers and the `sensor.vic_tariff_compare_ranking` template sensor. | Use **A** or **B** below. |
| [`ranking_dashboard.yaml`](../custom_components/vic_tariff_compare/dashboard/ranking_dashboard.yaml) | **Lovelace dashboard layout.** Displays the results sensor and calls the recalculation button. | `/config/vic_tariff_ranking_dashboard.yaml` in both cases. **Do not put this file in `/config/packages/`.** |

### A. You already load `/config/packages/` with `!include_dir_named`

If `configuration.yaml` already contains:

```yaml
homeassistant:
  packages: !include_dir_named packages
```

Copy **`ranking_package.yaml`** to **`/config/packages/vic_tariff_ranking.yaml`**. Leave the existing `homeassistant.packages` line unchanged. If your include names a different directory, copy it into that directory instead.

### B. You do not use a packages directory

Copy **`ranking_package.yaml`** to **`/config/vic_tariff_ranking_package.yaml`**. Add this named package to `configuration.yaml` (merge into your existing `homeassistant:` and `packages:` mappings if present):

```yaml
homeassistant:
  packages:
    vic_tariff_ranking: !include vic_tariff_ranking_package.yaml
```

### Both A and B: register the dashboard

Copy **`ranking_dashboard.yaml`** to **`/config/vic_tariff_ranking_dashboard.yaml`**. Add the following to `configuration.yaml`, merging with any existing `lovelace:` and `dashboards:` mappings:

```yaml
lovelace:
  dashboards:
    vic-tariffs:
      mode: yaml
      title: Victorian Tariffs
      icon: mdi:transmission-tower
      show_in_sidebar: true
      require_admin: true
      filename: vic_tariff_ranking_dashboard.yaml
```

1. Check your Home Assistant configuration and restart.
2. Once `vic_tariff_compare.get_catalogue` returns offers, open **Victorian Tariffs → Recalculate ranking**. This uses cached offers; to fetch new prices, run `vic_tariff_compare.refresh_catalogue` first and wait for it to finish.
3. The package also recalculates at **07:15 daily** in Home Assistant’s configured time zone. Recalculate after changing the supply location or grid sensors. If either dashboard entity ID got a suffix or was renamed, update its references in the copied YAML.
4. If the card says **Comparison failed**, run `vic_tariff_compare.rank_net_costs` directly in Developer Tools to see the error. Check for catalogue availability and at least one complete day of the required Recorder statistics.

The dashboard shows up to ten scored offers, five requiring review and five unscored examples; the action returns all rows. The package creates a regular HA sensor whose state attributes include results and aggregate history. Other users with read access to the sensor may be able to see those attributes even though the dashboard itself is admin-only. Do not enable the package on a shared instance if that is undesirable. To avoid saving snapshot attributes in Recorder, add `sensor.vic_tariff_compare_ranking` to your existing `recorder.exclude.entities` list. Do not exclude your underlying grid meters.

Home Assistant references: [configuration packages](https://<scrubbed-url-domain>/docs/configuration/packages/) and [Markdown cards](https://<scrubbed-url-domain>/dashboards/markdown/).
