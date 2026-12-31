# Import-only tariff ranking

Use this action if you want to compare **only the charges for purchased electricity** or do not yet have enough overlapping history for the [net comparison and dashboard](net-ranking.md). It does not require export data and is not the dashboard’s data source.

After the catalogue has loaded, run as an administrator in **Developer Tools → Actions**:

```yaml
action: vic_tariff_compare.rank_import_costs
```

`ranked` contains current local offers with no known eligibility issue. `eligibility_review` holds separately priced offers that need confirmation. `not_scored` includes a reason for each candidate the engine could not price. Use the response’s history and catalogue fields to check usable hours, internal gaps, and catalogue freshness before comparing amounts.

The action applies today’s advertised GST-inclusive import usage prices to up to 12 months of hourly Recorder sums from the configured grid import sensor. Every scored offer sees the same usable hours. It omits missing/decreasing intervals rather than assuming zero or bridging gaps. It supports single-rate and hourly-aligned time-of-use rates, including free windows, recurring non-overlapping seasons, overnight day masks, and declared Melbourne local time or fixed offsets. Ambiguous schedules, public-holiday-specific, demand, stepped, quota, controlled-load and flexible tariffs are not scored. Supply charges, export credits, fees and discounts are not part of this result. The results are not historical bills or annualised estimates.
