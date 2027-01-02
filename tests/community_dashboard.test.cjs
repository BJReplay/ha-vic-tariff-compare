const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = fs.readFileSync(
  path.join(
    __dirname,
    "..",
    "custom_components",
    "vic_tariff_compare",
    "dashboard",
    "community-dashboard.js",
  ),
  "utf8",
);
// Distinct module loads have distinct lexical scopes, even in the same window.
const moduleBody = new vm.Script(`(() => {\n${script}\n})();`);

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.textContent = "";
    this.listeners = {};
    this.open = false;
  }
  append(...nodes) {
    this.children.push(...nodes);
  }
  replaceChildren(...nodes) {
    this.children = nodes;
  }
  attachShadow() {
    this.shadowRoot = new Element("#shadow");
  }
  setAttribute() {}
  addEventListener(event, listener) {
    (this.listeners[event] ||= []).push(listener);
  }
  get text() {
    return this.textContent + this.children.map((node) => node.text).join(" ");
  }
}

function setup() {
  const registry = new Map();
  const window = {};
  const sandbox = vm.createContext({
    window,
    HTMLElement: Element,
    document: { createElement: (tag) => new Element(tag) },
    URL,
    customElements: {
      get: (tag) => registry.get(tag),
      define: (tag, ctor) => registry.set(tag, ctor),
    },
    setInterval: () => 1,
    clearInterval: () => {},
  });
  moduleBody.runInContext(sandbox);
  return { window, registry, sandbox };
}

const settle = () => new Promise((resolve) => setImmediate(resolve));
const admin = { id: "admin", is_admin: true };

function findElements(root, predicate) {
  const found = [];
  function visit(node) {
    if (predicate(node)) found.push(node);
    for (const child of node.children) visit(child);
  }
  visit(root);
  return found;
}

function cardFor(registry, user, callWS) {
  const card = new (registry.get("vic-tariff-compare-ranking"))();
  card.isConnected = true;
  card.hass = { user, callWS };
  return card;
}

test("strategy is selectable and points at a bundled card", async () => {
  const { window, registry, sandbox } = setup();
  moduleBody.runInContext(sandbox);
  assert.equal(window.customStrategies.length, 1);
  assert.equal(window.customStrategies[0].strategyType, "dashboard");
  const strategy = registry.get("ll-strategy-dashboard-vic-tariff-compare");
  const config = await strategy.generate();
  const type = config.views[0].cards[0].type;
  assert.equal(type, "custom:vic-tariff-compare-ranking");
  assert.ok(registry.has(type.slice(7)));
});

