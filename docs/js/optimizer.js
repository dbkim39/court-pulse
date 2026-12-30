/**
 * Exact 4G / 4F / 2C / 2UT lineup optimizer with Fantrax last-name sorting,
 * B2B/injury-aware game overrides, and live ACTIVE/BENCH swap diff.
 */
(function (global) {
  const SLOTS = ["G", "G", "G", "G", "F", "F", "F", "F", "C", "C", "UT", "UT"];
  const SLOT_ORDER = ["G", "F", "C", "UT"];
  const SUFFIX_RE = /\b(jr|sr|ii|iii|iv|v)\.?$/i;

  function isOutInjury(inj) {
    if (!inj || !inj.status) return false;
    const s = String(inj.status).toLowerCase();
    return s.includes("out") || s.includes("susp");
  }

  function lastNameKey(fullName) {
    const cleaned = String(fullName || "")
      .trim()
      .replace(SUFFIX_RE, "")
      .trim();
    const parts = cleaned.split(/\s+/);
    const last = parts.length > 1 ? parts[parts.length - 1] : cleaned;
    return `${last.toLowerCase()} ${cleaned.toLowerCase()}`;
  }

  function blendedRate(p) {
    if (typeof p.blend === "number" && !Number.isNaN(p.blend)) {
      return p.blend;
    }
    const recent = p.gp7 >= 2 ? p.fp7 : p.gp14 > 0 ? p.fp14 : p.fp3;
    return ((Number(p.sFp) || 0) + (Number(recent) || 0)) / 2;
  }

  function isCurrentlyActive(p) {
    const s = String(p.fxSlot || "").toUpperCase();
    return s === "ACTIVE" || s === "ACT" || s === "STARTER";
  }

  /**
   * Solve the mathematically optimal 12-player lineup for `roster` in `period` ("curr" | "next").
   * `overrides` maps player.id -> overridden integer game count.
   */
  function optimizeLineup(roster, period, overrides = {}) {
    const isNext = period === "next";
    const items = roster.map((p) => {
      const schedGames = isNext ? Number(p.gNext || 0) : Number(p.gCurr || 0);
      const days = isNext ? p.dNext || [] : p.dCurr || [];
      const b2b = isNext ? Boolean(p.b2bNext) : Boolean(p.b2bCurr);
      const outByDefault = isOutInjury(p.inj);
      const defaultGames = outByDefault ? 0 : schedGames;
      const hasOverride = Object.prototype.hasOwnProperty.call(overrides, p.id);
      const effGames = hasOverride ? Math.max(0, Number(overrides[p.id])) : defaultGames;
      const rate = blendedRate(p);
      const proj = Math.round(rate * effGames * 100) / 100;
      const posList = Array.isArray(p.pos) && p.pos.length ? p.pos : ["F"];
      return {
        player: p,
        id: p.id,
        pos: posList,
        schedGames,
        defaultGames,
        effGames,
        hasOverride,
        days,
        b2b,
        outByDefault,
        rate,
        proj,
        activeNow: isCurrentlyActive(p),
      };
    });

    // Sort candidates descending by projected points (then rate) for fast branch-and-bound pruning
    items.sort((a, b) => b.proj - a.proj || b.rate - a.rate || lastNameKey(a.player.name).localeCompare(lastNameKey(b.player.name)));

    const n = items.length;
    const targetSlots = SLOTS.slice(0, Math.min(SLOTS.length, n));

    // Precompute optimistic upper bound for remaining slots
    const maxRem = new Array(targetSlots.length + 1).fill(0);
    for (let k = 0; k < targetSlots.length; k++) {
      let sum = 0;
      const rem = targetSlots.length - k;
      for (let i = 0; i < Math.min(rem, n); i++) sum += items[i].proj;
      maxRem[k] = sum;
    }

    let bestScore = -1;
    let bestNaturalBonus = -1;
    let bestAssign = null;
    const used = new Uint8Array(n);
    const current = new Array(targetSlots.length);

    function search(slotIdx, accScore, accBonus) {
      if (slotIdx === targetSlots.length) {
        if (
          accScore > bestScore + 1e-6 ||
          (Math.abs(accScore - bestScore) <= 1e-6 && accBonus > bestNaturalBonus)
        ) {
          bestScore = accScore;
          bestNaturalBonus = accBonus;
          bestAssign = current.slice();
        }
        return;
      }

      if (accScore + maxRem[slotIdx] < bestScore - 1e-6) {
        return;
      }

      const sl = targetSlots[slotIdx];
      // Canonical order within identical consecutive slot types avoids duplicate permutations
      let startIdx = 0;
      if (slotIdx > 0 && targetSlots[slotIdx] === targetSlots[slotIdx - 1]) {
        startIdx = current[slotIdx - 1].idx + 1;
      }

      for (let i = startIdx; i < n; i++) {
        if (used[i]) continue;
        const item = items[i];
        if (sl !== "UT" && !item.pos.includes(sl)) continue;

        // Slight tie-break preference for placing single-position players in their native slot
        // and keeping currently active Fantrax players in their existing active status on exact ties
        let bonus = 0;
        if (sl !== "UT" && item.pos.length === 1) bonus += 2;
        else if (sl !== "UT") bonus += 1;
        if (item.activeNow) bonus += 0.5;

        used[i] = 1;
        current[slotIdx] = { slot: sl, idx: i, item };
        search(slotIdx + 1, accScore + item.proj, accBonus + bonus);
        used[i] = 0;
      }
    }

    search(0, 0, 0);

    // Fallback if a bizarre roster lacks 2 C's or 4 F's: greedy fill remaining valid slots
    if (!bestAssign) {
      const taken = new Set();
      bestAssign = [];
      for (const sl of targetSlots) {
        const pickIdx = items.findIndex(
          (it, idx) => !taken.has(idx) && (sl === "UT" || it.pos.includes(sl))
        );
        if (pickIdx >= 0) {
          taken.add(pickIdx);
          bestAssign.push({ slot: sl, idx: pickIdx, item: items[pickIdx] });
        }
      }
    }

    // Group & sort in exact Fantrax order: G G G G / F F F F / C C / UT UT, alphabetized by last name
    const starterIds = new Set(bestAssign.map((a) => a.item.id));
    const starters = [];
    for (const sl of SLOT_ORDER) {
      const group = bestAssign
        .filter((a) => a.slot === sl)
        .sort((a, b) => lastNameKey(a.item.player.name).localeCompare(lastNameKey(b.item.player.name)));
      for (const g of group) {
        starters.push({ slot: sl, ...g.item });
      }
    }

    const bench = items
      .filter((it) => !starterIds.has(it.id))
      .sort((a, b) => b.proj - a.proj || lastNameKey(a.player.name).localeCompare(lastNameKey(b.player.name)));

    const totalProj = Math.round(starters.reduce((s, x) => s + x.proj, 0) * 100) / 100;
    const totalGames = starters.reduce((s, x) => s + x.effGames, 0);

    const hasLiveSlots = items.some((it) => Boolean(it.player.fxSlot));
    const toStart = hasLiveSlots ? starters.filter((x) => !x.activeNow) : [];
    const toBench = hasLiveSlots ? bench.filter((x) => x.activeNow) : [];
    const currentActiveProj = hasLiveSlots
      ? Math.round(items.filter((x) => x.activeNow).reduce((s, x) => s + x.proj, 0) * 100) / 100
      : null;
    const projGain =
      currentActiveProj !== null ? Math.round((totalProj - currentActiveProj) * 100) / 100 : null;

    return {
      period,
      starters,
      bench,
      totalProj,
      totalGames,
      hasLiveSlots,
      toStart,
      toBench,
      currentActiveProj,
      projGain,
    };
  }

  global.CourtOptimizer = {
    SLOTS,
    optimizeLineup,
    lastNameKey,
    blendedRate,
    isOutInjury,
    isCurrentlyActive,
  };
})(typeof window !== "undefined" ? window : globalThis);
