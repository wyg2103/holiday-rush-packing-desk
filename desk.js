'use strict';

const el = id => document.getElementById(id);
const fmt = n => n.toLocaleString('en-US');
const dayLabel = d => new Date(d + 'T00:00:00Z').toLocaleDateString('en-US',
  {timeZone:'UTC', day:'numeric', month:'short', year:'numeric'});
const text = (id, value) => { el(id).textContent = value; };

function node(tag, value, className) {
  const item = document.createElement(tag);
  if (value !== undefined) item.textContent = value;
  if (className) item.className = className;
  return item;
}

function tableRow(target, values, type='td') {
  const tr = node('tr');
  for (const value of values) {
    const cell = node(type);
    if (value instanceof Node) cell.append(value);
    else cell.textContent = value;
    tr.append(cell);
  }
  target.append(tr);
}

async function read(path) {
  const res = await fetch(path, {signal: AbortSignal.timeout(20000), cache:'no-store'});
  const data = await res.json();
  if (!res.ok || data?.error) {
    const failure = new Error(data?.error || 'HTTP ' + res.status);
    failure.status = res.status;
    throw failure;
  }
  return data;
}

async function nativeValue(name) {
  const data = await read('/api/SC/scbi/v1/kpi/values/' + encodeURIComponent(name));
  const value = data.values?.[0]?.value;
  if ((typeof value !== 'number' && !(typeof value === 'string' && value.trim())) ||
      !Number.isFinite(Number(value)) || Number(value) < 0 || Number(value) > 100) {
    throw Error('Missing native KPI value for ' + name);
  }
  return Number(value);
}

function showView() {
  const key = location.hash.slice(1);
  const view = ['inventory','suppliers','humidity'].includes(key) ? key : 'dispatch';
  for (const section of document.querySelectorAll('[data-view]')) section.hidden = section.dataset.view !== view;
  for (const a of document.querySelectorAll('nav a')) {
    if (a.hash === '#' + view) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  }
  text('title', {dispatch:'Dispatch plan', inventory:'Inventory & picking',
                 suppliers:'Supplier history',humidity:'Humidity watch'}[view]);
  if (current) renderReadiness();
  window.scrollTo(0, 0);
}
window.addEventListener('hashchange', showView);
let baseline, current, supplierStats;
showView();
let filter = 'waiting', page = 0;
const pageSize = 8;

function inboundEvidence(shipments) {
  const list = node('div');
  if (!shipments.length) list.append(node('p', 'No overdue shipment recorded for this part.'));
  for (const r of shipments) {
    const block = node('div', undefined, 'evidence-row');
    block.append(node('strong', r.name + ' · ' + r.supplier),
      node('p', fmt(r.units) + ' units in transit · Committed ' + dayLabel(r.committed)),
      node('p', 'PO ' + r.po), node('p', 'Shipment ' + r.shipment));
    list.append(block);
  }
  return list;
}

function showTrackRecord() {
  const link = el('trackRecord');
  const inbound = current?.materials.find(m => m.gap > 0)?.inbound[0];
  link.hidden = !inbound;
  if (!inbound) return;
  const stats = supplierStats?.find(s => s.code === inbound.supplier);
  const label = !stats ? 'Check supplier history' : stats.rate === null ?
    'KPI unavailable · ' + stats.openOrders + ' POs still short' :
    stats.rate.toFixed(1) + '% of POs on time · ' + stats.openOrders + ' POs still short';
  link.textContent = inbound.supplier + ' · ' + label + ' →';
}

