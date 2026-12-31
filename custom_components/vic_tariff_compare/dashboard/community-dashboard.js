// The integration serves this module locally; it has no frontend dependencies.
const NAME = 'vic-tariff-compare';
const TITLE = 'Victorian Tariff Compare';
const ICON = 'mdi:transmission-tower';
const CARD = `${NAME}-ranking`;

function element(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = String(text);
  return node;
}

function offerName(offer) {
  return `${offer.brandName || offer.brand || ''}: ${offer.displayName || offer.planId || ''}`;
}

function formatKwh(value) {
  if ((typeof value !== 'number' && typeof value !== 'string') || String(value).trim() === '') return 'n/a';
  const amount = Number(value);
  return Number.isFinite(amount) ? amount.toFixed(1) : 'n/a';
}

function publishedLink(label, value) {
  if (typeof value !== 'string') return null;
  try {
    const url = new URL(value);
    if (url.protocol !== 'https:' || url.username || url.password) return null;
    const link = element('a', label);
    link.href = url.href;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    return link;
  } catch {
    return null;
  }
}

function offerCell(offer) {
  const cell = element('td');
  const details = element('details');
  details.append(element('summary', offerName(offer)));
  if (offer.planId) details.append(element('p', `Plan ID: ${offer.planId}`));
  const eligibility = offer.eligibility;
  const reasons = Array.isArray(eligibility?.reasons) ? eligibility.reasons : [];
  for (const reason of reasons) {
    if (reason?.text) details.append(element('p', reason.text));
  }
  const links = [publishedLink('Published eligibility details', eligibility?.eligibility_url),
    publishedLink('Published terms', eligibility?.terms_url)].filter(Boolean);
  for (const link of links) {
    const line = element('p');
    line.append(link);
    details.append(line);
  }
  if (!links.length) details.append(element('p', 'No link published. Quote the plan ID when checking with the retailer.'));
  cell.append(details);
  return cell;
}

function resultsTable(title, offers, limit) {
  const section = element('section');
  section.append(element('h3', title));
  if (!offers.length) {
    section.append(element('p', 'No priced offers in this group.'));
    return section;
  }
  const shown = offers.slice(0, limit);
  section.append(element('p', `Showing ${shown.length} of ${offers.length}.`));
  const scroll = element('div');
  scroll.className = 'scroll';
  const table = element('table');
  const head = element('thead');
  const headings = element('tr');
  for (const label of ['#', 'Offer', 'Import', 'Supply', 'Credit', 'Net']) {
    const cell = element('th', label);
    cell.scope = 'col';
    headings.append(cell);
  }
  head.append(headings);
  const body = element('tbody');
  shown.forEach((offer, index) => {
    const row = element('tr');
    row.append(element('td', index + 1), offerCell(offer));
    for (const value of [offer.import_cost_aud, offer.supply_cost_aud,
      offer.feed_in_credit_aud, offer.net_cost_aud]) {
      row.append(element('td', value ?? 'n/a'));
    }
    body.append(row);
  });
  table.append(head, body);
  scroll.append(table);
  section.append(scroll);
  return section;
}

class RankingCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode: 'open'});
    this.busy = false;
    this.started = false;
  }

  setConfig() {}
  getCardSize() { return 8; }
  connectedCallback() { this.maybeStart(); }

  set hass(value) {
    const changedUser = this._hass?.user?.id !== value?.user?.id;
    this._hass = value;
    if (changedUser) {
      this.started = false;
      if (!this.busy) this.render();
    }
    this.maybeStart();
  }

  maybeStart() {
    if (this.isConnected && this._hass?.user && !this.started && !this.busy) {
      this.started = true;
      if (this._hass.user.is_admin) void this.recalculate();
      else this.render();
    }
  }

  async recalculate() {
    const current = this._hass;
    if (this.busy || !current?.user?.is_admin) return;
    this.busy = true;
    this.render();
    let result;
    let error;
    try {
      const reply = await current.callWS({type: 'call_service', domain: 'vic_tariff_compare',
        service: 'rank_net_costs', service_data: {}, return_response: true});
      result = reply?.response;
      if (!result?.history) throw new Error('The ranking action returned no comparison.');
    } catch (err) {
      error = err?.message || 'The comparison failed.';
    } finally {
      this.busy = false;
      if (current.user.id === this._hass?.user?.id && this._hass.user.is_admin) {
        this.render(result, error);
      } else {
        this.render();
        this.maybeStart();
      }
    }
  }

  render(result, error) {
    const style = element('style', `ha-card{padding:16px} h2,h3{margin:0 0 8px} section{margin:16px 0}
      p{margin:8px 0} button{padding:8px 12px;cursor:pointer;color:var(--primary-text-color);background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:6px}
      .scroll{overflow-x:auto} table{width:100%;border-collapse:collapse} th,td{border-bottom:1px solid var(--divider-color);padding:6px;text-align:left} th:nth-child(n+3),td:nth-child(n+3){text-align:right} td:last-child{font-weight:bold}`);
    const card = element('ha-card');
    card.append(element('h2', 'Net electricity cost comparison'));
    if (!this._hass?.user?.is_admin) {
      card.append(element('p', 'An administrator is required to compare tariff costs.'));
    } else {
      const button = element('button', 'Recalculate ranking');
      button.type = 'button';
      button.disabled = this.busy;
      button.addEventListener('click', () => void this.recalculate());
      card.append(button);
      const status = element('p', this.busy ? 'Calculating from recorded usage…' : error ?
        `${error} If the catalogue is still loading, try again when it is ready.` :
        result ? 'AUD. Current rates applied to recorded usage; fees and discounts excluded.' : 'Waiting for ranking results.');
      status.setAttribute('role', 'status');
      card.append(status);
      if (result) {
        const h = result.history;
        card.append(element('p', `${result.postcode} · ${result.distributor} · ${h.first_day} to ${h.last_day} · ${h.days_priced} complete days · ${formatKwh(h.import_kwh)} kWh imported · ${formatKwh(h.export_kwh)} kWh exported.`));
        if (h.days_omitted) card.append(element('p', `${h.days_omitted} days omitted due to incomplete history.`));
        if (result.catalogue_partial) card.append(element('p', 'Catalogue incomplete or stale. Not every advertised offer is represented.'));
        card.append(element('p', `Calculated ${new Date(result.computed_at).toLocaleString()}.`));
        card.append(resultsTable('Known eligibility checks met', result.ranked || [], 15));
        card.append(resultsTable('Eligibility not confirmed', result.eligibility_review || [], 15));
        card.append(element('p', 'Check retailer conditions and actual rates before switching. Published estimates are not a replay of wholesale or variable costs.'));
        const skipped = result.not_scored || [];
        if (skipped.length) {
          const details = element('details');
          details.append(element('summary', `${skipped.length} offers not scored`));
          const list = element('ul');
          for (const offer of skipped.slice(0, 5)) list.append(element('li', `${offerName(offer)}: ${offer.reason}`));
          details.append(list, element('p', 'For all reasons, run vic_tariff_compare.rank_net_costs in Developer Tools.'));
          card.append(details);
        }
      }
    }
    this.shadowRoot.replaceChildren(style, card);
  }
}

class VictorianTariffStrategy extends HTMLElement {
  static getCreateSuggestions() { return {title: TITLE, icon: ICON}; }
  static async generate() {
    defineElements();
    return {title: TITLE, views: [{title: 'Tariff ranking', path: 'ranking', type: 'panel',
      cards: [{type: `custom:${CARD}`}]}]};
  }
}

function defineElements() {
  for (const [tag, implementation] of [[CARD, RankingCard],
    [`ll-strategy-dashboard-${NAME}`, VictorianTariffStrategy],
    [`ll-strategy-${NAME}`, VictorianTariffStrategy]]) {
    if (!customElements.get(tag)) customElements.define(tag, class extends implementation {});
  }
}

defineElements();
window.customStrategies ||= [];
if (!window.customStrategies.some((entry) => entry.type === NAME && entry.strategyType === 'dashboard')) {
  window.customStrategies.push({type: NAME, strategyType: 'dashboard', name: TITLE,
    description: 'Compare Victorian electricity offers against your recorded grid import and export.'});
}
// Some frontend versions initialise a new registry during dashboard startup.
const until = Date.now() + 30000;
const timer = setInterval(() => {
  defineElements();
  if (Date.now() >= until) clearInterval(timer);
}, 100);
