'use strict';

const el = id => document.getElementById(id);
const fmt = n => n.toLocaleString('en-US');
const dollars = new Intl.NumberFormat('en-US', {style:'currency', currency:'USD'});
const money = cents => dollars.format(cents / 100);
const signed = value => (value > 0 ? '+' : '') + value;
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

let trafficVersion = 0;
function showView() {
  const key = location.hash.slice(1);
  const view = ['decisions','inventory','suppliers','humidity','interfaces'].includes(key) ? key : 'dispatch';
  for (const section of document.querySelectorAll('[data-view]')) section.hidden = section.dataset.view !== view;
  for (const a of document.querySelectorAll('nav a')) {
    if (a.hash === '#' + view) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  }
  text('title', {dispatch:'Dispatch plan', decisions:'Decision center', inventory:'Inventory & picking',
                 suppliers:'Supplier history',humidity:'Humidity watch',interfaces:'Production messages'}[view]);
  if (view === 'interfaces') refreshTraffic();
  el('metrics').hidden = document.querySelector('.headline .controls').hidden = view === 'decisions';
  if (view === 'decisions') refreshDecisions();
  if (baseline) renderReadiness();
  window.scrollTo(0, 0);
}
window.addEventListener('hashchange', showView);
let baseline, current, supplierStats;
let filter = 'waiting', page = 0;
const pageSize = 8;

const inboundLines = m => [...m.inbound, ...m.alternatives];

// Match the report's single-choice slicer. Only the selected plan is requested from SCO.
const monday = '2026-12-14';
const reportPlans = [
  [monday, 'stock', 'Stock only'],
  [monday, 'pending', 'Hold all'],
  [monday, 'partial', 'Release 49'],
  [monday, 'bridge', 'Release 50'],
  [monday, 'short', '50, one short dated'],
  [monday, 'full', 'Release 440'],
  ['2026-12-23', 'stock', 'Stock only'],
  ['2026-12-23', 'full', 'Release 440'],
  ['2026-12-29', 'stock', 'Stock only'],
  ['2026-12-29', 'line:b78908ef-5515-4f50-949d-a0eedda86a21-10:460', 'Release 460 cookies']
].map(([day, key, label], i) => ({day, key, label, id:String(i + 1).padStart(2, '0')}));
for (const p of reportPlans) {
  el('reportPlan').add(new Option(p.id + ' · ' + p.day.slice(-2) + ' Dec · ' + p.label, p.id));
}

function metric(label, value, display=fmt(value), id) {
  const block = node('div');
  const number = node('data', display);
  number.value = value;
  if (id) number.id = id;
  const dd = node('dd');
  dd.append(number);
  block.append(node('dt',label), dd);
  return block;
}

function renderReportPlan(plan) {
  const choice = !plan.protection && reportPlans.find(p => p.day === plan.day && p.key === plan.scenario);
  const part = plan.materials.find(m => m.item === (plan.day === '2026-12-29' ? 'PART003' : 'PART001'));
  const summary = el('reportSummary');
  summary.hidden = !choice || !part;
  el('reportPlan').value = summary.dataset.plan = summary.hidden ? '' : choice.id;
  if (summary.hidden) return;
  const delta = plan.changes;
  const net = delta?.netReadyCents ?? 0;
  const receipt = plan.cases[plan.scenario];
  el('planMetrics').replaceChildren(
    metric('Ready',plan.ready,fmt(plan.ready),'factReady'),
    metric('Waiting',plan.waiting,fmt(plan.waiting),'factWaiting'),
    metric('Newly ready',delta?.newlyReady ?? 0,undefined,'factJoined'),
    metric('Back to waiting',delta?.backToWaiting ?? 0,undefined,'factDropped'),
    metric('Ready value change',net,(net > 0 ? '+' : '') + money(net),'factCents'));
  const facts = el('planFacts');
  facts.replaceChildren(part.name + ' · ' + part.item + ' · ' + fmt(part.demand) + ' needed · ' +
    fmt(part.available) + ' on hand');
  for (const [key,value,label] of [['Released',part.added,'eligible from receipt'],
      ['Held',receipt?.held ?? 0,'held'], ['Short',receipt?.short ?? 0,'short dated']]) {
    const quantity = node('data', fmt(value));
    quantity.id = 'fact' + key;
    quantity.value = value;
    facts.append(' · ', quantity, ' ' + label);
  }
  facts.append(' · Gap ' + fmt(part.gap) + ' · First eligible expiry ', node('time',plan.firstExpiry));
}

function applyReportPlan(choice) {
  const key = choice.key;
  const line = key.startsWith('line:') ? key.split(':')[1] : baseline.cases[key]?.line;
  const select = el('line');
  if (key === 'stock') populateLines(baseline);
  else if (line && [...select.options].some(option => option.value === line)) {
    selectedLine = select.value = line;
  } else {
    renderPlan(baseline);
    el('status').className = 'fail';
    text('status','The report line is unavailable. Showing stock only.');
    return;
  }
  return preview(key);
}

el('reportPlan').addEventListener('change', () => {
  const choice = reportPlans.find(p => p.id === el('reportPlan').value);
  if (!choice) return;
  if (baseline?.day === choice.day) return applyReportPlan(choice);
  el('day').value = choice.day;
  return loadDay(null, choice);
});

function inboundEvidence(shipments) {
  const list = node('div');
  for (const r of shipments) {
    const block = node('div', undefined, 'evidence-row');
    block.append(node('strong', r.name + ' · ' + r.supplier + (r.overdue ? ' · overdue at snapshot' : ' · confirm arrival')),
      node('p', fmt(r.units) + ' × ' + r.item + ' of ' + fmt(r.shipmentUnits) + ' units on shipment'),
      node('p', 'Committed ' + dayLabel(r.committed) + (r.eta ? ' · Reported ETA ' + dayLabel(r.eta) : '')),
      node('p', 'PO ' + r.po), node('p', 'Shipment line ' + r.line));
    list.append(block);
  }
  return list;
}

function nextLines(plan) {
  const gap = plan?.materials.find(m => m.gap > 0);
  // A simulated delivery is already at the dock. Its held units are not a second delivery.
  return gap ? inboundLines(gap).filter(r => r.line !== plan.cases[plan.scenario]?.line) : [];
}

function showTrackRecord() {
  const link = el('trackRecord');
  const inbound = nextLines(current)[0];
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
  const simulated = plan.cases[plan.scenario];
  const part = gap || simulated || baseline.materials[0];
  const lines = nextLines(plan);
  const shipment = lines[0];
  const count = plan.waiting;
  text('waiting', count ? fmt(count) + (count === 1 ? ' order waiting' : ' orders waiting') : 'No orders waiting');
  el('waiting').classList.toggle('ok', count === 0);
  text('waitingValue', money(plan.waitingCents));
  text('balanceNote', 'waiting · ' + money(plan.totalCents) + ' unshipped' + (simulated ? ' · preview' : ''));
  text('priority', shipment ? (simulated ? 'Next call in preview' : 'First call') : gap ? 'Material shortfall' : 'Allocation check');
  text('priorityTitle', shipment ? 'Call ' + shipment.name : gap ? 'Source ' + gap.name :
    plan.total ? (plan.scenario === 'stock' ? 'All orders covered' : 'All orders covered in this preview') : 'No orders due');
  const shortage = plan.materials.filter(m => m.gap > 0);
  let message = plan.total ? 'Every due order has enough eligible material.' : 'Select a later ship date.';
  if (gap) {
    message = 'Need ' + fmt(gap.gap) + ' more ' + gap.name + '. ';
    if (shipment) {
      message += 'No receipt for the ' + fmt(shipment.units) + ' units ' +
        (shipment.overdue ? 'promised by ' : 'due by ') + dayLabel(shipment.committed) + '. ';
    } else message += 'No other line is promised by dispatch. ';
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
  el('inbound').replaceChildren(inboundEvidence(lines));
  el('evidence').querySelector('summary').textContent =
    'View ' + lines.length + (lines.length === 1 ? ' inbound line' : ' inbound lines') + ' & purchase orders';
}

function renderMaterials(plan) {
  const table = node('table');
  tableRow(table, ['Component','Demand','On hand','Preview +','Gap','Inbound by dispatch'], 'th');
  for (const m of plan.materials) {
    const cell = node('div', '—');
    const lines = inboundLines(m);
    if (lines.length) {
      const details = node('details');
      details.append(node('summary', lines.length + ' lines · ' + m.inbound.length + ' overdue'), inboundEvidence(lines));
      cell.replaceChildren(details);
    }
    tableRow(table, [m.name + ' · ' + m.item, fmt(m.demand), fmt(m.available), fmt(m.added), fmt(m.gap), cell]);
  }
  const box = node('div', undefined, 'scroll');
  box.append(table);
  el('materials').replaceChildren(node('p',
    'Demand covers unshipped balances through this date. Gaps compare all demand with stock plus accepted preview units. Listed lines were in transit on the snapshot date and promised by dispatch. Verify actual receipt and quality before use.'), box);
}

function explainOrder(order) {
  const panel = node('div', undefined, 'proof');
  panel.append(node('strong', order.order + ' · ' + order.customer),
    node('p', 'Ship by ' + dayLabel(order.due) + ' · Requested delivery ' + dayLabel(order.requested)));
  panel.append(node('p', money(order.valueCents) + ' remaining order value'));
  if (order.previousMissing) {
    const before = Object.entries(order.previousMissing);
    panel.append(node('strong', before.length ? 'Newly ready · previously missing ' +
      before.map(([part,n]) => n + ' × ' + current.products[part]).join(', ') :
      current.protection ? 'Back to waiting · higher-priority orders now use stock this order needed.' :
        'Back to waiting · earlier orders now consume stock this order needed.'));
  }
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
    if (order.picks.some(p => !p.simulated && p.expires === current.firstExpiry)) {
      panel.append(node('strong','Last eligible ship day for a physical lot. Recheck the plan if shipping slips by one day.'));
    }
  }
  return panel;
}