function renderDecision(plan) {
  const gap = plan.materials.find(m => m.gap > 0);
  const part = gap || baseline.materials[0];
  const shipment = gap?.inbound[0];
  const count = plan.waiting;
  text('waiting', count ? fmt(count) + (count === 1 ? ' order waiting' : ' orders waiting') : 'No orders waiting');
  el('waiting').classList.toggle('ok', count === 0);
  text('priority', shipment ? 'First call' : gap ? 'Material shortfall' : 'Allocation check');
  text('priorityTitle', shipment ? 'Call ' + shipment.name : gap ? 'Source ' + gap.name :
    plan.total ? (plan.scenario === 'stock' ? 'All orders covered' : 'All orders covered in this preview') : 'No orders due');
  const shortage = plan.materials.filter(m => m.gap > 0);
  let message = plan.total ? 'Every due order has enough eligible material.' : 'Select a later ship date.';
  if (gap) {
    message = 'Need ' + fmt(gap.gap) + ' more ' + gap.name + '. ';
    if (shipment) message += fmt(shipment.units) + ' units were promised by ' + dayLabel(shipment.committed) + ' and have no receipt. ';
    if (shortage.length > 1) message += shortage.length + ' materials are short. Review all material gaps below.';
    else message += 'Confirm availability before packing.';
  } else if (plan.scenario !== 'stock') {
    message += ' Wait for a real receipt and quality clearance before release.';
  }
  text('decision', message);
  showTrackRecord();
  const m = gap || plan.materials.find(row => row.item === part?.item);
  el('supply').replaceChildren();
  el('physicalBar').parentNode.hidden = !m;
  if (m) {
    el('physicalBar').style.width = Math.min(100, m.available / m.demand * 100) + '%';
    el('extraBar').style.width = Math.min(m.added, Math.max(0,m.demand-m.available)) / m.demand * 100 + '%';
    el('supply').append(node('span', fmt(m.available) + ' on hand'));
    if (m.added) el('supply').append(node('span', '+' + fmt(m.added) + ' preview'));
    el('supply').append(node('span', fmt(m.demand) + ' required · ' + m.item));
  }
  el('evidence').hidden = !shipment;
  el('inbound').replaceChildren(inboundEvidence(gap?.inbound || []));
}

function renderMaterials(plan) {
  const table = node('table');
  tableRow(table, ['Component','Demand','On hand','Preview +','Gap','Overdue inbound at snapshot'], 'th');
  for (const m of plan.materials) {
    const cell = node('div', '—');
    if (m.inbound.length) {
      const details = node('details');
      details.append(node('summary', m.inbound.length + ' shipment(s)'), inboundEvidence(m.inbound));
      cell.replaceChildren(details);
    }
    tableRow(table, [m.name + ' · ' + m.item, fmt(m.demand), fmt(m.available), fmt(m.added), fmt(m.gap), cell]);
  }
  const box = node('div', undefined, 'scroll');
  box.append(table);
  el('materials').replaceChildren(node('p',
    'Demand covers unshipped balances through this date. Gaps compare all demand with stock plus accepted preview units. Inbound evidence uses the receipt snapshot.'), box);
}

function explainOrder(order) {
  const panel = node('div', undefined, 'proof');
  panel.append(node('strong', order.order + ' · ' + order.customer),
    node('p', 'Ship by ' + dayLabel(order.due) + ' · Requested delivery ' + dayLabel(order.requested)));
  for (const [sku, qty] of Object.entries(order.baskets)) {
    panel.append(node('p', qty + ' × ' + current.products[sku] + ' (' + sku + ')'));
    panel.append(node('small', 'Each basket uses ' + Object.entries(current.recipes[sku])
      .map(([part,n]) => n + ' × ' + current.products[part]).join(', ')));
  }
  if (Object.keys(order.missing).length) {
    panel.append(node('strong','Still needed after earlier allocations'),
      node('p', Object.entries(order.missing).map(([part,n]) => n + ' × ' + current.products[part]).join(', ')),
      node('small','Skipped as a whole. This order consumes no stock in this plan.'));
  } else {
    const list = node('ul');
    for (const pick of order.picks) {
      list.append(node('li', pick.units + ' × ' + current.products[pick.item] +
        (pick.simulated ? ' · SIMULATED ' : ' · Lot ') + pick.lot + ' · expires ' + pick.expires));
    }
    panel.append(node('strong','Planned picks · no reservation'), list);
  }
  return panel;
}