test("prefers the saved ranking on open and recalculates only on request", async () => {
  const { registry } = setup();
  let calls = 0;
  const cachePreferences = [];
  async function callWS(message) {
    calls += 1;
    cachePreferences.push(message.service_data.prefer_cached);
    assert.equal(message.type, "call_service");
    assert.equal(message.domain, "vic_tariff_compare");
    assert.equal(message.service, "rank_net_costs");
    assert.equal(message.return_response, true);
    return {
      response: {
        postcode: "3000",
        distributor: "CITIPOWER",
        computed_at: "2026-01-10T08:00:00Z",
        history: {
          first_day: "2026-01-01",
          last_day: "2026-01-01",
          days_priced: 1,
          import_kwh: "12.00",
          export_kwh: "3.00",
        },
        ranked: [],
        ranking_cached: message.service_data.prefer_cached,
        eligibility_review: [
          {
            brandName: "Retailer",
            displayName: "<Offer>",
            import_cost_aud: "2.98",
            supply_cost_aud: "1.73",
            feed_in_credit_aud: "0.00",
            net_cost_aud: "4.71",
          },
        ],
      },
    };
  }
  const card = cardFor(registry, admin, callWS);
  await settle();
  assert.deepEqual(cachePreferences, [true]);
  assert.match(card.shadowRoot.text, /Showing a saved ranking/);
  assert.match(card.shadowRoot.text, /Eligibility not confirmed/);
  assert.match(card.shadowRoot.text, /Grid imports 12\.0 kWh Grid exports 3\.0 kWh/);
  const summary = findElements(
    card.shadowRoot,
    (node) => node.className === "summary-grid",
  )[0];
  assert.equal(summary.children.length, 4);
  assert.equal(summary.children[2].children[1].textContent, "12.0 kWh");
  const section = card.shadowRoot.children[1].children.find(
    (node) =>
      node.tag === "section" &&
      node.children[0].textContent === "Eligibility not confirmed",
  );
  const table = section.children.find((node) => node.className === "scroll")
    .children[0];
  const [row] = table.children.find((node) => node.tag === "tbody").children;
  const [rank, offer, ...costs] = row.children;
  assert.equal(rank.textContent, "1");
  const [details] = offer.children;
  assert.equal(details.tag, "details");
  assert.equal(details.children[0].tag, "summary");
  assert.equal(details.children[0].textContent, "Retailer: <Offer>");
  assert.match(details.text, /No link published/);
  assert.deepEqual(
    Array.from(costs, (cell) => cell.textContent),
    ["2.98", "1.73", "0.00", "4.71"],
  );
  await card.recalculate();
  assert.deepEqual(cachePreferences, [true, false]);
  card.hass = { user: admin, callWS };
  assert.equal(calls, 2);
});

test("separates catalogue route warnings from actual partial and stale data", async () => {
  const { registry } = setup();
  const card = cardFor(registry, admin, async () => ({
    response: {
      postcode: "3000",
      distributor: "CITIPOWER",
      computed_at: "2027-01-02T06:00:00Z",
      catalogue_partial: false,
      catalogue_stale: false,
      catalogue_warnings: ["Snowy Energy: No product URI"],
      history: {
        first_day: "2027-01-01",
        last_day: "2027-01-01",
        days_priced: 1,
        import_kwh: "1",
        export_kwh: "0",
      },
      ranked: [],
      eligibility_review: [],
    },
  }));
  await settle();
  assert.match(card.shadowRoot.text, /Catalogue discovery reported routes that could not be used/);
  assert.match(card.shadowRoot.text, /does not mean successfully retrieved feeds are stale/);
  assert.doesNotMatch(card.shadowRoot.text, /more than 25 hours old/);
  assert.doesNotMatch(card.shadowRoot.text, /Some tariff feeds or plan details could not be retrieved/);
});

test("shows feed failures and age as distinct catalogue messages", async () => {
  const { registry } = setup();
  const card = cardFor(registry, admin, async () => ({
    response: {
      postcode: "3000",
      distributor: "CITIPOWER",
      computed_at: "2027-01-02T06:00:00Z",
      catalogue_partial: true,
      catalogue_stale: true,
      catalogue_issues: ["https://retailer.example: HTTP 503"],
      history: {
        first_day: "2027-01-01",
        last_day: "2027-01-01",
        days_priced: 1,
        import_kwh: "1",
        export_kwh: "0",
      },
      ranked: [],
      eligibility_review: [],
    },
  }));
  await settle();
  assert.match(card.shadowRoot.text, /Some tariff feeds or plan details could not be retrieved/);
  assert.match(card.shadowRoot.text, /HTTP 503/);
  assert.match(card.shadowRoot.text, /more than 25 hours old/);
});

test("non-admin does not call the action", async () => {
  const { registry } = setup();
  let calls = 0;
  const card = cardFor(registry, { id: "member", is_admin: false }, () => {
    calls += 1;
  });
  await card.recalculate();
  assert.equal(calls, 0);
  assert.match(card.shadowRoot.text, /administrator is required/);
});