function renderQueue() {
  if (!current) return;
  const term = el('search').value.trim().toLowerCase();
  const matching = current.orders.filter(order => {
    const status = Object.keys(order.missing).length ? 'waiting' : 'ready';
    const change = order.previousMissing ? (status === 'waiting' ? 'backToWaiting' : 'newlyReady') : 'unchanged';
    return (filter === 'all' || status === filter || change === filter) &&
      (order.order + ' ' + order.customer).toLowerCase().includes(term);
  });
  const total = matching.length;
  const start = page * pageSize;
  for (const button of el('filters').children) {
    const key = button.dataset.filter;
    button.setAttribute('aria-pressed', String(filter === key));
    button.textContent = key[0].toUpperCase() + key.slice(1) + ' ' + (key === 'all' ? current.total : current[key]);
  }
  const changes = current.changes;
  el('changes').hidden = !changes;
  if (changes) {
    const labels = {newlyReady: 'Newly ready', backToWaiting: 'Back to waiting', unchanged:'Unchanged'};
    const unchanged = current.total - changes.newlyReady - changes.backToWaiting;
    for (const button of el('changeFilters').children) {
      const key = button.dataset.filter;
      const count = key === 'unchanged' ? unchanged : changes[key];
      button.setAttribute('aria-pressed', String(filter === key));
      button.textContent = labels[key] + ' ' + count;
      button.disabled = !count;
    }
    const amount = changes.netReadyCents;
    text('net', 'Ready value vs. stock  ' + (amount > 0 ? '+' : '') + money(amount));
  }
  const body = el('orders');
  body.replaceChildren();
  for (const order of matching.slice(start, start + pageSize)) {
    const amount = Object.values(order.baskets).reduce((a,b) => a + b,0);
    const blocked = Object.entries(order.missing);
    const row = node('details', undefined, blocked.length ? 'order' : 'order good');
    const summary = node('summary');
    const id = node('strong', order.order.slice(0,8) + ' · ' + order.customer);
    if (current.protection?.protectedOrders.includes(order.order)) id.append(node('small','Protected in preview'));
    if (order.previousMissing) id.append(node('small', blocked.length ? 'Back to waiting' : 'Newly ready'));
    summary.append(id,
      node('span','Due ' + dayLabel(order.due)), node('span', amount + (amount === 1 ? ' basket' : ' baskets') + ' · ' + money(order.valueCents)),
      node('span', blocked.length ? blocked.map(([part,n]) => n + ' × ' + current.products[part]).join(' · ') : current.scenario === 'stock' ? 'Ready to pack' : 'Ready in preview'));
    row.append(summary, explainOrder(order));
    body.append(row);
  }
  if (!total) body.append(node('p', 'No orders match this view.', 'empty'));
  text('pageNote', total ? (start + 1) + '–' + Math.min(total,start + pageSize) + ' of ' + total : '0 orders');
  el('prev').disabled = page === 0;
  el('next').disabled = start + pageSize >= total;
}

function applyFilter(event) {
  if (event.target.dataset.filter) {
    filter = event.target.dataset.filter;
    page = 0;
    renderQueue();
  }
}
el('filters').addEventListener('click', applyFilter);
el('changeFilters').addEventListener('click', applyFilter);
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

let selectedLine;

function populateLines(plan) {
  const select = el('line');
  select.replaceChildren();
  for (const m of plan.materials.filter(m => m.gap)) {
    const group = node('optgroup');
    group.label = m.name + ' · need ' + fmt(m.gap);
    for (const r of inboundLines(m)) {
      const timing = r.overdue ? 'overdue' : 'due ' + r.committed.slice(5);
      const option = new Option(m.name + ' · ' + r.supplier + ' · ' + fmt(r.units) + ' · ' + timing +
        ' · ' + r.line.slice(0,8), r.line);
      group.append(option);
    }
    if (group.childElementCount) select.append(group);
  }
  selectedLine = select.value;
}

function renderSimulator(plan) {
  const key = plan.scenario;
  const selected = plan.cases[key];
  const source = baseline.materials.find(m => inboundLines(m).some(r => r.line === selectedLine));
  const line = source && inboundLines(source).find(r => r.line === selectedLine);
  text('mode', selected ? 'Preview · no writes' : 'Stock only');
  el('mode').classList.toggle('on', Boolean(selected));
  const buttons = el('cases');
  const detail = el('inspectionRows');
  const focus = document.activeElement?.dataset.case;
  buttons.replaceChildren();
  detail.replaceChildren();
  el('line').hidden = el('inspections').hidden = !line;
  if (!line) {
    text('simTitle', 'No receipt to test');
    text('simPart', plan.waiting ? 'No shipment for a short item is promised by this date.' : 'No material shortfall.');
    text('impact', 'Select another ship date to review the inbound queue.');
    return;
  }
  const sample = plan.cases.bridge.line === line.line;
  const gap = Math.min(line.units, source.gap);
  text('simTitle', 'What if this line clears QA?');
  text('simPart', line.name + ' · ' + fmt(line.units) + ' of ' + fmt(line.shipmentUnits) +
    ' units on shipment ' + line.shipment.slice(0,8));
  el('units').max = line.units;
  el('units').value = selected ? (selected.released + selected.short || gap) : gap;
  text('assumptions', 'Custom quantity assumes expiry on ' + plan.firstExpiry +
    '. Remaining units stay on hold. Only one line is tested at a time.');
  const options = new Map([[gap, 'line:' + line.line + ':' + gap],
                           [line.units, 'line:' + line.line + ':' + line.units]]);
  if (sample) {
    for (const id of ['partial','bridge','full']) {
      const c = plan.cases[id];
      options.set(c.released + c.short, id);
    }
    detail.append(caseButton('pending','Hold all', key), caseButton('short','Test short date', key));
  }
  buttons.append(caseButton('stock', 'Stock', key));
  for (const [qty,id] of [...options].sort(([a],[b]) => a-b)) {
    const btn = caseButton(id, '+' + qty, key);
    btn.title = plan.cases[id]?.label || 'Assume ' + qty + ' eligible units';
    btn.setAttribute('aria-label', 'Preview ' + qty + ' units · ' + btn.title);
    buttons.append(btn);
  }
  if (focus) [...document.querySelectorAll('[data-case]')].find(b => b.dataset.case === focus)?.focus({preventScroll:true});
  if (selected) {
    const delta = plan.changes.newlyReady - plan.changes.backToWaiting;
    text('impact', (key.startsWith('line:') ? 'Custom' : 'Sample') + ' · ' + selected.released + ' eligible · ' +
      plan.ready + ' of ' + plan.total + ' ready · ' + signed(delta) + ' orders vs. stock · ' +
      selected.held + ' held by QA · ' + selected.short + ' short dated');
    detail.append(node('div', selected.label + ' · ' + selected.line));
    for (const lot of selected.lots) {
      detail.append(node('div', lot.lot + ' · ' + lot.units + ' units · ' + lot.inspection +
        (lot.expires ? ' · expires ' + lot.expires : '')));
    }
  } else {
    text('impact', 'Try +' + gap + (gap < source.gap ? ' toward the ' + fmt(source.gap) + '-unit shortage.' :
      ' to cover the shortfall.') + ' No stock is changed.');
    detail.append(node('div', 'Shipment line ' + line.line));
  }
}