function renderQueue() {
  if (!current) return;
  const term = el('search').value.trim().toLowerCase();
  const matching = current.orders.filter(order => {
    const status = Object.keys(order.missing).length ? 'waiting' : 'ready';
    return (filter === 'all' || status === filter) &&
      (order.order + ' ' + order.customer).toLowerCase().includes(term);
  });
  const total = matching.length;
  const start = page * pageSize;
  for (const button of el('filters').children) {
    const key = button.dataset.filter;
    button.setAttribute('aria-pressed', String(filter === key));
    button.textContent = key[0].toUpperCase() + key.slice(1) + ' ' + (key === 'all' ? current.total : current[key]);
  }
  const body = el('orders');
  body.replaceChildren();
  for (const order of matching.slice(start, start + pageSize)) {
    const amount = Object.values(order.baskets).reduce((a,b) => a + b,0);
    const blocked = Object.entries(order.missing);
    const row = node('details', undefined, blocked.length ? 'order' : 'order good');
    const summary = node('summary');
    summary.append(node('strong', order.order.slice(0,8) + ' · ' + order.customer),
      node('span','Due ' + dayLabel(order.due)), node('span', amount + (amount === 1 ? ' basket' : ' baskets')),
      node('span', blocked.length ? blocked.map(([part,n]) => n + ' × ' + current.products[part]).join(' · ') : current.scenario === 'stock' ? 'Ready to pack' : 'Ready in preview'));
    row.append(summary, explainOrder(order));
    body.append(row);
  }
  if (!total) body.append(node('p', 'No orders match this view.', 'empty'));
  text('pageNote', total ? (start + 1) + '–' + Math.min(total,start + pageSize) + ' of ' + total : '0 orders');
  el('prev').disabled = page === 0;
  el('next').disabled = start + pageSize >= total;
}

el('filters').addEventListener('click', event => {
  if (event.target.dataset.filter) {
    filter = event.target.dataset.filter;
    page = 0;
    renderQueue();
  }
});
el('search').addEventListener('input', () => { page = 0; renderQueue(); });
el('prev').addEventListener('click', () => { page--; renderQueue(); });
el('next').addEventListener('click', () => { page++; renderQueue(); });

function caseButton(key, label, active) {
  const button = node('button', label);
  button.dataset.case = key;
  button.setAttribute('aria-pressed', String(active === key));
  button.addEventListener('click', () => preview(key));
  return button;
}

function renderSimulator(plan) {
  const key = plan.scenario;
  const selected = plan.cases[key];
  const sample = selected || plan.cases.bridge;
  const source = plan.materials.find(m => m.item === sample.item);
  const extra = plan.ready - baseline.ready;
  text('mode', selected ? 'Preview · no writes' : 'Stock only');
  el('mode').classList.toggle('on', Boolean(selected));
  text('simTitle', 'What if this shipment clears QA?');
  text('simPart', plan.products[sample.item] + ' · ' +
    sample.lots.reduce((a,b) => a + b.units, 0) + ' inbound · ' + (source?.available || 0) + ' usable now');
  const focus = document.activeElement?.dataset.case;
  const buttons = el('cases');
  buttons.replaceChildren(caseButton('stock', 'Stock', key));
  for (const id of ['partial','bridge','full']) {
    const c = plan.cases[id];
    const cleared = c.released + c.short;
    const btn = caseButton(id, '+' + cleared, key);
    btn.title = c.label + ' · ' + cleared + ' cleared · ' + c.released + ' eligible units';
    btn.setAttribute('aria-label', btn.title);
    buttons.append(btn);
  }
  text('impact', selected ? plan.ready + ' of ' + plan.total + ' ready · ' +
    (extra >= 0 ? '+' : '') + extra + ' orders vs. stock · ' + selected.held + ' held by QA · ' +
    selected.short + ' short dated' : 'Try a release quantity. These are simulated receipts, never real stock.');
  const detail = el('inspectionRows');
  detail.replaceChildren(caseButton('pending','Hold all', key), caseButton('short','Test short date', key));
  if (focus) document.querySelector('[data-case="' + focus + '"]')?.focus({preventScroll:true});
  if (selected) {
    detail.append(node('div', selected.label + ' · ' + selected.shipment));
    for (const lot of selected.lots) {
      detail.append(node('div', lot.lot + ' · ' + lot.units + ' units · ' + lot.inspection + ' · expires ' + lot.expires));
    }
  } else {
    detail.append(node('div', 'Choose a scenario to see its lot dates and inspection decisions.'));
  }
}

