# Victorian Tariff Compare

Compare publicly advertised Victorian residential electricity offers against the grid import and export already recorded in Home Assistant. The integration fetches and filters the offers, estimates usage and supply charges less feed-in credits, and ranks the offers it can price. This is a replay of **today’s advertised rates**, not a recreation of historical bills or a recommendation that a retailer will accept your application.

## Install and configure

1. In HACS, add `BJReplay/ha-vic-tariff-compare` as a custom repository in the **Integration** category, then install **Victorian Tariff Compare** from an available version. To test a branch before it is merged or released, use the manual installation below.
2. For manual installation, copy the repository’s `custom_components/vic_tariff_compare/` directory to `/config/custom_components/vic_tariff_compare/`. When updating, retain any existing `data/` boundary files. Restart Home Assistant.
3. Open **Settings → Devices & services → Add integration → Victorian Tariff Compare**. Confirm the Victorian supply postcode and the **distributor on your bill**, not the retailer. Choose a cumulative grid import energy sensor and either a cumulative grid export energy sensor or explicit **This property does not export** mode. Use **Reconfigure** to change those settings later.
4. Optionally declare battery/EV ownership and select equipment sensors. Ownership and telemetry are independent: a battery or EV can be declared without sensors. Battery charge/discharge energy, battery power, EV charger energy, and EV charger power are optional. They are not added to grid use or used to shorten the grid history window. The energy calculation does not infer export from solar production, equipment power, or state of charge.

Grid sensors need Recorder hourly cumulative energy statistics (`sum` in Wh or kWh). Compatible sensors can be saved before history accumulates. The setup review describes the available hourly history; the net ranking further requires complete Melbourne calendar days.

## Add the dashboard

On Home Assistant 2026.5 or newer, go to **Settings → Dashboards → Add dashboard → Community dashboards → Victorian Tariff Compare**. Leave **Show in sidebar** enabled. The dashboard calculates when opened and has a **Recalculate ranking** button. No YAML package, helper, resource entry or custom card install is required. Comparison data requires an administrator.

See the [dashboard guide](docs/community-dashboard.md) for startup and migration details. The [manual YAML dashboard](docs/net-ranking.md#install-the-native-dashboard) remains available.

## Run or inspect a comparison

In **Developer Tools → Actions**, run one of these actions after the first catalogue load:

| Action | Result |
| --- | --- |
| `vic_tariff_compare.rank_net_costs` | Full ranking by import + supply − feed-in credit; includes coverage, eligibility review and reasons offers were not scored. |
| `vic_tariff_compare.rank_import_costs` | Import usage charges only. See [import-only ranking](docs/import-ranking.md). |
| `vic_tariff_compare.get_catalogue` | Catalogue status, warnings, matching brands, offer summaries and eligibility. |
| `vic_tariff_compare.refresh_catalogue` | Starts a background refresh of advertised offers. |
| `vic_tariff_compare.download_distributor_boundaries` | Downloads Victorian distributor data and returns a suggested distributor without changing the saved supply location. See [distributor boundary setup](docs/distributor-boundaries.md). |

The ranking and boundary download actions require an administrator when called by a user. The first catalogue sweep can take several minutes. Catalogue refresh also runs at startup and every 24 hours; repeated manual requests are coalesced and have a 60-second cooldown. The cache is scoped to the confirmed supply location. Failed feeds can retain previous offers marked stale, and expired offers are excluded. To page through the catalogue, pass `next_offset` back as `offset`; `limit` is capped at 100. Optional filters are `brand`, `plan_id` and `eligibility`; `include_detail: true` also returns the raw CDR plan detail.

## What gets priced

- Net ranking uses up to 12 months of **complete Melbourne billing days**, including daylight-saving transitions. If export is enabled, both grid sensors must cover every hour included in a day. Missing data is never zero. No results are annualised.
- Supports flat and hourly-aligned residential import rates, standard daily supply charges, and unambiguous current retailer flat or hourly-aligned feed-in rates. Import and supply include GST. Feed-in credits use the published rate without a GST uplift for ordinary residential exporters not registered for GST.
- Fees, metering charges, discounts, incentives and concessions are excluded. Stale, geographically unresolved and unsupported offers are not ranked. Examples include demand charges, banded supply, tiers or caps that cannot be modelled, public-holiday or sub-hour windows, and ambiguous feed-in rates. Offers needing eligibility confirmation are priced in a separate group, not treated as confirmed matches.

## Location, offer coverage and privacy

Manual postcode/distributor entry does not require boundary files. The [distributor boundary action](docs/distributor-boundaries.md) downloads a statewide map and performs the location lookup locally. Postcode boundaries remain optional and separately sourced from [Vicmap Admin Postcode Polygon](https://<scrubbed-url-domain>/dataset/vicmap-admin-postcode-polygon). The confirmed distributor takes precedence over suggestions.

Offer discovery uses the public CDR Register Brands Summary v2 `productBaseUri` plus starter routes from the [AER retailer URI directory](https://<scrubbed-url-domain>/documents/consumer-data-right-energy-retailer-base-uris-and-cdr-brands). The [AER product reference data](https://<scrubbed-url-domain>/energy-product-reference-data) is paginated and details are fetched for plausible matches only. Source availability determines coverage. Coordinates, equipment ownership and grid history are not sent to the public data services.

`known_checks_met` means simple known requirements passed, not retailer approval. `no_restrictions_reported` does not prove eligibility. `needs_review` includes conditions the integration cannot verify, such as approved equipment, VPP enrolment, memberships, retailer relationships and meter restrictions. `not_eligible` means a supported requirement conflicts with the setup declaration. Usage alone does not verify eligibility.

## Development

GitHub Actions runs the offline tests on `main`, the feature branch and pull requests. HACS validation and Hassfest are separate workflows. Run the suites from the repository root using Python 3.14 and Node.js:

```bash
python -m pip install -r requirements-test.txt
python -m unittest discover -s tests -v
node --test tests/community_dashboard.test.cjs
```

The offline tests do not replace a live test inside Home Assistant.