el('line').addEventListener('change', () => {
  selectedLine = el('line').value;
  preview('stock');
});
el('release').addEventListener('submit', event => {
  event.preventDefault();
  if (selectedLine && el('units').validity.valid) preview('line:' + selectedLine + ':' + el('units').valueAsNumber);
});

function renderReadiness() {
  const plan = el('planArea').closest('section').hidden ? baseline : current;
  if (!plan) {
    text('ready','–');
    text('readyNote','Calculating preview');
    return;
  }
  text('ready', fmt(plan.ready));
  text('readyNote', (plan.total ? (100 * plan.ready / plan.total).toFixed(1) + '% ready' : 'No orders due') +
    (plan.scenario === 'stock' ? ' · stock only' : ' · SIMULATION'));
}

function showChangedOrder(id) {
  filter = 'all';
  page = 0;
  el('search').value = id;
  renderQueue();
  const row = el('orders').querySelector('details');
  row.open = true;
  row.querySelector('summary').focus();
}

function movementList(title, rows) {
  const group = node('details');
  const amount = rows.reduce((sum,r) => sum + r.valueCents, 0);
  group.append(node('summary', title + ' · ' + rows.length + ' · ' + money(amount)));
  const box = node('div', undefined, 'movement');
  for (const r of rows) {
    const button = node('button', r.order.slice(0,8) + ' · ' + r.customer + ' · ' + money(r.valueCents));
    button.append(node('small', 'Ship by ' + dayLabel(r.due) + ' · View order →'));
    button.addEventListener('click', () => showChangedOrder(r.order));
    box.append(button);
  }
  group.append(box);
  group.open = rows.length > 0 && rows.length <= 3;
  return group;
}

function updateSelection() {
  const n = el('keepList').querySelectorAll(':checked').length;
  el('keepSelected').disabled = !n || n > 16;
  text('keepSelected', n > 16 ? 'Select up to 16 orders' : 'Preview selected (' + n + ')');
}

function renderProtection(plan, selection) {
  const info = plan.protection;
  const panel = el('protection');
  text('sequence', info ? 'Protected orders first, then earliest commitment.' : 'Earliest commitment first.');
  panel.hidden = !info && !plan.changes?.backToWaiting;
  panel.open = Boolean(info);
  for (const id of ['keepList','keepResult','keepMoves']) el(id).replaceChildren();
  el('keepChoices').open = false;
  if (panel.hidden) return;
  const lookup = new Map(plan.orders.map(o => [o.order,o]));
  const candidates = info ? info.displaced.map(id => lookup.get(id)) :
    plan.orders.filter(o => o.previousMissing && Object.keys(o.missing).length);
  const held = new Set(info?.protectedOrders);
  const first = candidates[0].order;
  const original = plan.ready - plan.changes.newlyReady + plan.changes.backToWaiting;
  text('protectTitle', info ? 'Priority preview · ' + held.size + ' protected · ' +
    plan.changes.backToWaiting + ' from the original list now waiting' :
    'Review ' + candidates.length + (candidates.length === 1 ? ' displaced order' : ' displaced orders') + ' · Try protecting a commitment');
  text('protectHint', 'Assume selected orders were promised to customers. They go first. Everyone else stays in queue order. This preview reserves nothing.');
  text('keepFirst', 'Keep ' + first.slice(0,8));
  text('keepDisplaced', 'Keep displaced (' + candidates.length + ')');
  text('keepReady', 'Keep original list (' + original + ')');
  for (const [id,key] of [['keepFirst',first],['keepDisplaced','displaced'],['keepReady','ready'],['keepDefault','']]) {
    const button = el(id);
    button.setAttribute('aria-pressed', String(selection === key));
    button.onclick = () => preview(plan.scenario, key);
  }
  for (const r of candidates) {
    const label = node('label');
    const input = node('input');
    input.type = 'checkbox';
    input.value = r.order;
    input.checked = selection !== 'ready' && held.has(r.order);
    const desc = node('span',r.order.slice(0,8) + ' · ' + r.customer);
    desc.append(node('small',dayLabel(r.due) + ' · ' + money(r.valueCents)));
    label.append(input,desc);
    el('keepList').append(label);
  }
  updateSelection();
  if (!info) return;
  const out = info.movedOut.map(id => lookup.get(id));
  const added = info.movedIn.map(id => lookup.get(id));
  const difference = plan.readyCents - info.defaultReadyCents;
  const result = el('keepResult');
  result.append(node('strong', 'Same receipt vs. default priority · ' + info.defaultReady + ' → ' + plan.ready + ' ready · ' +
    (difference > 0 ? '+' : '') + money(difference) + ' in ready order value'));
  const latest = candidates.filter(o => held.has(o.order)).map(o => o.due).sort().at(-1);
  const earlier = out.filter(o => o.due < latest);
  if (earlier.length) result.append(node('p', earlier.length + (earlier.length === 1 ? ' order due before ' :
    ' orders due before ') + dayLabel(latest) + (earlier.length === 1 ? ' now waits.' : ' now wait.') +
    ' Check those ship dates before confirming the switch.'));
  const lastDay = p => !p.simulated && p.expires === plan.firstExpiry;
  const atLimit = info.protectedOrders.filter(id => lookup.get(id).picks.some(lastDay));
  if (atLimit.length) {
    const warning = node('div', undefined, 'expiry-warning');
    const subject = held.size === 1 ? 'Order ' + atLimit[0].slice(0,8) :
      atLimit.length + ' of ' + held.size + ' protected orders';
    warning.append(node('strong', 'Last eligible ship day · ' + subject +
      (atLimit.length === 1 ? ' uses' : ' use') + ' stock expiring ' +
      dayLabel(plan.firstExpiry) + '. Recheck if dispatch slips.'));
    if (held.size === 1) {
      for (const p of lookup.get(atLimit[0]).picks.filter(lastDay)) {
        warning.append(node('div', p.units + ' × ' + plan.products[p.item] + ' · lot ' + p.lot.slice(0,8)));
      }
    }
    result.append(warning);
  }
  el('keepMoves').append(movementList('Now waiting',out),movementList('Now ready',added));
}
el('keepList').addEventListener('change',updateSelection);
el('keepSelected').addEventListener('click', () => {
  const ids = [...el('keepList').querySelectorAll(':checked')].map(input => input.value);
  preview(current.scenario,ids.join(','));
});

// Keep call outcomes separate from inventory, simulated receipts and server state.
const shiftCalls = new Map();