function renderReadiness() {
  const plan = el('planArea').closest('section').hidden ? baseline : current;
  text('ready', fmt(plan.ready));
  text('readyNote', (plan.total ? (100 * plan.ready / plan.total).toFixed(1) + '% ready' : 'No orders due') +
    (plan.scenario === 'stock' ? ' · stock only' : ' · SIMULATION'));
}

function renderPlan(plan) {
  current = plan;
  text('total', fmt(plan.total));
  text('basketCount', fmt(plan.baskets) + ' baskets still to ship');
  const earlier = plan.orders.filter(o => o.due < plan.day).length;
  text('earlier', fmt(earlier) + ' due before ' + dayLabel(plan.day) + '.');
  renderReadiness();
  renderDecision(plan);
  renderSimulator(plan);
  renderMaterials(plan);
  filter = plan.waiting ? 'waiting' : 'ready';
  page = 0;
  el('search').value = '';
  renderQueue();
  for (const id of ['planArea','queue','gaps']) el(id).hidden = false;
  document.querySelector('.action').style.visibility = '';
}

let planVersion = 0;
async function preview(key) {
  const version = ++planVersion;
  const base = baseline;
  current = null;
  text('status','');
  text('impact','Calculating an inspection scenario…');
  text('ready','–');
  text('readyNote','Calculating preview');
  for (const id of ['queue','gaps','inspections']) el(id).hidden = true;
  document.querySelector('.action').style.visibility = 'hidden';
  try {
    const plan = key === 'stock' ? base :
      await read('plan?' + new URLSearchParams({shipDate:base.day,scenario:key}));
    if (version !== planVersion) return;
    if (plan.day !== base.day || plan.scenario !== key) throw Error('Mismatched plan');
    renderPlan(plan);
    el('inspections').hidden = false;
    text('status','');
  } catch (err) {
    if (version !== planVersion) return;
    renderPlan(base);
    el('inspections').hidden = false;
    el('status').className = 'fail';
    text('status', 'Preview failed. Showing confirmed stock only. ' + err.message);
  }
}

let pickVersion = 0;
async function pick(event) {
  if (event) event.preventDefault();
  const version = ++pickVersion;
  const shipDay = el('day');
  el('lot').className = '';
  if (shipDay.disabled) return;
  if (!shipDay.validity.valid) {
    text('lot', 'Choose a ship date on or after ' + shipDay.min + '.');
    return;
  }
  const day = shipDay.value;
  const part = el('item').value;
  text('lot','Checking available inventory…');
  try {
    const data = await read('lots/' + encodeURIComponent(part) + '?shipDate=' + day);
    if (version !== pickVersion) return;
    if (data.shipDate !== day || data.product !== part) throw Error('Mismatched lot');
    if (!data.lot) {
      el('lot').className = 'problem';
      text('lot', 'Hold this pick. Verify the missing lot number for inventory record ' + data.inventoryId + '.');
      return;
    }
    text('lot', data.available + ' ' + data.unit + ' available from lot ' + data.lot +
      '. Expires ' + data.expires + ' (' + data.remainingDays + ' days after shipment).');
  } catch (err) {
    if (version !== pickVersion) return;
    el('lot').className = 'problem';
    text('lot', err.status === 404 && err.message === 'no_eligible_lot'
      ? 'Hold this pick. No available lot meets the shelf-life requirement.' : 'Lot lookup failed. ' + err.message);
  }
}

