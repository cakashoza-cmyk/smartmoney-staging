/* Money Flow tab — renders precomputed official figures. No numbers are invented here. */
'use strict';
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const isN = x => typeof x === 'number' && isFinite(x);
function inr(x, d) {
  if (!isN(x)) return null;
  const n = Math.abs(x);
  const opts = { maximumFractionDigits: d ?? (n < 10 ? 2 : 0), minimumFractionDigits: d ?? (n < 10 ? 2 : 0) };
  return n.toLocaleString('en-IN', opts);
}
function cr(x, d) {
  if (!isN(x)) return '<span class="na">Insufficient data</span>';
  const cls = x > 0 ? 'pos' : x < 0 ? 'neg' : '';
  return `<span class="${cls}">${x < 0 ? '−' : ''}₹${inr(x, d)} cr</span>`;
}
function pp(x) {
  if (!isN(x)) return '<span class="na">Insufficient data</span>';
  const cls = x > 0 ? 'pos' : x < 0 ? 'neg' : '';
  return `<span class="${cls}">${x > 0 ? '+' : ''}${x.toFixed(2)} pp</span>`;
}
const srcA = (u, t) => u ? `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(t || 'source')}</a>` : '';

function spark(series, field, color) {
  const pts = (series || []).map(r => [r.date, r[field]]).filter(p => p[0] && isN(p[1]));
  if (pts.length < 2) return '<p class="na">Insufficient data for a sparkline</p>';
  const ys = pts.map(p => p[1]);
  const min = Math.min(...ys, 0), max = Math.max(...ys, 0), span = max - min || 1;
  const w = 640, h = 56, p = 4;
  const coord = (i, v) => {
    const x = p + i * (w - 2 * p) / (pts.length - 1);
    const y = h - p - (v - min) / span * (h - 2 * p);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  };
  const line = pts.map((pt, i) => coord(i, pt[1])).join(' ');
  const zero = h - p - (0 - min) / span * (h - 2 * p);
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="Net flow over time">
    <line x1="0" y1="${zero.toFixed(1)}" x2="${w}" y2="${zero.toFixed(1)}" stroke="#e6e0d6"/>
    <polyline fill="none" stroke="${color || '#1d4e89'}" stroke-width="2" points="${line}"/>
  </svg>`;
}

function wins(windows, fields) {
  // fields: [{key, label, pick}] pick(w)->number
  const names = [['1w', '1 week'], ['1m', '1 month'], ['3m', '3 months'], ['12m', '12 months']];
  let html = '<div class="win">';
  for (const [k, lab] of names) {
    const w = (windows || {})[k] || {};
    const v = fields(w);
    html += `<div class="kpi"><div class="l">${lab}</div><div class="v">${w.status === 'ok' && isN(v) ? cr(v) : '<span class="na">Insufficient data</span>'}</div></div>`;
  }
  return html + '</div>';
}

function tbl(cols, rows, empty) {
  if (!rows || !rows.length) return `<p class="na">${esc(empty || 'Insufficient data')}</p>`;
  let h = '<table><thead><tr>' + cols.map(c => `<th class="${c.n ? 'n' : ''}">${esc(c.t)}</th>`).join('') + '</tr></thead><tbody>';
  for (const r of rows) {
    h += '<tr>' + cols.map(c => `<td class="${c.n ? 'n' : ''}">${c.fmt(r)}</td>`).join('') + '</tr>';
  }
  return h + '</tbody></table>';
}

function render(D) {
  const m = D.meta || {};
  $('#edu').textContent = m.disclaimer || $('#edu').textContent;
  $('#fresh').textContent = m.generated_at ? `Built ${m.generated_at}` : '';
  const h = D.headline || {};
  $('#headline').innerHTML = `<h2>Where is money going${h.as_of ? ' (as of ' + esc(h.as_of) + ')' : ''}?</h2>
    ${h.lines && h.lines.length ? '<ol>' + h.lines.map(l => `<li>${esc(l)}</li>`).join('') : '<p class="na">Insufficient data</p>'}
    ${h.method ? `<p class="tiny">${esc(h.method)}</p>` : ''}`;

  const it = D.investor_type || {};
  const fpi = it.fpi_nsdl || {};
  const nse = it.fiidii_nse || {};
  const amfi = it.amfi || {};
  $('#layer1').innerHTML = `
    <h3>${esc(fpi.title || 'FPI confirmed flows (NSDL daily)')}</h3>
    <p class="note">${esc(fpi.note || '')} As of ${esc(fpi.as_of || 'Unknown')}. Coverage: ${esc(fpi.coverage || 'Unknown')}. ${srcA(fpi.source_url, 'NSDL latest')} · ${srcA(fpi.archive_url, 'archive')}.</p>
    ${wins(fpi.windows, w => w.value)}
    ${spark(fpi.series, 'equity_net', '#1d4e89')}
    <h3>${esc(nse.title || 'NSE provisional FII / DII')}</h3>
    <p class="note">${esc(nse.note || '')} As of ${esc(nse.as_of || 'Unknown')}. Coverage: ${esc(nse.coverage || 'Unknown')}. ${srcA(nse.source_url, 'NSE FII/DII')}.</p>
    <p class="tiny">FII / FPI (provisional), last week: ${nse.windows && nse.windows['1w'] && nse.windows['1w'].status === 'ok' ? cr(nse.windows['1w'].fii_net) : '<span class="na">Insufficient data</span>'}
    · DII, last week: ${nse.windows && nse.windows['1w'] && nse.windows['1w'].status === 'ok' ? cr(nse.windows['1w'].dii_net) : '<span class="na">Insufficient data</span>'}
    ${nse.windows && nse.windows.available_days != null ? ` · sessions on file: ${nse.windows.available_days}` : ''}</p>
    ${wins(nse.windows && nse.windows.fii, w => w.value)}
    <p class="tiny">FII / FPI net, NSE windows</p>
    ${spark(nse.series, 'fii_net', '#1d4e89')}
    ${wins(nse.windows && nse.windows.dii, w => w.value)}
    <p class="tiny">DII net, NSE windows</p>
    ${spark(nse.series, 'dii_net', '#157a3a')}
    <h3>${esc(amfi.title || 'AMFI monthly mutual-fund inflows')}</h3>
    <p class="note">${esc(amfi.note || '')} Latest month: ${esc(amfi.latest_month || 'Unknown')}. Coverage: ${esc(amfi.coverage || 'Unknown')}. ${srcA(amfi.source_url, 'AMFI monthly')}.</p>
    ${amfiCat(amfi)}
  `;

  const sec = (D.sector || {}).fpi_fortnightly || {};
  const mf = (D.sector || {}).mf_allocation || {};
  const latest = sec.latest || {};
  $('#layer2').innerHTML = `
    <h3>${esc(sec.title || 'FPI sector flows (NSDL fortnightly)')}</h3>
    <p class="note">${esc(sec.note || '')} Latest fortnight: ${esc(latest.period_start || 'Unknown')} to ${esc(latest.period_end || 'Unknown')}. Coverage: ${esc(sec.coverage || 'Unknown')}. ${srcA(sec.source_url, 'NSDL fortnightly')}.</p>
    ${tbl([
      { t: 'Sector', fmt: r => esc(r.industry || r.industry_id) },
      { t: 'Net equity ₹ cr', n: 1, fmt: r => cr(r.value) },
    ], (latest.flows || []).slice(0, 20), 'Insufficient data')}
    <p class="src">${latest.top_in ? srcA(latest.top_in.source_url, 'Source for this fortnight') : ''}</p>
    <h3>Mutual-fund sector allocation</h3>
    ${mfBlock(mf)}
  `;

  const shp = (D.stocks || {}).shp || {};
  const deals = (D.stocks || {}).deals || {};
  const hi = shp.highlights || {};
  $('#layer3').innerHTML = `
    <h3>${esc(shp.title || 'Shareholding-pattern changes')}</h3>
    <p class="note">${esc(shp.note || '')} Universe: ${esc(shp.universe || 'Unknown')}
    (${shp.companies != null ? shp.companies + ' companies' : 'Unknown'}).
    Quarters on file: ${esc((shp.quarters || []).join(', ') || 'Unknown')}. ${srcA(shp.source_url, 'NSE shareholding patterns')}.</p>
    ${holderBlock('FII / FPI', hi.fii)}
    ${holderBlock('Domestic institutions', hi.dii)}
    ${holderBlock('Mutual funds', hi.mf)}
    ${holderBlock('Promoters', hi.promoter)}
    ${holderBlock('Public', hi.public)}
    <h3>${esc(deals.title || 'Bulk and block deals')}</h3>
    <p class="note">${esc(deals.note || '')} ${esc(deals.from || 'Unknown')} to ${esc(deals.to || 'Unknown')}.
    ${deals.count != null ? deals.count + ' reported deals in this window.' : ''}
    Full deals coverage on file: ${esc(deals.coverage_all || 'Unknown')}. ${srcA(deals.source_url, 'NSE deals')}.</p>
    <h3>Largest reported purchases</h3>
    ${dealTable(deals.top_buys)}
    <h3>Largest reported sales</h3>
    ${dealTable(deals.top_sells)}
  `;

  const pit = (D.insider || {}).pit || {};
  const sast = (D.insider || {}).sast || {};
  const pldg = (D.insider || {}).pledges || {};
  $('#layer4').innerHTML = `
    <h3>${esc(pit.title || 'Insider (PIT) filings')}</h3>
    <p class="note">${esc(pit.note || '')} Filings listed: ${pit.filings_listed ?? 'Unknown'}. Trades parsed from XBRL: ${pit.trades_parsed ?? 'Unknown'}. ${srcA(pit.source_url, 'NSE insider trading')}.</p>
    <h3>Largest reported insider purchases</h3>
    ${pitTable(pit.top_buys)}
    <h3>Largest reported insider sales</h3>
    ${pitTable(pit.top_sells)}
    <h3>Clusters — several people buying the same company</h3>
    ${clusterList(pit.clusters)}
    <h3>${esc(sast.title || 'SAST Regulation 29')}</h3>
    <p class="note">${esc(sast.note || '')} Disclosures on file: ${sast.count ?? 'Unknown'}. ${srcA(sast.source_url, 'NSE SAST')}.</p>
    <h3>Recent acquisitions as filed</h3>
    ${sastTable(sast.recent_acquisitions)}
    <h3>Recent sales as filed</h3>
    ${sastTable(sast.recent_sales)}
    <h3>Promoter clusters</h3>
    ${clusterList(sast.promoter_clusters)}
    <h3>${esc(pldg.title || 'Promoter pledges')}</h3>
    <p class="note">${esc(pldg.note || pldg.note || '')} As of ${esc(pldg.as_of || 'Unknown')}.
    ${pldg.status === 'ok' ? 'Compared with ' + esc(pldg.prev) + '.' : esc(pldg.note || 'Change in pledges: Insufficient data.')}
    ${srcA(pldg.source_url, 'NSE pledged data')}.</p>
    ${pldg.status === 'ok' ? '<h3>Rising pledged share (pp)</h3>' + pledgeTable(pldg.rising) + '<h3>Falling pledged share (pp)</h3>' + pledgeTable(pldg.falling) : '<p class="na">Change in pledges: Insufficient data</p>'}
    <h3>Highest pledged share of equity, latest book</h3>
    ${pledgeTable(pldg.largest, false)}
  `;

  const srcs = D.sources || [];
  $('#sourceBody').innerHTML = `<p class="note">Every figure on this page is taken from an official public source. A source that could not be read is marked blocked or unavailable; missing figures show as Insufficient data, never as zero.</p>` +
    tbl([
      { t: 'Source', fmt: r => `${esc(r.name)}<div class="tiny">${srcA(r.url, r.publisher || 'link')}</div>` },
      { t: 'Status', fmt: r => esc(r.status || 'Unknown') },
      { t: 'As of', fmt: r => esc(r.as_of || r.coverage || 'Unknown') },
      { t: 'Notes', fmt: r => esc((r.notes || []).filter(Boolean).join(' ') || r.coverage || '') },
    ], srcs);
  const notes = (D.analyst_notes || {}).notes || [];
  $('#notesBody').innerHTML = notes.length ? '<ul>' + notes.map(n => `<li>${esc(n)}</li>`).join('') + '</ul>' :
    '<p class="tiny">No analyst note has been added. Official figures above stand on their own.</p>';
  $('#foot').innerHTML = esc(m.disclaimer || '');
}

function amfiCat(amfi) {
  const rows = (amfi.latest_rows || []).filter(r => isN(r.net_inflow_inr_cr));
  const show = rows.filter(r => (r.section || '').toLowerCase().includes('equity') || r.entity_id === 'amfi_grand_total' || (r.section || '').toLowerCase().includes('exchange'));
  const use = show.length ? show : rows.slice(0, 20);
  return tbl([
    { t: 'Category', fmt: r => esc((r.section ? r.section + ' · ' : '') + (r.name || r.entity_id)) },
    { t: 'Net inflow ₹ cr', n: 1, fmt: r => cr(r.net_inflow_inr_cr) },
  ], use, 'Insufficient data') +
    (use[0] && use[0].source_url ? `<p class="src">${srcA(use[0].source_url, 'AMFI workbook for this month')}</p>` : '');
}
function mfBlock(mf) {
  if (!mf || mf.status === 'insufficient_data' || mf.status === 'unavailable') {
    return `<p class="na">${esc(mf && (mf.reason || mf.note) || 'Unknown. An all-India AMFI sector aggregate is not published as a free official file.')}</p>`;
  }
  const shifts = (mf.shifts || []).slice();
  const up = shifts.filter(s => isN(s.share_chg_pp)).sort((a, b) => b.share_chg_pp - a.share_chg_pp).slice(0, 8);
  const down = shifts.filter(s => isN(s.share_chg_pp)).sort((a, b) => a.share_chg_pp - b.share_chg_pp).slice(0, 8);
  return `<p class="note">${esc(mf.note || '')} ${esc(mf.prev || 'Unknown')} → ${esc(mf.cur || 'Unknown')}. Status: ${esc(mf.status)}. ${srcA(mf.source_url, 'AMC portfolio disclosures')}.</p>` +
    '<h3>Largest rise in share of these portfolios</h3>' +
    tbl([{ t: 'Sector', fmt: r => esc(r.industry) }, { t: 'Share change', n: 1, fmt: r => pp(r.share_chg_pp) }, { t: 'Value change ₹ cr', n: 1, fmt: r => cr(r.value_chg_cr) }], up) +
    '<h3>Largest fall in share of these portfolios</h3>' +
    tbl([{ t: 'Sector', fmt: r => esc(r.industry) }, { t: 'Share change', n: 1, fmt: r => pp(r.share_chg_pp) }, { t: 'Value change ₹ cr', n: 1, fmt: r => cr(r.value_chg_cr) }], down);
}
function holderBlock(title, block) {
  if (!block) return `<h3>${esc(title)}</h3><p class="na">Insufficient data</p>`;
  const cols = [
    { t: 'Company', fmt: r => `${esc(r.symbol || '')} · ${esc(r.name || '')}` },
    { t: 'Latest %', n: 1, fmt: r => holderPct(r, title) },
    { t: 'Change', n: 1, fmt: r => pp(holderChg(r, title)) },
    { t: 'Filings', fmt: r => `${esc(r.prev_period || '—')} → ${esc(r.period || 'Unknown')}` },
  ];
  return `<h3>${esc(title)} — largest increases</h3>${tbl(cols, block.increases, 'Insufficient data')}
          <h3>${esc(title)} — largest decreases</h3>${tbl(cols, block.decreases, 'Insufficient data')}`;
}
function holderKey(title) {
  if (title.startsWith('FII')) return 'fii';
  if (title.startsWith('Domestic')) return 'dii';
  if (title.startsWith('Mutual')) return 'mf';
  if (title.startsWith('Promoter')) return 'promoter';
  return 'public';
}
function holderPct(r, title) {
  const v = r[holderKey(title) + '_pct'];
  return isN(v) ? v.toFixed(2) + '%' : '<span class="na">Insufficient data</span>';
}
function holderChg(r, title) { return r[holderKey(title) + '_chg_pp']; }
function dealTable(rows) {
  return tbl([
    { t: 'Date', fmt: r => esc(r.date || 'Unknown') },
    { t: 'Stock', fmt: r => `${esc(r.symbol || '')} <span class="tiny">${esc(r.kind || '')}</span>` },
    { t: 'Client', fmt: r => esc(r.client || r.group || 'Unknown') },
    { t: '₹ cr', n: 1, fmt: r => cr(r.amount_inr_cr, 2) },
  ], rows, 'Insufficient data');
}
function pitTable(rows) {
  return tbl([
    { t: 'Trade date', fmt: r => esc(r.trade_from || r.filing_date || 'Unknown') },
    { t: 'Stock', fmt: r => esc(r.symbol || '') },
    { t: 'Person', fmt: r => `${esc(r.person || 'Unknown')}<div class="tiny">${esc(r.category || '')}${r.mode ? ' · ' + esc(r.mode) : ''}</div>` },
    { t: '₹ cr', n: 1, fmt: r => cr(r.value_inr_cr, 2) },
  ], rows, 'Insufficient data');
}
function sastTable(rows) {
  return tbl([
    { t: 'Filed', fmt: r => esc(r.date || 'Unknown') },
    { t: 'Stock', fmt: r => esc(r.symbol || '') },
    { t: 'Person', fmt: r => `${esc(r.person || 'Unknown')}${r.promoter === true ? ' <span class="tiny">promoter</span>' : ''}` },
    { t: 'After %', n: 1, fmt: r => isN(r.pct_after) ? r.pct_after.toFixed(2) + '%' : '<span class="na">Unknown</span>' },
  ], rows, 'Insufficient data');
}
function pledgeTable(rows, chg) {
  const cols = [
    { t: 'Company', fmt: r => esc(r.company || 'Unknown') },
    { t: 'Pledged %', n: 1, fmt: r => isN(r.pct_shares_pledged) ? r.pct_shares_pledged.toFixed(2) + '%' : '<span class="na">Unknown</span>' },
  ];
  if (chg !== false) cols.push({ t: 'Change', n: 1, fmt: r => pp(r.chg_pp) });
  return tbl(cols, rows, 'Insufficient data');
}
function clusterList(rows) {
  if (!rows || !rows.length) return '<p class="na">No cluster of this kind in the window on file.</p>';
  return rows.map(c => `<div class="cluster"><b>${esc(c.symbol || '')} · ${esc(c.company || '')}</b>
    <div class="tiny">${esc(c.note || '')} ${esc(c.from || '')} to ${esc(c.to || '')}. People: ${esc((c.people || []).join(', '))}</div></div>`).join('');
}

fetch('data/moneyflow.json?v=' + Date.now().toString().slice(0, 8))
  .then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
  .then(D => { render(D); if (location.hash === '#all') document.querySelectorAll('details').forEach(d => d.open = true); })
  .catch(e => { $('#headline').innerHTML = `<p class="err">Could not load Money Flow data (${esc(e.message)}).</p>`; });
