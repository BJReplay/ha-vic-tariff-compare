# Download Victorian distributor boundaries

With Victorian Tariff Compare loaded, open **Developer Tools → Actions** as a Home Assistant administrator and run:

```yaml
action: vic_tariff_compare.download_distributor_boundaries
```

The action returns `feature_count` and `suggested_distributor`. `null` means the local lookup did not find a unique distributor, for example at a boundary or outside the mapped area. Confirm the distributor against your electricity bill. Use **Reconfigure** if you want to change the saved distributor; downloading does not change it or refresh offers.

The action replaces `custom_components/vic_tariff_compare/data/distributors.geojson` only after validating the download. A failed refresh keeps the existing file. New setup flows can use the installed file for distributor suggestions. To update the file, run the action again. Back up the `data/` directory before replacing the integration directory. Postcode boundaries are separate and are not downloaded by this action.

Source: [Victorian Government, Electricity Distributor polygon layer](https://<scrubbed-url-domain>/gis/rest/services/electricity_infrastructure/MapServer/9). The download requests statewide WGS84 GeoJSON and does not send the Home Assistant latitude or longitude; the point-in-polygon lookup runs locally.