function holdDetails(group, day) {
  const details = node('details');
  const list = node('ul');
  details.append(node('summary',group.name), list);
  let loading = false;
  details.addEventListener('toggle', async () => {
    if (!details.open || loading) return;
    loading = true;
    list.textContent = 'Loading held lots…';
    try {
      const lots = await read('holds/' + encodeURIComponent(group.item) + '?shipDate=' + day);
      if (!details.isConnected || day !== el('day').value) return;
      list.replaceChildren();
      for (const stock of lots) {
        const label = stock.lot ? 'Lot ' + stock.lot : 'Check stock record ' + stock.inventoryId;
        list.append(node('li', label + ' · expires ' + stock.expires + ' · ' + stock.available + ' ' + stock.unit));
      }
      if (!lots.length) list.textContent = 'No lots currently on hold.';
    } catch {
      list.textContent = 'Could not load held lots. Close and reopen to retry.';
    } finally {
      loading = false;
    }
  });
  return details;
}

function renderInventory(brief, plan) {
  const buckets = plan.inventory;
  const total = Object.values(buckets).reduce((a,b) => a + b, 0);
  const held = brief.holds.reduce((a,b) => a + b.units, 0);
  const lots = brief.holds.reduce((a,b) => a + b.lots, 0);
  const share = total ? (100 * held / total).toFixed(1) + '% of stock' : 'No available units';
  text('holdUnits',fmt(held));
  text('holdMetric', lots + ' lots · ' + share);
  text('hold',fmt(held) + ' available units miss the shipment window on ' + brief.shipDate + '. Set these aside for review.');
  el('holds').replaceChildren();
  for (const h of brief.holds) tableRow(el('holds'), [holdDetails(h, brief.shipDate), h.lots, fmt(h.units)]);
  el('bands').replaceChildren();
  for (const [name,kind] of [['Eligible',''],['Short dated','hold'],['Expired','expired'],['Check label','hold']]) {
    if (name === 'Check label' && !buckets[name]) continue;
    const quantity = buckets[name] || 0;
    const block = node('div');
    const label = node('div',undefined,'bar');
    label.append(node('span',name),node('strong',fmt(quantity)));
    const scale = node('div',undefined,'scale');
    const bar = node('i',undefined,kind);
    bar.style.width = (total ? 100 * quantity / total : 0) + '%';
    scale.append(bar);
    block.append(label,scale);
    el('bands').append(block);
  }
  text('cutoff','Ship ' + brief.shipDate + ' · First acceptable expiry ' + plan.firstExpiry +
    '. Reserved stock is excluded. Simulations never change this view.');
}


let supplierVersion = 0;
async function showSuppliers(suppliers) {
  const version = ++supplierVersion;
  text('call','Reading six native Business KPIs…');
  el('supplierRows').replaceChildren();
  const ranked = await Promise.all(suppliers.map(async s => {
    try {
      return {...s, rate: await nativeValue('PackingOTD' + s.code.replace('-', ''))};
    } catch {
      return {...s, rate:null};
    }
  }));
  if (version !== supplierVersion) return;
  ranked.sort((a,b) => (a.rate ?? Infinity) - (b.rate ?? Infinity) || a.code.localeCompare(b.code));
  supplierStats = ranked;
  showTrackRecord();
  if (!ranked.length) text('call','No due purchase orders.');
  else if (ranked.some(s => s.rate === null)) {
    text('call','Supplier ranking incomplete. Review missed orders while KPI data is unavailable.');
  } else {
    const first = ranked[0];
    text('call', first.name + ' has the lowest historical PO rate. ' + (first.due - first.onTime) +
      ' orders missed the deadline, but only ' + first.openOrders + ' are still short.');
  }
  for (const s of ranked) {
    const name = node('span',s.name);
    name.append(node('small',s.code));
    const rate = node('span', 'KPI unavailable');
    if (s.rate !== null) {
      rate.textContent = s.rate.toFixed(1) + '%';
      const meter = node('meter');
      meter.min = 0;
      meter.max = 100;
      meter.value = s.rate;
      meter.setAttribute('aria-label',s.name + ' on-time delivery rate');
      rate.append(meter);
    }
    const promises = s.commitments;
    tableRow(el('supplierRows'), [name, s.onTime + ' / ' + s.due, rate, s.split,
      promises.onTime + ' / ' + promises.due, s.openOrders, fmt(s.missing)]);
  }
}

