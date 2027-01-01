# Add the Victorian Tariff Compare dashboard

Requires Home Assistant 2026.5 or newer for the Community dashboards picker.

1. Install or update Victorian Tariff Compare, restart Home Assistant, and configure the integration if you have not already done so.
2. Reload the Home Assistant frontend. As an administrator, open **Settings → Dashboards → Add dashboard**.
3. Under **Community dashboards**, select **Victorian Tariff Compare**. Leave **Show in sidebar** enabled, select **Admin only** if available, and create the dashboard. Use a different URL if the old YAML dashboard still uses your preferred one.
4. Open the dashboard. It requests a saved ranking when the catalogue, configuration, selected statistics and local billing date still match. Otherwise, it calculates from the cached catalogue and Recorder history. **Recalculate ranking** always recalculates the result; **Refresh tariff list** refreshes offers before recalculating. The action checks administrator permission on the server regardless of sidebar visibility.

The dashboard keeps priced offers needing eligibility confirmation separate, and shows import, supply, feed-in and net cost, history coverage and examples of exclusions. It uses the existing net ranking action and does not require a package, a template sensor, a manually added resource, or a change to `configuration.yaml` for a new install. Normalized hourly Recorder history and completed rankings are stored asynchronously per config entry and reused for up to 24 hours, including across Home Assistant restarts while each cache is fresh. A cache miss or explicit recalculation replays the cached hourly history against the current catalogue; opening the dashboard with a matching saved ranking skips that replay.

Each priced group initially shows 15 offers in a scrollable table. Change retailer selections and choose **Apply filter** to repopulate those 15 rows from the current ranking without recalculating it. **Show more** reveals the next batch from the existing ranking response; it does not start another comparison. Expand an offer for its plan ID, known eligibility conditions, and published links. **Load CDR Generic Plan Detail** retrieves the selected offer's detail from the local catalogue snapshot on demand. The structured view omits included and excluded postcode lists; **Full JSON** retains the complete response.

## Migrate from the YAML dashboard

After confirming the new dashboard works, remove only the old `vic-tariffs` dashboard entry (or its equivalent) under `lovelace.dashboards`, and remove the dedicated tariff ranking package include. For `!include_dir_merge_named`, that is the `vic_tariff_ranking.yaml` wrapper containing `vic_tariff_ranking_package: !include ...`. Leave the `packages` include and all unrelated dashboards and packages alone. Check the configuration and restart. This integration never edits or deletes those files itself.

The bundled YAML dashboard and package are still available for users who prefer a manually managed layout. See [manual setup](net-ranking.md).