function renderHandoff(plan) {
  const receipt = plan.cases[plan.scenario];
  const lineId = receipt ? receipt.line : selectedLine;
  const gaps = baseline.materials.filter(m => m.gap);
  const line = gaps.flatMap(inboundLines).find(r => r.line === lineId);
  const source = el('snapshot').textContent;
  const formatGaps = rows => rows.map(m => fmt(m.gap) + ' × ' + m.name).join(', ');
  text('handoffTitle', 'Shift handoff · Ship date ' + dayLabel(plan.day));
  text('handoffSource', source);
  text('handoffGuard', (receipt ? 'SIMULATION' : 'SAMPLE STOCK') +
    ' · For review only. No stock reserved. This sheet does not authorize shipment.');
  text('handoffStock', 'Stock alone · ' + fmt(baseline.ready) + ' of ' + fmt(baseline.total) + ' ready · ' +
    fmt(baseline.waiting) + ' waiting (' + money(baseline.waitingCents) + '). ' +
    (gaps.length ? 'Short by ' + formatGaps(gaps) + '.' : plan.total ? 'No material gap.' : 'No orders due.'));

  const outcome = el('handoffOutcome'), followUp = el('handoffFollowUp');
  const key = line && JSON.stringify([source, plan.day, line.line]);
  const entry = shiftCalls.get(key);
  el('handoffCall').hidden = !line;
  outcome.value = entry?.outcome || 'pending';
  followUp.value = entry?.date || '';
  let incomplete = entry?.incomplete ?? false;
  text('handoffLine', line ? 'Selected line · ' + line.name + ' · PO ' + line.po.slice(0,8) +
    ' · shipment ' + line.shipment.slice(0,8) + ' · line ' + line.line.split('-').at(-1) + '. ' +
    fmt(line.units) + ' × ' + plan.products[line.item] + ' of ' + fmt(line.shipmentUnits) +
    ' units on the shipment. Promised ' + dayLabel(line.committed) + '.' :
    gaps.length ? 'No line selected. Check sourcing options for the stock gaps.' : 'No supplier call needed for this plan.');

  function updateCall() {
    const valid = !incomplete && followUp.validity.valid;
    followUp.classList.toggle('empty',valid && !followUp.value);
    el('clearFollowUp').hidden = valid && !followUp.value;
    el('handoffDownload').disabled = el('handoffPrint').disabled = !valid;
    if (!line) return text('handoffAction','');
    if (!valid) return text('handoffAction','Complete the next check date or clear it before sharing.');
    const date = followUp.value;
    const next = {
      pending:'Confirm quantity and arrival time.',
      waiting:'Follow up before committing to a customer.',
      expected:'Verify the receipt at the dock before counting units.',
      unavailable:'Escalate the gap and check alternatives. Exclude this line from commitments.'
    }[outcome.value];
    text('handoffAction', 'Call draft · ' + outcome.selectedOptions[0].textContent + '. ' +
      (date ? 'Next check ' + dayLabel(date) + '. ' : '') + next +
      (date > plan.day ? ' The check falls after dispatch. Escalate now.' : ''));
  }
  function recordCall(event) {
    if (event.target !== outcome) incomplete = !followUp.validity.valid;
    if (key) shiftCalls.set(key, {outcome:outcome.value, date:incomplete ? '' : followUp.value, incomplete});
    updateCall();
  }
  outcome.onchange = followUp.oninput = followUp.onchange = recordCall;
  el('clearFollowUp').onclick = event => { followUp.value = ''; recordCall(event); };
  updateCall();

  text('handoffReceipt', receipt ? 'Assumed inspection · ' + fmt(receipt.released) + ' eligible · ' +
    fmt(receipt.held) + ' held by QA · ' + fmt(receipt.short) + ' short dated. ' +
    'Confirm actual receipt and lot labels before release.' : plan.total ?
    'Check the actual receipt and QA clearance before adding inbound units.' : 'No picks to check.');
  const lastDay = plan.orders.filter(o => o.picks.some(p => !p.simulated && p.expires === plan.firstExpiry));
  text('handoffExpiry', plan.total ? 'Use lots expiring on or after ' + dayLabel(plan.firstExpiry) +
    ' (at least 22 days left). ' + (lastDay.length ? fmt(lastDay.length) +
    (lastDay.length === 1 ? ' order uses' : ' orders use') +
    ' physical stock at this limit. Recheck if dispatch slips.' : 'Hold shorter dates.') : '');

  const c = plan.changes, priority = plan.protection;
  const remaining = plan.materials.filter(m => m.gap);
  text('handoffDecision', c ? 'Preview vs. stock · ' + fmt(plan.ready) + ' ready · ' + fmt(plan.waiting) +
    ' waiting (' + money(plan.waitingCents) + '). ' + fmt(c.newlyReady) +
    ' newly ready · ' + fmt(c.backToWaiting) + ' back to waiting · ' + money(c.netReadyCents) +
    ' change in ready order value. ' + (remaining.length ? 'Still short by ' + formatGaps(remaining) + '.' :
    'Confirm all releases before packing.') : plan.total ?
    'Check unshipped balances against the current picking list.' : 'Select a later date to review orders.');
  text('handoffPriority', priority ? 'Same receipt vs. default priority · ' + fmt(priority.protectedOrders.length) +
    ' protected · ' + fmt(priority.defaultReady) + ' → ' + fmt(plan.ready) + ' ready · ' +
    money(plan.readyCents - priority.defaultReadyCents) + ' change in ready order value.' : '');
  const waiting = plan.orders.filter(o => Object.keys(o.missing).length);
  const displaced = waiting.filter(o => o.previousMissing);
  text('handoffReview', displaced.length || priority?.movedOut.length ?
    'Check earlier commitments and confirm any delays before switching.' :
    waiting.length ? 'Review the waiting queue before setting delivery dates.' : '');

  const orders = el('handoffOrders');
  orders.replaceChildren();
  function list(label, rows) {
    if (!rows.length) return;
    orders.append(node('h3', label + ' · ' + rows.length));
    const ul = node('ul');
    for (const row of rows) {
      ul.append(node('li', row.order.slice(0,8) + ' · ship by ' + dayLabel(row.due) + ' · ' + money(row.valueCents)));
    }
    orders.append(ul);
  }
  list('Back to waiting vs. stock', displaced);
  if (priority) {
    const byId = new Map(plan.orders.map(o => [o.order,o]));
    list('Now waiting vs. default priority', priority.movedOut.map(id => byId.get(id)));
    list('Now ready vs. default priority', priority.movedIn.map(id => byId.get(id)));
  }
  if (!priority && !displaced.length) list('First due in the waiting queue', waiting.slice(0,3));
  el('handoff').hidden = false;
}

el('handoffDownload').addEventListener('click', () => {
  const lines = [...el('handoffSheet').querySelectorAll('h2,h3,p,li')].map(row => row.textContent).filter(Boolean);
  const link = node('a');
  link.href = URL.createObjectURL(new Blob([lines.join('\r\n') + '\r\n'], {type:'text/plain;charset=utf-8'}));
  link.download = 'shift-handoff-' + current.day + '.txt';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
});
el('handoffPrint').addEventListener('click', () => {
  document.body.classList.add('print-handoff');
  try { window.print(); }
  finally { document.body.classList.remove('print-handoff'); }
});

function renderPlan(plan, selection='') {
  current = plan;
  setDecisionSource(plan, selection);
  text('total', fmt(plan.total));
  text('basketCount', fmt(plan.baskets) + ' baskets still to ship');
  const earlier = plan.orders.filter(o => o.due < plan.day).length;
  text('earlier', fmt(earlier) + ' due before ' + dayLabel(plan.day) + '.');
  renderReadiness();
  renderDecision(plan);
  renderSimulator(plan);
  renderReportPlan(plan);
  renderMaterials(plan);
  renderProtection(plan, selection);
  renderHandoff(plan);
  filter = plan.waiting ? 'waiting' : 'ready';
  page = 0;
  el('search').value = '';
  renderQueue();
  for (const id of ['planArea','queue','gaps']) el(id).hidden = false;
  document.querySelector('.action').style.visibility = '';
}

