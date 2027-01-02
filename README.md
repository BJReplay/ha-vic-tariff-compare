# Victorian Tariff Compare

Compare publicly advertised Victorian electricity offers against the grid import and export already recorded in Home Assistant. The integration fetches and filters the offers, estimates usage and supply charges less feed-in credits, and ranks the offers it can price. This is a replay of **today’s advertised rates**, not a recreation of historical bills or a recommendation that a retailer will accept your application. Commercial offers remain in eligibility review because commercial tariff and tax treatment is not modelled. It attempts to do a little bit of what [Victorian Energy Compare](https://compare.energy.vic.gov.au/) does, but with the data you have in Home Assistant, and with the view that it will get smarter as the community provides feedback via the discussions on this repo.

Hit the star button if you like it.

[![Marketplace](https://img.shields.io/badge/HACS-custom-blue.svg?style=for-the-badge&logo=homeassistant&logoColor=white&color=0A84FF)](https://hacs.xyz/docs/marketplace/)
[![Victoria region](https://img.shields.io/badge/Region-Victoria-0A84FF?style=for-the-badge)](https://compare.energy.vic.gov.au/)
![Cloud polling](https://img.shields.io/badge/IoT%20Class-cloud_polling-1f6feb?style=for-the-badge)
[![GitHub Release](https://img.shields.io/github/v/release/BJReplay/ha-vic-tariff-compare?style=for-the-badge)](https://github.com/BJReplay/ha-vic-tariff-compare/releases/latest)
[![hacs_downloads](https://img.shields.io/github/downloads/BJReplay/ha-vic-tariff-compare/latest/total?style=for-the-badge)](https://github.com/BJReplay/ha-vic-tariff-compare/releases/latest)
<!--  [![Endpoint Badge](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FBJReplay%2Fha-vic-tariff-compare%2Frefs%2Fheads%2Fmain%2F.github%2Fbadges%2Fmax-downloads.json&style=for-the-badge)](https://github.com/BJReplay/ha-vic-tariff-compare/releases/latest)  -->
[![GitHub License](https://img.shields.io/github/license/BJReplay/ha-vic-tariff-compare?style=for-the-badge&color=brightgreen)](https://github.com/BJReplay/ha-vic-tariff-compare?tab=Apache-2.0-1-ov-file)
[![GitHub commit activity](https://img.shields.io/github/commit-activity/y/BJReplay/ha-vic-tariff-compare?style=for-the-badge&color=0A84FF)](https://github.com/BJReplay/ha-vic-tariff-compare/commits/main/)
[![Tests](https://img.shields.io/github/actions/workflow/status/BJReplay/ha-vic-tariff-compare/tests.yml?branch=main&label=tests&style=for-the-badge)](https://github.com/BJReplay/ha-vic-tariff-compare/actions/workflows/tests.yml)
[![Maintenance](https://img.shields.io/maintenance/yes/2027?style=for-the-badge&color=brightgreen)](https://github.com/BJReplay/ha-vic-tariff-compare/commits/main/)
<!-- ha-marketplace:exclude-start -->
[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=BJReplay&repository=ha-vic-tariff-compare&category=integration)

## Install and configure

1. In HACS, add `BJReplay/ha-vic-tariff-compare` as a custom repository in the **Integration** category, then install **Victorian Tariff Compare** from an available version. To test a branch before it is merged or released, use the manual installation below.
2. For manual installation, copy the repository’s `custom_components/vic_tariff_compare/` directory to `/config/custom_components/vic_tariff_compare/`. When updating, retain any existing `data/` boundary files. Restart Home Assistant.
3. Open **Settings → Devices & services → Add integration → Victorian Tariff Compare**. Confirm the Victorian supply postcode and the **distributor on your bill**, not the retailer. Choose either the Energy Dashboard's configured grid connections or manual sensor selection. Energy Dashboard mode selects all configured connections by default and keeps each connection's import/export pair together. It sums selected energy deltas, so select distinct, additive buckets only; overlapping summary meters would be counted twice. Power and cost settings are not used. Manual mode accepts a cumulative grid import sensor and either a cumulative grid export sensor or explicit **This property does not export** mode. Use **Reconfigure** to change those settings later.
4. Set the eligibility profile: customer type, smart-meter and pensioner status, and which plan restrictions you are willing to accept. Willingness options default to accepted; opt out of conditions you would not accept. You can edit the profile later in the integration's options. Optionally declare battery/EV ownership and select equipment sensors. Ownership and telemetry are independent: a battery or EV can be declared without sensors. Battery charge/discharge energy, battery power, EV charger energy, and EV charger power are optional. They are not added to grid use or used to shorten the grid history window. The energy calculation does not infer export from solar production, equipment power, or state of charge.

Selected grid statistics need Recorder hourly cumulative energy statistics (`sum` in Wh or kWh). Energy Dashboard mode supports entity-backed and external statistic IDs recognized by Recorder metadata. An unchanged cumulative reading for an inactive utility-meter tariff bucket contributes a zero delta; a genuinely missing Recorder reading is not assumed to be zero. The setup review describes available common hourly history; the net ranking further requires complete Victorian local calendar days.

## Add the dashboard

On Home Assistant 2026.5 or newer, go to **Settings → Dashboards → Add dashboard → Community dashboards → Victorian Tariff Compare**. Leave **Show in sidebar** enabled. The dashboard calculates when opened and has a **Recalculate ranking** button. It caches normalized hourly Recorder history for up to 24 hours in per-entry persistent storage and reuses a fresh cache after restarts. Each priced group shows 15 offers initially; use **Show more** to reveal additional ranked offers. Expand an offer and load its CDR plan detail for a structured view and the full JSON. No YAML package, helper, resource entry or custom card install is required. Comparison data requires an administrator.

See the [dashboard guide](docs/community-dashboard.md) for startup and migration details. The [manual YAML dashboard](docs/net-ranking.md#install-the-native-dashboard) remains available.

## Run or inspect a comparison

In **Developer Tools → Actions**, run one of these actions after the first catalogue load:

| Action | Result |
| --- | --- |
| `vic_tariff_compare.rank_net_costs` | Full ranking by import + supply − feed-in credit; includes coverage, eligibility review and reasons offers were not scored. Calls recalculate by default; `prefer_cached: true` returns a matching saved ranking from the last 24 hours. |
| `vic_tariff_compare.rank_import_costs` | Import usage charges only. See [import-only ranking](docs/import-ranking.md). |
| `vic_tariff_compare.get_catalogue` | Catalogue status, warnings, matching brands, offer summaries and eligibility. |
| `vic_tariff_compare.refresh_catalogue` | Starts a background refresh of advertised offers. |
| `vic_tariff_compare.download_distributor_boundaries` | Downloads Victorian distributor data and returns a suggested distributor without changing the saved supply location. See [distributor boundary setup](docs/distributor-boundaries.md). |

The ranking and boundary download actions require an administrator when called by a user. The first catalogue sweep can take several minutes. Catalogue refresh also runs at startup and every 24 hours; repeated manual requests are coalesced and have a 60-second cooldown. The cache is scoped to the confirmed supply location. Failed feeds can retain previous offers marked stale, and expired offers are excluded. Register brands without usable product routes are reported as discovery warnings, separately from feed failures and catalogue age. To page through the catalogue, pass `next_offset` back as `offset`; `limit` is capped at 100. Optional filters are `brand`, `plan_id` and `eligibility`; `include_detail: true` also returns the raw CDR plan detail.

## What gets priced

- Net ranking uses up to 12 months of **complete billing days**, including daylight-saving transitions. If export is enabled, both grid sensors must cover every hour included in a day. Missing data is never zero. No results are annualised.
- Supports flat and hourly-aligned residential import rates, standard daily supply charges, and unambiguous current retailer flat or hourly-aligned feed-in rates. Import and supply include GST. Feed-in credits use the published rate without a GST uplift for ordinary residential exporters not registered for GST.
- Fees, metering charges, discounts, incentives and concessions are excluded. Stale, geographically unresolved and unsupported offers are not ranked. Examples include demand charges, banded supply, tiers or caps that cannot be modelled, public-holiday or sub-hour windows, and ambiguous feed-in rates. Offers needing eligibility confirmation are priced in a separate group, not treated as confirmed matches.

## Location, offer coverage and privacy

Manual postcode/distributor entry does not require boundary files. The [distributor boundary action](docs/distributor-boundaries.md) downloads the statewide [Victorian Planning Electricity Distributor layer](https://spatial.planning.vic.gov.au/gis/rest/services/electricity_infrastructure/MapServer/9) and performs the location lookup locally. Postcode boundaries are optional and sourced separately from [Vicmap Admin Postcode Polygon](https://discover.data.vic.gov.au/dataset/vicmap-admin-postcode-polygon). The confirmed distributor takes precedence over suggestions.

Offer discovery uses the public CDR Register Brands Summary v2 `productBaseUri` field and starter routes from the [AER retailer URI directory](https://www.aer.gov.au/documents/consumer-data-right-energy-retailer-base-uris-and-cdr-brands). The integration fetches [AER product reference data](https://www.aer.gov.au/energy-product-reference-data) for advertised plans and requests full details only for plausible local matches. Coordinates, equipment ownership and grid history are not sent to these services.

`known_checks_met` means simple known requirements passed, not retailer approval. `no_restrictions_reported` does not prove eligibility. The profile checks customer type, pensioner status, smart-meter requirements, and whether the customer is willing to accept recognized plan conditions; willingness defaults to yes and can be opted out of. Applicable-network-tariff wording alone is not treated as a restriction. Commercial offers remain in review because commercial tariff and tax treatment is not modeled. `needs_review` includes conditions the integration cannot confidently interpret, such as approved equipment, VPP enrolment, memberships, retailer relationships and meter restrictions. `not_eligible` means a supported requirement conflicts with the setup declaration. Usage alone does not verify eligibility.

## Development

GitHub Actions runs the offline tests on `main`, the feature branch and pull requests. HACS validation and Hassfest are separate workflows. Run the suites from the repository root using Python 3.14 and Node.js:

```bash
python -m pip install -r requirements-test.txt
python -m unittest discover -s tests -v
node --test tests/community_dashboard.test.cjs
```

The offline tests do not replace a live test inside Home Assistant.
