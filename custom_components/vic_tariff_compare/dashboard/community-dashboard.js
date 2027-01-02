// The integration serves this module locally; it has no frontend dependencies.
const NAME = "vic-tariff-compare";
const TITLE = "Victorian Tariff Compare";
const ICON = "mdi:transmission-tower";
const CARD = `${NAME}-ranking`;

function element(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = String(text);
  return node;
}

function offerName(offer) {
  return `${offer.brandName || offer.brand || ""}: ${offer.displayName || offer.planId || ""}`;
}

function formatKwh(value) {
  if (
    (typeof value !== "number" && typeof value !== "string") ||
    String(value).trim() === ""
  )
    return "n/a";
  const amount = Number(value);
  return Number.isFinite(amount) ? amount.toFixed(1) : "n/a";
}

function publishedLink(label, value) {
  if (typeof value !== "string") return null;
  try {
    const url = new URL(value);
    if (url.protocol !== "https:" || url.username || url.password) return null;
    const link = element("a", label);
    link.href = url.href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
  } catch {
    return null;
  }
}

function humanize(value) {
  return String(value)
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/([A-Z])([A-Z][a-z])/g, "$1 $2")
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function planValue(value, key, depth = 0) {
  if (depth > 10) return element("span", JSON.stringify(value));
  if (Array.isArray(value)) {
    if (!value.length) return element("span", "None listed");
    const list = element("ul");
    for (const item of value) {
      const row = element("li");
      row.append(planValue(item, key, depth + 1));
      list.append(row);
    }
    return list;
  }
  if (value && typeof value === "object") {
    const fields = element("dl");
    fields.className = "plan-data";
    for (const [name, field] of Object.entries(value)) {
      if (/^(included|excluded)postcodes$/i.test(name)) continue;
      if (field === null || field === undefined) continue;
      fields.append(element("dt", humanize(name)));
      const definition = element("dd");
      definition.append(planValue(field, name, depth + 1));
      fields.append(definition);
    }
    return fields;
  }
  if (typeof value === "string" && /(?:uri|url)$/i.test(key)) {
    return (
      publishedLink(`Open ${humanize(key)}`, value) || element("span", value)
    );
  }
  return element("span", value);
}

function planDetailContents(detail) {
  const content = element("div");
  content.className = "plan-detail";
  content.append(element("h4", "Published plan details"));
  content.append(planValue(detail, "plan"));
  const raw = element("details");
  raw.append(element("summary", "Full JSON"));
  raw.append(element("pre", JSON.stringify(detail, null, 2)));
  content.append(raw);
  return content;
}

function planDetailDisclosure(offer, hass) {
  const details = element("details");
  const summary = element("summary", "Load CDR Generic Plan Detail");
  details.append(summary);
  let loading = false;
  let loaded = false;
  details.addEventListener("toggle", async () => {
    if (!details.open || loading || loaded) return;
    loading = true;
    details.replaceChildren(summary);
    const message = element("p", "Loading published plan details…");
    details.append(message);
    try {
      const result = await service(hass, "get_catalogue", {
        plan_id: offer.planId,
        include_detail: true,
        limit: 1,
      });
      const match = (result?.offers || []).find(
        (item) => (item.planId || item.summary?.planId) === offer.planId,
      );
      if (!match?.detail || typeof match.detail !== "object") {
        throw new Error("No cached plan detail is available for this offer.");
      }
      details.replaceChildren(summary, planDetailContents(match.detail));
      loaded = true;
    } catch (err) {
      message.textContent = `Unable to load plan details: ${err?.message || "Unknown error."}`;
    } finally {
      loading = false;
    }
  });
  return details;
}