let planVersion = 0;
async function preview(key, protect='') {
  const version = ++planVersion;
  const base = baseline;
  const reviewing = protect || (current?.protection && current.scenario === key);
  current = null;
  setDecisionSource(null);
  el('status').className = '';
  text('status','');
  text('impact','Calculating an inspection scenario…');
  renderReadiness();
  for (const id of ['queue','gaps','inspections','reportSummary','handoff']) el(id).hidden = true;
  document.querySelector('.action').style.visibility = 'hidden';
  try {
    const params = new URLSearchParams({shipDate:base.day,scenario:key});
    if (protect) params.set('protect',protect);
    const plan = key === 'stock' ? base : await read('plan?' + params);
    if (version !== planVersion) return;
    if (plan.day !== base.day || plan.scenario !== key || Boolean(protect) !== Boolean(plan.protection)) throw Error('Mismatched plan');
    renderPlan(plan, protect);
    if (reviewing && !el('protection').hidden) {
      el('protectTitle').focus({preventScroll:true});
      el('protection').scrollIntoView({block:'start'});
    }
    text('status','');
  } catch (err) {
    if (version !== planVersion) return;
    renderPlan(base);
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
  const checks = el('labelChecks');
  checks.replaceChildren();
  if (plan.labelChecks.length) {
    checks.append(node('strong', 'Verify labels before picking'));
    for (const row of plan.labelChecks) {
      checks.append(node('p', row.product + ' · ' + fmt(row.available) + ' units · ' + row.inventoryId +
        (row.lot ? ' · missing expiry' : ' · missing lot number')));
    }
  }
  text('cutoff','Ship ' + brief.shipDate + ' · First acceptable expiry ' + plan.firstExpiry +
    '. Reserved stock is excluded. Simulations never change this view.');
}


let mondayPart, supplierTotals;
function renderSupplierReport() {
  const id = el('supplierChoice').value;
  const rows = supplierTotals.filter(s => !id || s.code === id);
  const sum = fn => rows.reduce((total, s) => total + fn(s), 0);
  function rate(label, kept, due) {
    const display = due ? (100 * kept / due).toFixed(1) + '%' : 'No due items';
    const block = metric(label, kept + '/' + due, display);
    block.append(node('small',fmt(kept) + ' of ' + fmt(due)));
    return block;
  }
  const kept = sum(s => s.commitments.onTime);
  const promises = sum(s => s.commitments.due);
  el('supplierSummary').replaceChildren(
    rate('POs on time',sum(s => s.onTime),sum(s => s.due)),
    rate('Shipments on time',kept,promises),
    metric('Split POs',sum(s => s.split)),
    metric('Incomplete POs',sum(s => s.openOrders)),
    metric('Missed promises',promises - kept));
  const body = el('supplierLines');
  body.replaceChildren();
  const lines = mondayPart ? inboundLines(mondayPart) : [];
  const first = lines.find(r => r.overdue);
  text('mondayPriority',first ? 'First call · ' + first.name + ' · Confirm ' + fmt(mondayPart.gap) +
    ' of ' + fmt(first.units) + ' packs on shipment ' + first.shipment.slice(0,8) + ' before release.' :
    mondayPart === undefined ? 'Checking Monday’s inbound lines…' :
    mondayPart ? 'No overdue candy cane line at the snapshot.' : 'Monday’s lines are unavailable. Refresh to retry.');
  for (const r of lines.filter(r => !id || r.supplier === id)) {
    tableRow(body,[node('span',r.overdue ? 'Call' : 'Check',r.overdue ? 'badge' : 'muted'),
      r.name,r.committed,r.shipment.slice(0,8),r.line.split('-').pop(),fmt(r.units),
      fmt(r.shipmentUnits),r.po.slice(0,8)]);
  }
  el('noLines').hidden = !mondayPart || !!body.rows.length;
  text('noLines','No open Monday candy cane lines for this selection. Try another supplier.');
}

async function rememberMonday(stock) {
  // The call list is tied to Monday even if the selected ship date changes while it loads.
  const refresh = loadVersion;
  const plan = await stock.catch(() => null);
  if (refresh !== loadVersion) return;
  if (plan?.day === monday && plan.scenario === 'stock') {
    mondayPart = plan.materials.find(m => m.item === 'PART001') ?? null;
  } else if (!mondayPart) mondayPart = null;
  renderSupplierReport();
}

el('supplierChoice').addEventListener('change',renderSupplierReport);
el('trackRecord').addEventListener('click', () => {
  const supplier = nextLines(current)[0]?.supplier;
  if (supplierTotals?.some(s => s.code === supplier)) {
    el('supplierChoice').value = supplier;
    renderSupplierReport();
  }
});

let supplierVersion = 0;
async function showSuppliers(suppliers) {
  const version = ++supplierVersion;
  supplierTotals = suppliers;
  const choice = el('supplierChoice');
  for (const row of suppliers) choice.add(new Option(row.name,row.code));
  choice.disabled = !suppliers.length;
  renderSupplierReport();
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
  card.dataset.issue = issue.id;
  const link = node('a', issue.id + ' ↗');
  link.href = '/api/SC/scdata/v1/issues/' + encodeURIComponent(issue.id);
  link.target = '_blank';
  link.rel = 'noopener';
  card.append(node('strong',issue.status + ' · '), link, node('p',issue.text));
  return card;
}

const causes = {
  network: ['Network', 'Check the connection and retry the weather feed.'],
  provider: ['Provider HTTP', 'Check the upstream service and request limits.'],
  invalid: ['Invalid data', 'Check units, warehouse coordinates and observation time.'],
  store: ['SCO processing', 'Review the SC production event log and weather cube.']
};

function renderPollHistory(history) {
  const panel = el('pollHistory'), log = el('pollLog'), rows = el('pollRows');
  panel.hidden = !history?.length;
  if (panel.hidden) {
    rows.replaceChildren();
    return;
  }
  text('pollLabel', 'Recent automatic polls · ' + history.length + ' shown, newest first');
  const requests = step => Number.isInteger(step) ? 'HTTP ' + step :
    step === 'ok' ? 'Fetched' : causes[step][0];
  const next = rows.cloneNode(false);
  for (const poll of [...history].reverse()) {
    const result = poll.outcome === 'success' ? node('strong','Success') :
      node('strong','Failed · ' + causes[poll.outcome][0],'warning');
    tableRow(next, [poll.at.slice(0,19).replace('T',' '), result,
      poll.tries?.length ? poll.tries.map(requests).join(' → ') : 'No request details']);
    next.lastChild.dataset.at = poll.at;
  }
  if (rows.isEqualNode(next)) return;
  // Preserve the visible poll when an automatic refresh adds rows above it.
  const anchor = log.scrollTop && [...rows.children].find(r => r.offsetTop + r.offsetHeight > log.scrollTop);
  const offset = anchor && anchor.offsetTop - log.scrollTop;
  rows.replaceChildren(...next.children);
  const restored = anchor && [...rows.children].find(r => r.dataset.at === anchor.dataset.at);
  if (restored) log.scrollTop = restored.offsetTop - offset;
}

function renderCollector(c, failed) {
  const utc = time => time.slice(0,19).replace('T',' ') + ' UTC';
  const warning = failed || c.stale || !!c.retryNotBefore;
  const status = failed ? 'Latest automatic poll failed. ' + causes[c.outcome][1] :
    !c.attempts ? 'No automatic poll yet. Confirm the service is running in SC.' :
    c.stale ? 'Automatic reading is stale. Check the service and verify humidity indoors.' :
    'Automatic feed is current.';
  el('feedStatus').classList.toggle('warning', Boolean(warning));
  const wait = c.retryNotBefore ? ' Automatic requests paused until at least ' + utc(c.retryNotBefore) + '.' : '';
  text('feedStatus', status + wait);
  const percentage = c.attempts ? ' (' + (100*c.failed/c.attempts).toFixed(1) + '%)' : '';
  text('pollTotals', fmt(c.failed) + ' failed' + percentage + ' · ' + fmt(c.successes) +
    ' succeeded · ' + fmt(c.attempts) + (c.attempts === 1 ? ' total poll' : ' total polls'));
  const times = el('pollTimes');
  times.replaceChildren();
  if (c.lastAttempt) times.append(node('span','Last attempt · ' + utc(c.lastAttempt)));
  if (c.lastSuccess) times.append(node('span','Last success · ' + utc(c.lastSuccess)));
  if (c.receipt) times.append(node('span','Automatic observation · ' + c.receipt.time.replace('T',' ') + ' UTC'));
  if (c.lastFailure) times.append(node('span','Last error · ' + causes[c.reason][0] + ' · ' + utc(c.lastFailure)));
  if (c.failureStreak) times.append(node('span','Consecutive failed polls · ' + fmt(c.failureStreak)));
  if (c.deferred) times.append(node('span','Scheduled checks skipped during provider waits · ' + fmt(c.deferred)));
  const details = el('pollDetails');
  details.replaceChildren();
  if (c.retryPolls) details.append(node('p', 'Successful after retry · ' + fmt(c.retrySuccesses) +
    ' of ' + fmt(c.retryPolls) + ' retried polls'));
  if (c.lastHttpStatus && c.lastHttpAt) details.append(node('p', 'Last HTTP error · ' + c.lastHttpStatus +
    ' · Poll ended ' + utc(c.lastHttpAt)));
  if (c.lastRecovery) {
    const {failedAt,recoveredAt,failures} = c.lastRecovery;
    details.append(node('p', 'Last recovery after ' + fmt(failures) + (failures === 1 ? ' failed poll' : ' failed polls') +
      ' · ' + utc(failedAt) + ' → ' + utc(recoveredAt)));
  }
  renderPollHistory(c.history);
  const chart = el('pollChart');
  chart.replaceChildren(node('small', 'Failures by cause · share of all failed polls'));
  for (const [key,[label]] of Object.entries(causes)) {
    const count = c.errors[key];
    const share = c.failed ? 100*count/c.failed : 0;
    const row = node('div');
    const scale = node('div',undefined,'scale');
    const bar = node('i');
    bar.style.width = share + '%';
    scale.append(bar);
    row.append(node('span',label), scale, node('strong', fmt(count) + (c.failed ? ' · ' + share.toFixed(1) + '%' : '')));
    chart.append(row);
  }
}

function renderTraffic(report) {
  const label = host => host.name || 'Unassigned';
  const rate = (part, total) => (100 * part / total).toFixed(1) + '%';
  const hosts = report.targets.map(host => ({
    ...host, flagged:host.errors.reduce((n, group) => n + group.count, 0)
  })).sort((a,b) => b.flagged - a.flagged || b.requests - a.requests || a.name.localeCompare(b.name));
  const rows = el('targets');
  const all = el('allTargets');
  rows.replaceChildren();
  text('trafficStatus', hosts.length
    ? 'Up to the latest ' + fmt(report.limit) + ' SC requests, across all targets. Select a target to filter. The ship date does not change this sample.'
    : 'No SC requests recorded yet. Check the production in SC and refresh messages.');
  el('traffic').hidden = !hosts.length;
  if (!hosts.length) return;

  function select(selected) {
    all.setAttribute('aria-pressed', String(!selected));
    const byCode = new Map();
    let flagged = 0, total = 0, weatherErrors = false;
    for (const host of hosts) {
      host.button.setAttribute('aria-pressed', String(host === selected));
      if (selected && selected !== host) continue;
      total += host.requests;
      flagged += host.flagged;
      if (host.name === 'Packing.WeatherOperation' && host.flagged) weatherErrors = true;
      for (const error of host.errors) {
        const group = byCode.get(error.code) || {code:error.code, count:0, latest:0};
        group.count += error.count;
        if (error.latestRequestId > group.latest) {
          group.latest = error.latestRequestId;
          group.target = label(host);
        }
        byCode.set(error.code, group);
      }
    }
    text('scope', selected ? label(selected) : 'All targets');
    text('errorTotals', fmt(flagged) + ' of ' + fmt(total) + ' flagged · ' + rate(flagged,total));
    const chart = el('errorCodes');
    chart.replaceChildren();
    if (!flagged) {
      text('errorAction', 'No errors flagged here. A failed weather download can stop before a message is sent. Check the last automatic reading before relying on it.');
      return;
    }
    chart.append(node('small','First error code · share of flagged requests'));
    for (const group of [...byCode.values()].sort((a,b) => b.count - a.count || b.latest - a.latest)) {
      const item = node('section');
      const heading = node('div',undefined,'bar');
      heading.append(node('strong',group.code === 'Unclassified' ? group.code : 'Code ' + group.code),
        node('span',fmt(group.count) + ' · ' + rate(group.count,flagged)));
      const scale = node('div',undefined,'scale');
      const bar = node('i');
      bar.style.width = 100 * group.count / flagged + '%';
      scale.append(bar);
      item.append(heading, scale, node('small','Latest request #' + group.latest + ' · ' + group.target));
      chart.append(item);
    }
    text('errorAction', (weatherErrors ? 'Check indoor humidity at receiving now. ' : '') +
      'Give the target and request ID to the SC operator. Review the leading code in Message Viewer before retrying.');
  }

  for (const host of hosts) {
    host.button = node('button', label(host));
    host.button.onclick = () => select(host);
    tableRow(rows, [host.button,fmt(host.requests),fmt(host.flagged),rate(host.flagged,host.requests)]);
  }
  all.onclick = () => select(null);
  select(null);
}

async function refreshTraffic() {
  const version = ++trafficVersion;
  el('traffic').hidden = true;
  text('trafficStatus','Reading SC message headers…');
  try {
    const report = await read('interfaces');
    if (version === trafficVersion) renderTraffic(report);
  } catch {
    if (version !== trafficVersion) return;
    el('traffic').hidden = true;
    text('trafficStatus','Message counts unavailable. Refresh messages or check the SC production.');
  }
}

el('reloadTraffic').addEventListener('click',refreshTraffic);

function renderReadings(data) {
  const r = data.weather;
  const live = r?.source === 'Open-Meteo';
  const stale = live && data.stale;
  const failed = data.collector.outcome && data.collector.outcome !== 'success';
  renderCollector(data.collector, failed);
  // The last observation and the latest automatic poll can have different outcomes.
  const notes = [];
  if (!r) notes.push('No reading');
  else if (!live) notes.push('Demo replay');
  else if (stale) notes.push('Stale reading');
  else if (r.rh >= 75) notes.push('Inspect receiving doors');
  if (failed) notes.push('Auto feed failed');
  else if (live && (stale || data.collector.stale)) notes.push('Check auto feed');
  text('rh', r ? r.rh + '%' : '–');
  text('rhNote', notes.length ? notes.join(' · ') : 'Below 75% threshold');
  el('rhSource').hidden = !live;
  el('weather').classList.toggle('stale', Boolean(stale));
  text('weather', r ? (stale ? 'Stale observation · ' : '') +
    r.rh + '% outdoor RH · ' + r.source + ' · ' + r.time + ' UTC' : 'No weather observation received yet.');
  text('peak','');
  el('replay').hidden = !(live && data.replay);
  if (data.replay) text('replay','Demo replay: ' + data.replay.rh + '% at ' + data.replay.time + ' UTC');
  el('issues').replaceChildren(...data.issues.map(issueCard));
  if (!data.issues.length) text('issues','No investigations have been created.');
}

let weatherVersion = 0, queueVersion = 0, pagesWanted = 1;
async function refreshIssues() {
  const version = ++queueVersion;
  const list = el('openIssues');
  const more = el('moreIssues');
  more.disabled = true;
  el('retryIssues').hidden = true;
  try {
    // Re-read the visible prefix. Closed investigations may have shifted every cursor.
    let queue;
    const records = [];
    for (let page = 0; page < pagesWanted; page++) {
      queue = await read(queue ? 'alerts?after=' + encodeURIComponent(queue.next) : 'alerts');
      if (version !== queueVersion) return;
      records.push(...queue.issues);
      if (!queue.next) break;
    }
    pagesWanted = Math.max(1, Math.ceil(records.length / 10));
    const top = list.getBoundingClientRect().top;
    const anchor = [...list.children].find(card => card.getBoundingClientRect().bottom > top);
    const offset = anchor && anchor.getBoundingClientRect().top - top;
    const position = list.scrollTop;
    const focused = document.activeElement?.closest('#openIssues .issue')?.dataset.issue;
    list.replaceChildren(...records.map(issueCard));
    const restored = [...list.children].find(card => card.dataset.issue === anchor?.dataset.issue);
    if (restored) list.scrollTop += restored.getBoundingClientRect().top - top - offset;
    else list.scrollTop = position;
    if (focused) [...list.children].find(card => card.dataset.issue === focused)?.querySelector('a')?.focus({preventScroll:true});
    el('openBadge').hidden = !queue.total;
    text('openBadge',queue.total);
    text('alertNote',queue.total ? 'Showing ' + records.length + ' of ' + queue.total + ' unresolved live issues.' :
      'No unresolved live issues. Demo observations appear in recent activity.');
    more.hidden = !queue.next;
    more.disabled = false;
  } catch {
    if (version !== queueVersion) return;
    el('openBadge').hidden = true;
    more.hidden = true;
    el('retryIssues').hidden = false;
    list.replaceChildren();
    text('alertNote','Open issues unavailable. Retry to refresh all requested pages.');
  }
}

async function refreshWeather() {
  const version = ++weatherVersion;
  refreshIssues();
  let readings;
  try {
    readings = await read('readings');
  } catch {
    if (version !== weatherVersion) return;
  }
  if (version !== weatherVersion) return;
  if (!Array.isArray(readings?.issues) || !readings.collector) {
    text('rh','–');
    text('rhNote','Feed unavailable');
    el('rhSource').hidden = true;
    el('weather').classList.remove('stale');
    text('weather','Could not refresh readings. Check the weather service.');
    text('peak','');
    el('replay').hidden = true;
    text('issues','Recent issues unavailable.');
    text('feedStatus','Automatic collection statistics unavailable.');
    el('feedStatus').classList.add('warning');
    for (const id of ['pollTotals','pollTimes','pollChart','pollDetails']) text(id,'');
    renderPollHistory([]);
    return;
  }
  renderReadings(readings);
  if (readings.weather?.source !== 'Open-Meteo') return;
  try {
    const peak = await nativeValue('PackingHumidityPeak');
    if (version === weatherVersion) text('peak','Peak across live observations ' + peak + '%');
  } catch {
    if (version === weatherVersion) text('peak','Live peak unavailable');
  }
}

el('moreIssues').addEventListener('click', () => {
  pagesWanted++;
  refreshIssues();
});
el('retryIssues').addEventListener('click',refreshIssues);
setInterval(() => { if (!document.hidden) refreshWeather(); }, 60000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshWeather(); });

