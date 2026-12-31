# Compare grid import usage charges

After the catalogue has loaded, run as an administrator in **Developer Tools → Actions**:

```yaml
action: vic_tariff_compare.rank_import_costs
```

The response ranks confirmed local offers with no known eligibility issue in `ranked`, puts offers needing eligibility confirmation in `eligibility_review`, and explains why other offers are in `not_scored`. It flags an incomplete catalogue and will not score stale offers. `history` gives the interval, import kWh and usable/missing hourly buckets. No energy history is sent outside Home Assistant.

This compares **today's advertised import usage price applied to recorded usage**, with GST added to the CDR unit price. It is not a historical bill or a whole-plan cost. It excludes supply charges, metering fees, incentives, discounts, and feed-in credits. It does not use export, battery or EV sensor readings. The lookback is up to 12 calendar months, ending at the latest complete UTC hour. The integrator uses Recorder's cumulative sums, not raw meter states; it omits missing or decreasing intervals rather than assuming zero or bridging gaps. Every scored plan sees the same intervals.

The initial model supports single-rate and hourly-aligned time-of-use plans, including zero-price periods, annual recurring non-overlapping seasons, overnight day masks, and explicitly declared Melbourne local time or fixed AEST/UTC offsets. Unclear, public-holiday, demand, stepped, quota, controlled-load and flexible tariffs are not scored. Multiple simultaneous seasonal periods (including separately itemised charge components) are not yet supported. Retailer terms and advertised prices can change; check the offer before switching.