test("a failed calculation can be retried", async () => {
  const { registry } = setup();
  let calls = 0;
  const card = cardFor(registry, admin, async () => {
    calls += 1;
    throw new Error("No cached offers yet.");
  });
  await settle();
  assert.match(card.shadowRoot.text, /No cached offers yet/);
  assert.equal(card.busy, false);
  await card.recalculate();
  assert.equal(calls, 2);
});

test("shows more already-ranked offers without another ranking call", async () => {
  const { registry } = setup();
  let calls = 0;
  const offers = Array.from({ length: 18 }, (_, index) => ({
    brand: "retailer",
    brandName: "Retailer",
    displayName: `Offer ${index + 1}`,
    import_cost_aud: "1.00",
    supply_cost_aud: "2.00",
    feed_in_credit_aud: "0.00",
    net_cost_aud: "3.00",
  }));
  const card = cardFor(registry, admin, async () => {
    calls += 1;
    return {
      response: {
        postcode: "3000",
        distributor: "CITIPOWER",
        computed_at: "2026-01-10T08:00:00Z",
        history: {
          first_day: "2026-01-01",
          last_day: "2026-01-01",
          days_priced: 1,
          import_kwh: "12",
          export_kwh: "0",
        },
        ranked: offers,
      },
    };
  });
  await settle();
  const section = findElements(
    card.shadowRoot,
    (node) =>
      node.tag === "section" &&
      node.children[0]?.textContent === "Known eligibility checks met",
  )[0];
  const table = section.children.find((node) => node.className === "scroll")
    .children[0];
  assert.equal(
    table.children.find((node) => node.tag === "tbody").children.length,
    15,
  );
  const more = section.children.find((node) => node.tag === "button");
  assert.equal(more.textContent, "Show 3 more");
  await more.listeners.click[0]();
  const rerendered = findElements(
    card.shadowRoot,
    (node) =>
      node.tag === "section" &&
      node.children[0]?.textContent === "Known eligibility checks met",
  )[0];
  const rows = rerendered.children
    .find((node) => node.className === "scroll")
    .children[0].children.find((node) => node.tag === "tbody").children;
  assert.equal(rows.length, 18);
  assert.equal(
    rerendered.children.find((node) => node.tag === "p").textContent,
    "Showing 18 of 18.",
  );
  assert.equal(calls, 1);
});

test("applying retailer filters repopulates 15 offers without recalculating", async () => {
  const { registry } = setup();
  let calls = 0;
  const offers = Array.from({ length: 36 }, (_, index) => {
    const keep = index >= 18;
    return {
      brand: keep ? "keep" : "remove",
      brandName: keep ? "Keep retailer" : "Remove retailer",
      displayName: `Offer ${index + 1}`,
      import_cost_aud: "1.00",
      supply_cost_aud: "2.00",
      feed_in_credit_aud: "0.00",
      net_cost_aud: "3.00",
    };
  });
  const card = cardFor(registry, admin, async () => {
    calls += 1;
    return {
      response: {
        postcode: "3000",
        distributor: "CITIPOWER",
        computed_at: "2026-01-10T08:00:00Z",
        history: {
          first_day: "2026-01-01",
          last_day: "2026-01-01",
          days_priced: 1,
          import_kwh: "12",
          export_kwh: "0",
        },
        ranked: offers,
      },
    };
  });
  await settle();

  const knownOffers = () =>
    findElements(
      card.shadowRoot,
      (node) =>
        node.tag === "section" &&
        node.children[0]?.textContent === "Known eligibility checks met",
    )[0];
  const offerRows = (section) =>
    section.children
      .find((node) => node.className === "scroll")
      .children[0].children.find((node) => node.tag === "tbody").children;

  const more = knownOffers().children.find(
    (node) => node.textContent === "Show 15 more",
  );
  await more.listeners.click[0]();
  assert.equal(offerRows(knownOffers()).length, 30);

  const picker = findElements(
    card.shadowRoot,
    (node) => node.className === "retailer-picker",
  )[0];
  const removeRetailer = findElements(
    picker,
    (node) => node.tag === "label",
  ).find((label) => label.children[1].textContent === "Remove retailer");
  const checkbox = removeRetailer.children[0];
  checkbox.checked = false;
  checkbox.listeners.change[0]();
  const apply = findElements(
    picker,
    (node) => node.tag === "button" && node.textContent === "Apply filter",
  )[0];
  assert.equal(apply.disabled, false);
  apply.listeners.click[0]();

  const refreshed = knownOffers();
  const rows = offerRows(refreshed);
  assert.equal(rows.length, 15);
  assert.ok(
    rows.every((row) => row.children[1].text.includes("Keep retailer")),
  );
  assert.equal(
    refreshed.children.find((node) => node.tag === "button").textContent,
    "Show 3 more",
  );
  assert.equal(calls, 1);
});