function offerCell(offer, hass) {
  const cell = element("td");
  const details = element("details");
  details.append(element("summary", offerName(offer)));
  if (offer.planId) details.append(element("p", `Plan ID: ${offer.planId}`));
  if (offer.planId) details.append(planDetailDisclosure(offer, hass));
  const eligibility = offer.eligibility;
  const reasons = Array.isArray(eligibility?.reasons)
    ? eligibility.reasons
    : [];
  for (const reason of reasons) {
    if (reason?.text) details.append(element("p", reason.text));
  }
  const links = [
    publishedLink(
      "Published eligibility details",
      eligibility?.eligibility_url,
    ),
    publishedLink("Published terms", eligibility?.terms_url),
  ].filter(Boolean);
  for (const link of links) {
    const line = element("p");
    line.append(link);
    details.append(line);
  }
  if (!links.length)
    details.append(
      element(
        "p",
        "No link published. Quote the plan ID when checking with the retailer.",
      ),
    );
  cell.append(details);
  return cell;
}

const OFFER_BATCH = 15;

function resultsTable(title, offers, visibleCount, onShowMore, hass) {
  const section = element("section");
  section.className = "results-section";
  section.append(element("h3", title));
  if (!offers.length) {
    section.append(element("p", "No priced offers in this group."));
    return section;
  }
  const shown = offers.slice(0, visibleCount);
  section.append(element("p", `Showing ${shown.length} of ${offers.length}.`));
  const scroll = element("div");
  scroll.className = "scroll";
  const table = element("table");
  const head = element("thead");
  const headings = element("tr");
  for (const label of ["#", "Offer", "Import", "Supply", "Credit", "Net"]) {
    const cell = element("th", label);
    cell.scope = "col";
    headings.append(cell);
  }
  head.append(headings);
  const body = element("tbody");
  shown.forEach((offer, index) => {
    const row = element("tr");
    row.append(element("td", index + 1), offerCell(offer, hass));
    for (const value of [
      offer.import_cost_aud,
      offer.supply_cost_aud,
      offer.feed_in_credit_aud,
      offer.net_cost_aud,
    ]) {
      row.append(element("td", value ?? "n/a"));
    }
    body.append(row);
  });
  table.append(head, body);
  scroll.append(table);
  section.append(scroll);
  if (shown.length < offers.length) {
    const button = element(
      "button",
      `Show ${Math.min(OFFER_BATCH, offers.length - shown.length)} more`,
    );
    button.type = "button";
    button.className = "load-more";
    button.addEventListener("click", onShowMore);
    section.append(button);
  }
  return section;
}

function summaryMetric(label, value, detail) {
  const metric = element("div");
  metric.className = "metric";
  metric.append(element("span", label), element("strong", value));
  if (detail) metric.append(element("small", detail));
  return metric;
}

const OFFER_GROUPS = ["ranked", "eligibility_review", "not_scored"];
const retailerKey = (offer) => offer.brand || offer.brandName || "";

function retailerChoices(result) {
  const choices = new Map();
  for (const group of OFFER_GROUPS) {
    for (const offer of result[group] || []) {
      const key = retailerKey(offer);
      if (key) choices.set(key, offer.brandName || key);
    }
  }
  return [...choices].sort((a, b) => a[1].localeCompare(b[1]));
}

function service(hass, name, data = {}) {
  return hass
    .callWS({
      type: "call_service",
      domain: "vic_tariff_compare",
      service: name,
      service_data: data,
      return_response: true,
    })
    .then((reply) => reply?.response);
}

async function refreshOffers(hass, active) {
  await service(hass, "refresh_catalogue");
  for (let attempt = 0; attempt < 120 && active(); attempt += 1) {
    const catalogue = await service(hass, "get_catalogue", { limit: 1 });
    if (catalogue?.status === "refreshing") {
      await new Promise((resolve) => setTimeout(resolve, 3000));
    } else if (
      catalogue?.status === "ready" ||
      (catalogue?.status === "partial" && catalogue.last_attempt)
    ) {
      return;
    } else {
      throw new Error(
        "Tariff catalogue unavailable. Check the catalogue status and try again.",
      );
    }
  }
  if (active())
    throw new Error(
      "Tariff refresh is still running. Try Recalculate ranking when it finishes.",
    );
}

class RankingCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.busy = false;
    this.started = false;
    this.retailers = [];
    this.selected = null; // null means all, including newly discovered retailers.
    this.visibleCounts = {
      ranked: OFFER_BATCH,
      eligibility_review: OFFER_BATCH,
    };
    this.filterPending = false;
    this.refreshing = false;
    this.preferCached = false;
  }

  setConfig() {}
  getCardSize() {
    return 8;
  }
  connectedCallback() {
    this.maybeStart();
  }

  set hass(value) {
    const changedUser = this._hass?.user?.id !== value?.user?.id;
    this._hass = value;
    if (changedUser) {
      this.started = false;
      this.retailers = [];
      this.selected = null;
      this.visibleCounts = {
        ranked: OFFER_BATCH,
        eligibility_review: OFFER_BATCH,
      };
      this.filterPending = false;
      if (!this.busy) this.render();
    }
    this.maybeStart();
  }

  maybeStart() {
    if (this.isConnected && this._hass?.user && !this.started && !this.busy) {
      this.started = true;
      if (this._hass.user.is_admin) void this.recalculate(false, true);
      else this.render();
    }
  }

  async recalculate(refresh = false, preferCached = false) {
    const current = this._hass;
    if (this.busy || !current?.user?.is_admin) return;
    const sameAdmin = () =>
      current.user.id === this._hass?.user?.id && this._hass.user.is_admin;
    this.busy = true;
    this.refreshing = refresh;
    this.preferCached = preferCached;
    this.render();
    let result;
    let error;
    try {
      if (refresh) {
        await refreshOffers(current, () => this.isConnected && sameAdmin());
        if (!this.isConnected || !sameAdmin()) return;
        this.refreshing = false;
        this.render();
      }
      const comparison = await service(current, "rank_net_costs", {
        prefer_cached: preferCached,
      });
      if (!comparison?.history)
        throw new Error("The ranking action returned no comparison.");
      if (sameAdmin()) {
        this.retailers = retailerChoices(comparison);
        this.visibleCounts = {
          ranked: OFFER_BATCH,
          eligibility_review: OFFER_BATCH,
        };
        this.filterPending = false;
        result = comparison;
      }
    } catch (err) {
      error = err?.message || "The comparison failed.";
    } finally {
      this.busy = false;
      this.refreshing = false;
      if (sameAdmin()) {
        this.render(result, error);
      } else {
        this.render();
        this.maybeStart();
      }
    }
  }

  retailerFilter(result, error) {
    const picker = element("details");
    picker.className = "retailer-picker";
    const summary = element("summary");
    const fields = element("fieldset");
    fields.disabled = this.busy;
    fields.append(element("legend", "Retailer filter"));
    const all = element("button", "Select all");
    const none = element("button", "Deselect all");
    const apply = element("button", "Apply filter");
    all.type = none.type = "button";
    apply.type = "button";
    const hint = element("p");
    hint.setAttribute("role", "status");
    const list = element("div");
    list.className = "retailer-options";
    function updateSummary() {
      const count = inputs.filter(([, input]) => input.checked).length;
      summary.textContent = `Retailers (${count} of ${inputs.length} selected)`;
      hint.textContent = this.filterPending
        ? "Apply the selection to update offers without recalculating."
        : "";
      apply.disabled = this.busy || !this.filterPending || !result;
    }
    apply.addEventListener("click", () => {
      if (this.busy || !this.filterPending || !result) return;
      this.visibleCounts = {
        ranked: OFFER_BATCH,
        eligibility_review: OFFER_BATCH,
      };
      this.filterPending = false;
      this.render(result, error);
    });
    const inputs = this.retailers.map(([key, name]) => {
      const label = element("label");
      const input = element("input");
      input.type = "checkbox";
      input.checked = this.selected === null || this.selected.has(key);
      input.addEventListener("change", () => {
        this.selected = new Set(
          inputs.filter(([, box]) => box.checked).map(([id]) => id),
        );
        this.filterPending = true;
        updateSummary.call(this);
      });
      label.append(input, element("span", name));
      list.append(label);
      return [key, input];
    });
    for (const [control, checked] of [
      [all, true],
      [none, false],
    ]) {
      control.addEventListener("click", () => {
        this.selected = checked ? null : new Set();
        for (const [, input] of inputs) input.checked = checked;
        this.filterPending = true;
        updateSummary.call(this);
      });
    }
    updateSummary.call(this);
    fields.append(all, none, apply, list, hint);
    picker.append(summary, fields);
    return picker;
  }

  render(result, error) {
    const style = element(
      "style",
      `:host{display:block;color:var(--primary-text-color)}
      ha-card{padding:clamp(16px,2.4vw,28px)}
      h2,h3,h4,p{margin:0}
      h2{font-size:1.45rem;line-height:1.3}
      h3{font-size:1.08rem;line-height:1.35}
      p{line-height:1.5}
      .header{display:flex;align-items:center;justify-content:space-between;gap:20px;margin-bottom:20px}
      .subtitle{margin-top:5px;color:var(--secondary-text-color);max-width:65ch}
      .toolbar{display:flex;flex-wrap:wrap;gap:8px}
      button{padding:9px 14px;cursor:pointer;color:var(--primary-text-color);background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:8px;font:inherit;font-weight:600}
      button:hover:not(:disabled){filter:brightness(.96)}
      button:disabled{opacity:.55;cursor:default}
      button.primary{background:var(--primary-color);border-color:var(--primary-color);color:var(--text-primary-color,#fff)}
      .status{margin:0 0 18px;padding:12px 14px;border:1px solid var(--divider-color);border-left:4px solid var(--primary-color);border-radius:8px;background:var(--secondary-background-color)}
      .status.error{border-left-color:var(--error-color,#db4437)}
      .summary-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:18px 0}
      .metric{display:flex;flex-direction:column;gap:5px;min-width:0;padding:14px;border:1px solid var(--divider-color);border-radius:10px;background:var(--secondary-background-color)}
      .metric span{font-size:.78rem;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:var(--secondary-text-color)}
      .metric strong{font-size:1.05rem;overflow-wrap:anywhere}
      .metric small,.result-meta{color:var(--secondary-text-color);line-height:1.45}
      .notice{margin:12px 0;padding:12px 14px;border-radius:8px;background:var(--secondary-background-color);border:1px solid var(--divider-color)}
      .notice.warning{border-left:4px solid var(--warning-color,#f0ad4e)}
      .result-meta{margin:14px 0;font-size:.88rem}
      .retailer-picker{margin:14px 0;padding:10px 12px;border:1px solid var(--divider-color);border-radius:8px}
      summary{cursor:pointer;font-weight:600}
      .retailer-picker fieldset{margin-top:10px;border:0;padding:0}
      .retailer-picker button{margin-right:8px}
      .retailer-options{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:2px 12px;max-height:14rem;overflow:auto;margin-top:10px}
      .retailer-options label{display:flex;gap:8px;align-items:center;padding:5px}
      .results-section{margin:22px 0;padding:16px;border:1px solid var(--divider-color);border-radius:12px;background:var(--card-background-color)}
      .results-section h3{margin-bottom:10px}
      .results-section>p{margin:0 0 10px;color:var(--secondary-text-color)}
      .scroll{max-height:60vh;overflow:auto;border:1px solid var(--divider-color);border-radius:8px}
      table{width:100%;min-width:720px;border-collapse:collapse}
      th,td{border-bottom:1px solid var(--divider-color);padding:10px 12px;text-align:left;vertical-align:top}
      th{position:sticky;top:0;z-index:1;background:var(--secondary-background-color);font-size:.82rem;white-space:nowrap}
      th:nth-child(n+3),td:nth-child(n+3){text-align:right;font-variant-numeric:tabular-nums}
      tbody tr:nth-child(even){background:var(--secondary-background-color)}
      td:last-child{font-weight:700}
      td details{min-width:180px}
      td details p{margin:8px 0;color:var(--secondary-text-color)}
      .load-more{display:block;margin:12px auto 0}
      .plan-detail{margin:12px 0;padding:12px;border-radius:8px;background:var(--secondary-background-color)}
      .plan-detail h4{margin-bottom:8px}
      .plan-data{display:grid;grid-template-columns:minmax(120px,auto) minmax(0,1fr);gap:5px 12px;margin:4px 0 12px}
      .plan-data dt{font-weight:600}
      .plan-data dd{margin:0;overflow-wrap:anywhere}
      .plan-data ul{margin:0;padding-left:20px}
      .plan-detail pre{max-height:50vh;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere}
      .legal-note{margin-top:18px;color:var(--secondary-text-color);font-size:.88rem}
      .not-scored{margin-top:14px;padding:12px;border:1px solid var(--divider-color);border-radius:8px}
      .not-scored ul{padding-left:22px}
      @media(max-width:600px){.header{align-items:flex-start;flex-direction:column}.toolbar{width:100%}.toolbar button{flex:1}.results-section{padding:10px}.plan-data{grid-template-columns:1fr;gap:2px}.plan-data dd{margin-bottom:6px}}`,
    );
    const card = element("ha-card");
    const header = element("header");
    header.className = "header";
    const title = element("div");
    title.append(
      element("h2", "Net electricity cost comparison"),
      element(
        "p",
        "Current advertised Victorian plans compared with your recorded grid energy.",
      ),
    );
    title.children[1].className = "subtitle";
    header.append(title);
    card.append(header);
    if (!this._hass?.user?.is_admin) {
      card.append(
        element("p", "An administrator is required to compare tariff costs."),
      );
    } else {
      const toolbar = element("div");
      toolbar.className = "toolbar";
      const button = element("button", "Recalculate ranking");
      button.type = "button";
      button.className = "primary";
      button.disabled = this.busy;
      button.addEventListener("click", () => void this.recalculate());
      const refresh = element("button", "Refresh tariff list");
      refresh.type = "button";
      refresh.disabled = this.busy;
      refresh.addEventListener("click", () => void this.recalculate(true));
      toolbar.append(button, refresh);
      card.append(toolbar);
      if (this.retailers.length)
        card.append(this.retailerFilter(result, error));
      const status = element(
        "p",
        this.refreshing
          ? "Refreshing advertised tariffs..."
          : this.busy
            ? this.preferCached
              ? "Checking for a saved ranking…"
              : "Recalculating from recorded usage…"
            : error
              ? `${error} If the catalogue is still loading, try again when it is ready.`
              : result
                ? result.ranking_cached
                  ? "Showing a saved ranking. Use Recalculate ranking to refresh it."
                  : "Ranking recalculated using current advertised rates."
                : "Waiting for ranking results.",
      );
      status.setAttribute("role", "status");
      status.className = error ? "status error" : "status";
      card.append(status);
      if (result) {
        const h = result.history;
        const summary = element("div");
        summary.className = "summary-grid";
        summary.setAttribute("aria-label", "Comparison summary");
        summary.append(
          summaryMetric("Distributor", result.distributor, `Supply postcode ${result.postcode}`),
          summaryMetric(
            "History window",
            `${h.first_day} – ${h.last_day}`,
            `${h.days_priced} complete Victorian billing days`,
          ),
          summaryMetric("Grid imports", `${formatKwh(h.import_kwh)} kWh`),
          summaryMetric("Grid exports", `${formatKwh(h.export_kwh)} kWh`),
        );
        card.append(summary);
        if (h.days_omitted) {
          const warning = element(
            "p",
            `${h.days_omitted} days omitted because required history was incomplete.`,
          );
          warning.className = "notice warning";
          card.append(warning);
        }
        if (result.catalogue_partial) {
          const issues = Array.isArray(result.catalogue_issues)
            ? result.catalogue_issues.slice(0, 3).join("; ")
            : "";
          const warning = element(
            "p",
            `Some tariff feeds or plan details could not be retrieved. Results may omit offers. ${issues}`,
          );
          warning.className = "notice warning";
          card.append(warning);
        }
        if (result.catalogue_stale) {
          const warning = element(
            "p",
            "Catalogue data is more than 25 hours old and may no longer be current.",
          );
          warning.className = "notice warning";
          card.append(warning);
        }
        if (result.catalogue_warnings?.length) {
          const warning = element(
            "p",
            `Catalogue discovery reported routes that could not be used; some offers may be missing. This does not mean successfully retrieved feeds are stale. ${result.catalogue_warnings.slice(0, 3).join("; ")}`,
          );
          warning.className = "notice warning";
          card.append(warning);
        }
        const computed = element(
          "p",
          `Computed ${new Date(result.computed_at).toLocaleString()} · ${result.ranking_cached ? "cached" : "fresh"}`,
        );
        computed.className = "result-meta";
        card.append(computed);
        const matching = (group) =>
          (result[group] || []).filter(
            (offer) =>
              this.selected === null || this.selected.has(retailerKey(offer)),
          );
        const showMore = (group) => {
          this.visibleCounts[group] += OFFER_BATCH;
          this.render(result, error);
        };
        if (
          this.selected !== null &&
          !this.retailers.some(([key]) => this.selected.has(key))
        ) {
          card.append(
            element(
              "p",
              "No retailers selected. Select retailers and apply the filter to see offers.",
            ),
          );
        } else {
          card.append(
            resultsTable(
              "Known eligibility checks met",
              matching("ranked"),
              this.visibleCounts.ranked,
              () => showMore("ranked"),
              this._hass,
            ),
          );
          card.append(
            resultsTable(
              "Eligibility not confirmed",
              matching("eligibility_review"),
              this.visibleCounts.eligibility_review,
              () => showMore("eligibility_review"),
              this._hass,
            ),
          );
        }
        const disclaimer = element(
          "p",
          "Check retailer conditions and actual rates before switching. Published estimates are not a replay of wholesale or variable costs; fees and discounts are excluded.",
        );
        disclaimer.className = "legal-note";
        card.append(disclaimer);
        const skipped = matching("not_scored");
        if (skipped.length) {
          const details = element("details");
          details.className = "not-scored";
          details.append(
            element("summary", `${skipped.length} offers not scored`),
          );
          const list = element("ul");
          for (const offer of skipped.slice(0, 5))
            list.append(element("li", `${offerName(offer)}: ${offer.reason}`));
          details.append(
            list,
            element(
              "p",
              "For all reasons, run vic_tariff_compare.rank_net_costs in Developer Tools.",
            ),
          );
          card.append(details);
        }
      }
    }
    this.shadowRoot.replaceChildren(style, card);
  }
}