function issueCard(issue) {
  const card = node('div',undefined,'issue');
  const link = node('a', issue.id + ' ↗');
  link.href = '/api/SC/scdata/v1/issues/' + encodeURIComponent(issue.id);
  link.target = '_blank';
  link.rel = 'noopener';
  card.append(node('strong',issue.status + ' · '), link, node('p',issue.text));
  return card;
}

function renderReadings(data) {
  const live = data.weather?.source === 'Open-Meteo';
  const r = data.weather;
  const stale = live && data.stale;
  text('rh', r ? r.rh + '%' : '–');
  text('rhNote', !r ? 'No reading' : !live ? 'Demo replay' : stale ? 'Stale · check feed'
      : r.rh >= 75 ? 'Inspect receiving doors' : 'Below 75% threshold');
  el('weather').classList.toggle('stale', Boolean(stale));
  text('weather', r ? (stale ? 'Stale observation · ' : '') +
    r.rh + '% outdoor RH · ' + r.source + ' · ' + r.time + ' UTC' : 'No weather observation received yet.');
  text('peak','');
  el('replay').hidden = !(live && data.replay);
  if (data.replay) text('replay','Demo replay: ' + data.replay.rh + '% at ' + data.replay.time + ' UTC');
  el('issues').replaceChildren(...data.issues.map(issueCard));
  if (!data.issues.length) text('issues','No investigations have been created.');
}

let weatherVersion = 0, nextAlert = null, shown = 0;
function showOpen(queue, append) {
  if (!append) {
    el('openIssues').replaceChildren();
    shown = 0;
  }
  shown += queue.issues.length;
  el('openIssues').append(...queue.issues.map(issueCard));
  nextAlert = queue.next;
  el('openBadge').hidden = !queue.total;
  text('openBadge',queue.total);
  text('alertNote',queue.total ? 'Showing ' + shown + ' of ' + queue.total + ' unresolved live issues.' :
    'No unresolved live issues. Demo observations appear in recent activity.');
  el('moreIssues').hidden = !nextAlert;
  el('moreIssues').disabled = false;
  text('moreIssues','Show next 10');
}

async function refreshWeather() {
  const version = ++weatherVersion;
  nextAlert = null;
  el('moreIssues').disabled = true;
  const [readings,alerts] = await Promise.allSettled([read('readings'),read('alerts')]);
  if (version !== weatherVersion) return;
  if (alerts.status === 'fulfilled' && Array.isArray(alerts.value?.issues)) showOpen(alerts.value, false);
  else {
    el('openBadge').hidden = true;
    el('moreIssues').hidden = true;
    el('openIssues').replaceChildren();
    text('alertNote','Open issues unavailable. Refresh to retry.');
  }
  if (readings.status === 'rejected' || !Array.isArray(readings.value?.issues)) {
    text('rh','–');
    text('rhNote','Feed unavailable');
    text('weather','Could not refresh readings. Check the weather service.');
    text('peak','');
    el('replay').hidden = true;
    text('issues','Recent issues unavailable.');
    return;
  }
  renderReadings(readings.value);
  if (readings.value.weather?.source !== 'Open-Meteo') return;
  try {
    const peak = await nativeValue('PackingHumidityPeak');
    if (version === weatherVersion) text('peak','Peak across live observations ' + peak + '%');
  } catch {
    if (version === weatherVersion) text('peak','Live peak unavailable');
  }
}