function resetPlan() {
  ++planVersion;
  ++pickVersion;
  current = baseline = selectedLine = null;
  setDecisionSource(null);
  el('handoff').hidden = el('reportSummary').hidden = true;
  el('labelChecks').replaceChildren();
  el('planArea').hidden = true;
  el('inspections').open = el('evidence').open = false;
  el('holds').replaceChildren();
  el('bands').replaceChildren();
  for (const id of ['total','ready','holdUnits']) text(id,'–');
  for (const id of ['basketCount','readyNote','holdMetric','hold','cutoff','lot']) text(id,'');
}

async function loadDay(initial, choice) {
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
    const stock = read('plan?shipDate=' + day);
    if (day === monday) rememberMonday(stock);
    const [brief,plan] = await Promise.all([initial?.shipDate === day ? initial : read('brief?shipDate=' + day), stock]);
    if (version !== planVersion) return;
    if (brief.shipDate !== day || plan.day !== day || plan.scenario !== 'stock') throw Error('Mismatched dates');
    baseline = plan;
    populateLines(plan);
    renderInventory(brief,plan);
    if (choice) return applyReportPlan(choice);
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
  supplierTotals = [];
  mondayPart = undefined;
  el('supplierChoice').replaceChildren(new Option('All suppliers',''));
  el('supplierChoice').disabled = true;
  el('supplierLines').replaceChildren();
  el('supplierSummary').replaceChildren();
  el('noLines').hidden = true;
  text('mondayPriority','Checking Monday’s inbound lines…');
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
    if (el('day').value !== monday) rememberMonday(read('plan?shipDate=' + monday));
    await loadDay(brief);
  } catch (err) {
    if (version !== loadVersion) return;
    text('call','History unavailable.');
    text('mondayPriority','Supplier calls unavailable. Refresh to retry.');
    text('snapshot','Snapshot unavailable');
    text('lot','Refresh the warehouse before choosing a lot.');
    el('status').className = 'fail';
    text('status','Could not load the warehouse. Refresh to retry. ' + err.message);
  }
}

