/**
 * Court Pulse — Mobile-first encrypted daily NBA free-agent analytics dashboard.
 */
(function () {
  const PASS_KEY = "cp_saved_passcode_v1";
  const CLAIMS_KEY = "cp_claims_shortlist_v1";
  const THEME_KEY = "cp_theme_v1";
  const FEED_URL = "./data/feed.enc.json";

  const state = {
    feed: null,
    players: [],
    tab: "fa",
    windowKey: "fp7",
    posFilter: "ALL",
    sortKey: "hot",
    search: "",
    hideOut: true,
    minGames: true,
    allSearch: "",
    allOwnerFilter: "ALL",
    selectedTeam: "",
    lineupPeriod: "curr",
    gameOverrides: { curr: {}, next: {} },
    lastOptimized: null,
    claims: loadClaims(),
    localCsv: window.CourtCsv.loadLocalRosters(),
  };

  // DOM helpers
  const $ = (id) => document.getElementById(id);
  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function loadClaims() {
    try {
      const raw = localStorage.getItem(CLAIMS_KEY);
      return raw ? JSON.parse(raw) : [];
    } catch (_) {
      return [];
    }
  }

  function saveClaims() {
    localStorage.setItem(CLAIMS_KEY, JSON.stringify(state.claims));
    updateClaimsBadges();
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem(THEME_KEY, theme);
    const btn = $("theme-btn");
    if (btn) btn.textContent = theme === "dark" ? "Light" : "Dark";
  }

  // Merge optional browser-local CSV roster overlay onto feed players
  function computeEffectivePlayers() {
    if (!state.feed) return [];
    const csvMap = state.localCsv ? state.localCsv.rostered : null;
    return state.feed.players.map((p) => {
      if (csvMap) {
        const hit = csvMap[p.norm];
        return {
          ...p,
          effectiveOwner: hit ? hit.owner : null,
          effectivePosRaw: hit && hit.posRaw ? hit.posRaw : p.posRaw,
        };
      }
      return {
        ...p,
        effectiveOwner: p.owner || null,
        effectivePosRaw: p.posRaw,
      };
    });
  }

  function isOutStatus(inj) {
    if (!inj || !inj.status) return false;
    const s = inj.status.toLowerCase();
    return s.includes("out") || s.includes("susp");
  }

  function injuryBadgeHtml(inj) {
    if (!inj || !inj.status) return "";
    const cls = isOutStatus(inj) ? "badge-out" : "badge-dtd";
    const short = inj.status.replace(/Day-To-Day/i, "DTD");
    return `<span class="badge ${cls}" title="${esc(inj.note || inj.status)}">${esc(short)}</span>`;
  }

  function fmtDelta(val, digits = 2) {
    const n = Number(val) || 0;
    const sign = n > 0 ? "+" : "";
    const cls = n > 0.01 ? "delta-pos" : n < -0.01 ? "delta-neg" : "";
    return `<span class="${cls}">${sign}${n.toFixed(digits)}</span>`;
  }

  function updateClaimsBadges() {
    const n = String(state.claims.length);
    $("claims-badge-top").textContent = n;
    $("claims-badge-bot").textContent = n;
  }

  function updateRosterSyncPill() {
    const pill = $("roster-sync-pill");
    const label = $("roster-sync-text");
    const meta = state.feed.meta;

    if (state.localCsv && state.localCsv.count > 0) {
      pill.classList.add("synced");
      label.textContent = `CSV · ${state.localCsv.count}`;
    } else if (meta.rosterSource === "fantrax_api" && meta.rosteredCount > 0) {
      pill.classList.add("synced");
      label.textContent = `Fantrax · ${meta.rosteredCount}`;
    } else {
      pill.classList.remove("synced");
      label.textContent = "Add Roster CSV";
    }
  }

  function renderPeriodStrip() {
    const meta = state.feed.meta;
    const w = meta.windows;
    const pickText = meta.myWaiverPick
      ? `Pick #${meta.myWaiverPick} · Prep ~${meta.myWaiverPick} claims`
      : `${state.players.filter((p) => !p.effectiveOwner).length} Free Agents`;

    $("period-strip").innerHTML = `
      <div class="period-card">
        <div class="period-label">Current Period</div>
        <div class="period-value">${esc(w.current.label)}</div>
      </div>
      <div class="period-card">
        <div class="period-label">Next Period</div>
        <div class="period-value">${esc(w.next.label)}</div>
      </div>
      <div class="period-card">
        <div class="period-label">Waiver Lens</div>
        <div class="period-value">${esc(pickText)}</div>
      </div>
    `;
  }

  function renderPlayerRow(p, { showOwner = false } = {}) {
    const starred = state.claims.includes(p.id);
    const winVal = Number(p[state.windowKey] ?? p.fp7).toFixed(2);
    const winLabel = { fp7: "7D FP/G", fp14: "14D FP/G", fp3: "3G FP/G", sFp: "SZN FP/G" }[state.windowKey] || "FP/G";
    const ownerTag = showOwner
      ? p.effectiveOwner
        ? `<span class="badge badge-owner">${esc(p.effectiveOwner)}</span>`
        : `<span class="badge badge-fa">FA</span>`
      : "";

    return `
      <article class="player-row" data-pid="${esc(p.id)}">
        <button type="button" class="star-btn ${starred ? "starred" : ""}" data-star="${esc(p.id)}" aria-label="Toggle waiver shortlist">
          ${starred ? "★" : "☆"}
        </button>

        <div class="player-main">
          <div class="player-name-line">
            <span class="player-name">${esc(p.name)}</span>
            <span class="badge badge-pos">${esc(p.pos.join("/"))}</span>
            ${injuryBadgeHtml(p.inj)}
            ${ownerTag}
          </div>
          <div class="player-sub">
            <span>${esc(p.team)}</span>
            <span>·</span>
            <span class="mono">${p.box.pts}p / ${p.box.reb}r / ${p.box.ast}a</span>
            ${p.gp7 ? `<span>· ${p.gp7}g (7D)</span>` : ""}
          </div>
        </div>

        <div class="stat-cell stat-fp">
          <div class="stat-k">${winLabel}</div>
          <div class="stat-v primary">${winVal}</div>
          <div class="stat-sub">Szn ${p.sFp.toFixed(2)}</div>
        </div>

        <div class="mobile-substats">
          <div class="stat-cell">
            <div class="stat-k">7D Trend</div>
            <div class="stat-v">${fmtDelta(p.tr7, 2)}</div>
            <div class="stat-sub">Hot ${p.hot.toFixed(2)}</div>
          </div>

          <div class="stat-cell">
            <div class="stat-k">MIN</div>
            <div class="stat-v">${p.min7.toFixed(1)}</div>
            <div class="stat-sub">${fmtDelta(p.minD, 1)}m</div>
          </div>

          <div class="stat-cell">
            <div class="stat-k">Next (${p.gNext}g)</div>
            <div class="stat-v">${p.pNext.toFixed(2)}</div>
            <div class="stat-sub">Curr ${p.gCurr}g · ${p.pCurr.toFixed(1)}</div>
          </div>
        </div>
      </article>
    `;
  }

  function renderHotFAs() {
    const q = state.search.trim().toLowerCase();
    const hasRosterSync =
      (state.localCsv && state.localCsv.count > 0) ||
      (state.feed.meta.rosterSource === "fantrax_api" && state.feed.meta.rosteredCount > 0);

    const banner = $("fa-empty-banner");
    if (!hasRosterSync) {
      banner.hidden = false;
      banner.innerHTML =
        "Showing all NBA players — connect your Fantrax API key in GitHub Secrets or tap <strong>Add Roster CSV</strong> above to filter out rostered players.";
    } else {
      banner.hidden = true;
    }

    let list = state.players.filter((p) => !p.effectiveOwner);
    if (state.posFilter !== "ALL") {
      list = list.filter((p) => p.pos.includes(state.posFilter));
    }
    if (state.hideOut) {
      list = list.filter((p) => !isOutStatus(p.inj));
    }
    if (state.minGames) {
      list = list.filter((p) => p.gp7 >= 2 || (state.windowKey === "sFp" && p.gp >= 5));
    }
    if (q) {
      list = list.filter(
        (p) => p.name.toLowerCase().includes(q) || p.team.toLowerCase().includes(q)
      );
    }

    const sortKey = state.sortKey === "window" ? state.windowKey : state.sortKey;
    list.sort((a, b) => (Number(b[sortKey]) || 0) - (Number(a[sortKey]) || 0));

    const container = $("fa-list");
    if (!list.length) {
      container.innerHTML = `<div class="period-card"><p class="muted">No players match your current filters.</p></div>`;
      return;
    }
    container.innerHTML = list.slice(0, 75).map((p) => renderPlayerRow(p)).join("");
  }

  function renderClaims() {
    const byId = new Map(state.players.map((p) => [p.id, p]));
    const meta = state.feed.meta;
    if (meta.myWaiverPick) {
      $("claims-subtitle").textContent = `Waiver Pick #${meta.myWaiverPick} — aim for ~${meta.myWaiverPick} ranked targets before Monday 12:00 PM ET.`;
    }

    const container = $("claims-list");
    const valid = state.claims.map((id) => byId.get(id)).filter(Boolean);
    if (!valid.length) {
      container.innerHTML = `<div class="period-card"><p class="muted">No claims starred yet. Tap ☆ next to any free agent in Hot FAs to add them here.</p></div>`;
      return;
    }

    container.innerHTML = valid
      .map(
        (p, idx) => `
        <div class="claim-row">
          <div class="claim-left" data-pid="${esc(p.id)}" style="cursor:pointer;">
            <span class="claim-rank">#${idx + 1}</span>
            <div class="player-main">
              <div class="player-name-line">
                <span class="player-name">${esc(p.name)}</span>
                <span class="badge badge-pos">${esc(p.pos.join("/"))}</span>
                ${injuryBadgeHtml(p.inj)}
                ${p.effectiveOwner ? `<span class="badge badge-out">Taken: ${esc(p.effectiveOwner)}</span>` : ""}
              </div>
              <div class="player-sub mono">
                ${esc(p.team)} · 7D ${p.fp7.toFixed(2)} · Szn ${p.sFp.toFixed(2)} · Next ${p.gNext}g (${p.pNext.toFixed(2)} pts)
              </div>
            </div>
          </div>
          <div class="claim-controls">
            <button type="button" class="mini-btn" data-move="up" data-idx="${idx}" aria-label="Move up">↑</button>
            <button type="button" class="mini-btn" data-move="down" data-idx="${idx}" aria-label="Move down">↓</button>
            <button type="button" class="mini-btn" data-remove="${esc(p.id)}" aria-label="Remove">×</button>
          </div>
        </div>
      `
      )
      .join("");
  }

  function renderOptimizerRow(item, { isStarter, hasLiveSlots }) {
    const p = item.player;
    const slotLabel = isStarter ? item.slot : "BN";
    const daysText = item.days && item.days.length ? item.days.join(", ") : "No games";
    const b2bBadge = item.b2b ? `<span class="badge badge-b2b" title="Back-to-back games in this period">B2B</span>` : "";

    let swapBadge = "";
    if (hasLiveSlots) {
      if (isStarter && !item.activeNow) {
        swapBadge = `<span class="badge badge-swap-in">IN ↑</span>`;
      } else if (!isStarter && item.activeNow) {
        swapBadge = `<span class="badge badge-swap-out">OUT ↓</span>`;
      }
    }

    return `
      <article class="opt-row ${isStarter ? "" : "bench-row"}" data-pid="${esc(p.id)}">
        <span class="slot-pill slot-${esc(slotLabel)}">${esc(slotLabel)}</span>

        <div class="player-main">
          <div class="player-name-line">
            <span class="player-name">${esc(p.name)}</span>
            <span class="badge badge-pos">${esc(p.pos.join("/"))}</span>
            ${injuryBadgeHtml(p.inj)}
            ${b2bBadge}
            ${swapBadge}
          </div>
          <div class="player-sub">
            <span>${esc(p.team || "—")}</span>
            <span>·</span>
            <span>${esc(daysText)}</span>
            <span>·</span>
            <span class="mono">Szn ${p.sFp.toFixed(2)} / 7D ${p.fp7.toFixed(2)}</span>
          </div>
        </div>

        <div class="opt-controls">
          <div class="stat-cell opt-rate">
            <div class="stat-k">Rate</div>
            <div class="stat-v">${item.rate.toFixed(2)}</div>
            <div class="stat-sub">per g</div>
          </div>

          <div class="game-stepper" data-stepper-stop="1">
            <button type="button" class="step-btn" data-step-pid="${esc(p.id)}" data-step-delta="-1" aria-label="Decrease games">−</button>
            <span class="step-val ${item.hasOverride ? "overridden" : ""}">${item.effGames}g</span>
            <button type="button" class="step-btn" data-step-pid="${esc(p.id)}" data-step-delta="1" aria-label="Increase games">+</button>
          </div>
        </div>

        <div class="stat-cell opt-proj">
          <div class="stat-k">Proj</div>
          <div class="stat-v primary">${item.proj.toFixed(2)}</div>
          <div class="stat-sub">${item.schedGames}g sched</div>
        </div>
      </article>
    `;
  }

  function renderTeamTab() {
    const owners = [...new Set(state.players.map((p) => p.effectiveOwner).filter(Boolean))].sort();
    const select = $("team-select");
    const myTeamCfg = (state.feed.meta.myTeam || "").toLowerCase();
    const w = state.feed.meta.windows;

    if (w) {
      $("period-btn-curr").textContent = `Current (${w.current.label})`;
      $("period-btn-next").textContent = `Next (${w.next.label})`;
    }
    document.querySelectorAll(".period-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.period === state.lineupPeriod);
    });

    const overrides = state.gameOverrides[state.lineupPeriod] || {};
    $("reset-overrides-btn").hidden = Object.keys(overrides).length === 0;

    if (!owners.length) {
      select.innerHTML = `<option value="">No rosters synced yet</option>`;
      $("team-swaps-card").hidden = true;
      $("team-summary").innerHTML = "";
      $("team-starters-list").innerHTML = `<div class="period-card"><p class="muted">Connect Fantrax API secrets or upload a Fantrax CSV export to optimize lineups.</p></div>`;
      $("team-bench-list").innerHTML = "";
      renderStandings();
      return;
    }

    if (!state.selectedTeam || !owners.includes(state.selectedTeam)) {
      const match = myTeamCfg ? owners.find((o) => o.toLowerCase().includes(myTeamCfg)) : null;
      state.selectedTeam = match || owners[0];
    }

    select.innerHTML = owners
      .map((o) => `<option value="${esc(o)}" ${o === state.selectedTeam ? "selected" : ""}>${esc(o)}</option>`)
      .join("");

    const roster = state.players.filter((p) => p.effectiveOwner === state.selectedTeam);
    const opt = window.CourtOptimizer.optimizeLineup(roster, state.lineupPeriod, overrides);
    state.lastOptimized = opt;

    // Swaps Callout Card (when live Fantrax ACTIVE/BENCH slots exist)
    const swapsEl = $("team-swaps-card");
    if (opt.hasLiveSlots) {
      swapsEl.hidden = false;
      const swapCount = Math.max(opt.toStart.length, opt.toBench.length);
      if (swapCount === 0) {
        swapsEl.className = "swaps-card optimal";
        swapsEl.innerHTML = `
          <div class="swaps-title">
            <span>Optimal lineup already set in Fantrax</span>
            <span class="mono">0 swaps</span>
          </div>
          <div class="muted">Your current active 12 matches the highest-projected 4G / 4F / 2C / 2UT lineup for this period.</div>
        `;
      } else {
        swapsEl.className = "swaps-card";
        const gainStr = opt.projGain > 0 ? `+${opt.projGain.toFixed(2)} pts` : `${opt.projGain.toFixed(2)} pts`;
        const inList = opt.toStart.map((x) => `${esc(x.player.name)} (${x.slot}, ${x.effGames}g)`).join(", ");
        const outList = opt.toBench.map((x) => `${esc(x.player.name)} (${x.effGames}g)`).join(", ");
        swapsEl.innerHTML = `
          <div class="swaps-title">
            <span>${swapCount} Swap${swapCount === 1 ? "" : "s"} Recommended vs. Current Fantrax Active</span>
            <span class="mono">${esc(gainStr)}</span>
          </div>
          <div class="swaps-lines">
            ${inList ? `<div><span class="swap-tag-in">START (IN):</span> ${inList}</div>` : ""}
            ${outList ? `<div><span class="swap-tag-out">BENCH (OUT):</span> ${outList}</div>` : ""}
          </div>
        `;
      }
    } else {
      swapsEl.hidden = true;
    }

    const b2bCount = [...opt.starters, ...opt.bench].filter((x) => x.b2b).length;
    const injCount = roster.filter((p) => p.inj).length;
    const gainKpi = opt.hasLiveSlots
      ? opt.projGain > 0.005
        ? `+${opt.projGain.toFixed(2)} pts`
        : "Optimal ✓"
      : "—";

    $("team-summary").innerHTML = `
      <div class="period-card">
        <div class="period-label">Optimal Projected</div>
        <div class="period-value mono">${opt.totalProj.toFixed(2)} pts</div>
      </div>
      <div class="period-card">
        <div class="period-label">Starter Games</div>
        <div class="period-value mono">${opt.totalGames} games</div>
      </div>
      <div class="period-card">
        <div class="period-label">vs. Current Active</div>
        <div class="period-value mono">${esc(gainKpi)}</div>
      </div>
      <div class="period-card">
        <div class="period-label">Flags / B2Bs</div>
        <div class="period-value mono">${injCount} inj · ${b2bCount} B2B</div>
      </div>
    `;

    $("team-starters-list").innerHTML = opt.starters
      .map((item) => renderOptimizerRow(item, { isStarter: true, hasLiveSlots: opt.hasLiveSlots }))
      .join("");

    $("team-bench-list").innerHTML = opt.bench
      .map((item) => renderOptimizerRow(item, { isStarter: false, hasLiveSlots: opt.hasLiveSlots }))
      .join("");

    renderStandings();
  }

  function renderStandings() {
    const standings = state.feed.standings || [];
    const block = $("standings-block");
    if (!standings.length) {
      block.hidden = true;
      return;
    }
    block.hidden = false;
    const total = standings.length;
    const myCfg = (state.feed.meta.myTeam || "").toLowerCase();

    $("standings-table").innerHTML = `
      <table class="data-table">
        <thead>
          <tr>
            <th>Rk</th>
            <th>Team</th>
            <th class="num">Rec</th>
            <th class="num">FPts</th>
            <th class="num">Waiver #</th>
          </tr>
        </thead>
        <tbody>
          ${standings
            .map((row) => {
              const isMine = myCfg && row.teamName.toLowerCase().includes(myCfg);
              const pick = total - row.rank + 1;
              return `
                <tr class="${isMine ? "highlight-row" : ""}">
                  <td class="num">${row.rank}</td>
                  <td>${esc(row.teamName)}</td>
                  <td class="num">${esc(row.record)}</td>
                  <td class="num">${Number(row.fpts || 0).toFixed(2)}</td>
                  <td class="num">#${pick}</td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    `;
  }

  function renderAllPool() {
    const q = state.allSearch.trim().toLowerCase();
    let list = [...state.players];
    if (state.allOwnerFilter === "FA") {
      list = list.filter((p) => !p.effectiveOwner);
    } else if (state.allOwnerFilter === "ROSTERED") {
      list = list.filter((p) => Boolean(p.effectiveOwner));
    }
    if (q) {
      list = list.filter(
        (p) =>
          p.name.toLowerCase().includes(q) ||
          p.team.toLowerCase().includes(q) ||
          (p.effectiveOwner || "").toLowerCase().includes(q)
      );
    }
    list.sort((a, b) => b.sFp - a.sFp);
    $("all-list").innerHTML = list
      .slice(0, 100)
      .map((p) => renderPlayerRow(p, { showOwner: true }))
      .join("");
  }

  function openPlayerDrawer(pid) {
    const p = state.players.find((x) => x.id === pid);
    if (!p) return;

    $("drawer-name").textContent = p.name;
    $("drawer-sub").textContent = `${p.team} · ${p.effectivePosRaw || p.pos.join("/")} · ${
      p.effectiveOwner ? `Owned by ${p.effectiveOwner}` : "Free Agent"
    }`;

    const injHtml = p.inj
      ? `<div class="info-banner" style="margin:0;"><strong>${esc(p.inj.status)}:</strong> ${esc(p.inj.note || "Listed on injury report.")}</div>`
      : "";

    const logsRows = (p.logs || [])
      .map(
        (g) => `
        <tr>
          <td class="mono">${esc(g.d)}</td>
          <td>${esc(g.opp)}</td>
          <td class="num">${g.min}</td>
          <td class="num">${g.pts}</td>
          <td class="num">${g.reb}</td>
          <td class="num">${g.ast}</td>
          <td class="num">${g.stl + g.blk}</td>
          <td class="num"><strong>${g.fp.toFixed(2)}</strong></td>
        </tr>
      `
      )
      .join("");

    $("drawer-body").innerHTML = `
      ${injHtml}
      <div class="drawer-grid">
        <div class="drawer-metric">
          <div class="stat-k">7D FP/G</div>
          <div class="stat-v primary">${p.fp7.toFixed(2)}</div>
        </div>
        <div class="drawer-metric">
          <div class="stat-k">14D FP/G</div>
          <div class="stat-v">${p.fp14.toFixed(2)}</div>
        </div>
        <div class="drawer-metric">
          <div class="stat-k">Season FP/G</div>
          <div class="stat-v">${p.sFp.toFixed(2)}</div>
        </div>
        <div class="drawer-metric">
          <div class="stat-k">7D MIN</div>
          <div class="stat-v">${p.min7.toFixed(1)} (${fmtDelta(p.minD, 1)})</div>
        </div>
        <div class="drawer-metric">
          <div class="stat-k">Curr (${p.gCurr}g)</div>
          <div class="stat-v">${p.pCurr.toFixed(2)}</div>
        </div>
        <div class="drawer-metric">
          <div class="stat-k">Next (${p.gNext}g)</div>
          <div class="stat-v">${p.pNext.toFixed(2)}</div>
        </div>
      </div>

      <div>
        <div class="stat-k" style="margin-bottom:8px;">Recent Per-Game Averages (7D)</div>
        <div class="period-card mono" style="font-size:0.84rem;">
          ${p.box.pts} PTS · ${p.box.reb} REB · ${p.box.ast} AST · ${p.box.stl} STL · ${p.box.blk} BLK · ${p.box.tpm} 3PM · ${p.box.to} TO
        </div>
      </div>

      <div>
        <div class="stat-k" style="margin-bottom:8px;">Last 5 Game Logs</div>
        <table class="data-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Opp</th>
              <th class="num">Min</th>
              <th class="num">Pts</th>
              <th class="num">Reb</th>
              <th class="num">Ast</th>
              <th class="num">Stk</th>
              <th class="num">FP</th>
            </tr>
          </thead>
          <tbody>${logsRows || `<tr><td colspan="8" class="muted">No recent games.</td></tr>`}</tbody>
        </table>
      </div>
    `;

    $("drawer-backdrop").hidden = false;
    $("player-drawer").classList.add("open");
    $("player-drawer").setAttribute("aria-hidden", "false");
  }

  function closeDrawer() {
    $("drawer-backdrop").hidden = true;
    $("player-drawer").classList.remove("open");
    $("player-drawer").setAttribute("aria-hidden", "true");
  }

  function switchTab(tab) {
    state.tab = tab;
    document.querySelectorAll(".nav-tab, .mobile-tab").forEach((el) => {
      el.classList.toggle("active", el.dataset.tab === tab);
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      const isActive = panel.id === `tab-${tab}`;
      panel.hidden = !isActive;
      panel.classList.toggle("active", isActive);
    });
    renderActiveTab();
  }

  function renderActiveTab() {
    if (!state.feed) return;
    if (state.tab === "fa") renderHotFAs();
    else if (state.tab === "claims") renderClaims();
    else if (state.tab === "team") renderTeamTab();
    else if (state.tab === "all") renderAllPool();
  }

  function renderAll() {
    state.players = computeEffectivePlayers();
    const gen = new Date(state.feed.meta.generatedAt);
    const fmt = isNaN(gen.getTime())
      ? state.feed.meta.asOf
      : gen.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    $("meta-line").textContent = `Updated ${fmt} · ${state.players.length} NBA players`;

    updateRosterSyncPill();
    updateClaimsBadges();
    renderPeriodStrip();
    renderActiveTab();
  }

  async function unlockWithPasscode(passcode, remember) {
    const errEl = $("unlock-error");
    const btn = $("unlock-btn");
    errEl.hidden = true;
    btn.disabled = true;
    btn.textContent = "Decrypting…";

    try {
      const resp = await fetch(`${FEED_URL}?t=${Date.now()}`, { cache: "no-store" });
      if (!resp.ok) {
        throw new Error(
          resp.status === 404
            ? "Encrypted feed not published yet. Run the Daily Update GitHub Action first."
            : `Could not load encrypted feed (HTTP ${resp.status}).`
        );
      }
      const envelope = await resp.json();
      const feed = await window.CourtCrypto.decryptEnvelope(envelope, passcode);
      state.feed = feed;

      if (remember) {
        localStorage.setItem(PASS_KEY, passcode);
      } else {
        localStorage.removeItem(PASS_KEY);
      }

      $("lock-screen").hidden = true;
      $("app-shell").hidden = false;
      renderAll();
    } catch (err) {
      errEl.textContent = err.message || "Failed to decrypt feed.";
      errEl.hidden = false;
      localStorage.removeItem(PASS_KEY);
    } finally {
      btn.disabled = false;
      btn.textContent = "Unlock Feed";
    }
  }

  function bindEvents() {
    $("toggle-pass-btn").addEventListener("click", () => {
      const input = $("passcode-input");
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      $("toggle-pass-btn").textContent = show ? "Hide" : "Show";
    });

    $("unlock-form").addEventListener("submit", (e) => {
      e.preventDefault();
      unlockWithPasscode($("passcode-input").value, $("remember-checkbox").checked);
    });

    $("lock-btn").addEventListener("click", () => {
      localStorage.removeItem(PASS_KEY);
      state.feed = null;
      state.players = [];
      $("passcode-input").value = "";
      $("app-shell").hidden = true;
      $("lock-screen").hidden = false;
      closeDrawer();
    });

    $("theme-btn").addEventListener("click", () => {
      const curr = document.documentElement.getAttribute("data-theme") || "light";
      applyTheme(curr === "dark" ? "light" : "dark");
    });

    document.querySelectorAll(".nav-tab, .mobile-tab").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });

    document.querySelectorAll(".seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.windowKey = btn.dataset.window;
        renderHotFAs();
      });
    });

    document.querySelectorAll(".pos-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".pos-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.posFilter = btn.dataset.pos;
        renderHotFAs();
      });
    });

    $("fa-search").addEventListener("input", (e) => {
      state.search = e.target.value;
      renderHotFAs();
    });

    $("fa-sort").addEventListener("change", (e) => {
      state.sortKey = e.target.value;
      renderHotFAs();
    });

    $("hide-out-toggle").addEventListener("change", (e) => {
      state.hideOut = e.target.checked;
      renderHotFAs();
    });

    $("min-games-toggle").addEventListener("change", (e) => {
      state.minGames = e.target.checked;
      renderHotFAs();
    });

    $("all-search").addEventListener("input", (e) => {
      state.allSearch = e.target.value;
      renderAllPool();
    });

    $("all-owner-filter").addEventListener("change", (e) => {
      state.allOwnerFilter = e.target.value;
      renderAllPool();
    });

    $("team-select").addEventListener("change", (e) => {
      state.selectedTeam = e.target.value;
      renderTeamTab();
    });

    document.querySelectorAll(".period-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.lineupPeriod = btn.dataset.period;
        renderTeamTab();
      });
    });

    $("reset-overrides-btn").addEventListener("click", () => {
      state.gameOverrides[state.lineupPeriod] = {};
      renderTeamTab();
    });

    $("copy-lineup-btn").addEventListener("click", async () => {
      const opt = state.lastOptimized;
      if (!opt || !opt.starters.length) return;
      const w = state.feed.meta.windows;
      const label = state.lineupPeriod === "next" ? w.next.label : w.current.label;
      const lines = [
        `${state.selectedTeam} — Optimal Lineup (${label})`,
        ...opt.starters.map((x) => `${x.slot.padEnd(2)} | ${x.player.name} (${x.effGames}g) — ${x.proj.toFixed(2)}`),
        `Total: ${opt.totalProj.toFixed(2)} pts (${opt.totalGames} games)`,
      ];
      if (opt.toStart.length || opt.toBench.length) {
        lines.push(`IN: ${opt.toStart.map((x) => x.player.name).join(", ") || "None"}`);
        lines.push(`OUT: ${opt.toBench.map((x) => x.player.name).join(", ") || "None"}`);
      }
      const text = lines.join("\n");
      try {
        await navigator.clipboard.writeText(text);
        $("copy-lineup-btn").textContent = "Copied!";
        setTimeout(() => ($("copy-lineup-btn").textContent = "Copy Lineup"), 1500);
      } catch (_) {
        alert(text);
      }
    });

    // Delegate star clicks, game steppers, and player drawer opens
    document.addEventListener("click", (e) => {
      const stepBtn = e.target.closest("[data-step-pid]");
      if (stepBtn) {
        e.stopPropagation();
        const pid = stepBtn.dataset.stepPid;
        const delta = Number(stepBtn.dataset.stepDelta || 0);
        const opt = state.lastOptimized;
        if (opt) {
          const allItems = [...opt.starters, ...opt.bench];
          const found = allItems.find((x) => x.id === pid);
          if (found) {
            const nextVal = Math.max(0, Math.min(5, found.effGames + delta));
            const map = state.gameOverrides[state.lineupPeriod];
            if (nextVal === found.defaultGames) {
              delete map[pid];
            } else {
              map[pid] = nextVal;
            }
            renderTeamTab();
          }
        }
        return;
      }

      if (e.target.closest("[data-stepper-stop]")) {
        e.stopPropagation();
        return;
      }

      const starBtn = e.target.closest("[data-star]");
      if (starBtn) {
        e.stopPropagation();
        const pid = starBtn.dataset.star;
        const idx = state.claims.indexOf(pid);
        if (idx >= 0) state.claims.splice(idx, 1);
        else state.claims.push(pid);
        saveClaims();
        renderActiveTab();
        return;
      }

      const moveBtn = e.target.closest("[data-move]");
      if (moveBtn) {
        const idx = Number(moveBtn.dataset.idx);
        const dir = moveBtn.dataset.move === "up" ? -1 : 1;
        const next = idx + dir;
        if (next >= 0 && next < state.claims.length) {
          [state.claims[idx], state.claims[next]] = [state.claims[next], state.claims[idx]];
          saveClaims();
          renderClaims();
        }
        return;
      }

      const remBtn = e.target.closest("[data-remove]");
      if (remBtn) {
        state.claims = state.claims.filter((id) => id !== remBtn.dataset.remove);
        saveClaims();
        renderClaims();
        return;
      }

      const row = e.target.closest("[data-pid]");
      if (row) {
        openPlayerDrawer(row.dataset.pid);
      }
    });

    $("copy-claims-btn").addEventListener("click", async () => {
      const byId = new Map(state.players.map((p) => [p.id, p]));
      const text = state.claims
        .map((id) => byId.get(id))
        .filter(Boolean)
        .map((p, i) => `${i + 1}. ${p.name} (${p.team}, ${p.pos.join("/")}) — 7D: ${p.fp7.toFixed(2)}, Next ${p.gNext}g: ${p.pNext.toFixed(2)}`)
        .join("\n");
      if (!text) return;
      try {
        await navigator.clipboard.writeText(text);
        $("copy-claims-btn").textContent = "Copied!";
        setTimeout(() => ($("copy-claims-btn").textContent = "Copy Ranked List"), 1500);
      } catch (_) {
        alert(text);
      }
    });

    $("clear-claims-btn").addEventListener("click", () => {
      state.claims = [];
      saveClaims();
      renderClaims();
    });

    $("drawer-close").addEventListener("click", closeDrawer);
    $("drawer-backdrop").addEventListener("click", closeDrawer);

    // CSV Modal
    const openCsvModal = () => {
      $("csv-modal-backdrop").hidden = false;
      $("csv-modal").hidden = false;
      $("csv-status").textContent = state.localCsv
        ? `Loaded ${state.localCsv.count} rostered players locally.`
        : "";
    };
    const closeCsvModal = () => {
      $("csv-modal-backdrop").hidden = true;
      $("csv-modal").hidden = true;
    };

    $("roster-sync-pill").addEventListener("click", openCsvModal);
    $("csv-close-btn").addEventListener("click", closeCsvModal);
    $("csv-done-btn").addEventListener("click", closeCsvModal);
    $("csv-modal-backdrop").addEventListener("click", closeCsvModal);

    $("csv-file-input").addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      try {
        const text = await file.text();
        const parsed = window.CourtCsv.parseFantraxCsv(text);
        window.CourtCsv.saveLocalRosters(parsed);
        state.localCsv = parsed;
        $("csv-status").textContent = `Filtered ${parsed.count} rostered players locally.`;
        renderAll();
      } catch (err) {
        $("csv-status").textContent = `Error: ${err.message}`;
      }
    });

    $("csv-clear-btn").addEventListener("click", () => {
      window.CourtCsv.clearLocalRosters();
      state.localCsv = null;
      $("csv-status").textContent = "Cleared local CSV filter.";
      renderAll();
    });
  }

  function init() {
    applyTheme(localStorage.getItem(THEME_KEY) || "light");
    bindEvents();
    const savedPass = localStorage.getItem(PASS_KEY);
    if (savedPass) {
      unlockWithPasscode(savedPass, true);
    }
  }

  init();
})();
