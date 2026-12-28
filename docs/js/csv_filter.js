/**
 * Local Fantrax CSV roster parser (runs 100% in browser, stored only in localStorage).
 */
(function (global) {
  const STORAGE_KEY = "cp_local_roster_csv_v1";

  function normalizeName(name) {
    if (!name) return "";
    let s = name.normalize("NFKD").replace(/[\u0300-\u036f]/g, "");
    if (s.includes(",")) {
      const [last, first] = s.split(",", 2);
      s = `${first.trim()} ${last.trim()}`;
    }
    return s
      .toLowerCase()
      .replace(/[-'.]/g, " ")
      .replace(/\b(jr|sr|ii|iii|iv|v)\b/g, "")
      .replace(/[^a-z0-9 ]+/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function parseCsvLine(line) {
    const out = [];
    let cur = "";
    let inQuotes = false;
    for (let i = 0; i < line.length; i++) {
      const ch = line[i];
      if (ch === '"') {
        if (inQuotes && line[i + 1] === '"') {
          cur += '"';
          i++;
        } else {
          inQuotes = !inQuotes;
        }
      } else if (ch === "," && !inQuotes) {
        out.push(cur.trim());
        cur = "";
      } else {
        cur += ch;
      }
    }
    out.push(cur.trim());
    return out;
  }

  function parseFantraxCsv(text) {
    const lines = text.replace(/^\uFEFF/, "").split(/\r?\n/).filter((l) => l.trim());
    if (lines.length < 2) {
      throw new Error("CSV appears empty.");
    }
    const headers = parseCsvLine(lines[0]).map((h) => h.toLowerCase());
    const playerIdx = headers.findIndex((h) => h === "player" || h === "name");
    const statusIdx = headers.findIndex((h) => h === "status" || h === "owner" || h === "fantasy team");
    const posIdx = headers.findIndex((h) => h === "position" || h === "pos");
    const salIdx = headers.findIndex((h) => h === "salary" || h === "sal");

    if (playerIdx === -1 || statusIdx === -1) {
      throw new Error("Could not find 'Player' and 'Status' columns in CSV.");
    }

    const rostered = {};
    let count = 0;
    for (let i = 1; i < lines.length; i++) {
      const cols = parseCsvLine(lines[i]);
      const name = cols[playerIdx] || "";
      const status = (cols[statusIdx] || "").trim();
      if (!name || !status) continue;
      if (["FA", "W", "WAIVERS", "FREE AGENT", "-"].includes(status.toUpperCase())) continue;

      const norm = normalizeName(name);
      if (!norm) continue;
      rostered[norm] = {
        owner: status,
        posRaw: posIdx >= 0 ? (cols[posIdx] || "").toUpperCase() : "",
        salary: salIdx >= 0 ? cols[salIdx] : null,
      };
      count++;
    }
    return { count, rostered, updatedAt: new Date().toISOString() };
  }

  function saveLocalRosters(parsed) {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(parsed));
  }

  function loadLocalRosters() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (_) {
      return null;
    }
  }

  function clearLocalRosters() {
    localStorage.removeItem(STORAGE_KEY);
  }

  global.CourtCsv = {
    normalizeName,
    parseFantraxCsv,
    saveLocalRosters,
    loadLocalRosters,
    clearLocalRosters,
  };
})(window);
