# Victorian Tariff Compare 0.2.0

Copy `custom_components/vic_tariff_compare` into your Home Assistant configuration directory and restart Home Assistant. If you already installed 0.1.0, replace the integration code, preserve any `data/` boundary files, and keep the existing config entry. The domain and entry data version are unchanged. Otherwise, add Victorian Tariff Compare in Settings → Devices & services. Use Reconfigure to edit the location, sources, or equipment declarations.

This release adds a cached public plan catalogue and an eligibility screen implemented as action response data. It does not calculate bills or rank plans by cost.

## Inspect the catalogue

In Developer Tools → Actions, run:

```yaml
action: vic_tariff_compare.get_catalogue
data:
  limit: 25
```

The response includes status, catalogue warnings, fresh matching brands, offer summaries and individual eligibility reasons and URLs. Use `offset: <next_offset>` to get another page. Use `brand`, `plan_id` or `eligibility` to filter; set `include_detail: true` to return full CDR payloads. A page is bounded to 100 offers. To start an immediate refresh:

```yaml
action: vic_tariff_compare.refresh_catalogue
```

Refresh runs in the background at setup and every 24 hours. The first sweep can take several minutes. Use the get action to check progress. If a feed fails we retain its previous offers when available, but mark them stale and report the error. Cache is scoped to the confirmed location and the config entry. Expired offers are excluded. Manual refresh is coalesced and has a 60-second cooldown.

## Sources and coverage

- Public CDR energy Register Brands Summary, version 2: `productBaseUri` discovers endpoints; `publicBaseUri` is not used.
- The AER official directory supplies starter routes, which supplement Register discovery and provide a partial fallback. The starter list is not an exhaustive copy of the PDF.
- The integration only connects to the CDR Register and the AER CDR host. Missing or unsupported endpoints are reported as coverage gaps. It queries each distinct AER base, follows same-path pagination, and gets v3 detail only for plausible local offers. Actual coverage depends on the public sources. It does not send the supply location, ownership or usage history to those APIs.
- See https://www.aer.gov.au/energy-product-reference-data and https://www.aer.gov.au/documents/consumer-data-right-energy-retailer-base-uris-and-cdr-brands.

## Eligibility states

- `not_eligible`: a clear equipment prerequisite conflicts with the setup declaration.
- `known_checks_met`: the simple, machine-checked requirements are met. Not a retailer approval.
- `needs_review`: unresolved conditions, ambiguous equipment wording, unavailable details, geographic uncertainty, a linked eligibility condition, other offer text where flagged, a bundle, or stale data.
- `no_restrictions_reported`: no restriction was found in the fields this version reads. Not proof of eligibility.

EV checks recognise a small set of unambiguous ownership-only phrases in CDR `OTHER` rules; more complex wording remains review-only. Battery checks use `EXISTING_BATTERY` with supported simple wording. Approved makes, VPP enrolment, memberships, retailer relationship and meter conditions are not inferred. No eligibility is inferred from a sensor or from grid export. Eligibility URLs are returned, not fetched.

## Location data

Manual postcode/distributor entry works immediately; the package does not contain boundary data. For automatic suggestions, supply these optional, locally sourced **WGS84 (EPSG:4326, longitude/latitude)** GeoJSON FeatureCollections (Polygon or MultiPolygon) before restart:

- `custom_components/vic_tariff_compare/data/postcodes.geojson`: retain/rename the postcode property to `POSTCODE`. Source: https://discover.data.vic.gov.au/dataset/vicmap-admin-postcode-polygon
- `custom_components/vic_tariff_compare/data/distributors.geojson`: retain `ENERGY_DISTRIBUTOR` with the official layer labels. Source: https://spatial.planning.vic.gov.au/gis/rest/services/electricity_infrastructure/MapServer/9

Download/export the datasets separately, retain attribution and check redistribution terms before bundling. Restart Home Assistant after replacing the data. Boundaries or ambiguous matches are not auto-selected. The confirmed bill address overrides suggestions. A four-digit postcode is syntactically validated; manual entry relies on the user's confirmation that it is their Victorian supply address. No location or readings are sent off-box by this package.

## Sensor behaviour and runtime contract

- Grid import is required. Export sensor is required unless the user explicitly declares no export.
- Equipment ownership (`yes`, `no`, `unknown`) is independent of telemetry. An EV can be declared with no charger sensor. An owned battery can have either, both or neither cumulative charge/discharge sensor, plus optional signed power. No state-of-charge or battery capacity measurements as energy substitutes. Power channels are not integrated to manufacture energy history. Never add equipment energy to grid energy. Battery polarity must be confirmed before a future engine interprets direction.
- Recorder metadata validates stored units and sum/mean capabilities. A compatible current entity can be saved before its statistics appear. Missing data is not zero. The review uses the past 12 calendar months in UTC, ends at the latest complete clock hour, and displays local timestamps. It counts gaps only between the first and last common usable grid hour; it does not promise every point covers all source updates within the hour.
- Config data stores entity IDs and, where available, registry IDs. Before reading sensors after a rename, resolve registry IDs back to current entity IDs; this scaffold does that on reconfigure. The future runtime should do the same when fetching history. Optional equipment data never shortens grid coverage.
- Ownership must not auto-confirm plan eligibility. Keep offers requiring approved equipment, VPP enrolment, vehicle or charger models, or special tariff metering as eligibility unconfirmed until the relevant condition is established.
- A later pricing runtime must not present today’s offered prices as past actual rates.
