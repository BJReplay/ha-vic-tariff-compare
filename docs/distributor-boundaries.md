# Download Victorian distributor boundaries

With Victorian Tariff Compare loaded, open **Developer Tools → Actions** as a Home Assistant administrator and run:

```yaml
action: vic_tariff_compare.download_distributor_boundaries
```

The action returns `feature_count` and `suggested_distributor`. `null` means the local lookup did not find a unique distributor, for example at a boundary or outside the mapped area. Confirm the distributor against your electricity bill. Use **Settings → Devices & services → Victorian Tariff Compare → Reconfigure** to change the saved distributor. Downloading alone does not change it, refresh offers, or rerun a ranking.

The action replaces `/config/custom_components/vic_tariff_compare/data/distributors.geojson` only after validating the statewide download. A failed refresh keeps the existing file. New setup flows can use the installed file for distributor suggestions without a restart after a successful action. For a manual update, copy valid WGS84 GeoJSON with the `ENERGY_DISTRIBUTOR` field to that location and restart to clear any cached copy. Preserve `data/` when replacing the integration manually.

Source: [Victorian Government Electricity Distributor polygon layer](https://<scrubbed-url-domain>/gis/rest/services/electricity_infrastructure/MapServer/9). The download requests statewide WGS84 GeoJSON and does not send the Home Assistant latitude or longitude; the point-in-polygon lookup runs locally.

## Postcode is separate

This action does not download postcode boundaries. Manual postcode entry works without any file. For offline postcode suggestions in new setup flows, optionally supply `/config/custom_components/vic_tariff_compare/data/postcodes.geojson` as a WGS84 longitude/latitude GeoJSON FeatureCollection with `Polygon` or `MultiPolygon` geometries and a `POSTCODE` feature property. See [Vicmap Admin Postcode Polygon](https://<scrubbed-url-domain>/dataset/vicmap-admin-postcode-polygon) for the source. Retain attribution and check redistribution terms before bundling data.