el('moreIssues').addEventListener('click',async () => {
  if (!nextAlert) return;
  const version = weatherVersion;
  el('moreIssues').disabled = true;
  try {
    const result = await read('alerts?after=' + encodeURIComponent(nextAlert));
    if (version === weatherVersion) showOpen(result,true);
  } catch {
    if (version === weatherVersion) {
      text('moreIssues','Load failed · retry');
      el('moreIssues').disabled = false;
    }
  }
});
setInterval(() => { if (!document.hidden) refreshWeather(); }, 60000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshWeather(); });

function resetPlan() {
  ++planVersion;
  ++pickVersion;
  current = baseline = null;
  el('planArea').hidden = true;
  el('inspections').open = el('evidence').open = false;
  el('holds').replaceChildren();
  el('bands').replaceChildren();
  for (const id of ['total','ready','holdUnits']) text(id,'–');
  for (const id of ['basketCount','readyNote','holdMetric','hold','cutoff','lot']) text(id,'');
}

async function loadDay(initial) {
  resetPlan();
  const version = planVersion;
  const date = el('day');
  if (!date.validity.valid) {
    el('status').className = 'fail';
    text('status','Choose a ship date on or after ' + date.min + '.');
    text('lot',el('status').textContent);
    return;
  }
  const day = date.value;
  el('status').className = 'busy';
  text('status','Checking orders and shelf life…');
  pick();
  try {
    const [brief,plan] = await Promise.all([
      initial?.shipDate === day ? initial : read('brief?shipDate=' + day), read('plan?shipDate=' + day)
    ]);
    if (version !== planVersion) return;
    if (brief.shipDate !== day || plan.day !== day || plan.scenario !== 'stock') throw Error('Mismatched dates');
    baseline = plan;
    el('inspections').hidden = false;
    renderInventory(brief,plan);
    renderPlan(plan);
    text('status','');
  } catch (err) {
    if (version !== planVersion) return;
    resetPlan();
    el('status').className = 'fail';
    text('status','Could not calculate this plan. Refresh to retry. ' + err.message);
  }
}

let loadVersion = 0;
async function load() {
  const version = ++loadVersion;
  ++supplierVersion;
  supplierStats = null;
  resetPlan();
  el('day').disabled = true;
  el('status').className = 'busy';
  text('status','Refreshing warehouse data…');
  el('supplierRows').replaceChildren();
  text('call','Loading receipt history…');
  refreshWeather();
  try {
    const brief = await read('brief');
    if (version !== loadVersion) return;
    text('snapshot','Inventory & orders as of ' + dayLabel(brief.day) + ' · ' + brief.warehouse.id);
    el('day').min = brief.day;
    if (!el('day').value) el('day').value = brief.defaultDay;
    el('day').disabled = false;
    const item = el('item').value || 'PART006';
    el('item').replaceChildren();
    for (const [id,name] of Object.entries(brief.items).sort()) el('item').add(new Option(name + ' · ' + id,id));
    el('item').value = item;
    showSuppliers(brief.suppliers);
    await loadDay(brief);
  } catch (err) {
    if (version !== loadVersion) return;
    text('call','History unavailable.');
    text('snapshot','Snapshot unavailable');
    text('lot','Refresh the warehouse before choosing a lot.');
    el('status').className = 'fail';
    text('status','Could not load the warehouse. Refresh to retry. ' + err.message);
  }
}

el('pick').addEventListener('submit',pick);
el('item').addEventListener('change',() => pick());
el('day').addEventListener('change',() => loadDay());
el('refresh').addEventListener('click',load);
load();