// The public build switches this literal when assembling its assets. A rehearsal
// never opens the private API and is discarded when the document unloads.
const decisionRehearsal = false;
const rehearsals = new Map();
const decisionLabels = {
  approve:'Approve plan', reject:'Reject', cancel:'Cancel plan', start:'Recheck & start picking',
  report:'Record result', handoff:'Leave handoff', acknowledge:'Acknowledge handoff',
  submit:'Submit', stale:'Stop work'
};
let sourcePriority = '', draftId = '', selectedDecision = null, decisionRows = [], decisionBusy = false;
let decisionReady = false;
text('decisionMode',decisionRehearsal ? 'Browser rehearsal · Sample data' : 'Local workspace · Saved in IRIS');
text('decisionScope', (decisionRehearsal ?
  'Try approvals and handoffs in this tab. Reset or reload to clear the rehearsal. ' :
  'This sample records actions under your signed-in account. ') +
  'Only stock plans can produce pick tickets. No stock is reserved, received or shipped.');
el('decisionReset').hidden = !decisionRehearsal;

function rehearse(command) {
  const {action, note, order, outcome} = command;
  let record = rehearsals.get(command.id);
  if (action === 'submit') {
    record = {id:'D'+String(rehearsals.size+1).padStart(6,'0'), day:current.day, scenario:current.scenario,
      protect:command.protect, reason:command.reason, ready:current.ready, readyCents:current.readyCents,
      changes:current.changes, protection:current.protection, status:'pending', version:0, actor:'Visitor',
      completed:0, exceptions:0, tasks:[], events:[], handoff:null, source:current};
    rehearsals.set(record.id,record);
  } else {
    if (record.version !== command.version || !record.actions.includes(action)) throw Error('stale_decision');
    if (action === 'approve') record.status = record.scenario === 'stock' ? 'approved' : 'conditional';
    if (action === 'reject') record.status = 'rejected';
    if (action === 'cancel') record.status = 'cancelled';
    if (action === 'start') {
      if ([...rehearsals.values()].some(r => r.status === 'active')) throw Error('run_active');
      record.tasks = record.source.orders.filter(r => !Object.keys(r.missing).length).map(r =>
        ({order:r.order, customer:r.customer, picks:r.picks, status:'open', note:''}));
      record.status = 'active';
    }
    if (action === 'report') {
      const task = record.tasks.find(t => t.order === order && t.status === 'open');
      if (!task) throw Error('task_closed');
      task.note = note;
      task.status = outcome;
      if (outcome === 'done') record.completed++;
      else record.exceptions++;
      if (record.completed + record.exceptions === record.tasks.length) record.status = 'closed';
    }
    if (action === 'handoff') record.handoff = {note,acknowledged:false};
    if (action === 'acknowledge') record.handoff.acknowledged = true;
  }
  record.version++;
  record.updated = new Date().toISOString();
  record.events.push({action,actor:'Visitor',at:record.updated,note:note || record.reason,order,outcome});
  record.actions = {pending:['approve','reject','cancel'],approved:['start','cancel'],
    conditional:['cancel'],active:['report']}[record.status] || [];
  record.actions.push(record.handoff && !record.handoff.acknowledged ? 'acknowledge' : 'handoff');
  return record;
}

function decisionSummary(plan) {
  const protectedCount = plan.protection?.protectedOrders.length;
  const strategy = protectedCount ? protectedCount + ' prioritized' :
    plan.protect ? 'Protected priority' : 'Default priority';
  return dayLabel(plan.day) + ' · ' + (plan.scenario === 'stock' ? 'Stock only' : 'Preview: ' + plan.scenario) +
    ' · ' + strategy + ' · ' + fmt(plan.ready) + ' ready · ' + money(plan.readyCents);
}

function setDecisionSource(plan, selection='') {
  sourcePriority = selection;
  draftId = '';
  el('decisionForm').hidden = true;
  text('decisionSource',plan ? decisionSummary(plan) : 'Select a valid plan in Dispatch.');
  decisionReady = !!plan?.ready;
  el('decisionNew').disabled = decisionBusy || !decisionReady;
}

function matchesDecision(item) {
  const filter = el('decisionFilter').value;
  if (filter === 'exceptions') return item.exceptions > 0;
  if (filter === 'handoff') return !!item.handoff && !item.handoff.acknowledged;
  return filter === 'all' || filter === item.status;
}

function showDecisionQueue() {
  const list = el('decisionList');
  list.replaceChildren();
  for (const item of decisionRows) {
    if (!matchesDecision(item)) continue;
    const button = node('button',item.id + ' · ' + item.status);
    button.type = 'button';
    button.dataset.id = item.id;
    if (selectedDecision?.id === item.id) button.setAttribute('aria-current','true');
    button.append(node('br'),node('small',dayLabel(item.day) + ' · ' + item.ready + ' ready' +
      (item.handoff && !item.handoff.acknowledged ? ' · Handoff' : '') +
      (item.exceptions ? ' · ' + item.exceptions + (item.exceptions === 1 ? ' exception' : ' exceptions') : '')));
    button.onclick = () => refreshDecisions(item.id);
    list.append(button);
  }
  if (!list.childElementCount) list.append(node('p','No matching decisions.','muted'));
}

function renderTicket() {
  const task = selectedDecision.tasks.find(t => t.order === el('taskOrder').value);
  el('taskResult').hidden = task.status !== 'open' || !selectedDecision.actions.includes('report');
  el('taskOutcome').value = 'done';
  el('decisionNote').value = '';
  const report = el('decisionActions').querySelector('[data-action="report"]');
  if (report) report.hidden = el('taskResult').hidden;
  text('taskDetails',task.order + ' · ' + task.status + (task.note ? ' · ' + task.note : ''));
  el('taskPicks').replaceChildren(...task.picks.map(p =>
    node('li',fmt(p.units) + ' × ' + p.item + ' · Lot ' + p.lot + ' · Expires ' + dayLabel(p.expires))));
}