class VictorianTariffStrategy extends HTMLElement {
  static getCreateSuggestions() {
    return { title: TITLE, icon: ICON };
  }
  static async generate() {
    defineElements();
    return {
      title: TITLE,
      views: [
        {
          title: "Tariff ranking",
          path: "ranking",
          type: "panel",
          cards: [{ type: `custom:${CARD}` }],
        },
      ],
    };
  }
}

function defineElements() {
  for (const [tag, implementation] of [
    [CARD, RankingCard],
    [`ll-strategy-dashboard-${NAME}`, VictorianTariffStrategy],
    [`ll-strategy-${NAME}`, VictorianTariffStrategy],
  ]) {
    if (!customElements.get(tag))
      customElements.define(tag, class extends implementation {});
  }
}

defineElements();
window.customStrategies ||= [];
if (
  !window.customStrategies.some(
    (entry) => entry.type === NAME && entry.strategyType === "dashboard",
  )
) {
  window.customStrategies.push({
    type: NAME,
    strategyType: "dashboard",
    name: TITLE,
    description:
      "Compare Victorian electricity offers against your recorded grid import and export.",
  });
}
// Some frontend versions initialise a new registry during dashboard startup.
const until = Date.now() + 30000;
const timer = setInterval(() => {
  defineElements();
  if (Date.now() >= until) clearInterval(timer);
}, 100);