test("loads CDR plan detail on demand and renders data as text with full JSON", async () => {
  const { registry } = setup();
  const calls = [];
  const offer = {
    planId: "plan-1",
    brand: "retailer",
    brandName: "Retailer",
    displayName: "Example plan",
    eligibility: { reasons: [] },
    import_cost_aud: "1.00",
    supply_cost_aud: "2.00",
    feed_in_credit_aud: "0.00",
    net_cost_aud: "3.00",
  };
  const detail = {
    planId: "plan-1",
    displayName: "Example plan",
    description: "<img src=x onerror=alert(1)>",
    geography: {
      includedPostcodes: ["3000", "3001"],
      excludedPostcodes: ["3002"],
    },
    additionalInformation: { termsUri: "https://retailer.example/terms" },
    electricityContract: { pricingModel: "SINGLE_RATE" },
  };
  const card = cardFor(registry, admin, async (message) => {
    calls.push(message);
    if (message.service === "rank_net_costs") {
      return {
        response: {
          postcode: "3000",
          distributor: "CITIPOWER",
          computed_at: "2026-01-10T08:00:00Z",
          history: {
            first_day: "2026-01-01",
            last_day: "2026-01-01",
            days_priced: 1,
            import_kwh: "12",
            export_kwh: "0",
          },
          ranked: [offer],
        },
      };
    }
    assert.equal(message.service, "get_catalogue");
    assert.equal(message.service_data.plan_id, "plan-1");
    assert.equal(message.service_data.include_detail, true);
    assert.equal(message.service_data.limit, 1);
    return {
      response: { offers: [{ summary: { planId: "plan-1" }, detail }] },
    };
  });
  await settle();
  assert.equal(
    calls.filter((call) => call.service === "get_catalogue").length,
    0,
  );

  const disclosure = findElements(
    card.shadowRoot,
    (node) =>
      node.tag === "details" &&
      node.children[0]?.textContent === "Load CDR Generic Plan Detail",
  )[0];
  disclosure.open = true;
  await disclosure.listeners.toggle[0]();

  assert.equal(
    calls.filter((call) => call.service === "get_catalogue").length,
    1,
  );
  assert.match(disclosure.text, /Pricing Model/);
  assert.match(disclosure.text, /SINGLE_RATE/);
  assert.match(disclosure.text, /Full JSON/);
  assert.match(disclosure.text, /<img src=x onerror=alert\(1\)>/);
  const structured = disclosure.children[1].children[1];
  assert.doesNotMatch(
    structured.text,
    /3000|3001|3002|includedPostcodes|excludedPostcodes/,
  );
  const fullJson = disclosure.children[1].children.find(
    (node) => node.tag === "details",
  );
  assert.match(fullJson.text, /includedPostcodes/);
  assert.equal(
    findElements(disclosure, (node) => node.tag === "img").length,
    0,
  );
  const link = findElements(disclosure, (node) => node.tag === "a")[0];
  assert.equal(link.href, "https://retailer.example/terms");
  assert.equal(link.rel, "noopener noreferrer");
});
