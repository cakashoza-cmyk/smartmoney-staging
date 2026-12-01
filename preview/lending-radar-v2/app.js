/* global fetch, navigator, document, window */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  let DATA = null;
  let current = null;

  const stanceClass = (s) => {
    if (s === "OK") return "ok";
    if (s === "Caution") return "caution";
    if (s === "Avoid") return "avoid";
    return "insufficient";
  };

  const fmtRatio = (r) => {
    if (r == null) return "Insufficient data";
    if (r === Infinity || r === "Infinity" || r === "inf") return "no downgrades";
    return Number(r).toFixed(2);
  };
  const pct = (x) => (x == null ? "Insufficient data" : Math.round(x * 100) + "%");

  function load() {
    return fetch("data/bundle.json", { cache: "no-store" })
      .then((r) => {
        if (!r.ok) throw new Error("Could not load data (" + r.status + ")");
        return r.json();
      })
      .then((d) => {
        DATA = d;
        $("trust").textContent = d.trust_note || $("trust").textContent;
        $("cautionNote").textContent = d.caution_label || $("cautionNote").textContent;
        renderSg(d.south_gujarat_recent || []);
        renderHeat(d.industries || []);
        renderMethod(d);
        const params = new URLSearchParams(location.search);
        const q = params.get("q") || params.get("i") || params.get("c");
        if (q) {
          $("q").value = q;
          pickFromQuery(q);
        }
      })
      .catch((e) => {
        $("heatList").innerHTML = "<li class='err'>" + escapeHtml(e.message) + "</li>";
      });
  }

  function escapeHtml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/"/g, "&quot;");
  }

  function renderSg(rows) {
    const el = $("sgList");
    if (!rows.length) {
      el.innerHTML = "<li class='m'>Insufficient data — no South Gujarat addresses were found in the rationales on file.</li>";
      return;
    }
    el.innerHTML = rows.slice(0, 15).map((r) => {
      const pill = stanceFromAction(r.action, r.inc);
      const where = (r.places || r.districts || []).join(", ");
      const label = (r.action || "action") + (r.rating ? " · " + r.rating : "") + (r.inc ? " · INC" : "");
      return `<li>
        <span class="pill ${pill.cls}">${escapeHtml(pill.label)}</span>
        <div>
          <a class="n" href="${escapeHtml(r.url)}" target="_blank" rel="noopener">${escapeHtml(r.company)}</a>
          <div class="m">${escapeHtml(r.date)} · ${escapeHtml(r.agency)} · ${escapeHtml(label)}${where ? " · " + escapeHtml(where) : ""}</div>
        </div>
      </li>`;
    }).join("");
  }

  function stanceFromAction(action, inc) {
    if (action === "default" || action === "downgrade" || action === "downgrade_inc") return { cls: "avoid", label: "Down" };
    if (action === "upgrade") return { cls: "ok", label: "Up" };
    if (inc || (action || "").startsWith("inc") || action === "watch_negative" || action === "outlook_negative") return { cls: "caution", label: "Caution" };
    if (action === "reaffirm" || action === "assigned") return { cls: "ok", label: "OK" };
    return { cls: "insufficient", label: action || "—" };
  }

  function renderHeat(inds) {
    const el = $("heatList");
    const ready = inds.filter((i) => i.stance !== "Insufficient data");
    const show = (ready.length ? ready : inds).slice(0, 20);
    if (!show.length) {
      el.innerHTML = "<li class='m'>Insufficient data — no agency-stated industries with usable actions.</li>";
      return;
    }
    el.innerHTML = show.map((i) => {
      const sh = pct(i.m12 && i.m12.downgrade_share_of_up_down);
      const n = (i.m12 && i.m12.downgrades) + "/" + ((i.m12 && (i.m12.upgrades + i.m12.downgrades)) || 0);
      return `<li>
        <span class="pill ${stanceClass(i.stance)}">${escapeHtml(i.stance)}</span>
        <div>
          <a href="#" class="n" data-open-industry="${escapeHtml(i.name)}">${escapeHtml(i.name)}</a>
          <div class="m">${i.m12 ? i.m12.actions : 0} actions in 12 months · ${i.company_count} companies</div>
        </div>
        <span class="r">${escapeHtml(sh)} down (${escapeHtml(String(n))})</span>
      </li>`;
    }).join("");
    el.querySelectorAll("[data-open-industry]").forEach((a) => {
      a.addEventListener("click", (ev) => {
        ev.preventDefault();
        openIndustry(a.getAttribute("data-open-industry"));
      });
    });
  }

  function reasonsHtml(reasons) {
    if (!reasons || !reasons.length) return "<p class='m'>Insufficient data.</p>";
    return "<ul class='reasons'>" + reasons.map((r) => {
      const link = r.url ? ` <a href="${escapeHtml(r.url)}" target="_blank" rel="noopener">source</a>` : "";
      return `<li>${escapeHtml(r.text)}${link}</li>`;
    }).join("") + "</ul>";
  }

  function linksHtml(links) {
    if (!links || !links.length) return "";
    return "<p class='tiny'>Know the Industry: " + links.map((l) =>
      `<a href="${escapeHtml(l.url)}" target="_blank" rel="noopener">${escapeHtml(l.title)}</a>`
    ).join(" · ") + "</p>";
  }

  function openIndustry(name) {
    const i = (DATA.industries || []).find((x) => x.name === name);
    if (!i) return;
    current = { type: "industry", item: i };
    $("q").value = i.name;
    hideSuggest();
    const m12 = i.m12 || {};
    const meta = [
      "12-month upgrade/downgrade ratio " + fmtRatio(m12.upgrade_downgrade_ratio),
      "downgrade share " + pct(m12.downgrade_share_of_up_down),
      "INC share " + pct(m12.inc_share),
      "net notch drift " + (m12.net_notch_drift == null ? "Insufficient data" : (m12.net_notch_drift > 0 ? "+" : "") + m12.net_notch_drift),
      m12.d_migrations + " D migration(s)",
    ].join(" · ");
    $("result").hidden = false;
    $("result").innerHTML = `
      <div class="card" id="card">
        <p class="tiny">Industry</p>
        <p class="title">${escapeHtml(i.name)}</p>
        <p class="meta">${escapeHtml(meta)}</p>
        <div class="badge ${stanceClass(i.stance)}">${escapeHtml(i.stance)}</div>
        ${reasonsHtml(i.reasons)}
        ${linksHtml(i.links)}
        <button class="btn" type="button" id="copyBtn">Copy for WhatsApp</button>
      </div>`;
    $("copyBtn").addEventListener("click", copyWhatsApp);
    $("card").scrollIntoView({ behavior: "smooth", block: "start" });
    history.replaceState(null, "", "?i=" + encodeURIComponent(i.name));
  }

  function miniCompany(it) {
    return {
      key: it.key,
      name: it.name,
      stance: it.stance,
      trend: it.trend || "Unknown",
      reasons: it.url ? [{ text: it.rating ? ("Latest stated rating is " + it.rating + (it.outlook ? " / " + it.outlook : "") + " (" + (it.agency || "") + ", " + (it.date || "") + ").") : "A public rating action is on file, with limited detail in this compact view.", url: it.url, kind: "level" }] : [{ text: "Insufficient data for a full company card.", kind: "coverage" }],
      latest: it.rating || it.date ? { rating: it.rating, outlook: it.outlook, agency: it.agency, date: it.date, url: it.url, inc: false, watch: null } : null,
      industries: [],
      south_gujarat_districts: [],
      south_gujarat_places: [],
      links: [],
      recent: it.url ? [{ date: it.date, agency: it.agency, action: null, rating: it.rating, url: it.url }] : [],
      action_count: null,
    };
  }

  function openCompany(keyOrName) {
    let c = (DATA.companies || []).find((x) => x.key === keyOrName || x.name === keyOrName || x.name.toLowerCase() === String(keyOrName).toLowerCase());
    if (!c) {
      const it = (DATA.search || []).map(asSearchItem).find((x) => x.t === "company" && (x.key === keyOrName || x.name === keyOrName || (x.name || "").toLowerCase() === String(keyOrName).toLowerCase()));
      if (!it) return;
      c = miniCompany(it);
    }
    current = { type: "company", item: c };
    $("q").value = c.name;
    hideSuggest();
    const latest = c.latest || {};
    const loc = (c.south_gujarat_places || c.south_gujarat_districts || []).join(", ");
    const meta = [
      latest.rating ? ("Latest " + latest.rating + (latest.outlook ? " / " + latest.outlook : "")) : "Latest rating: Insufficient data",
      latest.agency || "",
      latest.date || "",
      c.trend ? ("Trend: " + c.trend) : "",
      loc ? ("South Gujarat: " + loc) : "South Gujarat address: not stated",
      (c.industries || []).join(", "),
    ].filter(Boolean).join(" · ");
    const recents = (c.recent || []).slice(0, 5).map((a) => {
      const lab = [a.date, a.agency, a.action, a.rating, a.inc ? "INC" : ""].filter(Boolean).join(" · ");
      return `<li><a href="${escapeHtml(a.url)}" target="_blank" rel="noopener">${escapeHtml(lab)}</a></li>`;
    }).join("");
    $("result").hidden = false;
    $("result").innerHTML = `
      <div class="card" id="card">
        <p class="tiny">Company</p>
        <p class="title">${escapeHtml(c.name)}</p>
        <p class="meta">${escapeHtml(meta)}</p>
        <div class="badge ${stanceClass(c.stance)}">${escapeHtml(c.stance)}</div>
        ${reasonsHtml(c.reasons)}
        ${recents ? "<p class='tiny'>Recent actions</p><ul class='reasons'>" + recents + "</ul>" : ""}
        ${linksHtml(c.links)}
        <button class="btn" type="button" id="copyBtn">Copy for WhatsApp</button>
      </div>`;
    $("copyBtn").addEventListener("click", copyWhatsApp);
    $("card").scrollIntoView({ behavior: "smooth", block: "start" });
    history.replaceState(null, "", "?c=" + encodeURIComponent(c.name));
  }

  function pickFromQuery(q) {
    const exactI = (DATA.industries || []).find((x) => x.name.toLowerCase() === q.toLowerCase());
    if (exactI) return openIndustry(exactI.name);
    const exactC = (DATA.companies || []).find((x) => x.name.toLowerCase() === q.toLowerCase() || x.key === q.toLowerCase());
    if (exactC) return openCompany(exactC.key);
    const hits = search(q);
    if (hits[0] && hits[0].t === "industry") openIndustry(hits[0].name);
    else if (hits[0]) openCompany(hits[0].key || hits[0].name);
  }


  function asSearchItem(it) {
    if (Array.isArray(it)) {
      return { t: "company", name: it[0], key: it[1], stance: it[2], rating: it[3], outlook: it[4], agency: it[5], date: it[6], url: it[7], trend: it[8], sg: !!it[9] };
    }
    return it;
  }

  function search(q) {
    q = (q || "").trim().toLowerCase();
    if (!q || !DATA) return [];
    const items = DATA.search || [];
    const starts = [];
    const contains = [];
    for (const raw of items) {
      const it = asSearchItem(raw);
      const n = (it.name || "").toLowerCase();
      if (n.startsWith(q)) starts.push(it);
      else if (n.includes(q)) contains.push(it);
      if (starts.length + contains.length >= 20) break;
    }
    return starts.concat(contains).slice(0, 20);
  }

  function hideSuggest() { $("suggest").style.display = "none"; }

  function renderSuggest(items) {
    const box = $("suggest");
    if (!items.length) { hideSuggest(); return; }
    box.style.display = "block";
    box.innerHTML = items.map((it, i) =>
      `<button type="button" role="option" data-i="${i}" aria-selected="${i === 0}">
        ${escapeHtml(it.name)} <span class="k">${escapeHtml(it.t)} · ${escapeHtml(it.stance)}</span>
      </button>`
    ).join("");
    box.querySelectorAll("button").forEach((b, i) => {
      b.addEventListener("click", () => {
        const it = items[i];
        if (it.t === "industry") openIndustry(it.name);
        else openCompany(it.key || it.name);
      });
    });
  }

  function copyWhatsApp() {
    if (!current || !DATA) return;
    const it = current.item;
    const lines = [];
    lines.push("Lending Radar (public credit-rating actions)");
    lines.push((current.type === "industry" ? "Industry: " : "Company: ") + it.name);
    lines.push("View: " + it.stance + (it.trend ? " · trend " + it.trend : ""));
    (it.reasons || []).forEach((r) => lines.push("• " + r.text + (r.url ? " " + r.url : "")));
    lines.push(DATA.trust_note);
    lines.push(DATA.caution_label);
    lines.push(location.href.split("#")[0]);
    const text = lines.join("\n");
    const done = () => {
      const b = $("copyBtn");
      if (b) { b.textContent = "Copied"; setTimeout(() => { b.textContent = "Copy for WhatsApp"; }, 1500); }
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done));
    } else fallbackCopy(text, done);
  }

  function fallbackCopy(text, done) {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); } catch (e) { /* ignore */ }
    document.body.removeChild(ta);
    done();
  }

  function renderMethod(d) {
    const cov = d.coverage || {};
    const bt = d.backtest || {};
    const st = d.source_status || [];
    const india = (d.all_india && d.all_india.m12) || {};
    const src = st.map((s) => {
      const flag = s.ok ? "working" : (s.error ? "blocked or failed" : "partial");
      return `<li><strong>${escapeHtml(s.source)}</strong> — ${escapeHtml(flag)}. ${escapeHtml(s.rows || 0)} rows. ${escapeHtml(s.note || s.error || "")}</li>`;
    }).join("");
    $("methodBody").innerHTML = `
      <p>As of ${escapeHtml(d.as_of)}. ${escapeHtml(String(cov.usable_actions || 0))} usable actions (${escapeHtml(String(cov.actions || 0))} including unknown), ${escapeHtml(String(cov.companies || 0))} companies, ${escapeHtml(String(cov.industries_stated || 0))} agency-stated industries, ${escapeHtml(String(cov.south_gujarat_companies || 0))} with a stated South Gujarat address. Date range ${escapeHtml(cov.date_min || "—")} to ${escapeHtml(cov.date_max || "—")}.</p>
      <p>All-India 12-month baseline: upgrade/downgrade ratio ${escapeHtml(fmtRatio(india.upgrade_downgrade_ratio))}, downgrade share ${escapeHtml(pct(india.downgrade_share_of_up_down))}, INC share ${escapeHtml(pct(india.inc_share))}, ${escapeHtml(String(india.d_migrations || 0))} D migrations.</p>
      <p><strong>Back-test:</strong> ${escapeHtml(bt.summary || "not enough history")}. ${escapeHtml(bt.detail || "")}</p>
      <p>Thresholds are in the page data (caution-only until a back-test supports them). Industry stances are compared with the all-India baseline, because Issuer Not Cooperating is common in SME ratings and an absolute cut-off would paint almost every sector Caution.</p>
      <p>Agencies and sources:</p>
      <ul>${src}</ul>
      <p class="tiny">No HDFC branding. No customer data. No buy, sell or investment calls. Missing figures are shown as Insufficient data, never as zero.</p>
    `;
  }

  $("q").addEventListener("input", () => renderSuggest(search($("q").value)));
  $("q").addEventListener("keydown", (e) => {
    if (e.key === "Escape") hideSuggest();
    if (e.key === "Enter") {
      e.preventDefault();
      const items = search($("q").value);
      if (items[0]) {
        if (items[0].t === "industry") openIndustry(items[0].name);
        else openCompany(items[0].key || items[0].name);
      }
    }
  });
  document.addEventListener("click", (e) => {
    if (!$("q").contains(e.target) && !$("suggest").contains(e.target)) hideSuggest();
  });

  load();
})();
