# Net tariff ranking and dashboard

Run `vic_tariff_compare.rank_net_costs` in **Developer Tools → Actions** after the catalogue is ready. The existing `rank_import_costs` action remains unchanged.

**Net cost = grid import charges + daily supply charges − grid export credits.** Rates are today's advertised rates applied to recorded usage, not historical bills. The comparison covers up to 12 months. Only complete Melbourne calendar days are scored, including 23-/25-hour daylight-saving days. If export is configured, both meters must have the corresponding hour; missing history skips the whole day. Only explicit no-export mode substitutes zero. The action reports omitted full days; partial days at either boundary are not counted. Nothing is annualised.

Supply and import charges include GST. The export credit is the published AUD/kWh rate without added GST, for ordinary residential exporters not registered for GST. Supported credits are an unambiguous current retailer flat or hourly-aligned time-varying tariff. Feed-in eligibility dates select the currently advertised tariff, which is replayed across the historical usage period. Missing feed-in rates with nonzero export, legacy/government or multiple active feed-in options, caps, banded supply, demand, and unresolvable schedules are not estimated. Check retailer terms for any restrictions not encoded in the CDR data. Fees, discounts, concessions and incentives are excluded. Each monetary component rounds for display, and sorting uses the unrounded net.

## Install the native dashboard

The dashboard is opt-in. No frontend card extensions are required. After installing the integration branch, copy the two files from `custom_components/vic_tariff_compare/dashboard/` into `/config/` as `vic_tariff_ranking_package.yaml` and `vic_tariff_ranking_dashboard.yaml`, respectively. Merge the following into existing `homeassistant:` and `lovelace:` sections rather than creating duplicate keys:

```yaml
homeassistant:
  packages:
    vic_tariff_ranking: !include vic_tariff_ranking_package.yaml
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

If you already use `packages: !include_dir_named packages`, put the package in that directory instead of changing the include. Check configuration, restart, and open **Victorian Tariffs → Recalculate ranking** once the catalogue is ready. The button recalculates from the cache; it does not fetch a new catalogue. The package also recalculates daily at 07:15 in the Home Assistant timezone. Results show their calculation time and supply location; recalculate after reconfiguring the integration. If Home Assistant has assigned different entity IDs, update the dashboard and package YAML accordingly.

The dashboard shows up to ten scored offers, five requiring review and five unscored examples; the action returns all rows. The package creates a regular HA sensor whose state attributes include results and aggregate history. Other users with read access to that sensor may be able to see the attributes, even with the dashboard set to admin-only. Do not enable the optional package on a shared instance if that is undesirable. To avoid saving repeated dashboard attribute snapshots in Recorder, merge `sensor.vic_tariff_compare_ranking` into your existing `recorder.exclude.entities` list. Do not exclude your underlying grid meters.
