const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, '..', 'custom_components',
  'vic_tariff_compare', 'dashboard', 'community-dashboard.js'), 'utf8');
// Distinct module loads have distinct lexical scopes, even in the same window.
const moduleBody = new vm.Script(`(() => {\n${script}\n})();`);

class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.textContent = ''; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  attachShadow() { this.shadowRoot = new Element('#shadow'); }
  setAttribute() {}
  addEventListener() {}
  get text() { return this.textContent + this.children.map(node => node.text).join(' '); }
}

function setup() {
  const registry = new Map();
  const window = {};
  const sandbox = vm.createContext({window, HTMLElement: Element,
    document: {createElement: tag => new Element(tag)},
    customElements: {get: tag => registry.get(tag), define: (tag, ctor) => registry.set(tag, ctor)},
    setInterval: () => 1, clearInterval: () => {}});
  moduleBody.runInContext(sandbox);
  return {window, registry, sandbox};
}

const settle = () => new Promise(resolve => setImmediate(resolve));
const admin = {id: 'admin', is_admin: true};

function cardFor(registry, user, callWS) {
  const card = new (registry.get('vic-tariff-compare-ranking'))();
  card.isConnected = true;
  card.hass = {user, callWS};
  return card;
}

test('strategy is selectable and points at a bundled card', async () => {
  const {window, registry, sandbox} = setup();
  moduleBody.runInContext(sandbox);
  assert.equal(window.customStrategies.length, 1);
  assert.equal(window.customStrategies[0].strategyType, 'dashboard');
  const strategy = registry.get('ll-strategy-dashboard-vic-tariff-compare');
  const config = await strategy.generate();
  const type = config.views[0].cards[0].type;
  assert.equal(type, 'custom:vic-tariff-compare-ranking');
  assert.ok(registry.has(type.slice(7)));
});

test('opens with a fresh ranking, renders breakdown and does not recalculate on ordinary state updates', async () => {
  const {registry} = setup();
  let calls = 0;
  async function callWS(message) {
    calls += 1;
    assert.equal(message.type, 'call_service');
    assert.equal(message.domain, 'vic_tariff_compare');
    assert.equal(message.service, 'rank_net_costs');
    assert.equal(message.return_response, true);
    return {response: {postcode: '3000', distributor: 'CITIPOWER',
      computed_at: '2026-01-10T08:00:00Z',
      history: {first_day: '2026-01-01', last_day: '2026-01-01', days_priced: 1,
        import_kwh: '12.00', export_kwh: '3.00'},
      ranked: [], eligibility_review: [{brandName: 'Retailer', displayName: '<Offer>',
        import_cost_aud: '2.98', supply_cost_aud: '1.73', feed_in_credit_aud: '0.00', net_cost_aud: '4.71'}]}};
  }
  const card = cardFor(registry, admin, callWS);
  await settle();
  assert.match(card.shadowRoot.text, /Eligibility not confirmed/);
  assert.match(card.shadowRoot.text, /12\.0 kWh imported .* 3\.0 kWh exported/);
  const section = card.shadowRoot.children[1].children.find(node =>
    node.tag === 'section' && node.children[0].textContent === 'Eligibility not confirmed');
  const table = section.children.find(node => node.className === 'scroll').children[0];
  const [row] = table.children.find(node => node.tag === 'tbody').children;
  const [rank, offer, ...costs] = row.children;
  assert.equal(rank.textContent, '1');
  const [details] = offer.children;
  assert.equal(details.tag, 'details');
  assert.equal(details.children[0].tag, 'summary');
  assert.equal(details.children[0].textContent, 'Retailer: <Offer>');
  assert.match(details.text, /No link published/);
  assert.deepEqual(Array.from(costs, cell => cell.textContent), ['2.98', '1.73', '0.00', '4.71']);
  card.hass = {user: admin, callWS};
  assert.equal(calls, 1);
});

test('non-admin does not call the action', async () => {
  const {registry} = setup();
  let calls = 0;
  const card = cardFor(registry, {id: 'member', is_admin: false}, () => { calls += 1; });
  await card.recalculate();
  assert.equal(calls, 0);
  assert.match(card.shadowRoot.text, /administrator is required/);
});

test('a failed calculation can be retried', async () => {
  const {registry} = setup();
  let calls = 0;
  const card = cardFor(registry, admin, async () => {
    calls += 1;
    throw new Error('No cached offers yet.');
  });
  await settle();
  assert.match(card.shadowRoot.text, /No cached offers yet/);
  assert.equal(card.busy, false);
  await card.recalculate();
  assert.equal(calls, 2);
});