function renderRecord(record) {
  selectedDecision = record;
  el('decisionDetail').hidden = !record;
  el('decisionEmpty').hidden = !!record;
  el('decisionNote').value = '';
  showDecisionQueue();
  if (!record) {
    text('decisionId','');
    el('decisionActions').replaceChildren();
    return;
  }
  text('decisionId',record.id);
  text('decisionState',record.status);
  text('decisionVersion',record.version);
  text('decisionMeta',decisionSummary(record) + ' · Submitted by ' + record.actor);
  text('decisionIntent',record.reason);
  text('decisionGuidance',{
    pending:record.scenario === 'stock' ? 'Check priorities and available stock before approval.' :
      'Conditional only. An assumed inspection cannot create picking work.',
    conditional:'Waiting for receipt and inspection. Submit a fresh stock plan once the lots are available.',
    approved:'Ready for a stock recheck. Only one picking run can be active at a time.',
    active:'Inspect the lots on each ticket. Record a result per order and hand off any exceptions.',
    closed:'Every order has a reported result. Check exceptions before closing the shift.',
    stale:'Stop work. The plan changed. Refresh Dispatch and submit a new decision.',
    rejected:'No picking work issued. Review the reason below.',
    cancelled:'This plan has been withdrawn.'
  }[record.status]);
  const movement = record.changes;
  const change = record.protection;
  text('decisionImpact',(movement ? movement.newlyReady + ' newly ready · ' + movement.backToWaiting +
    ' now waiting vs. stock. ' : '') + (change ? 'Priority over default: ' +
    signed(record.ready - change.defaultReady) + ' orders · ' + money(record.readyCents - change.defaultReadyCents) +
    ' · Prioritized ' + change.protectedOrders.map(id => id.slice(0,8)).join(', ') +
    ' · Displaced ' + (change.movedOut.map(id => id.slice(0,8)).join(', ') || 'none') + '.' : ''));
  const open = record.tasks.filter(t => t.status === 'open');
  el('decisionMetrics').replaceChildren(metric('Planned orders',record.ready),metric('Open tickets',open.length),
    metric('Completed',record.completed,fmt(record.completed),'decisionCompleted'),
    metric('Exceptions',record.exceptions,fmt(record.exceptions),'decisionExceptions'));
  const handoff = record.handoff;
  el('decisionHandoff').hidden = !handoff;
  if (handoff) text('decisionHandoff',(handoff.acknowledged ? 'Received' : 'Awaiting acknowledgment') +
    ' · ' + handoff.note);
  el('decisionActions').replaceChildren(...record.actions.map(action => {
    const button = node('button',decisionLabels[action],
      ['approve','start','report'].includes(action) ? 'primary' : '');
    button.type = 'button';
    button.dataset.action = action;
    button.onclick = () => applyDecision(record,action);
    return button;
  }));
  el('decisionEdit').hidden = !record.actions.length;
  el('decisionTasks').hidden = !record.tasks.length;
  if (record.tasks.length) {
    const tickets = [...open,...record.tasks.filter(t => t.status === 'exception'),...record.tasks.filter(t => t.status === 'done')];
    el('taskOrder').replaceChildren(...tickets.map(t =>
      new Option(t.order.slice(0,8) + ' · ' + t.customer + ' · ' + t.status,t.order)));
    renderTicket();
  }
  el('decisionEvents').replaceChildren(...record.events.slice().reverse().map(e => {
    const entry = node('li',(decisionLabels[e.action] || e.action) +
      (e.order ? ' · ' + e.order.slice(0,8) + ' · ' + e.outcome : '') + ' — ' + e.note);
    entry.append(node('small',e.actor + ' · ' + e.at));
    return entry;
  }));
}

function decisionError(message='') {
  el('decisionMessage').className = message ? 'fail' : '';
  text('decisionMessage',message);
}
function decisionLock(busy) {
  decisionBusy = busy;
  for (const field of el('decisions').querySelectorAll('input,button,select')) field.disabled = busy;
  el('decisionNew').disabled = busy || !decisionReady;
}

async function refreshDecisions(id=selectedDecision?.id) {
  if (decisionBusy) return;
  decisionLock(true);
  decisionError();
  try {
    // Only the initial unfiltered view opens the latest record automatically.
    const openLatest = !id && !decisionRows.length && el('decisionFilter').value === 'all';
    decisionRows = decisionRehearsal ? [...rehearsals.values()].reverse() : (await read('decisions')).items;
    const index = openLatest ? 0 : decisionRows.findIndex(row => row.id === id);
    const row = decisionRows[index];
    if (!row || !matchesDecision(row)) return renderRecord(null);
    // A handoff may have changed between the list and detail requests.
    if (!decisionRehearsal) decisionRows[index] = await read('decisions/' + encodeURIComponent(row.id));
    const record = decisionRows[index];
    renderRecord(matchesDecision(record) ? record : null);
  } catch (err) {
    decisionRows = [];
    renderRecord(null);
    decisionError('Cannot load decisions. Refresh to retry. ' + err.message);
  } finally {
    decisionLock(false);
  }
}

async function saveDecision(command) {
  if (decisionBusy) return;
  decisionLock(true);
  decisionError();
  try {
    let record;
    if (decisionRehearsal) record = rehearse(command);
    else {
      const res = await fetch('decisions',{method:'POST',headers:{'Content-Type':'application/json',
        'X-Packing-Action':'decision'},body:JSON.stringify(command),signal:AbortSignal.timeout(20000)});
      record = await res.json();
      if (!res.ok || record.error) throw Error(record.error || 'HTTP ' + res.status);
    }
    el('decisionForm').hidden = true;
    draftId = '';
    el('decisionFilter').value = 'all';
    decisionRows = [record,...decisionRows.filter(r => r.id !== record.id)];
    renderRecord(record);
  } catch (err) {
    if (['stale_plan','decision_conflict','task_conflict'].includes(err.message)) {
      renderRecord(null);
      if (err.message === 'stale_plan') setDecisionSource(null);
    }
    const hint = err.message === 'stale_plan' ? 'Stop work. Refresh the warehouse in Dispatch before submitting a new plan.' :
      err.message === 'run_active' ? 'Finish the active picking run first.' :
      'Refresh decisions to check the latest state before trying again.';
    decisionError('Action not confirmed · ' + err.message + '. ' + hint);
    el('decisionMessage').scrollIntoView({block:'nearest'});
  } finally {
    decisionLock(false);
  }
}

function checkedNote(field) {
  const value = el(field).value.trim();
  if (!/^[ -~]{1,240}$/.test(value)) {
    decisionError('Enter 1–240 printable English characters without line breaks.');
    el(field).focus();
    return '';
  }
  return value;
}

function applyDecision(record,action) {
  const note = checkedNote('decisionNote');
  if (!note) return;
  const command = {action,id:record.id,version:record.version,note};
  if (action === 'report') {
    command.order = el('taskOrder').value;
    command.outcome = el('taskOutcome').value;
  }
  saveDecision(command);
}

el('decisionFilter').onchange = () => {
  if (selectedDecision && !matchesDecision(selectedDecision)) renderRecord(null);
  else showDecisionQueue();
};
el('taskOrder').onchange = renderTicket;
el('decisionRefresh').onclick = () => refreshDecisions();
el('decisionReset').onclick = () => {
  if (!decisionRehearsal) return;
  rehearsals.clear();
  decisionRows = [];
  el('decisionFilter').value = 'all';
  setDecisionSource(current,sourcePriority);
  renderRecord(null);
  decisionError();
};
el('decisionNew').onclick = () => {
  if (draftId) return el('decisionReason').focus();
  draftId = crypto.randomUUID();
  text('decisionDraft',current.scenario === 'stock' ? 'Submit the orders ready on sample stock for review.' :
    'Conditional plan only. Simulated lots cannot be picked.');
  el('decisionReason').value = '';
  el('decisionForm').hidden = false;
  el('decisionReason').focus();
};
el('decisionDiscard').onclick = () => setDecisionSource(current,sourcePriority);
el('decisionForm').onsubmit = event => {
  event.preventDefault();
  const reason = checkedNote('decisionReason');
  if (reason && draftId && current) saveDecision({action:'submit',requestId:draftId,
    day:current.day,scenario:current.scenario,protect:sourcePriority,reason,planToken:current.planToken});
};

el('pick').addEventListener('submit',pick);
el('item').addEventListener('change',() => pick());
el('day').addEventListener('change',() => loadDay());
el('refresh').addEventListener('click',() => {
  if (location.hash === '#interfaces') refreshTraffic();
  load();
});
showView();
load();
