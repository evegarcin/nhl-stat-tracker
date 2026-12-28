/* Puck Lab — local NHL Stat Tracker dashboard.
   No build step: vanilla JS over the read-only Flask JSON API. */

(() => {
  "use strict";

  const state = {
    meta: null,
    overview: null,
    current: null,
    prospects: null,
    players: null,
    breakouts: null,
    teams: null,
    goalies: null,
    teamAnalysis: null,
    playoffAnalysis: null,
    data: null,
    modelsRendered: false,
    playerSearchSeed: "",
    ask: { question: "", loading: false, result: null, error: null, provider: null, providerLoaded: false },
  };

  const VIEW_META = {
    overview: {
      title: "Overview",
      subtitle: "Current projections, the 2026 draft board, and a model summary",
    },
    current: {
      title: "Current season",
      subtitle: "Cutoff-validated rest-of-season player point projections",
    },
    prospects: {
      title: "Draft prospects",
      subtitle: "2026 draft class: regular-status probabilities, career scoring, and scouting context",
    },
    players: {
      title: "Players",
      subtitle: "Career player totals, draft pedigree, and season-level detail",
    },
    breakouts: {
      title: "Breakouts & rookies",
      subtitle: "Year-over-year risers, drivers, and rookie-season comparisons",
    },
    teamanalysis: {
      title: "Team analysis",
      subtitle: "Playoff odds, injury/IR impact, and load-bearing players",
    },
    playoffs: {
      title: "Playoff predictor",
      subtitle: "Historical playoff performers, series model, and continuously updated title odds",
    },
    teams: {
      title: "Teams",
      subtitle: "Team scoring, expected-goal, and possession profiles by season",
    },
    goalies: {
      title: "Goalies",
      subtitle: "Goalie workload, save performance, and goals saved above expected",
    },
    models: {
      title: "Models & validation",
      subtitle: "Out-of-time metrics, assumption checks, conformal intervals, and enrichment tests",
    },
    data: {
      title: "Data & sources",
      subtitle: "Cached sources, database inventory, validation checks, and generated artifacts",
    },
  };

  // ---------- Utilities ----------
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[ch]));
  }

  function isNum(value) {
    return value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));
  }

  function fmt(value, digits = 2) {
    if (!isNum(value)) return "—";
    return Number(value).toLocaleString(undefined, {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
  }

  function fmtInt(value) {
    if (!isNum(value)) return "—";
    return Math.round(Number(value)).toLocaleString();
  }

  function fmtPct(value, digits = 1) {
    if (!isNum(value)) return "—";
    return `${(Number(value) * 100).toFixed(digits)}%`;
  }

  function fmtSigned(value, digits = 2, suffix = "") {
    if (!isNum(value)) return "—";
    const n = Number(value);
    const sign = n > 0 ? "+" : "";
    return `${sign}${n.toFixed(digits)}${suffix}`;
  }

  function fmtDeltaPp(value, digits = 1) {
    if (!isNum(value)) return "—";
    const n = Number(value) * 100;
    return `${n > 0 ? "+" : ""}${n.toFixed(digits)} pp`;
  }

  function signClass(value) {
    if (!isNum(value)) return "muted";
    const n = Number(value);
    if (n > 0) return "pos";
    if (n < 0) return "neg";
    return "muted";
  }

  function injuryBadge(group, status) {
    const label = group || status || "";
    if (!label) return "";
    const tone = label === "IR" ? "red" : label === "Out" ? "amber" : label === "Day-To-Day" || label === "Doubtful" ? "amber" : "outline";
    const text = label === "IR" ? "IR" : label === "Day-To-Day" ? "DTD" : label;
    return ` ${badge(text, tone)}`;
  }

  function fmtDeltaPct(value, digits = 1) {
    if (!isNum(value)) return "—";
    let n = Number(value) * 100;
    if (Math.abs(n) < 0.05) n = 0;
    return `${n > 0 ? "+" : ""}${n.toFixed(digits)} pp`;
  }

  function effectiveRos(row) {
    return isNum(row.injury_adjusted_ros_points) ? Number(row.injury_adjusted_ros_points) : Number(row.projected_ros_points);
  }

  function effectiveFinal(row) {
    return isNum(row.injury_adjusted_final_points) ? Number(row.injury_adjusted_final_points) : Number(row.projected_final_points);
  }

  function fmtP(value) {
    if (!isNum(value)) return "—";
    const n = Number(value);
    if (n < 0.0001) return n.toExponential(1);
    return n.toFixed(4);
  }

  function fmtBytes(size) {
    if (!isNum(size)) return "—";
    const n = Number(size);
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  }

  function fmtUtc(value) {
    if (!value) return "—";
    return String(value).replace("T", " ").slice(0, 16) + " UTC";
  }

  function fmtShortDate(value) {
    if (!value) return "—";
    return String(value).slice(0, 10);
  }

  function fmtLocalDateTime(value) {
    if (!value) return "—";
    const text = String(value).trim();
    const match = text.match(/^(\d{4}-\d\d-\d\d)[ T](\d\d:\d\d:\d\d)(?:\.\d+)?([+-]\d\d:?\d\d|Z)?$/);
    let date;
    if (match) {
      let zone = match[3] || "";
      if (zone && /^[+-]\d{4}$/.test(zone)) zone = `${zone.slice(0, 3)}:${zone.slice(3)}`;
      date = new Date(`${match[1]}T${match[2]}${zone}`);
    } else {
      date = new Date(text);
    }
    if (Number.isNaN(date.getTime())) return text.replace(/\.\d+/, "").slice(0, 16);
    return date.toLocaleString(undefined, {
      year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
    });
  }

  function heightText(inches) {
    if (!isNum(inches)) return "—";
    const n = Math.round(Number(inches));
    return `${Math.floor(n / 12)}' ${n % 12}"`;
  }

  function debounce(fn, ms = 200) {
    let timer;
    return (...args) => {
      clearTimeout(timer);
      timer = setTimeout(() => fn(...args), ms);
    };
  }

  function teamChip(team, light = false) {
    if (!team) return "";
    return `<span class="team-chip${light ? " light" : ""}">${esc(team)}</span>`;
  }

  function badge(text, tone = "") {
    return `<span class="badge ${tone}">${esc(text)}</span>`;
  }

  function probCell(value) {
    if (!isNum(value)) return "—";
    const pct = Math.max(0, Math.min(100, Number(value) * 100));
    return `<div class="prob-bar"><span class="prob-track"><span class="prob-fill" style="width:${pct.toFixed(1)}%"></span></span><span>${pct.toFixed(1)}%</span></div>`;
  }

  function fmtProb(value, digits = 3) {
    return isNum(value) ? Number(value).toFixed(digits) : "—";
  }

  function fmtRatioOdds(prob) {
    if (!isNum(prob)) return "—";
    const p = Number(prob);
    if (p >= 0.995) return "Lock";
    if (p <= 0) return "10000:1+";
    const target = (1 - p) / p;
    const odds = [
      [1, 200], [1, 150], [1, 100], [1, 75], [1, 50], [1, 40], [1, 33], [1, 25], [1, 20],
      [1, 10], [1, 5], [1, 4], [1, 3], [1, 2], [2, 3], [3, 4], [4, 5], [1, 1],
      [5, 4], [6, 5], [11, 8], [7, 5], [3, 2], [8, 5], [5, 3], [2, 1],
      [5, 2], [3, 1], [4, 1], [5, 1], [10, 1], [20, 1], [50, 1], [100, 1],
      [200, 1], [300, 1], [500, 1], [1000, 1], [2000, 1], [3000, 1], [5000, 1], [10000, 1],
    ];
    let best = odds[0];
    let bestDistance = Infinity;
    for (const [num, den] of odds) {
      const ratio = num / den;
      const distance = Math.abs(Math.log(ratio) - Math.log(target));
      if (distance < bestDistance) {
        bestDistance = distance;
        best = [num, den];
      }
    }
    return `${best[0]}:${best[1]}`;
  }

  function probDecimalCell(value) {
    if (!isNum(value)) return "—";
    const pct = Math.max(0, Math.min(100, Number(value) * 100));
    return `<div class="prob-bar"><span class="prob-track"><span class="prob-fill" style="width:${pct.toFixed(1)}%"></span></span><span>${fmtProb(value, 3)}</span></div>`;
  }

  function loadingHtml(label = "Loading…") {
    return `<div class="skeleton"><div class="sk-line w40"></div><div class="sk-line"></div><div class="sk-line"></div><div class="sk-line w60"></div><span class="muted small">${esc(label)}</span></div>`;
  }

  function errorHtml(message) {
    return `<div class="empty-state"><strong>Could not load this view</strong><span>${esc(message)}</span></div>`;
  }

  let toastTimer;
  function toast(message) {
    const el = $("#toast");
    el.textContent = message;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 2400);
  }

  async function api(path, params = null) {
    const url = new URL(path, window.location.origin);
    if (params) {
      Object.entries(params).forEach(([key, value]) => {
        if (value !== "" && value !== null && value !== undefined) {
          url.searchParams.set(key, value);
        }
      });
    }
    const response = await fetch(url, { headers: { Accept: "application/json" } });
    if (!response.ok) {
      let message = `Request failed (${response.status})`;
      try {
        const body = await response.json();
        if (body && body.error) message = body.error;
      } catch (_err) { /* ignore */ }
      throw new Error(message);
    }
    return response.json();
  }

  async function apiPost(path) {
    const response = await fetch(path, { method: "POST", headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error(`Request failed (${response.status})`);
    return response.json();
  }

  function defaultOrderFor(key) {
    return ["skater_prospect_rank", "goalie_prospect_rank", "overall_pick", "player_name", "age", "team"].includes(key)
      ? "asc"
      : "desc";
  }

  function sortableTh(label, key, currentSort, currentOrder, align = "") {
    const active = currentSort === key;
    const ind = active ? `<span class="sort-ind">${currentOrder === "asc" ? "▲" : "▼"}</span>` : "";
    return `<th class="sortable ${align}" data-sort="${esc(key)}">${esc(label)}${ind}</th>`;
  }

  function setSelectOptions(select, values, selectedValue) {
    const signature = values.join("|");
    if (select.dataset.signature !== signature) {
      const placeholder = select.dataset.placeholder || "";
      select.innerHTML = (placeholder ? `<option value="">${esc(placeholder)}</option>` : "") +
        values.map((v) => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
      select.dataset.signature = signature;
    }
    if (selectedValue !== undefined && selectedValue !== null) select.value = selectedValue;
  }

  // ---------- Charts ----------
  function lineChart(series, options = {}) {
    const height = options.height || 190;
    const width = 680;
    const padL = 42, padR = 16, padT = 16, padB = 30;
    const validSeries = series
      .map((s) => ({ ...s, points: (s.points || []).filter((p) => isNum(p.value)) }))
      .filter((s) => s.points.length);
    if (!validSeries.length) return `<div class="empty-state">No trend data available.</div>`;

    const labels = validSeries[0].points.map((p) => p.label);
    const n = labels.length;
    const allValues = validSeries.flatMap((s) => s.points.map((p) => Number(p.value)));
    let minVal = Math.min(...allValues);
    let maxVal = Math.max(...allValues);
    if (minVal === maxVal) { minVal -= 0.1; maxVal += 0.1; }
    const padding = (maxVal - minVal) * 0.12;
    minVal -= padding;
    maxVal += padding;
    if (options.zeroFloor && minVal < 0 && Math.min(...allValues) >= 0) minVal = 0;

    const x = (i) => padL + (n === 1 ? 0 : (i * (width - padL - padR)) / (n - 1));
    const y = (v) => padT + ((maxVal - v) / (maxVal - minVal)) * (height - padT - padB);
    const tickFormat = options.tickFormat || ((v) => v.toFixed(2));

    let svg = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(options.ariaLabel || "Line chart")}">`;
    for (let g = 0; g <= 3; g += 1) {
      const value = minVal + ((maxVal - minVal) * g) / 3;
      const gy = y(value);
      svg += `<line x1="${padL}" y1="${gy.toFixed(1)}" x2="${width - padR}" y2="${gy.toFixed(1)}" stroke="#e4e7ec" stroke-width="1"/>`;
      svg += `<text x="${padL - 6}" y="${(gy + 3.5).toFixed(1)}" text-anchor="end" font-size="10" fill="#98a2b3">${esc(tickFormat(value))}</text>`;
    }
    const labelStep = Math.max(1, Math.ceil((n - 1) / 5));
    let lastLabelIndex = -1;
    for (let i = 0; i < n; i += labelStep) {
      svg += `<text x="${x(i).toFixed(1)}" y="${height - 8}" text-anchor="middle" font-size="10" fill="#98a2b3">${esc(labels[i])}</text>`;
      lastLabelIndex = i;
    }
    if (n > 1 && lastLabelIndex !== n - 1 && (x(n - 1) - x(lastLabelIndex)) >= 48) {
      svg += `<text x="${x(n - 1).toFixed(1)}" y="${height - 8}" text-anchor="end" font-size="10" fill="#98a2b3">${esc(labels[n - 1])}</text>`;
    }
    validSeries.forEach((s) => {
      const color = s.color || "#d6232b";
      const coords = s.points.map((p, i) => `${x(i).toFixed(1)},${y(Number(p.value)).toFixed(1)}`).join(" ");
      if (s.points.length > 1) {
        svg += `<polyline points="${coords}" fill="none" stroke="${color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>`;
      }
      s.points.forEach((p, i) => {
        svg += `<circle cx="${x(i).toFixed(1)}" cy="${y(Number(p.value)).toFixed(1)}" r="3" fill="#ffffff" stroke="${color}" stroke-width="2"><title>${esc(`${s.name || ""} ${p.label}: ${tickFormat(Number(p.value))}`)}</title></circle>`;
      });
    });
    svg += "</svg>";
    const legend = validSeries.length > 1
      ? `<div class="spark-legend">${validSeries.map((s) => `<span><i style="background:${s.color || "#d6232b"}"></i>${esc(s.name || "")}</span>`).join("")}</div>`
      : "";
    return `<div class="spark-wrap">${legend}${svg}</div>`;
  }

  // ---------- Drawer / modal ----------
  function openDrawer(eyebrow, title, bodyHtml) {
    $("#drawer-eyebrow").textContent = eyebrow || "";
    $("#drawer-title").textContent = title || "Details";
    $("#drawer-body").innerHTML = bodyHtml;
    $("#drawer").classList.add("open");
    $("#drawer").setAttribute("aria-hidden", "false");
    $("#drawer-backdrop").hidden = false;
    document.body.classList.add("drawer-open");
  }

  function closeDrawer() {
    $("#drawer").classList.remove("open");
    $("#drawer").setAttribute("aria-hidden", "true");
    $("#drawer-backdrop").hidden = true;
    document.body.classList.remove("drawer-open");
  }

  function openModal(title, bodyHtml, rawUrl = "") {
    $("#modal-title").textContent = title || "Preview";
    $("#modal-body").innerHTML = bodyHtml;
    const link = $("#modal-open-link");
    link.href = rawUrl || "#";
    link.style.display = rawUrl ? "" : "none";
    $("#modal").hidden = false;
    $("#modal-backdrop").hidden = false;
    document.body.classList.add("modal-open");
  }

  function closeModal() {
    $("#modal").hidden = true;
    $("#modal-backdrop").hidden = true;
    document.body.classList.remove("modal-open");
    $("#modal-body").innerHTML = "";
  }

  async function openPreview(url, title, ext) {
    const cleanExt = (ext || url.split(".").pop() || "").toLowerCase();
    openModal(title, loadingHtml("Loading preview…"), url);
    try {
      if (cleanExt === "png" || cleanExt === "jpg" || cleanExt === "jpeg") {
        $("#modal-body").innerHTML = `<img class="preview-img" src="${esc(url)}" alt="${esc(title)}">`;
        return;
      }
      const response = await fetch(url);
      if (!response.ok) throw new Error(`Preview failed (${response.status})`);
      const text = await response.text();
      if (cleanExt === "md") {
        $("#modal-body").innerHTML = `<div class="md">${mdToHtml(text)}</div>`;
      } else {
        $("#modal-body").innerHTML = `<pre class="preview-pre">${esc(text)}</pre>`;
      }
    } catch (err) {
      $("#modal-body").innerHTML = errorHtml(err.message);
    }
  }

  async function openPlayer(playerId, season = null) {
    hideSearchResults();
    openDrawer("Player", "Loading…", loadingHtml("Loading player profile…"));
    try {
      const data = await api(`/api/players/${playerId}`, season ? { season } : null);
      renderPlayerDrawer(data);
    } catch (err) {
      openDrawer("Player", "Unavailable", errorHtml(err.message));
    }
  }

  function renderPlayerDrawer(data) {
    const bio = data.bio;
    const career = data.career;
    const projection = data.projection;
    const draft = data.draft;
    const seasons = data.seasons || [];

    const currentSeasonLabel = data.linemate_season_label;
    const seasonOptions = seasons.slice().reverse().map((s) => {
      const selected = Number(s.season) === Number(data.linemate_season) ? " selected" : "";
      const tag = s.is_season_complete ? "" : " (in progress)";
      return `<option value="${s.season}"${selected}>${esc(s.season_label)}${tag}</option>`;
    }).join("");

    const injuryList = data.injuries || [];
    const firstInjury = injuryList[0] || null;
    const injuryNote = firstInjury ? `
      <div class="context-note warn" style="margin-bottom:14px">
        <span class="note-icon">!</span>
        <span><strong>${esc(firstInjury.status || firstInjury.status_group || "Injury")}</strong>${firstInjury.short_comment ? ` — ${esc(firstInjury.short_comment)}` : ""} · availability ${fmtPct(firstInjury.availability_factor, 0)}${projection && isNum(projection.injury_adjusted_ros_points) ? ` · injury-adjusted ROS ${fmt(projection.injury_adjusted_ros_points, 1)} pts (raw ${fmt(projection.projected_ros_points, 1)})` : ""}</span>
      </div>` : "";
    const injAvail = projection && isNum(projection.availability_factor) ? Number(projection.availability_factor) : 1;
    const projRos = projection ? (isNum(projection.injury_adjusted_ros_points) ? projection.injury_adjusted_ros_points : projection.projected_ros_points) : null;
    const projFinal = projection ? (isNum(projection.injury_adjusted_final_points) ? projection.injury_adjusted_final_points : projection.projected_final_points) : null;
    const impact = data.impact || null;
    const impactContextHtml = impact ? `
      <div class="detail-section">
        <h4>Load-bearing context · 2026-27</h4>
        <div class="detail-grid">
          <div class="detail-kv"><div class="k">Label</div><div class="v">${esc(impact.load_bearing_label || "—")}</div></div>
          <div class="detail-kv"><div class="k">Driver</div><div class="v">${esc(impact.impact_driver || "—")}</div></div>
          <div class="detail-kv"><div class="k">xG swing / game</div><div class="v">${fmtSigned(impact.xg_swing_per_game, 2)}</div></div>
          <div class="detail-kv"><div class="k">Win swing (with–without)</div><div class="v">${Number(impact.missed_games) > 0 ? `${fmtSigned(impact.win_swing, 3)} (${fmtPct(impact.win_with, 0)} vs ${fmtPct(impact.win_without, 0)})` : "—"}</div></div>
          <div class="detail-kv"><div class="k">Goal swing / game</div><div class="v">${fmtSigned(impact.goal_swing_per_game, 2)}</div></div>
          <div class="detail-kv"><div class="k">Est. points swing</div><div class="v">${fmtSigned(impact.est_points_swing, 1)}</div></div>
          <div class="detail-kv"><div class="k">Playoff odds delta</div><div class="v">${fmtDeltaPct(impact.playoff_odds_delta, 1)}</div></div>
          <div class="detail-kv"><div class="k">Points share</div><div class="v">${fmtPct(impact.points_share, 1)}</div></div>
        </div>
      </div>` : "";
    const projectionHtml = projection ? `
      <div class="detail-section">
        <h4>Current-season projection · ${esc(projection.season_label)}${injAvail < 1 ? " · injury-adjusted" : ""}</h4>
        <div class="card card-pad">
          <div class="stat-grid">
            <div class="stat-box"><div class="s-label">To date</div><div class="s-value">${esc(projection.points_to_date)} pts / ${esc(projection.games_played_to_date)} GP</div></div>
            <div class="stat-box"><div class="s-label">Current PPG</div><div class="s-value">${fmt(projection.current_ppg, 3)}</div></div>
            <div class="stat-box"><div class="s-label">${injAvail < 1 ? "Adjusted ROS pts" : "ROS points"}</div><div class="s-value">${fmt(projRos, 1)}</div></div>
            <div class="stat-box"><div class="s-label">${injAvail < 1 ? "Adjusted final" : "Projected final"}</div><div class="s-value">${fmt(projFinal, 1)}</div></div>
            <div class="stat-box"><div class="s-label">80% ROS interval</div><div class="s-value">${fmt(projection.pi80_low_ros_points, 1)} – ${fmt(projection.pi80_high_ros_points, 1)}</div></div>
            <div class="stat-box"><div class="s-label">95% ROS interval</div><div class="s-value">${fmt(projection.pi95_low_ros_points, 1)} – ${fmt(projection.pi95_high_ros_points, 1)}</div></div>
          </div>
          <div class="context-note" style="margin-top:12px">
            <span class="note-icon">i</span>
            <span>Cohort <strong>${esc(projection.cohort)}</strong> · PP TOI/GP ${fmt(projection.current_pp_toi_pg, 2)} · on-ice xG% ${fmtPct(projection.current_on_ice_xg_pct)} · prior PPG ${fmt(projection.prior_ppg, 3)}.${injAvail < 1 ? " Injury-adjusted ROS = model rate × remaining team games × availability." : " Projection is cutoff-validated and frozen at each team's current games played."}</span>
          </div>
        </div>
      </div>` : "";

    const seasonRows = seasons.map((s) => `
      <tr>
        <td class="nowrap strong">${esc(s.season_label)}${s.is_season_complete ? "" : ` ${badge("in progress", "amber")}`}</td>
        <td>${esc(s.team || "")}</td>
        <td class="right">${fmtInt(s.age_at_season_start)}</td>
        <td class="right">${fmtInt(s.games_played)}</td>
        <td class="right">${fmtInt(s.goals)}</td>
        <td class="right">${fmtInt(s.assists)}</td>
        <td class="right strong">${fmtInt(s.points)}</td>
        <td class="right">${fmt(s.points_per_game, 3)}</td>
        <td class="right">${fmt(s.power_play_ice_time_per_game, 2)}</td>
        <td class="right">${fmtPct(s.on_ice_x_goals_pct)}</td>
        <td class="right">${fmt(s.teammate_ppg_weighted, 3)}</td>
      </tr>`).join("");

    const linemates = data.linemates || [];
    const linemateRows = linemates.length ? linemates.map((l) => `
      <tr>
        <td><button class="player-link" data-player-id="${l.teammate_id}">${esc(l.teammate)}</button></td>
        <td class="right">${fmt(l.shared_minutes, 1)}</td>
        <td class="right">${fmtPct(l.x_goals_pct)}</td>
        <td class="right">${fmtPct(l.corsi_pct)}</td>
        <td class="right">${fmtInt(l.goals_for)}</td>
        <td class="right">${fmtInt(l.goals_against)}</td>
      </tr>`).join("") : `<tr><td colspan="6"><div class="empty-state">No tracked 5-on-5 ${esc(data.linemate_type)} rows for this season.</div></td></tr>`;

    const chart = lineChart([{
      name: "Points per game",
      color: "#d6232b",
      points: seasons.map((s) => ({ label: s.season_label, value: s.points_per_game })),
    }], { height: 180, ariaLabel: `${bio.player_name} points per game by season` });

    const height = bio.height_text || heightText(bio.height_inches);
    const draftText = draft.draft_label || "Undrafted";
    const draftFrom = draft.amateur_club
      ? `${draft.amateur_club}${draft.amateur_league ? ` (${draft.amateur_league})` : ""}`
      : "";
    const playoffCareer = data.playoff_career || null;
    const playoffCareerHtml = playoffCareer ? `
      <div class="detail-section">
        <h4>Historical playoff performance</h4>
        <div class="detail-grid">
          <div class="detail-kv"><div class="k">Playoff GP</div><div class="v">${fmtInt(playoffCareer.playoff_gp)}</div></div>
          <div class="detail-kv"><div class="k">Playoff seasons</div><div class="v">${fmtInt(playoffCareer.playoff_seasons)}</div></div>
          ${playoffCareer.player_type === "goalie" ? `
            <div class="detail-kv"><div class="k">Playoff SV%</div><div class="v">${fmt(playoffCareer.playoff_sv_pct, 4)}</div></div>
            <div class="detail-kv"><div class="k">Regular SV%</div><div class="v">${fmt(playoffCareer.regular_save_pct, 4)}</div></div>
            <div class="detail-kv"><div class="k">SV% delta</div><div class="v">${fmtSigned(playoffCareer.sv_pct_delta, 4)}</div></div>
          ` : `
            <div class="detail-kv"><div class="k">Goals / Assists</div><div class="v">${fmtInt(playoffCareer.goals)} / ${fmtInt(playoffCareer.assists)}</div></div>
            <div class="detail-kv"><div class="k">Playoff points</div><div class="v">${fmtInt(playoffCareer.points)}</div></div>
            <div class="detail-kv"><div class="k">Playoff PPG</div><div class="v">${fmt(playoffCareer.playoff_ppg, 3)}</div></div>
            <div class="detail-kv"><div class="k">Regular PPG</div><div class="v">${fmt(playoffCareer.regular_ppg, 3)}</div></div>
            <div class="detail-kv"><div class="k">Playoff delta</div><div class="v ${signClass(playoffCareer.ppg_delta)}">${fmtSigned(playoffCareer.ppg_delta, 3)}</div></div>
          `}
          <div class="detail-kv"><div class="k">Clutch score</div><div class="v">${fmtSigned(playoffCareer.clutch_score, 3)}</div></div>
          <div class="detail-kv"><div class="k">Championships</div><div class="v">${fmtInt(playoffCareer.championships)}</div></div>
        </div>
      </div>` : "";

    openDrawer(
      `${bio.position || ""} · ${bio.team || ""}`,
      bio.player_name,
      `
      <div class="detail-hero">
        <div class="detail-hero-player">
          <img class="player-headshot" src="/api/players/${bio.player_id}/headshot" alt="${esc(bio.player_name)} headshot" loading="lazy" onerror="this.style.display='none'">
          <div>
            <h3>${esc(bio.player_name)}</h3>
            <div class="dh-sub">${esc(data.bio.position || "")} · ${esc(bio.team || "")} · ${esc(draftText)}${draftFrom ? ` · from ${esc(draftFrom)}` : ""}</div>
          </div>
        </div>
        <div class="dh-grid">
          <div class="dh-stat"><span>Birth</span><strong>${esc(bio.birth_date || "—")}</strong></div>
          <div class="dh-stat"><span>Nationality</span><strong>${esc(bio.nationality || "—")}</strong></div>
          <div class="dh-stat"><span>Size</span><strong>${esc(height)} · ${esc(bio.weight_lbs || "—")} lb</strong></div>
          <div class="dh-stat"><span>Shoots</span><strong>${esc(bio.shoots_catches || "—")}</strong></div>
          <div class="dh-stat"><span>Draft tier</span><strong>${esc(draft.draft_tier || "—")}</strong></div>
          <div class="dh-stat"><span>Drafted from</span><strong>${esc(draftFrom || "—")}</strong></div>
        </div>
      </div>

      <div class="detail-grid">
        <div class="detail-kv"><div class="k">Seasons</div><div class="v">${fmtInt(career.seasons)}</div></div>
        <div class="detail-kv"><div class="k">Career GP</div><div class="v">${fmtInt(career.gp)}</div></div>
        <div class="detail-kv"><div class="k">Goals</div><div class="v">${fmtInt(career.goals)}</div></div>
        <div class="detail-kv"><div class="k">Assists</div><div class="v">${fmtInt(career.assists)}</div></div>
        <div class="detail-kv"><div class="k">Points</div><div class="v">${fmtInt(career.points)}</div></div>
        <div class="detail-kv"><div class="k">Career PPG</div><div class="v">${fmt(career.career_ppg, 3)}</div></div>
        <div class="detail-kv"><div class="k">Peak points</div><div class="v">${fmtInt(career.peak_points)}</div></div>
        <div class="detail-kv"><div class="k">Peak PPG</div><div class="v">${fmt(career.peak_ppg, 3)}</div></div>
        <div class="detail-kv"><div class="k">Span</div><div class="v">${esc(career.first_season.slice(0, 4))}–${esc(career.last_season.slice(0, 4))}</div></div>
      </div>

      ${injuryNote}
      ${projectionHtml}
      ${impactContextHtml}
      ${playoffCareerHtml}

      <div class="detail-section">
        <h4>Scoring arc</h4>
        ${chart}
      </div>

      <div class="detail-section">
        <h4>Season-by-season</h4>
        <div class="detail-card">
          <div class="table-wrap">
            <table class="data compact">
              <thead><tr><th>Season</th><th>Team</th><th class="right">Age</th><th class="right">GP</th><th class="right">G</th><th class="right">A</th><th class="right">Pts</th><th class="right">PPG</th><th class="right">PP TOI/GP</th><th class="right">On-ice xG%</th><th class="right">Teammate PPG</th></tr></thead>
              <tbody>${seasonRows}</tbody>
            </table>
          </div>
        </div>
      </div>

      <div class="detail-section">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:9px">
          <h4 style="margin:0">Most common 5-on-5 ${esc(data.linemate_type === "pairing" ? "pairing partners" : "linemates")} · ${esc(currentSeasonLabel)}</h4>
          <select id="player-linemate-season" aria-label="Linemate season" style="height:32px;border:1px solid var(--line-strong);border-radius:6px;padding:3px 8px;background:#fff;font-size:12.5px">${seasonOptions}</select>
        </div>
        <div class="detail-card">
          <div class="table-wrap">
            <table class="data compact">
              <thead><tr><th>Teammate</th><th class="right">Shared min</th><th class="right">xG%</th><th class="right">Corsi%</th><th class="right">GF</th><th class="right">GA</th></tr></thead>
              <tbody>${linemateRows}</tbody>
            </table>
          </div>
        </div>
        <p class="small muted" style="margin:8px 2px 0">Shared minutes come from MoneyPuck's tracked 5-on-5 lines/pairings; coverage is lower from 2019 onward. Traded players have one team attached to their full-season totals.</p>
      </div>
      `
    );

    const select = $("#player-linemate-season");
    if (select) {
      select.addEventListener("change", (event) => openPlayer(playerId, event.target.value));
    }
  }

  async function openProspect(overallPick) {
    openDrawer("2026 Draft Prospect", "Loading…", loadingHtml("Loading prospect profile…"));
    try {
      const data = await api(`/api/prospects/${overallPick}`);
      renderProspectDrawer(data);
    } catch (err) {
      openDrawer("2026 Draft Prospect", "Unavailable", errorHtml(err.message));
    }
  }

  function renderProspectDrawer(data) {
    const row = data.row;
    const pick = data.draft_pick || {};
    const current = data.current_player || null;
    const currentTeam = current ? current.team : row.current_team;
    const fromClub = row.amateur_club || pick.amateur_club;
    const fromLeague = row.draft_league || row.amateur_league || pick.amateur_league;
    const isGoalie = Number(row.is_goalie_pick) === 1;
    const ncaa = data.ncaa_seasons || [];
    const combine = data.combine_tests || [];

    const combineSummary = Number(row.combine_any_perf_top10) === 1
      ? `${fmtInt(row.combine_perf_top10_count)} top-10 finish${Number(row.combine_perf_top10_count) === 1 ? "" : "es"} · score ${fmt(row.combine_perf_score, 3)} · best rank ${fmtInt(row.combine_perf_best_rank)}`
      : "No performance top-10 finishes in the cached combine data.";

    const ncaaRows = ncaa.length ? ncaa.map((s) => `
      <tr>
        <td class="nowrap strong">${esc(s.season_label)}</td>
        <td>${esc(s.team)}</td>
        <td>${esc(s.position)}</td>
        <td>${esc(s.class_year || "—")}</td>
        <td class="right">${fmtInt(s.gp)}</td>
        <td class="right">${fmtInt(s.goals)}</td>
        <td class="right">${fmtInt(s.assists)}</td>
        <td class="right">${fmtInt(s.points)}</td>
        <td class="right">${fmt(s.points_per_game, 3)}</td>
        <td class="right">${fmt(s.ppg_rel, 2)}×</td>
        <td class="right">${fmt(s.league_ppg, 3)}</td>
      </tr>`).join("") : `<tr><td colspan="11"><div class="empty-state">No matched pre-draft NCAA seasons.</div></td></tr>`;

    const combineRows = combine.length ? combine.map((t) => `
      <tr>
        <td>${esc(t.test_name)}</td>
        <td>${badge(t.test_group, t.test_group === "performance" ? "green" : t.test_group === "anthropometric" ? "blue" : "")}</td>
        <td class="right strong">#${fmtInt(t.rank)}</td>
        <td class="right">${esc(t.value_text || "—")}</td>
      </tr>`).join("") : `<tr><td colspan="4"><div class="empty-state">No combine top-10 results matched to this pick.</div></td></tr>`;

    const projectionCards = isGoalie ? `
      <div class="detail-grid">
        <div class="detail-kv"><div class="k">Goalie rank</div><div class="v">#${fmtInt(row.goalie_prospect_rank)}</div></div>
        <div class="detail-kv"><div class="k">P(50+ GP)</div><div class="v">${fmtProb(row.p_goalie_50gp, 3)}</div></div>
        <div class="detail-kv"><div class="k">Combine perf score</div><div class="v">${fmt(row.combine_perf_score, 3)}</div></div>
        <div class="detail-kv"><div class="k">Combine top-10s</div><div class="v">${fmtInt(row.combine_perf_top10_count)}</div></div>
      </div>` : `
      <div class="detail-grid">
        <div class="detail-kv"><div class="k">Player rank</div><div class="v">#${fmtInt(row.skater_prospect_rank)}</div></div>
        <div class="detail-kv"><div class="k">P(100+ GP regular)</div><div class="v">${fmtProb(row.p_nhl_regular_100gp, 3)}</div></div>
        <div class="detail-kv"><div class="k">PPG if regular</div><div class="v">${fmt(row.projected_career_ppg_if_regular, 3)}</div></div>
        <div class="detail-kv"><div class="k">80% PI</div><div class="v">${fmt(row.projected_career_ppg_pi80_low, 2)} – ${fmt(row.projected_career_ppg_pi80_high, 2)}</div></div>
        <div class="detail-kv"><div class="k">Unconditional PPG</div><div class="v">${fmt(row.expected_career_ppg_unconditional, 3)}</div></div>
        <div class="detail-kv"><div class="k">Combine perf score</div><div class="v">${fmt(row.combine_perf_score, 3)}</div></div>
      </div>`;

    openDrawer(
      `${row.draft_year} NHL Draft · Pick ${row.overall_pick}`,
      row.player_name,
      `
      <div class="detail-hero">
        <h3>${esc(row.player_name)}</h3>
        <div class="dh-sub">${esc(row.position_code || "")} · ${esc(row.country_code || "")} · Now: ${esc(currentTeam ? `${currentTeam} (NHL)` : "not yet in NHL")} · Drafted from ${esc(fromClub || "—")}${fromLeague ? ` (${esc(fromLeague)})` : ""} · drafted by ${esc(row.team_abbrev || "—")}</div>
        <div class="dh-grid">
          <div class="dh-stat"><span>Pick</span><strong>R${esc(row.round)} · #${esc(row.overall_pick)}</strong></div>
          <div class="dh-stat"><span>Now</span><strong>${esc(currentTeam ? `${currentTeam}${current && current.games_played_to_date ? ` · ${fmtInt(current.games_played_to_date)} GP` : " (NHL)"}` : "Not in NHL")}</strong></div>
          <div class="dh-stat"><span>Drafted from</span><strong>${esc(fromClub || "—")}</strong></div>
          <div class="dh-stat"><span>Draft league</span><strong>${esc(fromLeague || "—")}</strong></div>
          <div class="dh-stat"><span>Birth date</span><strong>${esc(pick.birth_date || "—")}</strong></div>
          <div class="dh-stat"><span>Height</span><strong>${esc(heightText(row.height_inches))}</strong></div>
          <div class="dh-stat"><span>Weight</span><strong>${esc(row.weight_lbs || "—")} lb</strong></div>
          <div class="dh-stat"><span>Drafted by</span><strong>${esc(pick.team_name || row.team_abbrev || "—")}</strong></div>
        </div>
      </div>

      <div class="context-note warn" style="margin-bottom:14px">
        <span class="note-icon">!</span>
        <span><strong>Scouting context, not a model input.</strong> NCAA and combine blocks were tested out of time and did not improve the final prospect models, so the rank and probabilities above come from the validated baseline prior.</span>
      </div>

      ${projectionCards}

      <div class="detail-section">
        <h4>NHL Scouting Combine performance top-10s</h4>
        <p class="small muted" style="margin:-3px 0 9px">${esc(combineSummary)}</p>
        <div class="detail-card">
          <div class="table-wrap">
            <table class="data compact">
              <thead><tr><th>Test</th><th>Group</th><th class="right">Rank</th><th class="right">Result</th></tr></thead>
              <tbody>${combineRows}</tbody>
            </table>
          </div>
        </div>
      </div>

      <div class="detail-section">
        <h4>Pre-draft NCAA seasons</h4>
        <div class="detail-card">
          <div class="table-wrap">
            <table class="data compact">
              <thead><tr><th>Season</th><th>School</th><th>Pos</th><th>Class</th><th class="right">GP</th><th class="right">G</th><th class="right">A</th><th class="right">Pts</th><th class="right">PPG</th><th class="right">PPG rel</th><th class="right">League avg</th></tr></thead>
              <tbody>${ncaaRows}</tbody>
            </table>
          </div>
        </div>
        <p class="small muted" style="margin:8px 2px 0">PPG rel is points per game divided by that season's NCAA D-I average (1.0× = league average). Only seasons ending draft_year−3 through draft_year are considered for pre-draft features.</p>
      </div>
      `
    );
  }

  async function openTeam(team, season = null) {
    openDrawer("Team", "Loading…", loadingHtml("Loading team profile…"));
    try {
      const querySeason = season || (state.meta && state.meta.latest_complete ? state.meta.latest_complete.season : null);
      const data = await api(`/api/teams/${encodeURIComponent(team)}`, querySeason ? { season: querySeason } : null);
      renderTeamDrawer(data);
    } catch (err) {
      openDrawer("Team", "Unavailable", errorHtml(err.message));
    }
  }

  function renderTeamDrawer(data) {
    const selected = data.selected;
    if (!selected) {
      openDrawer("Team", data.team || "Team", `<div class="empty-state"><strong>No team data for this season</strong><span>This franchise may not have a row for the requested season.</span></div>`);
      return;
    }
    const history = data.history || [];
    const skaters = data.skaters || [];
    const goalies = data.goalies || [];
    const team = data.team;
    const seasonLabel = selected.season_label || String(data.season);

    const skaterRows = skaters.length ? skaters.map((s) => `
      <tr>
        <td><button class="player-link" data-player-id="${s.player_id}">${esc(s.player_name)}</button></td>
        <td>${esc(s.position)}</td>
        <td class="right">${fmtInt(s.age)}</td>
        <td class="right">${fmtInt(s.games_played)}</td>
        <td class="right">${fmtInt(s.goals)}</td>
        <td class="right">${fmtInt(s.assists)}</td>
        <td class="right strong">${fmtInt(s.points)}</td>
        <td class="right">${fmt(s.points_per_game, 3)}</td>
        <td class="right">${fmtPct(s.on_ice_x_goals_pct)}</td>
      </tr>`).join("") : `<tr><td colspan="9"><div class="empty-state">No player rows for this season.</div></td></tr>`;

    const goalieRows = goalies.length ? goalies.map((g) => `
      <tr>
        <td>${esc(g.player_name)}</td>
        <td class="right">${fmtInt(g.games_played)}</td>
        <td class="right">${fmt(g.save_pct, 3)}</td>
        <td class="right">${fmt(g.goals_against_avg, 2)}</td>
        <td class="right ${signClass(g.goals_saved_above_expected)}">${fmtSigned(g.goals_saved_above_expected, 1)}</td>
      </tr>`).join("") : `<tr><td colspan="5"><div class="empty-state">No goalie rows for this season.</div></td></tr>`;

    const chart = lineChart([
      { name: "xG%", color: "#d6232b", points: history.map((h) => ({ label: h.season_label, value: h.x_goals_pct })) },
      { name: "Corsi%", color: "#1f4e8c", points: history.map((h) => ({ label: h.season_label, value: h.corsi_pct })) },
    ], { height: 190, tickFormat: (v) => `${(v * 100).toFixed(0)}%`, ariaLabel: `${team} xG% and Corsi% history` });

    const playoff = data.playoff || null;
    const teamTitle = data.title || null;
    const teamPlayoffHistory = data.playoff_history || [];
    const injuries = data.injuries || [];
    const impactPlayers = data.impact_players || [];
    const asOf = playoff && playoff.as_of_date
      ? String(playoff.as_of_date).replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3")
      : "";
    const playoffHtml = playoff ? `
      <div class="detail-section">
        <h4>${esc(playoff.season_label || "Current")} playoff outlook${asOf ? ` · as of ${esc(asOf)}` : ""}</h4>
        <div class="detail-grid">
          <div class="detail-kv"><div class="k">Playoff odds</div><div class="v">${fmtPct(playoff.playoff_odds, 1)}</div></div>
          <div class="detail-kv"><div class="k">If healthy</div><div class="v">${fmtPct(playoff.playoff_odds_healthy, 1)}</div></div>
          <div class="detail-kv"><div class="k">Injury impact</div><div class="v ${signClass(playoff.injury_odds_impact)}">${fmtDeltaPct(playoff.injury_odds_impact, 1)}</div></div>
          <div class="detail-kv"><div class="k">Projected points</div><div class="v">${fmt(playoff.projected_points, 1)}</div></div>
          <div class="detail-kv"><div class="k">Standings points</div><div class="v">${fmtInt(playoff.points)}</div></div>
          <div class="detail-kv"><div class="k">5v5 xG%</div><div class="v">${fmtPct(playoff.team_xg_pct, 1)}</div></div>
          <div class="detail-kv"><div class="k">Top scorer</div><div class="v">${esc(playoff.top_scorer || "—")}</div></div>
          <div class="detail-kv"><div class="k">Load-bearing</div><div class="v">${esc(playoff.load_bearing_player || "—")}</div></div>
          ${teamTitle ? `
            <div class="detail-kv"><div class="k">Conference title</div><div class="v">${fmtPct(teamTitle.conference_odds, 1)}</div></div>
            <div class="detail-kv"><div class="k">Finals odds</div><div class="v">${fmtPct(teamTitle.finals_odds, 1)}</div></div>
            <div class="detail-kv"><div class="k">Title odds</div><div class="v">${fmtPct(teamTitle.title_odds, 1)}</div></div>
            <div class="detail-kv"><div class="k">Prior playoff GP</div><div class="v">${fmt(teamTitle.prior_playoff_gp, 1)}</div></div>
          ` : ""}
        </div>
      </div>` : "";
    const historyHtml = teamPlayoffHistory.length ? `
      <div class="detail-section">
        <h4>Recent playoff history</h4>
        <div class="detail-card">
          <div class="table-wrap">
            <table class="data compact">
              <thead><tr><th>Season</th><th class="right">Series won</th><th class="right">GP</th><th class="right">W–L</th><th>Result</th></tr></thead>
              <tbody>${teamPlayoffHistory.map((h) => `
                <tr>
                  <td class="strong nowrap">${esc(h.season_label)}</td>
                  <td class="right">${fmtInt(h.series_won)} / ${fmtInt(h.series_played)}</td>
                  <td class="right">${fmtInt(h.playoff_gp)}</td>
                  <td class="right">${fmtInt(h.playoff_wins)}–${fmtInt(h.playoff_losses)}</td>
                  <td>${Number(h.champion) === 1 ? badge("Champion", "green") : h.series_won > 0 ? `Won ${h.series_won} series` : "—"}</td>
                </tr>`).join("")}</tbody>
            </table>
          </div>
        </div>
      </div>` : "";
    const injuryHtml = injuries.length ? `
      <div class="detail-section">
        <h4>Injuries &amp; IR · ${fmtInt(injuries.length)} listed</h4>
        <div class="detail-card">
          <div class="table-wrap">
            <table class="data compact">
              <thead><tr><th>Player</th><th>Status</th><th>Group</th><th>Updated</th></tr></thead>
              <tbody>${injuries.map((inj) => `
                <tr>
                  <td>${inj.player_id ? `<button class="player-link" data-player-id="${inj.player_id}">${esc(inj.player_name)}</button>` : esc(inj.player_name)}</td>
                  <td>${esc(inj.status || "—")}</td>
                  <td>${injuryBadge(inj.status_group, inj.status)}</td>
                  <td class="small muted">${inj.injury_date ? esc(String(inj.injury_date).slice(0, 10)) : "—"}</td>
                </tr>`).join("")}</tbody>
            </table>
          </div>
        </div>
      </div>` : "";
    const impactHtml = impactPlayers.length ? `
      <div class="detail-section">
        <h4>Load-bearing players</h4>
        <div class="detail-card">
          <div class="table-wrap">
            <table class="data compact">
              <thead><tr><th>Player</th><th class="right">TOI/GP</th><th class="right">xG swing</th><th class="right">Win swing</th><th class="right">Est. pts swing</th><th class="right">Odds delta</th><th>Driver</th><th>Label</th></tr></thead>
              <tbody>${impactPlayers.map((pl) => `
                <tr class="clickable" data-player-id="${pl.player_id}">
                  <td><button class="player-link" data-player-id="${pl.player_id}">${esc(pl.player_name)}</button></td>
                  <td class="right">${fmt(pl.toi5v5_per_game, 1)}</td>
                  <td class="right">${fmtSigned(pl.xg_swing_per_game, 2)}</td>
                  <td class="right">${Number(pl.missed_games) > 0 ? fmtSigned(pl.win_swing, 3) : "—"}</td>
                  <td class="right ${signClass(pl.est_points_swing)}">${fmtSigned(pl.est_points_swing, 1)}</td>
                  <td class="right ${signClass(pl.playoff_odds_delta)}">${fmtDeltaPct(pl.playoff_odds_delta, 1)}</td>
                  <td class="small muted">${esc(pl.impact_driver || "—")}</td>
                  <td>${esc(pl.load_bearing_label || "—")}</td>
                </tr>`).join("")}</tbody>
            </table>
          </div>
        </div>
      </div>` : "";

    openDrawer(
      `${seasonLabel}${selected.is_season_complete === 0 ? " · in progress" : ""}`,
      `${team} · ${seasonLabel}`,
      `
      <div class="detail-hero">
        <h3>${esc(team)}</h3>
        <div class="dh-sub">${esc(selected.season_status || "")} · ${fmtInt(selected.games_played)} team games played</div>
        <div class="dh-grid">
          <div class="dh-stat"><span>Record goals</span><strong>${fmtInt(selected.goals_for)} – ${fmtInt(selected.goals_against)}</strong></div>
          <div class="dh-stat"><span>Goal diff</span><strong>${fmtSigned(selected.goal_diff, 0)}</strong></div>
          <div class="dh-stat"><span>xG%</span><strong>${fmtPct(selected.x_goals_pct)}</strong></div>
          <div class="dh-stat"><span>Corsi%</span><strong>${fmtPct(selected.corsi_pct)}</strong></div>
          <div class="dh-stat"><span>Fenwick%</span><strong>${fmtPct(selected.fenwick_pct)}</strong></div>
        </div>
      </div>

      <div class="detail-grid">
        <div class="detail-kv"><div class="k">GF / GP</div><div class="v">${fmt(selected.goals_for_per_game, 2)}</div></div>
        <div class="detail-kv"><div class="k">GA / GP</div><div class="v">${fmt(selected.goals_against_per_game, 2)}</div></div>
        <div class="detail-kv"><div class="k">xGF</div><div class="v">${fmt(selected.x_goals_for, 1)}</div></div>
        <div class="detail-kv"><div class="k">xGA</div><div class="v">${fmt(selected.x_goals_against, 1)}</div></div>
        <div class="detail-kv"><div class="k">xGF / GP</div><div class="v">${fmt(selected.x_goals_for_per_game, 2)}</div></div>
        <div class="detail-kv"><div class="k">xGA / GP</div><div class="v">${fmt(selected.x_goals_against_per_game, 2)}</div></div>
        <div class="detail-kv"><div class="k">Shooting %</div><div class="v">${fmtPct(selected.shooting_pct)}</div></div>
        <div class="detail-kv"><div class="k">Faceoff win%</div><div class="v">${fmtPct(selected.faceoff_win_pct)}</div></div>
        <div class="detail-kv"><div class="k">PP goals for</div><div class="v">${fmtInt(selected.power_play_goals_for)}</div></div>
        <div class="detail-kv"><div class="k">PK goals against</div><div class="v">${fmtInt(selected.penalty_kill_goals_against)}</div></div>
      </div>

      ${playoffHtml}
      ${historyHtml}
      ${injuryHtml}
      ${impactHtml}

      <div class="detail-section">
        <h4>Underlying profile history</h4>
        ${chart}
      </div>

      <div class="detail-section">
        <h4>Top players · ${esc(seasonLabel)}</h4>
        <div class="detail-card">
          <div class="table-wrap">
            <table class="data compact">
              <thead><tr><th>Player</th><th>Pos</th><th class="right">Age</th><th class="right">GP</th><th class="right">G</th><th class="right">A</th><th class="right">Pts</th><th class="right">PPG</th><th class="right">On-ice xG%</th></tr></thead>
              <tbody>${skaterRows}</tbody>
            </table>
          </div>
        </div>
      </div>

      <div class="detail-section">
        <h4>Goalies · ${esc(seasonLabel)}</h4>
        <div class="detail-card">
          <div class="table-wrap">
            <table class="data compact">
              <thead><tr><th>Goalie</th><th class="right">GP</th><th class="right">SV%</th><th class="right">GAA</th><th class="right">GSAx</th></tr></thead>
              <tbody>${goalieRows}</tbody>
            </table>
          </div>
        </div>
      </div>
      `
    );
  }

  // ---------- Global search ----------
  function hideSearchResults() {
    const box = $("#global-search-results");
    box.hidden = true;
    box.innerHTML = "";
  }

  const runGlobalSearch = debounce(async (rawQuery) => {
    const query = rawQuery.trim();
    const box = $("#global-search-results");
    if (query.length < 2) {
      hideSearchResults();
      return;
    }
    try {
      const data = await api("/api/players", { q: query, page_size: 8 });
      if ($("#global-search").value.trim() !== query) return;
      if (!data.rows.length) {
        box.innerHTML = `<div class="search-empty">No players matched “${esc(query)}”.</div>`;
        box.hidden = false;
        return;
      }
      box.innerHTML = data.rows.map((p) => `
        <button class="search-result" type="button" data-player-id="${p.player_id}">
          <span>
            <span class="sr-name">${esc(p.player_name)}</span>
            <span class="sr-meta">${esc(p.position || "")} · ${esc(p.last_team || "—")} · ${fmtInt(p.career_points)} career pts · ${esc(p.draft_label || "Undrafted")}</span>
          </span>
          <span class="badge blue">${esc(String(p.last_season || ""))}</span>
        </button>`).join("") + `
        <button class="search-result" type="button" id="search-view-all" style="border-top:1px solid var(--line-soft);font-weight:650;color:var(--ice-700);justify-content:center">
          View all matches in Players
        </button>`;
      box.hidden = false;
      const viewAll = $("#search-view-all");
      if (viewAll) {
        viewAll.addEventListener("click", () => {
          state.playerSearchSeed = query;
          hideSearchResults();
          if (location.hash === "#players") {
            resetPlayersToSeed(query);
          } else {
            location.hash = "#players";
          }
        });
      }
    } catch (_err) {
      hideSearchResults();
    }
  }, 200);

  // ---------- Overview: ask the data ----------
  function updateAskProviderBadge() {
    const el = $("#ask-provider");
    if (!el) return;
    const provider = state.ask.provider;
    if (!provider) {
      el.textContent = "…";
      el.title = "Checking LLM provider";
      return;
    }
    if (!provider.available) {
      el.textContent = "LLM not configured";
      el.classList.add("unavailable");
      el.title = provider.detail || "No LLM provider is configured";
      return;
    }
    el.classList.remove("unavailable");
    el.textContent = provider.model && provider.model !== "default"
      ? `${provider.label} · ${provider.model}`
      : provider.label;
    el.title = `Questions are analyzed with ${provider.label}`;
  }

  async function refreshAskProvider() {
    if (state.ask.providerLoaded) {
      updateAskProviderBadge();
      return;
    }
    try {
      state.ask.provider = await api("/api/ask/status");
    } catch (_err) {
      state.ask.provider = { available: false, label: "Unavailable", detail: "Could not check the LLM provider." };
    }
    state.ask.providerLoaded = true;
    updateAskProviderBadge();
  }

  function askValueText(value) {
    if (value === null || value === undefined) return "—";
    if (typeof value === "number") {
      return Number.isInteger(value) ? value.toLocaleString() : fmt(value, 3);
    }
    return String(value);
  }

  function renderAskEvidence(queries) {
    if (!queries.length) return "";
    const blocks = queries.map((q, idx) => {
      const columns = q.columns || [];
      const preview = (q.rows || []).slice(0, 6);
      const table = columns.length && preview.length ? `
        <div class="table-wrap">
          <table class="data compact ask-evidence-table">
            <thead><tr>${columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
            <tbody>${preview.map((row) => `<tr>${row.map((v) => `<td>${esc(askValueText(v))}</td>`).join("")}</tr>`).join("")}</tbody>
          </table>
        </div>` : "";
      const truncNote = q.truncated ? `<span class="ask-trunc">Result capped at ${fmtInt(q.row_count)} rows.</span>` : "";
      return `
        <div class="ask-query-block">
          <div class="ask-query-head"><span>Query ${idx + 1}</span><span>${fmtInt(q.row_count)} row${Number(q.row_count) === 1 ? "" : "s"} returned ${truncNote}</span></div>
          <pre class="ask-sql"><code>${esc(q.sql || "")}</code></pre>
          ${table}
        </div>`;
    }).join("");
    return `
      <details class="ask-evidence">
        <summary>SQL &amp; query evidence · ${queries.length} ${queries.length === 1 ? "query" : "queries"}</summary>
        ${blocks}
      </details>`;
  }

  function renderAskResult() {
    const box = $("#ask-result");
    const input = $("#ask-input");
    const button = $("#ask-submit");
    if (!box) return;
    if (input) input.disabled = Boolean(state.ask.loading);
    if (button) {
      button.disabled = Boolean(state.ask.loading);
      button.textContent = state.ask.loading ? "Analyzing…" : "Ask";
    }
    if (state.ask.loading) {
      box.hidden = false;
      box.innerHTML = `<div class="ask-loading"><span class="ask-spinner" aria-hidden="true"></span><span>Analyzing the local database…</span></div>`;
      return;
    }
    if (state.ask.error) {
      box.hidden = false;
      box.innerHTML = `
        <div class="ask-result-card unable">
          <div class="ask-result-head"><span class="badge amber">Unable to determine</span></div>
          <p class="ask-answer-text">Unable to determine.</p>
          <p class="ask-reason">${esc(state.ask.error)}</p>
        </div>`;
      return;
    }
    const result = state.ask.result;
    if (!result) {
      box.hidden = true;
      box.innerHTML = "";
      return;
    }
    const answered = result.status === "answered";
    const queries = result.queries || [];
    const metaBits = [];
    if (queries.length) metaBits.push(`${queries.length} SQL ${queries.length === 1 ? "query" : "queries"}`);
    if (result.provider_label) metaBits.push(result.provider_label);
    if (result.elapsed_ms != null) metaBits.push(`${(Number(result.elapsed_ms) / 1000).toFixed(1)}s`);
    box.hidden = false;
    box.innerHTML = `
      <div class="ask-result-card ${answered ? "answered" : "unable"}">
        <div class="ask-result-head">
          <span class="badge ${answered ? "green" : "amber"}">${answered ? "Answered" : "Unable to determine"}</span>
          <span class="ask-meta">${esc(metaBits.join(" · "))}</span>
        </div>
        <p class="ask-answer-text">${esc(result.answer || "Unable to determine.").replace(/\n/g, "<br>")}</p>
        ${result.reason ? `<p class="ask-reason">${esc(result.reason)}</p>` : ""}
        ${renderAskEvidence(queries)}
      </div>`;
  }

  async function submitAsk(rawQuestion) {
    const question = String(rawQuestion || "").trim();
    if (!question) {
      toast("Enter a question about the data");
      return;
    }
    if (question.length > 500) {
      toast("Questions are limited to 500 characters");
      return;
    }
    state.ask.question = question;
    state.ask.loading = true;
    state.ask.result = null;
    state.ask.error = null;
    renderAskResult();
    try {
      const response = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ question }),
      });
      let data = {};
      try { data = await response.json(); } catch (_err) { data = {}; }
      if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
      state.ask.result = data;
    } catch (err) {
      state.ask.error = err && err.message ? err.message : "The question could not be analyzed.";
    }
    state.ask.loading = false;
    renderAskResult();
  }

  function bindAskCard() {
    const form = $("#ask-form");
    if (!form) return;
    const input = $("#ask-input");
    if (input) input.value = state.ask.question || "";
    $$(".ask-example").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (state.ask.loading) return;
        const question = btn.dataset.ask || "";
        if (input) input.value = question;
        submitAsk(question);
      });
    });
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (state.ask.loading || !input) return;
      submitAsk(input.value);
    });
    renderAskResult();
    updateAskProviderBadge();
    refreshAskProvider();
  }

  // ---------- Overview ----------
  function renderOverview() {
    const data = state.overview;
    const meta = data.meta;
    const current = meta.current || {};
    const draft = meta.draft || {};
    const leader = data.leader_metrics || {};
    const currentModel = leader.current_model || {};
    const prob = leader.prospect_probability || {};
    const career = leader.prospect_career || {};
    const topCurrent = (data.top_current || []).slice(0, 7);
    const topProspects = (data.top_prospects || []).slice(0, 7);

    const currentRows = topCurrent.map((p, idx) => `
      <tr class="clickable" data-player-id="${p.player_id}">
        <td class="faint">${idx + 1}</td>
        <td><button class="player-link" data-player-id="${p.player_id}">${esc(p.player_name)}</button>${injuryBadge(p.injury_group, p.injury_status)}</td>
        <td>${teamChip(p.team, true)}</td>
        <td>${esc(p.position)}</td>
        <td class="right">${fmtInt(p.games_played_to_date)}</td>
        <td class="right">${fmtInt(p.points_to_date)}</td>
        <td class="right strong">${fmt(effectiveRos(p), 1)}</td>
        <td class="right">${fmt(effectiveFinal(p), 1)}</td>
      </tr>`).join("");

    const prospectRows = topProspects.map((p, idx) => `
      <div class="mini-row">
        <span class="rank-num">${idx + 1}</span>
        <div class="mini-main">
          <button class="mini-name" data-prospect-pick="${p.overall_pick}">${esc(p.player_name)}</button>
          <div class="mini-sub">Pick #${p.overall_pick} · ${esc(p.position_code)} · Now: ${esc(p.current_team ? `${p.current_team} (NHL)` : "not yet in NHL")} · Drafted from: ${esc(p.amateur_club ? `${p.amateur_club} (${p.amateur_league || "—"})` : p.amateur_league || "—")}</div>
        </div>
        <div class="mini-stat"><strong>${fmtProb(p.p_nhl_regular_100gp, 3)}</strong><span>P(regular) · ${fmt(p.expected_career_ppg_unconditional, 2)} uncond. PPG</span></div>
      </div>`).join("");

    const seasonLabel = meta.latest_season ? meta.latest_season.season_label : "";
    const builtDate = fmtShortDate(meta.model && meta.model.built_at);
    const updateMeta = meta.update || {};
    const sourceMeta = meta.source || {};
    const lastPulled = sourceMeta.last_pulled || updateMeta.last_check || sourceMeta.downloaded_at;
    const sourceUpdated = sourceMeta.updated_at;
    const liveCutoff = meta.model && meta.model.current && meta.model.current.live_cutoff_date
      ? String(meta.model.current.live_cutoff_date).replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3")
      : "";

    $("#overview-root").innerHTML = `
      <div class="hero">
        <div class="hero-kicker">${esc(seasonLabel)} season</div>
        <h2>Current projections and the 2026 draft board.</h2>
        <p>Who is producing now, which prospects the model favors, and how the projections were validated. Open any player or prospect for the full record.</p>
      </div>

      <div class="card ask-card">
        <div class="ask-head">
          <div class="card-title">Ask the data</div>
          <span class="ask-provider" id="ask-provider">…</span>
        </div>
        <form class="ask-form" id="ask-form">
          <input id="ask-input" type="text" maxlength="500" autocomplete="off" aria-label="Ask a question about the data" placeholder="e.g. What percentage of first-round picks have birthdays in the first half of the year?">
          <button class="btn btn-primary" id="ask-submit" type="submit">Ask</button>
        </form>
        <div class="ask-examples">
          <span>Try:</span>
          <button type="button" class="ask-example" data-ask="What percentage of first-round draft picks have birthdays in the first half of the year?">Birthday split for first-round picks</button>
          <button type="button" class="ask-example" data-ask="Who has the highest projected rest-of-season points?">Top ROS projections</button>
          <button type="button" class="ask-example" data-ask="Which teams have the best 5-on-5 xG% in the latest season?">Best 5-on-5 teams</button>
        </div>
        <div id="ask-result" class="ask-result" hidden></div>
      </div>

      <div class="overview-stats">
        <div class="overview-stat">
          <span>Player projections</span>
          <strong>${fmtInt(current.n)}</strong>
          <small>${esc(current.season_label || seasonLabel)} rest of season</small>
        </div>
        <div class="overview-stat">
          <span>2026 draft picks</span>
          <strong>${fmtInt(draft.n)}</strong>
          <small>players and goalies</small>
        </div>
        <div class="overview-stat">
          <span>Model build</span>
          <strong>${esc(builtDate)}</strong>
          <small>latest local snapshot</small>
        </div>
      </div>

      <div class="overview-grid">
        <div class="card">
          <div class="card-head bordered">
            <div>
              <div class="card-title">Top rest-of-season projections</div>
              <div class="card-sub">Ranked by projected points from today to season end; Final pts includes points already scored</div>
            </div>
            <a class="btn btn-sm" href="#current">View all</a>
          </div>
          <div class="table-wrap">
            <table class="data compact">
              <thead><tr><th>#</th><th>Player</th><th>Team</th><th>Pos</th><th class="right">GP</th><th class="right">Pts</th><th class="right">ROS pts</th><th class="right">Final pts</th></tr></thead>
              <tbody>${currentRows || `<tr><td colspan="8"><div class="empty-state">No current projections.</div></td></tr>`}</tbody>
            </table>
          </div>
        </div>

        <div class="card">
          <div class="card-head bordered">
            <div>
              <div class="card-title">2026 draft board</div>
              <div class="card-sub">Top players by expected career scoring</div>
            </div>
            <a class="btn btn-sm" href="#prospects">View all</a>
          </div>
          <div class="mini-list">${prospectRows || `<div class="empty-state">No prospect projections.</div>`}</div>
        </div>
      </div>

      <div class="overview-check">
        <div class="overview-check-copy">
          <div class="card-title">Model check</div>
          <p>Current-season and prospect models use grouped out-of-time validation. NCAA and combine data were tested and kept as scouting context, not added to the final rankings.</p>
          <p class="model-check-data"><strong>Data last pulled:</strong> ${esc(fmtLocalDateTime(lastPulled))}${sourceUpdated ? ` · <strong>MoneyPuck updated:</strong> ${esc(fmtLocalDateTime(sourceUpdated))}` : ""}${liveCutoff ? ` · <strong>Games through:</strong> ${esc(liveCutoff)}` : ""}</p>
        </div>
        <div class="check-metrics">
          <div><span>Current holdout R²</span><strong>${fmt(currentModel.rate_r2, 3)}</strong></div>
          <div><span>Prospect holdout AUC</span><strong>${fmt(prob.auc, 3)}</strong></div>
          <div><span>Career holdout R²</span><strong>${fmt(career.r2, 3)}</strong></div>
        </div>
        <a class="btn btn-sm" href="#models">Validation details</a>
      </div>
    `;
    bindAskCard();
  }

  // ---------- Current season ----------
  function currentQuery() {
    return state.current.query;
  }

  function initCurrentShell() {
    const q = currentQuery();
    const tab = state.current.tab || "overview";
    $("#current-root").innerHTML = `
      <div class="view-tabs" id="current-tabs">
        <button type="button" data-tab="overview" class="${tab === "overview" ? "active" : ""}">Overview</button>
        <button type="button" data-tab="data" class="${tab === "data" ? "active" : ""}">Full table</button>
      </div>

      <div class="tab-panel" id="current-panel-overview" ${tab === "overview" ? "" : "hidden"}>
        <div id="current-overview-note"></div>
        <div class="overview-stats" id="current-overview-stats" style="margin-top:14px"></div>
        <div class="card" style="margin-top:16px">
          <div class="card-head bordered">
            <div>
              <div class="card-title">Top rest-of-season projections</div>
              <div class="card-sub">Ranked by projected points from today to season end; Final pts includes points already scored</div>
            </div>
            <button class="btn btn-sm" id="current-open-table" type="button">Open full table</button>
          </div>
          <div id="current-overview-table">${loadingHtml("Loading projections…")}</div>
        </div>
        <div class="context-note" style="margin-top:16px">
          <span class="note-icon">i</span>
          <span>Projected ROS points = predicted rate × remaining team games. Full table includes 80% and 95% intervals, cohort filters, and sorting.</span>
        </div>
      </div>

      <div class="tab-panel" id="current-panel-data" ${tab === "data" ? "" : "hidden"}>
        <div id="current-info"></div>
        <div class="toolbar" id="current-toolbar">
          <div class="field grow">
            <label for="cur-q">Search player</label>
            <input id="cur-q" type="search" placeholder="Name…" autocomplete="off">
          </div>
          <div class="field">
            <label for="cur-team">Team</label>
            <select id="cur-team" data-placeholder="All teams"><option value="">All teams</option></select>
          </div>
          <div class="field">
            <label for="cur-position">Position</label>
            <select id="cur-position" data-placeholder="All positions"><option value="">All positions</option></select>
          </div>
          <div class="field">
            <label for="cur-cohort">Cohort</label>
            <select id="cur-cohort" data-placeholder="All cohorts"><option value="">All cohorts</option></select>
          </div>
          <div class="field" style="min-width:90px">
            <label for="cur-min-gp">Min GP</label>
            <input id="cur-min-gp" type="number" min="0" max="82" step="1" placeholder="0">
          </div>
          <div class="field" style="min-width:100px">
            <label for="cur-size">Rows</label>
            <select id="cur-size"><option value="25">25</option><option value="50">50</option><option value="100">100</option></select>
          </div>
          <button class="btn btn-ghost" id="cur-reset" type="button">Reset</button>
        </div>
        <div class="card">
          <div id="current-table">${loadingHtml("Loading projections…")}</div>
          <div class="table-footer" id="current-footer"></div>
        </div>
      </div>
    `;

    $$("#current-tabs button").forEach((btn) => {
      btn.addEventListener("click", () => setCurrentTab(btn.dataset.tab));
    });
    $("#current-open-table").addEventListener("click", () => setCurrentTab("data"));

    const search = $("#cur-q");
    search.value = q.q || "";
    search.addEventListener("input", debounce(() => {
      q.q = search.value.trim();
      q.page = 1;
      fetchCurrent();
    }, 250));
    $("#cur-team").addEventListener("change", (e) => { q.team = e.target.value; q.page = 1; fetchCurrent(); });
    $("#cur-position").addEventListener("change", (e) => { q.position = e.target.value; q.page = 1; fetchCurrent(); });
    $("#cur-cohort").addEventListener("change", (e) => { q.cohort = e.target.value; q.page = 1; fetchCurrent(); });
    $("#cur-min-gp").addEventListener("change", (e) => {
      const val = parseInt(e.target.value, 10);
      q.min_gp = Number.isFinite(val) && val > 0 ? val : "";
      q.page = 1;
      fetchCurrent();
    });
    $("#cur-size").value = String(q.page_size);
    $("#cur-size").addEventListener("change", (e) => {
      q.page_size = parseInt(e.target.value, 10) || 25;
      q.page = 1;
      fetchCurrent();
    });
    $("#cur-reset").addEventListener("click", () => {
      Object.assign(q, { q: "", team: "", position: "", cohort: "", min_gp: "", page: 1, page_size: 25, sort: "projected_ros_points", order: "desc" });
      search.value = "";
      $("#cur-min-gp").value = "";
      $("#cur-size").value = "25";
      $("#cur-team").value = "";
      $("#cur-position").value = "";
      $("#cur-cohort").value = "";
      fetchCurrent();
    });
  }

  function setCurrentTab(tab) {
    state.current.tab = tab;
    $$("#current-tabs button").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === tab));
    $("#current-panel-overview").hidden = tab !== "overview";
    $("#current-panel-data").hidden = tab !== "data";
    if (tab === "overview") fetchCurrentOverview();
    else fetchCurrent();
  }

  async function refreshCurrentTab() {
    if ((state.current.tab || "overview") === "overview") return fetchCurrentOverview();
    return fetchCurrent();
  }

  async function fetchCurrentOverview() {
    const metaCurrent = (state.meta && state.meta.current) || {};
    const note = $("#current-overview-note");
    if (note) {
      note.innerHTML = `
        <div class="context-note">
          <span class="note-icon">i</span>
          <span><strong>${esc(metaCurrent.season_label || "")} snapshot.</strong> Projections are frozen at each team's current games played. Pace change and full intervals are available in the full table.</span>
        </div>`;
    }
    const stats = $("#current-overview-stats");
    if (stats) {
      stats.innerHTML = `
        <div class="overview-stat"><span>Player projections</span><strong>${fmtInt(metaCurrent.n)}</strong><small>${esc(metaCurrent.season_label || "")}</small></div>
        <div class="overview-stat"><span>Team games played</span><strong>${isNum(metaCurrent.min_team_gp) ? `${metaCurrent.min_team_gp}–${metaCurrent.max_team_gp}` : "—"}</strong><small>at the cutoff</small></div>
        <div class="overview-stat"><span>Model cohort</span><strong>2</strong><small>returning and rookie</small></div>`;
    }
    const container = $("#current-overview-table");
    if (!container) return;
    container.innerHTML = loadingHtml("Loading projections…");
    try {
      const data = await api("/api/current", { sort: "injury_adjusted_ros_points", order: "desc", page: 1, page_size: 6 });
      state.current.overviewData = data;
      const rows = data.rows.map((r, idx) => `
        <tr class="clickable" data-player-id="${r.player_id}">
          <td class="faint">${idx + 1}</td>
          <td><button class="player-link" data-player-id="${r.player_id}">${esc(r.player_name)}</button>${injuryBadge(r.injury_group, r.injury_status)}</td>
          <td>${teamChip(r.team, true)}</td>
          <td>${esc(r.position)}</td>
          <td class="right">${fmtInt(r.games_played_to_date)}</td>
          <td class="right">${fmtInt(r.points_to_date)}</td>
          <td class="right">${fmt(r.current_ppg, 3)}</td>
          <td class="right strong">${fmt(effectiveRos(r), 1)}</td>
          <td class="right">${fmt(effectiveFinal(r), 1)}</td>
        </tr>`).join("");
      container.innerHTML = `
        <div class="table-wrap">
          <table class="data compact">
            <thead><tr><th>#</th><th>Player</th><th>Team</th><th>Pos</th><th class="right">GP</th><th class="right">Pts</th><th class="right">Cur PPG</th><th class="right">ROS pts</th><th class="right">Final pts</th></tr></thead>
            <tbody>${rows || `<tr><td colspan="9"><div class="empty-state">No projections.</div></td></tr>`}</tbody>
          </table>
        </div>`;
    } catch (err) {
      container.innerHTML = errorHtml(err.message);
    }
  }

  async function fetchCurrent() {
    const q = currentQuery();
    const container = $("#current-table");
    if (!container) return;
    container.innerHTML = loadingHtml("Loading projections…");
    try {
      const data = await api("/api/current", q);
      state.current.data = data;
      populateCurrentFilters(data);
      renderCurrentInfo(data.snapshot);
      renderCurrentTable(data);
    } catch (err) {
      container.innerHTML = errorHtml(err.message);
    }
  }

  function populateCurrentFilters(data) {
    const q = currentQuery();
    setSelectOptions($("#cur-team"), data.filters.teams, q.team);
    setSelectOptions($("#cur-position"), data.filters.positions, q.position);
    setSelectOptions($("#cur-cohort"), data.filters.cohorts, q.cohort);
  }

  function renderCurrentInfo(snapshot) {
    const html = `
      <div class="context-note" style="margin-bottom:14px">
        <span class="note-icon">i</span>
        <span><strong>${esc(snapshot.season_label || "")} snapshot</strong> · ${fmtInt(snapshot.n)} player projections frozen at each team's current games played${isNum(snapshot.min_team_gp) ? ` (${snapshot.min_team_gp}–${snapshot.max_team_gp} team GP)` : ""}. Projected ROS points use the returner/rookie models with conformal intervals; <strong>IR/Out</strong> players are flagged and injury-adjusted projections are shown. <strong>Pace change</strong> is projected ROS points per team game minus current PPG.</span>
      </div>`;
    const info = $("#current-info");
    if (info && info.dataset.signature !== html) {
      info.innerHTML = html;
      info.dataset.signature = html;
    }
  }

  function renderCurrentTable(data) {
    const q = currentQuery();
    const start = data.total ? (data.page - 1) * data.page_size + 1 : 0;
    const end = Math.min(data.total, data.page * data.page_size);
    const rows = data.rows.map((r, idx) => `
      <tr class="clickable" data-player-id="${r.player_id}">
        <td class="faint">${start + idx}</td>
        <td><button class="player-link" data-player-id="${r.player_id}">${esc(r.player_name)}</button>${injuryBadge(r.injury_group, r.injury_status)}</td>
        <td>${teamChip(r.team, true)}</td>
        <td>${esc(r.position)}</td>
        <td class="right">${esc(r.age)}</td>
        <td>${badge(r.cohort, r.cohort === "rookie" ? "violet" : "blue")}</td>
        <td class="right">${fmtInt(r.games_played_to_date)}</td>
        <td class="right">${fmtInt(r.points_to_date)}</td>
        <td class="right strong">${fmt(r.current_ppg, 3)}</td>
        <td class="right">${fmt(r.prior_ppg, 3)}</td>
        <td class="right ${signClass(r.pace_change)}">${fmtSigned(r.pace_change, 3)}</td>
        <td class="right strong">${fmt(effectiveRos(r), 1)}</td>
        <td class="right strong">${fmt(effectiveFinal(r), 1)}</td>
        <td class="right nowrap">${fmt(r.pi80_low_ros_points, 1)} – ${fmt(r.pi80_high_ros_points, 1)}</td>
      </tr>`).join("");

    const tableHtml = data.rows.length ? `
      <div class="table-wrap">
        <table class="data compact">
          <thead>
            <tr>
              <th>#</th>
              <th>Player</th>
              <th>Team</th>
              <th>Pos</th>
              ${sortableTh("Age", "age", q.sort, q.order, "right")}
              <th>Cohort</th>
              ${sortableTh("GP", "games_played_to_date", q.sort, q.order, "right")}
              ${sortableTh("Pts", "points_to_date", q.sort, q.order, "right")}
              ${sortableTh("Cur PPG", "current_ppg", q.sort, q.order, "right")}
              ${sortableTh("Prior PPG", "prior_ppg", q.sort, q.order, "right")}
              ${sortableTh("ROS pace", "pace_change", q.sort, q.order, "right")}
              ${sortableTh("ROS pts", "projected_ros_points", q.sort, q.order, "right")}
              ${sortableTh("Final pts", "projected_final_points", q.sort, q.order, "right")}
              <th class="right">80% ROS interval</th>
            </tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>` : `<div class="empty-state"><strong>No players match these filters</strong><span>Try clearing the search or lowering the minimum GP.</span></div>`;

    const container = $("#current-table");
    container.innerHTML = tableHtml;
    $$("#current-table th[data-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.sort;
        if (q.sort === key) q.order = q.order === "asc" ? "desc" : "asc";
        else { q.sort = key; q.order = defaultOrderFor(key); }
        q.page = 1;
        fetchCurrent();
      });
    });

    const footer = $("#current-footer");
    footer.innerHTML = `
      <span>Showing ${fmtInt(start)}–${fmtInt(end)} of ${fmtInt(data.total)} players · ${esc((data.snapshot && data.snapshot.season_label) || "")}</span>
      <div class="pagination">
        <button class="btn btn-sm" data-page="${data.page - 2}" ${data.page <= 1 ? "disabled" : ""}>Previous</button>
        <span>Page ${data.page} of ${data.pages}</span>
        <button class="btn btn-sm" data-page="${data.page}" ${data.page >= data.pages ? "disabled" : ""}>Next</button>
      </div>`;
    $$("#current-footer [data-page]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const page = parseInt(btn.dataset.page, 10) + 1;
        if (page >= 1 && page <= data.pages) {
          q.page = page;
          fetchCurrent();
        }
      });
    });
  }

  // ---------- Prospects ----------
  function prospectQuery() {
    return state.prospects.query;
  }

  function initProspectsShell() {
    const q = prospectQuery();
    const tab = state.prospects.tab || "overview";
    $("#prospects-root").innerHTML = `
      <div class="view-tabs" id="prospect-tabs">
        <button type="button" data-tab="overview" class="${tab === "overview" ? "active" : ""}">Overview</button>
        <button type="button" data-tab="board" class="${tab === "board" ? "active" : ""}">Full board</button>
      </div>

      <div class="tab-panel" id="prospect-panel-overview" ${tab === "overview" ? "" : "hidden"}>
        <div class="context-note warn" style="margin-bottom:14px">
          <span class="note-icon">!</span>
          <span><strong>NCAA and combine stats are scouting context only.</strong> They did not improve out-of-time validation, so the 2026 rankings use the baseline models. “Uncond. PPG” is P(regular) × PPG if regular.</span>
        </div>
        <div id="prospect-overview-content">${loadingHtml("Loading 2026 board…")}</div>
      </div>

      <div class="tab-panel" id="prospect-panel-board" ${tab === "board" ? "" : "hidden"}>
        <div class="toolbar">
          <div class="field" style="min-width:auto">
            <label>Class</label>
            <div class="segmented" id="prospect-group" role="group" aria-label="Prospect group">
              <button type="button" data-group="skater" class="active">Players</button>
              <button type="button" data-group="goalie">Goalies</button>
            </div>
          </div>
          <div class="field grow">
            <label for="pro-q">Search player</label>
            <input id="pro-q" type="search" placeholder="Name…" autocomplete="off">
          </div>
          <div class="field">
            <label for="pro-pos">Position</label>
            <select id="pro-pos" data-placeholder="All positions"><option value="">All positions</option></select>
          </div>
          <div class="field">
            <label for="pro-country">Country</label>
            <select id="pro-country" data-placeholder="All countries"><option value="">All countries</option></select>
          </div>
          <div class="field">
            <label for="pro-league">League</label>
            <select id="pro-league" data-placeholder="All leagues"><option value="">All leagues</option></select>
          </div>
          <div class="field">
            <label for="pro-flag">Context</label>
            <select id="pro-flag">
              <option value="">Any</option>
              <option value="ncaa">Has NCAA data</option>
              <option value="combine">Combine top-10</option>
            </select>
          </div>
          <div class="field" style="min-width:90px">
            <label for="pro-size">Rows</label>
            <select id="pro-size"><option value="25">25</option><option value="50">50</option><option value="100">100</option></select>
          </div>
          <button class="btn btn-ghost" id="pro-reset" type="button">Reset</button>
        </div>
        <div class="card">
          <div id="prospect-table">${loadingHtml("Loading 2026 board…")}</div>
          <div class="table-footer" id="prospect-footer"></div>
        </div>
      </div>
    `;

    $$("#prospect-tabs button").forEach((btn) => {
      btn.addEventListener("click", () => setProspectTab(btn.dataset.tab));
    });

    const search = $("#pro-q");
    search.value = q.q || "";
    search.addEventListener("input", debounce(() => {
      q.q = search.value.trim();
      q.page = 1;
      fetchProspects();
    }, 250));
    $$("#prospect-group button").forEach((btn) => {
      btn.addEventListener("click", () => {
        const group = btn.dataset.group;
        if (q.group === group) return;
        q.group = group;
        q.q = "";
        q.position = "";
        q.country = "";
        q.league = "";
        q.flag = "";
        q.page = 1;
        q.sort = group === "goalie" ? "goalie_prospect_rank" : "skater_prospect_rank";
        q.order = "asc";
        search.value = "";
        $("#pro-flag").value = "";
        $$("#prospect-group button").forEach((b) => b.classList.toggle("active", b.dataset.group === group));
        fetchProspects();
      });
    });
    $("#pro-pos").addEventListener("change", (e) => { q.position = e.target.value; q.page = 1; fetchProspects(); });
    $("#pro-country").addEventListener("change", (e) => { q.country = e.target.value; q.page = 1; fetchProspects(); });
    $("#pro-league").addEventListener("change", (e) => { q.league = e.target.value; q.page = 1; fetchProspects(); });
    $("#pro-flag").addEventListener("change", (e) => { q.flag = e.target.value; q.page = 1; fetchProspects(); });
    $("#pro-size").addEventListener("change", (e) => {
      q.page_size = parseInt(e.target.value, 10) || 25;
      q.page = 1;
      fetchProspects();
    });
    $("#pro-reset").addEventListener("click", () => {
      q.q = "";
      q.position = "";
      q.country = "";
      q.league = "";
      q.flag = "";
      q.page = 1;
      q.page_size = 25;
      q.sort = q.group === "goalie" ? "goalie_prospect_rank" : "skater_prospect_rank";
      q.order = "asc";
      search.value = "";
      $("#pro-flag").value = "";
      $("#pro-size").value = "25";
      fetchProspects();
    });
  }

  function setProspectTab(tab) {
    state.prospects.tab = tab;
    $$("#prospect-tabs button").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === tab));
    $("#prospect-panel-overview").hidden = tab !== "overview";
    $("#prospect-panel-board").hidden = tab !== "board";
    if (tab === "overview") fetchProspectsOverview();
    else fetchProspects();
  }

  async function fetchProspectsOverview() {
    const container = $("#prospect-overview-content");
    if (!container) return;
    container.innerHTML = loadingHtml("Loading 2026 board…");
    try {
      const [skaters, goalies] = await Promise.all([
        api("/api/prospects", { group: "skater", page: 1, page_size: 6, sort: "skater_prospect_rank", order: "asc" }),
        api("/api/prospects", { group: "goalie", page: 1, page_size: 5, sort: "goalie_prospect_rank", order: "asc" }),
      ]);
      state.prospects.overviewData = { skaters, goalies };
      const cov = (skaters.enrichment && skaters.enrichment.coverage) || {};
      const skaterRows = skaters.rows.map((r, idx) => `
        <div class="mini-row">
          <span class="rank-num">${idx + 1}</span>
          <div class="mini-main">
            <button class="mini-name" data-prospect-pick="${r.overall_pick}">${esc(r.player_name)}</button>
            <div class="mini-sub">Pick #${r.overall_pick} · ${esc(r.position_code)} · Now: ${esc(r.current_team ? `${r.current_team} (NHL)` : "not yet in NHL")} · From: ${esc(r.amateur_club ? `${r.amateur_club} (${r.draft_league || r.amateur_league || "—"})` : r.draft_league || r.amateur_league || "—")}</div>
          </div>
          <div class="mini-stat"><strong>${fmtProb(r.p_nhl_regular_100gp, 3)}</strong><span>P(regular) · ${fmt(r.expected_career_ppg_unconditional, 2)} uncond. PPG</span></div>
        </div>`).join("");
      const goalieRows = goalies.rows.map((r, idx) => `
        <div class="mini-row">
          <span class="rank-num">${idx + 1}</span>
          <div class="mini-main">
            <button class="mini-name" data-prospect-pick="${r.overall_pick}">${esc(r.player_name)}</button>
            <div class="mini-sub">Pick #${r.overall_pick} · ${esc(r.country_code || "—")} · Now: ${esc(r.current_team ? `${r.current_team} (NHL)` : "not yet in NHL")}</div>
          </div>
          <div class="mini-stat"><strong>${fmtProb(r.p_goalie_50gp, 3)}</strong><span>P(50+ GP)</span></div>
        </div>`).join("");
      container.innerHTML = `
        <div class="overview-stats four">
          <div class="overview-stat"><span>Player prospects</span><strong>${fmtInt(skaters.total)}</strong><small>2026 draft class</small></div>
          <div class="overview-stat"><span>Goalie prospects</span><strong>${fmtInt(goalies.total)}</strong><small>2026 draft class</small></div>
          <div class="overview-stat"><span>With NCAA context</span><strong>${fmtInt(cov.target_with_ncaa_pre_draft)}</strong><small>pre-draft seasons matched</small></div>
          <div class="overview-stat"><span>With combine top-10</span><strong>${fmtInt(cov.target_with_combine_perf_top10)}</strong><small>performance top-10s</small></div>
        </div>
        <div class="overview-grid">
          <div class="card">
            <div class="card-head bordered">
              <div><div class="card-title">Top player prospects</div><div class="card-sub">Ranked by expected career scoring</div></div>
              <button class="btn btn-sm" type="button" data-prospect-open-board>View full board</button>
            </div>
            <div class="mini-list">${skaterRows || `<div class="empty-state">No player prospects.</div>`}</div>
          </div>
          <div class="card">
            <div class="card-head bordered">
              <div><div class="card-title">Top goalie prospects</div><div class="card-sub">Ranked by P(50+ NHL games)</div></div>
            </div>
            <div class="mini-list">${goalieRows || `<div class="empty-state">No goalie prospects.</div>`}</div>
          </div>
        </div>
        <div id="prospect-context"></div>`;
      renderProspectContext({ group: "skater", context: skaters.context });
      const openBoard = container.querySelector("[data-prospect-open-board]");
      if (openBoard) openBoard.addEventListener("click", () => setProspectTab("board"));
    } catch (err) {
      container.innerHTML = errorHtml(err.message);
    }
  }

  async function fetchProspects() {
    const q = prospectQuery();
    const container = $("#prospect-table");
    if (!container) return;
    container.innerHTML = loadingHtml("Loading 2026 board…");
    try {
      const data = await api("/api/prospects", q);
      state.prospects.data = data;
      setSelectOptions($("#pro-pos"), data.filters.positions, q.position);
      setSelectOptions($("#pro-country"), data.filters.countries, q.country);
      setSelectOptions($("#pro-league"), data.filters.leagues, q.league);
      renderProspectTable(data);
    } catch (err) {
      container.innerHTML = errorHtml(err.message);
    }
  }

  function renderProspectContext(data) {
    const container = $("#prospect-context");
    if (!container) return;
    if (data.group !== "skater") {
      container.innerHTML = "";
      return;
    }
    const ctx = data.context || {};
    const combineRows = (ctx.top_combine || []).map((r, i) => `
      <tr class="clickable" data-prospect-pick="${r.overall_pick}">
        <td class="faint">${i + 1}</td>
        <td><button class="player-link" data-prospect-pick="${r.overall_pick}">${esc(r.player_name)}</button></td>
        <td class="center">${teamChip(r.team_abbrev || "", true)}</td>
        <td>${esc(r.position_code)}</td>
        <td class="small muted">${esc(r.amateur_league || "")}</td>
        <td class="right">${fmtInt(r.combine_perf_top10_count)}</td>
        <td class="right strong">${fmt(r.combine_perf_score, 3)}</td>
        <td class="right">#${fmtInt(r.skater_prospect_rank)}</td>
      </tr>`).join("");
    const ncaaRows = (ctx.top_ncaa || []).map((r, i) => `
      <tr class="clickable" data-prospect-pick="${r.overall_pick}">
        <td class="faint">${i + 1}</td>
        <td><button class="player-link" data-prospect-pick="${r.overall_pick}">${esc(r.player_name)}</button></td>
        <td class="center">${teamChip(r.team_abbrev || "", true)}</td>
        <td>${esc(r.position_code)}</td>
        <td class="right">${fmtInt(r.ncaa_pre_draft_gp)}</td>
        <td class="right">${fmt(r.ncaa_draft_season_ppg, 3)}</td>
        <td class="right strong">${fmt(r.ncaa_draft_season_ppg_rel, 2)}×</td>
        <td class="center">${esc(r.ncaa_draft_season_class_code === 1 ? "Fr" : r.ncaa_draft_season_class_code === 2 ? "So" : r.ncaa_draft_season_class_code === 3 ? "Jr" : r.ncaa_draft_season_class_code === 4 ? "Sr" : "—")}</td>
      </tr>`).join("");

    container.innerHTML = `
      <details class="card acc" style="margin-top:16px">
        <summary>Scouting context leaders: combine top-10s and pre-draft NCAA scoring</summary>
        <div class="card-pad" style="padding-top:0">
          <div class="grid-2">
            <div class="card">
              <div class="card-head bordered">
                <div>
                  <div class="card-title">Combine performance top-10s</div>
                  <div class="card-sub">2026 class, top 8 by normalized score</div>
                </div>
              </div>
              <div class="table-wrap">
                <table class="data compact">
                  <thead><tr><th>#</th><th>Player</th><th class="center">Pick</th><th>Pos</th><th>League</th><th class="right">Top-10s</th><th class="right">Perf score</th><th class="right">Model rank</th></tr></thead>
                  <tbody>${combineRows || `<tr><td colspan="8"><div class="empty-state">No combine matches for this class.</div></td></tr>`}</tbody>
                </table>
              </div>
            </div>
            <div class="card">
              <div class="card-head bordered">
                <div>
                  <div class="card-title">Pre-draft NCAA scoring</div>
                  <div class="card-sub">2026 class, top 8 by era-adjusted PPG</div>
                </div>
              </div>
              <div class="table-wrap">
                <table class="data compact">
                  <thead><tr><th>#</th><th>Player</th><th class="center">Pick</th><th>Pos</th><th class="right">GP</th><th class="right">PPG</th><th class="right">PPG rel</th><th class="center">Class</th></tr></thead>
                  <tbody>${ncaaRows || `<tr><td colspan="8"><div class="empty-state">No pre-draft NCAA matches for this class.</div></td></tr>`}</tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      </details>`;
  }

  function renderProspectTable(data) {
    const q = prospectQuery();
    const isGoalie = data.group === "goalie";
    const start = data.total ? (data.page - 1) * data.page_size + 1 : 0;
    const end = Math.min(data.total, data.page * data.page_size);

    const nowCell = (r) => r.current_team
      ? `<span class="strong">${esc(r.current_team)}</span><div class="small muted">${r.current_games_played ? `${fmtInt(r.current_games_played)} GP` : "NHL"}</div>`
      : `<span class="faint">Not in NHL</span>`;
    const fromCell = (r) => (r.amateur_club || r.draft_league || r.amateur_league)
      ? `${esc(r.amateur_club || r.amateur_league || "—")}<div class="small muted">${esc(r.draft_league || r.amateur_league || "")}</div>`
      : `<span class="faint">—</span>`;
    const rowsHtml = data.rows.map((r, idx) => {
      if (isGoalie) {
        return `
          <tr class="clickable" data-prospect-pick="${r.overall_pick}">
            <td class="faint">${start + idx}</td>
            <td class="nowrap"><span class="strong">#${r.overall_pick}</span><div class="small muted">R${esc(r.round)} · ${esc(r.team_abbrev)}</div></td>
            <td><button class="player-link" data-prospect-pick="${r.overall_pick}">${esc(r.player_name)}</button></td>
            <td>${esc(r.position_code)}</td>
            <td>${esc(r.country_code || "—")}</td>
            <td>${nowCell(r)}</td>
            <td>${fromCell(r)}</td>
            <td class="right strong">${fmtProb(r.p_goalie_50gp, 3)}</td>
            <td class="right">${Number(r.combine_any_perf_top10) === 1 ? fmt(r.combine_perf_score, 3) : "—"}</td>
            <td class="right">${fmtInt(r.combine_perf_top10_count)}</td>
          </tr>`;
      }
      const ncaa = Number(r.has_ncaa_pre_draft) === 1
        ? `<span class="strong">${fmt(r.ncaa_draft_season_ppg_rel, 2)}×</span><div class="small muted">${fmt(r.ncaa_draft_season_ppg, 3)} PPG · ${fmtInt(r.ncaa_pre_draft_gp)} GP</div>`
        : `<span class="faint">—</span>`;
      const combine = Number(r.combine_any_perf_top10) === 1
        ? `<span class="strong">${fmt(r.combine_perf_score, 3)}</span><div class="small muted">${fmtInt(r.combine_perf_top10_count)} top-10${Number(r.combine_perf_top10_count) === 1 ? "" : "s"}</div>`
        : `<span class="faint">—</span>`;
      return `
        <tr class="clickable" data-prospect-pick="${r.overall_pick}">
          <td class="faint">${start + idx}</td>
          <td class="nowrap"><span class="strong">#${r.overall_pick}</span><div class="small muted">R${esc(r.round)} · ${esc(r.team_abbrev)}</div></td>
          <td><button class="player-link" data-prospect-pick="${r.overall_pick}">${esc(r.player_name)}</button></td>
          <td>${esc(r.position_code)}</td>
          <td>${esc(r.country_code || "—")}</td>
          <td>${nowCell(r)}</td>
          <td>${fromCell(r)}</td>
          <td class="right">${probDecimalCell(r.p_nhl_regular_100gp)}</td>
          <td class="right"><span class="strong">${fmt(r.projected_career_ppg_if_regular, 2)}</span><div class="small muted">${fmt(r.projected_career_ppg_pi80_low, 2)}–${fmt(r.projected_career_ppg_pi80_high, 2)}</div></td>
          <td class="right strong">${fmt(r.expected_career_ppg_unconditional, 3)}</td>
          <td class="right">${ncaa}</td>
          <td class="right">${combine}</td>
        </tr>`;
    }).join("");

    let headers;
    if (isGoalie) {
      headers = `
        <th>#</th>
        ${sortableTh("Pick", "overall_pick", q.sort, q.order)}
        <th>Player</th><th>Pos</th><th>Country</th><th>Now</th><th>Drafted from</th>
        ${sortableTh("P(50+ GP)", "p_goalie_50gp", q.sort, q.order, "right")}
        ${sortableTh("Combine score", "combine_perf_score", q.sort, q.order, "right")}
        <th class="right">Top-10 tests</th>`;
    } else {
      headers = `
        <th>#</th>
        ${sortableTh("Pick", "overall_pick", q.sort, q.order)}
        <th>Player</th><th>Pos</th><th>Country</th><th>Now</th><th>Drafted from</th>
        ${sortableTh("P(regular)", "p_nhl_regular_100gp", q.sort, q.order, "right")}
        ${sortableTh("PPG if regular", "projected_career_ppg_if_regular", q.sort, q.order, "right")}
        ${sortableTh("Uncond. PPG", "expected_career_ppg_unconditional", q.sort, q.order, "right")}
        ${sortableTh("NCAA PPG rel", "ncaa_draft_season_ppg_rel", q.sort, q.order, "right")}
        ${sortableTh("Combine score", "combine_perf_score", q.sort, q.order, "right")}`;
    }

    const tableHtml = data.rows.length ? `
      <div class="table-wrap">
        <table class="data compact">
          <thead><tr>${headers}</tr></thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>` : `<div class="empty-state"><strong>No prospects match these filters</strong><span>Try clearing the search or selecting “Any” context.</span></div>`;

    const container = $("#prospect-table");
    container.innerHTML = tableHtml;
    $$("#prospect-table th[data-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.sort;
        if (q.sort === key) q.order = q.order === "asc" ? "desc" : "asc";
        else { q.sort = key; q.order = defaultOrderFor(key); }
        q.page = 1;
        fetchProspects();
      });
    });

    const footer = $("#prospect-footer");
    footer.innerHTML = `
      <span>Showing ${fmtInt(start)}–${fmtInt(end)} of ${fmtInt(data.total)} ${isGoalie ? "goalie" : "player"} picks · ${data.draft_year} class</span>
      <div class="pagination">
        <button class="btn btn-sm" data-page="${data.page - 2}" ${data.page <= 1 ? "disabled" : ""}>Previous</button>
        <span>Page ${data.page} of ${data.pages}</span>
        <button class="btn btn-sm" data-page="${data.page}" ${data.page >= data.pages ? "disabled" : ""}>Next</button>
      </div>`;
    $$("#prospect-footer [data-page]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const page = parseInt(btn.dataset.page, 10) + 1;
        if (page >= 1 && page <= data.pages) {
          q.page = page;
          fetchProspects();
        }
      });
    });
  }

  // ---------- Players ----------
  function playersQuery() {
    return state.players.query;
  }

  function initPlayersShell() {
    const q = playersQuery();
    const tab = state.players.tab || "overview";
    $("#players-root").innerHTML = `
      <div class="view-tabs" id="player-tabs">
        <button type="button" data-tab="overview" class="${tab === "overview" ? "active" : ""}">Overview</button>
        <button type="button" data-tab="data" class="${tab === "data" ? "active" : ""}">All players</button>
      </div>

      <div class="tab-panel" id="players-panel-overview" ${tab === "overview" ? "" : "hidden"}>
        <div id="players-overview-content">${loadingHtml("Loading player leaders…")}</div>
      </div>

      <div class="tab-panel" id="players-panel-data" ${tab === "data" ? "" : "hidden"}>
        <div class="toolbar">
          <div class="field grow">
            <label for="pl-q">Search player</label>
            <input id="pl-q" type="search" placeholder="Name…" autocomplete="off">
          </div>
          <div class="field">
            <label for="pl-position">Position</label>
            <select id="pl-position" data-placeholder="All positions"><option value="">All positions</option></select>
          </div>
          <div class="field">
            <label for="pl-tier">Draft tier</label>
            <select id="pl-tier" data-placeholder="All tiers"><option value="">All tiers</option></select>
          </div>
          <label class="check-field"><input id="pl-active" type="checkbox"> Active in latest season</label>
          <div class="field" style="min-width:90px">
            <label for="pl-size">Rows</label>
            <select id="pl-size"><option value="25">25</option><option value="50">50</option><option value="100">100</option></select>
          </div>
          <button class="btn btn-ghost" id="pl-reset" type="button">Reset</button>
        </div>
        <div class="card">
          <div id="players-table">${loadingHtml("Loading players…")}</div>
          <div class="table-footer" id="players-footer"></div>
        </div>
      </div>
    `;

    $$("#player-tabs button").forEach((btn) => {
      btn.addEventListener("click", () => setPlayersTab(btn.dataset.tab));
    });

    const search = $("#pl-q");
    search.value = q.q || "";
    search.addEventListener("input", debounce(() => {
      q.q = search.value.trim();
      q.page = 1;
      fetchPlayers();
    }, 250));
    $("#pl-position").addEventListener("change", (e) => { q.position = e.target.value; q.page = 1; fetchPlayers(); });
    $("#pl-tier").addEventListener("change", (e) => { q.draft_tier = e.target.value; q.page = 1; fetchPlayers(); });
    $("#pl-active").checked = Boolean(q.active);
    $("#pl-active").addEventListener("change", (e) => { q.active = e.target.checked ? 1 : ""; q.page = 1; fetchPlayers(); });
    $("#pl-size").value = String(q.page_size);
    $("#pl-size").addEventListener("change", (e) => {
      q.page_size = parseInt(e.target.value, 10) || 25;
      q.page = 1;
      fetchPlayers();
    });
    $("#pl-reset").addEventListener("click", () => {
      Object.assign(q, { q: "", position: "", draft_tier: "", active: "", page: 1, page_size: 25, sort: "career_points", order: "desc" });
      search.value = "";
      $("#pl-active").checked = false;
      $("#pl-size").value = "25";
      fetchPlayers();
    });
  }

  function setPlayersTab(tab) {
    state.players.tab = tab;
    $$("#player-tabs button").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === tab));
    $("#players-panel-overview").hidden = tab !== "overview";
    $("#players-panel-data").hidden = tab !== "data";
    if (tab === "overview") {
      fetchPlayersOverview();
    } else {
      const input = $("#pl-q");
      if (input) input.value = state.players.query.q || "";
      fetchPlayers();
    }
  }

  async function fetchPlayersOverview() {
    const container = $("#players-overview-content");
    if (!container) return;
    container.innerHTML = loadingHtml("Loading player leaders…");
    try {
      const [career, current] = await Promise.all([
        api("/api/players", { sort: "career_points", order: "desc", page: 1, page_size: 6 }),
        api("/api/players", { active: 1, sort: "projected_final_points", order: "desc", page: 1, page_size: 6 }),
      ]);
      const careerRows = career.rows.map((p, idx) => `
        <tr class="clickable" data-player-id="${p.player_id}">
          <td class="faint">${idx + 1}</td>
          <td><button class="player-link" data-player-id="${p.player_id}">${esc(p.player_name)}</button></td>
          <td>${teamChip(p.last_team || "—", true)}</td>
          <td>${esc(p.position || "—")}</td>
          <td class="right">${fmtInt(p.seasons)}</td>
          <td class="right strong">${fmtInt(p.career_points)}</td>
          <td class="right">${fmt(p.career_ppg, 3)}</td>
          <td class="small muted">${esc(p.draft_label || "Undrafted")}</td>
        </tr>`).join("");
      const currentRows = current.rows.map((p, idx) => `
        <tr class="clickable" data-player-id="${p.player_id}">
          <td class="faint">${idx + 1}</td>
          <td><button class="player-link" data-player-id="${p.player_id}">${esc(p.player_name)}</button></td>
          <td>${teamChip(p.current_team || p.last_team || "—", true)}</td>
          <td>${esc(p.position || "—")}</td>
          <td class="right">${fmtInt(p.projected_final_points)}</td>
        </tr>`).join("");
      container.innerHTML = `
        <div class="overview-grid">
          <div class="card">
            <div class="card-head bordered">
              <div><div class="card-title">Career scoring leaders</div><div class="card-sub">Most points in the database</div></div>
              <button class="btn btn-sm" type="button" data-players-open-all>All players</button>
            </div>
            <div class="table-wrap">
              <table class="data compact">
                <thead><tr><th>#</th><th>Player</th><th>Team</th><th>Pos</th><th class="right">Seasons</th><th class="right">Pts</th><th class="right">PPG</th><th>Draft</th></tr></thead>
                <tbody>${careerRows}</tbody>
              </table>
            </div>
          </div>
          <div class="card">
            <div class="card-head bordered">
              <div><div class="card-title">Current-season leaders</div><div class="card-sub">Projected final points, 2026-27</div></div>
            </div>
            <div class="table-wrap">
              <table class="data compact">
                <thead><tr><th>#</th><th>Player</th><th>Team</th><th>Pos</th><th class="right">Proj. final pts</th></tr></thead>
                <tbody>${currentRows}</tbody>
              </table>
            </div>
          </div>
        </div>`;
      const openAll = container.querySelector("[data-players-open-all]");
      if (openAll) openAll.addEventListener("click", () => setPlayersTab("data"));
    } catch (err) {
      container.innerHTML = errorHtml(err.message);
    }
  }

  function resetPlayersToSeed(query) {
    if (!state.players) return;
    const q = playersQuery();
    q.q = query;
    q.page = 1;
    setPlayersTab("data");
  }

  async function fetchPlayers() {
    const q = playersQuery();
    const container = $("#players-table");
    if (!container) return;
    container.innerHTML = loadingHtml("Loading players…");
    try {
      const data = await api("/api/players", q);
      state.players.data = data;
      setSelectOptions($("#pl-position"), data.filters.positions, q.position);
      setSelectOptions($("#pl-tier"), data.filters.draft_tiers, q.draft_tier);
      renderPlayersTable(data);
    } catch (err) {
      container.innerHTML = errorHtml(err.message);
    }
  }

  function renderPlayersTable(data) {
    const q = playersQuery();
    const start = data.total ? (data.page - 1) * data.page_size + 1 : 0;
    const end = Math.min(data.total, data.page * data.page_size);
    const rows = data.rows.map((p, idx) => `
      <tr class="clickable" data-player-id="${p.player_id}">
        <td class="faint">${start + idx}</td>
        <td><button class="player-link" data-player-id="${p.player_id}">${esc(p.player_name)}</button></td>
        <td>${esc(p.position || "—")}</td>
        <td>${teamChip(p.last_team || "—", true)}</td>
        <td class="right">${fmtInt(p.seasons)}</td>
        <td class="right">${fmtInt(p.career_gp)}</td>
        <td class="right">${fmtInt(p.career_goals)}</td>
        <td class="right">${fmtInt(p.career_assists)}</td>
        <td class="right strong">${fmtInt(p.career_points)}</td>
        <td class="right">${fmt(p.career_ppg, 3)}</td>
        <td class="right">${fmt(p.best_ppg, 3)}</td>
        <td class="small">${esc(p.draft_label || "Undrafted")}</td>
        <td class="right">${fmt(p.projected_final_points, 1)}</td>
      </tr>`).join("");

    const tableHtml = data.rows.length ? `
      <div class="table-wrap">
        <table class="data compact">
          <thead>
            <tr>
              <th>#</th>
              ${sortableTh("Player", "player_name", q.sort, q.order)}
              <th>Pos</th><th>Last team</th><th class="right">Seasons</th><th class="right">GP</th>
              ${sortableTh("G", "career_goals", q.sort, q.order, "right")}
              <th class="right">A</th>
              ${sortableTh("Pts", "career_points", q.sort, q.order, "right")}
              ${sortableTh("PPG", "career_ppg", q.sort, q.order, "right")}
              ${sortableTh("Best PPG", "best_ppg", q.sort, q.order, "right")}
              <th>Draft</th>
              ${sortableTh("Proj. final pts", "projected_final_points", q.sort, q.order, "right")}
            </tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>` : `<div class="empty-state"><strong>No players match these filters</strong><span>Try a different name, position, or draft tier.</span></div>`;

    const container = $("#players-table");
    container.innerHTML = tableHtml;
    $$("#players-table th[data-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.sort;
        if (q.sort === key) q.order = q.order === "asc" ? "desc" : "asc";
        else { q.sort = key; q.order = defaultOrderFor(key); }
        q.page = 1;
        fetchPlayers();
      });
    });

    const footer = $("#players-footer");
    footer.innerHTML = `
      <span>Showing ${fmtInt(start)}–${fmtInt(end)} of ${fmtInt(data.total)} players</span>
      <div class="pagination">
        <button class="btn btn-sm" data-page="${data.page - 2}" ${data.page <= 1 ? "disabled" : ""}>Previous</button>
        <span>Page ${data.page} of ${data.pages}</span>
        <button class="btn btn-sm" data-page="${data.page}" ${data.page >= data.pages ? "disabled" : ""}>Next</button>
      </div>`;
    $$("#players-footer [data-page]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const page = parseInt(btn.dataset.page, 10) + 1;
        if (page >= 1 && page <= data.pages) {
          q.page = page;
          fetchPlayers();
        }
      });
    });
  }

  // ---------- Generic client-side table ----------
  function sortRows(rows, col, order, columns) {
    const accessor = col.sortValue || ((row) => row[col.key]);
    const sorted = rows.slice().sort((a, b) => {
      let av = accessor(a);
      let bv = accessor(b);
      const aMissing = av === null || av === undefined || av === "";
      const bMissing = bv === null || bv === undefined || bv === "";
      if (aMissing && bMissing) return 0;
      if (aMissing) return 1;
      if (bMissing) return -1;
      if (typeof av === "string" || typeof bv === "string") {
        return String(av).localeCompare(String(bv));
      }
      return Number(av) - Number(bv);
    });
    if (order === "desc") sorted.reverse();
    // Keep missing values last even when reversing.
    return sorted.sort((a, b) => {
      const av = accessor(a), bv = accessor(b);
      const aMissing = av === null || av === undefined || av === "";
      const bMissing = bv === null || bv === undefined || bv === "";
      if (aMissing && bMissing) return 0;
      if (aMissing) return 1;
      if (bMissing) return -1;
      return 0;
    });
  }

  function clientTable(rows, columns, sortState, options = {}) {
    if (!rows.length) {
      return `<div class="empty-state"><strong>No rows</strong><span>${esc(options.emptyText || "Try changing the filters.")}</span></div>`;
    }
    const activeCol = columns.find((c) => c.key === sortState.key) || columns[0];
    const sorted = sortRows(rows, activeCol, sortState.order, columns);
    const header = columns.map((col) => {
      const align = col.align ? ` class="${col.align} sortable"` : " class=\"sortable\"";
      const ind = sortState.key === col.key ? `<span class="sort-ind">${sortState.order === "asc" ? "▲" : "▼"}</span>` : "";
      return `<th${align} data-csort="${esc(col.key)}">${esc(col.label)}${ind}</th>`;
    }).join("");
    const body = sorted.map((row, idx) => {
      const attrs = options.rowAttrs ? options.rowAttrs(row) : "";
      const cls = options.rowClass ? ` class="${options.rowClass(row)}"` : "";
      return `<tr${cls} ${attrs}>${columns.map((col) => {
        const content = col.render ? col.render(row, idx) : esc(row[col.key] ?? "—");
        return `<td${col.align ? ` class="${col.align}"` : ""}>${content}</td>`;
      }).join("")}</tr>`;
    }).join("");
    return `
      <div class="table-wrap">
        <table class="data compact">
          <thead><tr>${header}</tr></thead>
          <tbody>${body}</tbody>
        </table>
      </div>`;
  }

  // ---------- Breakouts & rookies ----------
  function initBreakoutsShell() {
    const tab = state.breakouts.tab || "overview";
    $("#breakouts-root").innerHTML = `
      <div class="toolbar">
        <div class="field">
          <label for="bo-season">Season</label>
          <select id="bo-season"></select>
        </div>
        <div class="context-note" style="flex:1;padding:7px 10px;border:0;background:transparent" id="bo-method"></div>
      </div>
      <div class="view-tabs" id="breakouts-tabs">
        <button type="button" data-tab="overview" class="${tab === "overview" ? "active" : ""}">Overview</button>
        <button type="button" data-tab="breakouts" class="${tab === "breakouts" ? "active" : ""}">Breakout seasons</button>
        <button type="button" data-tab="rookies" class="${tab === "rookies" ? "active" : ""}">Rookie seasons</button>
      </div>
      <div class="tab-panel" id="breakouts-panel-overview" ${tab === "overview" ? "" : "hidden"}>
        <div id="breakouts-summary">${loadingHtml("Loading breakouts…")}</div>
      </div>
      <div class="tab-panel" id="breakouts-panel-breakouts" ${tab === "breakouts" ? "" : "hidden"}>
        <div class="card">
          <div class="card-head bordered">
            <div>
              <div class="card-title">Breakout seasons</div>
              <div class="card-sub" id="breakouts-count"></div>
            </div>
            <div class="field" style="min-width:220px">
              <label for="bo-search">Filter players</label>
              <input id="bo-search" type="search" placeholder="Name or team…" autocomplete="off">
            </div>
          </div>
          <div id="breakout-table"></div>
          <div class="table-footer" id="breakout-footer"></div>
        </div>
      </div>
      <div class="tab-panel" id="breakouts-panel-rookies" ${tab === "rookies" ? "" : "hidden"}>
        <div class="card">
          <div class="card-head bordered">
            <div>
              <div class="card-title">Rookie seasons</div>
              <div class="card-sub" id="rookies-count"></div>
            </div>
            <div class="field" style="min-width:220px">
              <label for="ro-search">Filter players</label>
              <input id="ro-search" type="search" placeholder="Name or team…" autocomplete="off">
            </div>
          </div>
          <div id="rookie-table"></div>
          <div class="table-footer" id="rookie-footer"></div>
        </div>
      </div>
    `;

    const select = $("#bo-season");
    const seasons = state.meta.seasons.slice().reverse();
    select.innerHTML = seasons.map((s) => `<option value="${s.season}">${esc(s.season_label)}${s.is_complete ? "" : " (in progress)"}</option>`).join("");
    const stateBO = state.breakouts;
    select.value = stateBO.season ? String(stateBO.season) : String(state.meta.latest_complete.season);
    select.addEventListener("change", () => {
      stateBO.season = parseInt(select.value, 10);
      stateBO.searchBreakouts = "";
      stateBO.searchRookies = "";
      stateBO.pageBreakouts = 1;
      stateBO.pageRookies = 1;
      $("#bo-search").value = "";
      $("#ro-search").value = "";
      fetchBreakouts();
    });
    $("#bo-search").addEventListener("input", debounce((e) => {
      stateBO.searchBreakouts = e.target.value.trim().toLowerCase();
      stateBO.pageBreakouts = 1;
      renderBreakoutsTables();
    }, 180));
    $("#ro-search").addEventListener("input", debounce((e) => {
      stateBO.searchRookies = e.target.value.trim().toLowerCase();
      stateBO.pageRookies = 1;
      renderBreakoutsTables();
    }, 180));
    $$("#breakouts-tabs button").forEach((btn) => {
      btn.addEventListener("click", () => setBreakoutsTab(btn.dataset.tab));
    });
  }

  function setBreakoutsTab(tab) {
    state.breakouts.tab = tab;
    $$("#breakouts-tabs button").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === tab));
    $("#breakouts-panel-overview").hidden = tab !== "overview";
    $("#breakouts-panel-breakouts").hidden = tab !== "breakouts";
    $("#breakouts-panel-rookies").hidden = tab !== "rookies";
  }

  async function fetchBreakouts() {
    const stateBO = state.breakouts;
    const summary = $("#breakouts-summary");
    const breakoutTable = $("#breakout-table");
    const rookieTable = $("#rookie-table");
    if (!summary) return;
    summary.innerHTML = loadingHtml("Loading breakouts…");
    breakoutTable.innerHTML = loadingHtml("Loading…");
    rookieTable.innerHTML = loadingHtml("Loading…");
    try {
      const data = await api("/api/breakouts", stateBO.season ? { season: stateBO.season } : null);
      stateBO.season = data.season;
      stateBO.data = data;
      $("#bo-season").value = String(data.season);
      renderBreakoutsSummary(data);
      renderBreakoutsTables();
    } catch (err) {
      summary.innerHTML = errorHtml(err.message);
      breakoutTable.innerHTML = "";
      rookieTable.innerHTML = "";
    }
  }

  function renderBreakoutsSummary(data) {
    const m = data.methodology || {};
    const method = $("#bo-method");
    if (method) {
      method.innerHTML = `
        <span class="note-icon">i</span>
        <span><strong>${esc(data.season_label)}</strong> · breakout qualifiers: ≥ ${m.breakout_min_gp} GP, ≥ ${m.breakout_min_prev_gp} prior GP, age ≤ ${m.breakout_max_age}. Rookie seasons: ≥ ${m.rookie_min_gp} GP.</span>`;
    }
    const container = $("#breakouts-summary");
    if (!container) return;

    const risers = [...(data.breakouts || [])].sort((a, b) => Number(b.delta_ppg || 0) - Number(a.delta_ppg || 0)).slice(0, 6);
    const rookies = (data.rookies || []).slice(0, 6);
    const riserRows = risers.map((r, i) => `
      <div class="mini-row">
        <span class="rank-num">${i + 1}</span>
        <div class="mini-main">
          <button class="mini-name" data-player-id="${r.player_id}">${esc(r.player_name)}</button>
          <div class="mini-sub">${esc(r.team)} · ${esc(r.position)} · ${fmtInt(r.points)} pts</div>
        </div>
        <div class="mini-stat"><strong class="${signClass(r.delta_ppg)}">${fmtSigned(r.delta_ppg, 2)}</strong><span>Δ PPG</span></div>
      </div>`).join("");
    const rookieRows = rookies.map((r, i) => `
      <div class="mini-row">
        <span class="rank-num">${i + 1}</span>
        <div class="mini-main">
          <button class="mini-name" data-player-id="${r.player_id}">${esc(r.player_name)}</button>
          <div class="mini-sub">${esc(r.season_label)} · ${esc(r.team)} · ${fmtInt(r.gp)} GP</div>
        </div>
        <div class="mini-stat"><strong>${fmt(r.ppg, 3)}</strong><span>${fmtInt(r.points)} pts</span></div>
      </div>`).join("");

    const drivers = data.drivers || [];
    const driverHtml = drivers.map((d) => {
      const corr = isNum(d.correlation) ? Number(d.correlation) : 0;
      const width = Math.min(100, (Math.abs(corr) / 0.65) * 100);
      return `
        <div class="driver-row">
          <span>${esc(d.label)}</span>
          <span class="driver-track"><span class="driver-fill" style="width:${width.toFixed(1)}%${corr < 0 ? ";background:#64748b" : ""}"></span></span>
          <span class="driver-val">${isNum(d.correlation) ? corr.toFixed(2) : "—"}</span>
        </div>`;
    }).join("");

    const tierBreakouts = (data.tier_breakouts || []).map((t) => `
      <tr>
        <td>${badge(t.draft_tier, t.draft_tier === "Top 3" ? "violet" : t.draft_tier === "Top 10" ? "blue" : "")}</td>
        <td class="right">${fmtInt(t.count)}</td>
        <td class="right strong ${signClass(t.avg_delta_ppg)}">${fmtSigned(t.avg_delta_ppg, 3)}</td>
        <td class="right">${fmtSigned(t.median_delta_ppg, 3)}</td>
        <td class="right">${fmtSigned(t.avg_delta_pp_toi_pg, 2)}</td>
        <td class="right">${fmtSigned(t.avg_delta_teammate_ppg, 3)}</td>
      </tr>`).join("");
    const rookieTiers = (data.rookie_tiers || []).map((t) => `
      <tr>
        <td>${badge(t.draft_tier, t.draft_tier === "Top 3" ? "violet" : t.draft_tier === "Top 10" ? "blue" : "")}</td>
        <td class="right">${fmtInt(t.rookies)}</td>
        <td class="right">${fmt(t.avg_gp, 1)}</td>
        <td class="right">${fmt(t.avg_age, 1)}</td>
        <td class="right strong">${fmt(t.avg_ppg, 3)}</td>
        <td class="right">${fmt(t.avg_pp_toi_pg, 2)}</td>
        <td>${esc(t.best_player)} <span class="muted small">(${esc(t.best_season)}, ${fmt(t.best_ppg, 2)})</span></td>
      </tr>`).join("");

    container.innerHTML = `
      <div class="overview-grid">
        <div class="card">
          <div class="card-head bordered">
            <div><div class="card-title">Top risers</div><div class="card-sub">Biggest year-over-year PPG gains</div></div>
            <button class="btn btn-sm" type="button" data-breakouts-open="breakouts">Full list</button>
          </div>
          <div class="mini-list">${riserRows || `<div class="empty-state">No breakout qualifiers.</div>`}</div>
        </div>
        <div class="card">
          <div class="card-head bordered">
            <div><div class="card-title">Top rookie seasons</div><div class="card-sub">Highest scoring rookie seasons</div></div>
            <button class="btn btn-sm" type="button" data-breakouts-open="rookies">Full list</button>
          </div>
          <div class="mini-list">${rookieRows || `<div class="empty-state">No rookie seasons.</div>`}</div>
        </div>
      </div>
      <div class="card" style="margin-top:16px">
        <div class="card-head bordered">
          <div><div class="card-title">What moved with Δ PPG</div><div class="card-sub">Correlation with year-over-year points-per-game change across ${fmtInt(drivers[0] ? drivers[0].n : 0)} qualifiers</div></div>
        </div>
        <div class="driver-list">${driverHtml || `<div class="empty-state">No driver data.</div>`}</div>
      </div>
      <details class="card acc" style="margin-top:16px">
        <summary>By draft tier</summary>
        <div class="card-pad" style="padding-top:0">
          <div class="grid-2">
            <div class="table-wrap">
              <table class="data compact">
                <thead><tr><th>Tier</th><th class="right">N</th><th class="right">Avg Δ PPG</th><th class="right">Median</th><th class="right">Δ PP TOI/GP</th><th class="right">Δ Tm PPG</th></tr></thead>
                <tbody>${tierBreakouts || `<tr><td colspan="6"><div class="empty-state">No qualifiers.</div></td></tr>`}</tbody>
              </table>
            </div>
            <div class="table-wrap">
              <table class="data compact">
                <thead><tr><th>Tier</th><th class="right">Rookies</th><th class="right">Avg GP</th><th class="right">Avg age</th><th class="right">Avg PPG</th><th class="right">PP TOI/GP</th><th>Best PPG season</th></tr></thead>
                <tbody>${rookieTiers || `<tr><td colspan="7"><div class="empty-state">No rookie seasons.</div></td></tr>`}</tbody>
              </table>
            </div>
          </div>
        </div>
      </details>`;

    $$("#breakouts-summary [data-breakouts-open]").forEach((btn) => {
      btn.addEventListener("click", () => setBreakoutsTab(btn.dataset.breakoutsOpen));
    });
  }

  function renderBreakoutsTables() {
    const stateBO = state.breakouts;
    const data = stateBO.data;
    if (!data) return;

    const breakoutCols = [
      { key: "player_name", label: "Player", render: (r) => `<button class="player-link" data-player-id="${r.player_id}">${esc(r.player_name)}</button>` },
      { key: "team", label: "Team", render: (r) => teamChip(r.team, true) },
      { key: "position", label: "Pos" },
      { key: "age", label: "Age", align: "right", render: (r) => fmtInt(r.age) },
      { key: "gp", label: "GP", align: "right", render: (r) => fmtInt(r.gp) },
      { key: "points", label: "Pts", align: "right", render: (r) => fmtInt(r.points) },
      { key: "ppg", label: "PPG", align: "right", render: (r) => fmt(r.ppg, 3) },
      { key: "delta_ppg", label: "Δ PPG", align: "right", render: (r) => `<span class="${signClass(r.delta_ppg)}">${fmtSigned(r.delta_ppg, 3)}</span>` },
      { key: "delta_pp_toi_pg", label: "Δ PP TOI/GP", align: "right", render: (r) => fmtSigned(r.delta_pp_toi_pg, 2) },
      { key: "delta_teammate_ppg", label: "Δ Tm PPG", align: "right", render: (r) => fmtSigned(r.delta_teammate_ppg, 3) },
      { key: "delta_shooting_pct", label: "Δ Sh%", align: "right", render: (r) => fmtDeltaPp(r.delta_shooting_pct, 1) },
      { key: "delta_on_ice_xg_pct", label: "Δ xG%", align: "right", render: (r) => fmtDeltaPp(r.delta_on_ice_xg_pct, 1) },
      { key: "delta_ice_time_pg", label: "Δ TOI/GP", align: "right", render: (r) => fmtSigned(r.delta_ice_time_pg, 2) },
      { key: "draft_tier", label: "Draft tier", render: (r) => esc(r.draft_tier || "—") },
    ];

    const rookieCols = [
      { key: "player_name", label: "Player", render: (r) => `<button class="player-link" data-player-id="${r.player_id}">${esc(r.player_name)}</button>` },
      { key: "season_label", label: "Season", render: (r) => `<span class="nowrap">${esc(r.season_label)}</span>` },
      { key: "team", label: "Team", render: (r) => teamChip(r.team, true) },
      { key: "position", label: "Pos" },
      { key: "age", label: "Age", align: "right", render: (r) => fmtInt(r.age) },
      { key: "gp", label: "GP", align: "right", render: (r) => fmtInt(r.gp) },
      { key: "goals", label: "G", align: "right", render: (r) => fmtInt(r.goals) },
      { key: "assists", label: "A", align: "right", render: (r) => fmtInt(r.assists) },
      { key: "points", label: "Pts", align: "right", render: (r) => fmtInt(r.points) },
      { key: "ppg", label: "PPG", align: "right", render: (r) => fmt(r.ppg, 3) },
      { key: "pp_points", label: "PP pts", align: "right", render: (r) => fmtInt(r.pp_points) },
      { key: "pp_toi_pg", label: "PP TOI/GP", align: "right", render: (r) => fmt(r.pp_toi_pg, 2) },
      { key: "draft_tier", label: "Draft tier", render: (r) => esc(r.draft_tier || "—") },
    ];

    const filterFn = (rows, needle) => {
      if (!needle) return rows;
      return rows.filter((r) => `${r.player_name || ""} ${r.team || ""}`.toLowerCase().includes(needle));
    };

    const breakoutFiltered = filterFn(data.breakouts || [], stateBO.searchBreakouts || "");
    const rookieFiltered = filterFn(data.rookies || [], stateBO.searchRookies || "");
    const pageSize = stateBO.pageSize || 25;

    const pageSlice = (rows, requestedPage) => {
      const pages = Math.max(1, Math.ceil(rows.length / pageSize));
      const page = Math.max(1, Math.min(pages, requestedPage || 1));
      const start = (page - 1) * pageSize;
      return { page, pages, rows: rows.slice(start, start + pageSize), start, end: Math.min(rows.length, start + pageSize), total: rows.length };
    };
    const breakoutSlice = pageSlice(breakoutFiltered, stateBO.pageBreakouts);
    const rookieSlice = pageSlice(rookieFiltered, stateBO.pageRookies);
    stateBO.pageBreakouts = breakoutSlice.page;
    stateBO.pageRookies = rookieSlice.page;
    stateBO.breakoutsFiltered = breakoutFiltered;
    stateBO.rookiesFiltered = rookieFiltered;

    $("#breakouts-count").textContent = `${fmtInt(breakoutSlice.total)} of ${fmtInt((data.breakouts || []).length)} qualifiers · ${esc(data.season_label)}`;
    $("#rookies-count").textContent = `${fmtInt((data.rookies || []).length)} top rookie seasons shown · ${fmtInt(data.rookie_qualifier_count)} qualifying all-time`;

    $("#breakout-table").innerHTML = clientTable(
      breakoutSlice.rows, breakoutCols, stateBO.sortBreakouts,
      { rowClass: () => "clickable", rowAttrs: (r) => `data-player-id="${r.player_id}"`, emptyText: "No breakout qualifiers match this filter." }
    );
    $("#rookie-table").innerHTML = clientTable(
      rookieSlice.rows, rookieCols, stateBO.sortRookies,
      { rowClass: () => "clickable", rowAttrs: (r) => `data-player-id="${r.player_id}"`, emptyText: "No rookie seasons match this filter." }
    );

    const setPager = (footerSel, slice, attr) => {
      const footer = $(footerSel);
      if (!footer) return;
      footer.innerHTML = slice.total ? `
        <span>Showing ${fmtInt(slice.start + 1)}–${fmtInt(slice.end)} of ${fmtInt(slice.total)}</span>
        <div class="pagination">
          <button class="btn btn-sm" data-${attr}-page="${slice.page - 1}" ${slice.page <= 1 ? "disabled" : ""}>Previous</button>
          <span>Page ${slice.page} of ${slice.pages}</span>
          <button class="btn btn-sm" data-${attr}-page="${slice.page + 1}" ${slice.page >= slice.pages ? "disabled" : ""}>Next</button>
        </div>` : "";
    };
    setPager("#breakout-footer", breakoutSlice, "bo");
    setPager("#rookie-footer", rookieSlice, "ro");
    $$("#breakout-footer [data-bo-page]").forEach((btn) => {
      btn.addEventListener("click", () => {
        stateBO.pageBreakouts = parseInt(btn.dataset.boPage, 10) || 1;
        renderBreakoutsTables();
      });
    });
    $$("#rookie-footer [data-ro-page]").forEach((btn) => {
      btn.addEventListener("click", () => {
        stateBO.pageRookies = parseInt(btn.dataset.roPage, 10) || 1;
        renderBreakoutsTables();
      });
    });

    $$("#breakout-table th[data-csort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.csort;
        if (stateBO.sortBreakouts.key === key) stateBO.sortBreakouts.order = stateBO.sortBreakouts.order === "asc" ? "desc" : "asc";
        else { stateBO.sortBreakouts.key = key; stateBO.sortBreakouts.order = defaultOrderFor(key); }
        stateBO.pageBreakouts = 1;
        renderBreakoutsTables();
      });
    });
    $$("#rookie-table th[data-csort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.csort;
        if (stateBO.sortRookies.key === key) stateBO.sortRookies.order = stateBO.sortRookies.order === "asc" ? "desc" : "asc";
        else { stateBO.sortRookies.key = key; stateBO.sortRookies.order = defaultOrderFor(key); }
        stateBO.pageRookies = 1;
        renderBreakoutsTables();
      });
    });
  }

  // ---------- Teams ----------
  function initTeamsShell() {
    const tab = state.teams.tab || "overview";
    $("#teams-root").innerHTML = `
      <div class="toolbar">
        <div class="field">
          <label for="team-season">Season</label>
          <select id="team-season"></select>
        </div>
        <div class="context-note" style="flex:1;padding:7px 10px;border:0;background:transparent" id="team-note"></div>
      </div>
      <div class="view-tabs" id="teams-tabs">
        <button type="button" data-tab="overview" class="${tab === "overview" ? "active" : ""}">Overview</button>
        <button type="button" data-tab="table" class="${tab === "table" ? "active" : ""}">Team table</button>
      </div>
      <div class="tab-panel" id="teams-panel-overview" ${tab === "overview" ? "" : "hidden"}>
        <div id="teams-summary">${loadingHtml("Loading team snapshot…")}</div>
      </div>
      <div class="tab-panel" id="teams-panel-table" ${tab === "table" ? "" : "hidden"}>
        <div class="card">
          <div class="card-head bordered">
            <div>
              <div class="card-title">Team table</div>
              <div class="card-sub">Click any row for the team profile, underlying trend, and top players/goalies</div>
            </div>
            <div class="field" style="min-width:220px">
              <label for="team-search">Filter teams</label>
              <input id="team-search" type="search" placeholder="Team code…" autocomplete="off">
            </div>
          </div>
          <div id="teams-table">${loadingHtml("Loading teams…")}</div>
        </div>
      </div>
    `;
    const select = $("#team-season");
    const seasons = state.meta.seasons.slice().reverse();
    select.innerHTML = seasons.map((s) => `<option value="${s.season}">${esc(s.season_label)}${s.is_complete ? "" : " (in progress)"}</option>`).join("");
    select.value = String(state.teams.season || state.meta.latest_complete.season);
    select.addEventListener("change", () => {
      state.teams.season = parseInt(select.value, 10);
      fetchTeams();
    });
    $("#team-search").addEventListener("input", debounce((e) => {
      state.teams.search = e.target.value.trim().toLowerCase();
      renderTeamsTable();
    }, 180));
    $$("#teams-tabs button").forEach((btn) => {
      btn.addEventListener("click", () => setTeamsTab(btn.dataset.tab));
    });
  }

  function setTeamsTab(tab) {
    state.teams.tab = tab;
    $$("#teams-tabs button").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === tab));
    $("#teams-panel-overview").hidden = tab !== "overview";
    $("#teams-panel-table").hidden = tab !== "table";
  }

  async function fetchTeams() {
    const stateTeam = state.teams;
    const summary = $("#teams-summary");
    const table = $("#teams-table");
    if (!summary) return;
    summary.innerHTML = loadingHtml("Loading team snapshot…");
    table.innerHTML = loadingHtml("Loading teams…");
    try {
      const data = await api("/api/teams", stateTeam.season ? { season: stateTeam.season } : null);
      stateTeam.season = data.season;
      stateTeam.data = data;
      $("#team-season").value = String(data.season);
      renderTeamsSummary(data);
      renderTeamsTable();
    } catch (err) {
      summary.innerHTML = errorHtml(err.message);
      table.innerHTML = "";
    }
  }

  function renderTeamsSummary(data) {
    const row = data.season_row || {};
    const note = $("#team-note");
    if (note) {
      note.innerHTML = row.is_complete
        ? `<span class="note-icon">i</span><span><strong>${esc(row.season_label)}</strong> · complete season · ${data.rows.length} teams</span>`
        : `<span class="note-icon">i</span><span><strong>${esc(row.season_label)}</strong> · in progress · per-game rates are partial-season samples</span>`;
    }
    const leaders = data.leaders || {};
    const cards = [
      ["Best xG%", leaders.x_goals_pct, (r) => fmtPct(r.x_goals_pct), (r) => `Corsi ${fmtPct(r.corsi_pct, 0)} · Fenwick ${fmtPct(r.fenwick_pct, 0)}`],
      ["Most goals for", leaders.goals_for, (r) => fmtInt(r.goals_for), (r) => `${fmt(r.goals_for_per_game, 2)} GF/GP · ${fmtInt(r.power_play_goals_for)} PP GF`],
      ["Fewest goals against", leaders.goals_against, (r) => fmtInt(r.goals_against), (r) => `${fmt(r.goals_against_per_game, 2)} GA/GP · ${fmtInt(r.penalty_kill_goals_against)} PK GA`],
    ];
    const topTeams = (data.rows || []).slice(0, 6);
    const topRows = topTeams.map((r, i) => `
      <div class="mini-row clickable" data-team-code="${esc(r.team)}" data-team-season="${data.season}">
        <span class="rank-num">${i + 1}</span>
        <div class="mini-main" style="display:flex;align-items:center;gap:9px">
          ${teamChip(r.team, true)}
          <div>
            <span class="strong">${esc(r.team)}</span>
            <div class="mini-sub">${fmtInt(r.goals_for)} GF · ${fmtInt(r.goals_against)} GA${isNum(r.goal_diff) ? ` · ${fmtSigned(r.goal_diff, 0)} GD` : ""}</div>
          </div>
        </div>
        <div class="mini-stat"><strong>${fmtPct(r.x_goals_pct)}</strong><span>Corsi ${fmtPct(r.corsi_pct, 0)}</span></div>
      </div>`).join("");
    $("#teams-summary").innerHTML = `
      <div class="grid-3">
        ${cards.map(([label, r, valueFn, subFn]) => `
          <div class="kpi">
            <div class="kpi-label">${esc(label)}</div>
            ${r ? `
              <div class="kpi-value" style="display:flex;align-items:center;gap:9px">${teamChip(r.team, true)} ${esc(valueFn(r))}</div>
              <div class="kpi-note">${esc(subFn(r))}</div>` : `<div class="kpi-value">—</div>`}
          </div>`).join("")}
      </div>
      <div class="card" style="margin-top:16px">
        <div class="card-head bordered">
          <div><div class="card-title">Top teams by xG%</div><div class="card-sub">${esc(row.season_label || "")} · click a team for the full profile</div></div>
          <button class="btn btn-sm" type="button" data-teams-open-table>Team table</button>
        </div>
        <div class="mini-list">${topRows || `<div class="empty-state">No team data.</div>`}</div>
      </div>`;
    const openTable = $("#teams-summary [data-teams-open-table]");
    if (openTable) openTable.addEventListener("click", () => setTeamsTab("table"));
  }

  function renderTeamsTable() {
    const stateTeam = state.teams;
    const data = stateTeam.data;
    if (!data) return;
    const rows = (data.rows || []).filter((r) => !stateTeam.search || String(r.team).toLowerCase().includes(stateTeam.search));
    const columns = [
      { key: "team", label: "Team", render: (r) => teamChip(r.team) },
      { key: "games_played", label: "GP", align: "right", render: (r) => fmtInt(r.games_played) },
      { key: "goals_for", label: "GF", align: "right", render: (r) => fmtInt(r.goals_for) },
      { key: "goals_against", label: "GA", align: "right", render: (r) => fmtInt(r.goals_against) },
      { key: "goal_diff", label: "GD", align: "right", render: (r) => `<span class="${signClass(r.goal_diff)}">${fmtSigned(r.goal_diff, 0)}</span>` },
      { key: "goals_for_per_game", label: "GF/GP", align: "right", render: (r) => fmt(r.goals_for_per_game, 2) },
      { key: "goals_against_per_game", label: "GA/GP", align: "right", render: (r) => fmt(r.goals_against_per_game, 2) },
      { key: "x_goals_for", label: "xGF", align: "right", render: (r) => fmt(r.x_goals_for, 1) },
      { key: "x_goals_against", label: "xGA", align: "right", render: (r) => fmt(r.x_goals_against, 1) },
      { key: "x_goals_pct", label: "xG%", align: "right", render: (r) => `<span class="strong">${fmtPct(r.x_goals_pct)}</span>` },
      { key: "corsi_pct", label: "Corsi%", align: "right", render: (r) => fmtPct(r.corsi_pct) },
      { key: "fenwick_pct", label: "Fenwick%", align: "right", render: (r) => fmtPct(r.fenwick_pct) },
      { key: "power_play_goals_for", label: "PP GF", align: "right", render: (r) => fmtInt(r.power_play_goals_for) },
      { key: "penalty_kill_goals_against", label: "PK GA", align: "right", render: (r) => fmtInt(r.penalty_kill_goals_against) },
      { key: "shooting_pct", label: "Sh%", align: "right", render: (r) => fmtPct(r.shooting_pct) },
      { key: "faceoff_win_pct", label: "FO%", align: "right", render: (r) => fmtPct(r.faceoff_win_pct) },
    ];
    $("#teams-table").innerHTML = clientTable(rows, columns, stateTeam.sort, {
      rowClass: () => "clickable",
      rowAttrs: (r) => `data-team-code="${esc(r.team)}" data-team-season="${data.season}"`,
      emptyText: "No teams match this filter.",
    });
    $$("#teams-table th[data-csort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.csort;
        if (stateTeam.sort.key === key) stateTeam.sort.order = stateTeam.sort.order === "asc" ? "desc" : "asc";
        else { stateTeam.sort.key = key; stateTeam.sort.order = defaultOrderFor(key); }
        renderTeamsTable();
      });
    });
  }

  // ---------- Goalies ----------
  function initGoaliesShell() {
    const tab = state.goalies.tab || "overview";
    $("#goalies-root").innerHTML = `
      <div class="toolbar">
        <div class="field">
          <label for="goalie-season">Season</label>
          <select id="goalie-season"></select>
        </div>
        <div class="context-note" style="flex:1;padding:7px 10px;border:0;background:transparent" id="goalie-note"></div>
      </div>
      <div class="view-tabs" id="goalies-tabs">
        <button type="button" data-tab="overview" class="${tab === "overview" ? "active" : ""}">Overview</button>
        <button type="button" data-tab="table" class="${tab === "table" ? "active" : ""}">All goalies</button>
      </div>
      <div class="tab-panel" id="goalies-panel-overview" ${tab === "overview" ? "" : "hidden"}>
        <div id="goalies-summary">${loadingHtml("Loading goalies…")}</div>
      </div>
      <div class="tab-panel" id="goalies-panel-table" ${tab === "table" ? "" : "hidden"}>
        <div class="card">
          <div class="card-head bordered">
            <div>
              <div class="card-title">Goalies</div>
              <div class="card-sub">Sorted by goals saved above expected</div>
            </div>
            <div style="display:flex;gap:10px;align-items:flex-end;flex-wrap:wrap">
              <div class="field" style="min-width:180px">
                <label for="goalie-search">Search goalie</label>
                <input id="goalie-search" type="search" placeholder="Name or team…" autocomplete="off">
              </div>
              <div class="field" style="min-width:85px">
                <label for="goalie-min-gp">Min GP</label>
                <input id="goalie-min-gp" type="number" min="0" max="82" step="1" value="1">
              </div>
            </div>
          </div>
          <div id="goalies-table">${loadingHtml("Loading goalies…")}</div>
          <div class="table-footer" id="goalies-footer"></div>
        </div>
      </div>
    `;
    const select = $("#goalie-season");
    const seasons = state.meta.seasons.slice().reverse();
    select.innerHTML = seasons.map((s) => `<option value="${s.season}">${esc(s.season_label)}${s.is_complete ? "" : " (in progress)"}</option>`).join("");
    select.value = String(state.goalies.season || state.meta.latest_complete.season);
    select.addEventListener("change", () => {
      state.goalies.season = parseInt(select.value, 10);
      state.goalies.page = 1;
      fetchGoalies();
    });
    $("#goalie-search").addEventListener("input", debounce((e) => {
      state.goalies.search = e.target.value.trim().toLowerCase();
      state.goalies.page = 1;
      renderGoaliesTable();
    }, 180));
    $("#goalie-min-gp").addEventListener("change", (e) => {
      const v = parseInt(e.target.value, 10);
      state.goalies.minGp = Number.isFinite(v) && v > 0 ? v : 0;
      state.goalies.page = 1;
      renderGoaliesTable();
    });
    $$("#goalies-tabs button").forEach((btn) => {
      btn.addEventListener("click", () => setGoaliesTab(btn.dataset.tab));
    });
  }

  function setGoaliesTab(tab) {
    state.goalies.tab = tab;
    $$("#goalies-tabs button").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === tab));
    $("#goalies-panel-overview").hidden = tab !== "overview";
    $("#goalies-panel-table").hidden = tab !== "table";
  }

  async function fetchGoalies() {
    const stateG = state.goalies;
    const summary = $("#goalies-summary");
    const table = $("#goalies-table");
    if (!table) return;
    if (summary) summary.innerHTML = loadingHtml("Loading goalies…");
    table.innerHTML = loadingHtml("Loading goalies…");
    try {
      const data = await api("/api/goalies", stateG.season ? { season: stateG.season } : null);
      stateG.season = data.season;
      stateG.data = data;
      $("#goalie-season").value = String(data.season);
      const row = data.season_row || {};
      const note = $("#goalie-note");
      if (note) {
        note.innerHTML = row.is_complete
          ? `<span class="note-icon">i</span><span><strong>${esc(row.season_label)}</strong> · complete season · GSAx = goals saved above expected</span>`
          : `<span class="note-icon">i</span><span><strong>${esc(row.season_label)}</strong> · in progress · partial-season sample</span>`;
      }
      renderGoaliesSummary(data);
      renderGoaliesTable();
    } catch (err) {
      if (summary) summary.innerHTML = errorHtml(err.message);
      table.innerHTML = "";
    }
  }

  function renderGoaliesSummary(data) {
    const container = $("#goalies-summary");
    if (!container) return;
    const rows = data.rows || [];
    const qualified = rows.filter((r) => Number(r.games_played || 0) >= 10);
    const maxBy = (list, key) => list.reduce((best, r) => (!best || Number(r[key]) > Number(best[key]) ? r : best), null);
    const minBy = (list, key) => list.reduce((best, r) => (!best || Number(r[key]) < Number(best[key]) ? r : best), null);
    const topGsax = maxBy(rows, "goals_saved_above_expected");
    const topSv = maxBy(qualified, "save_pct");
    const topGaa = minBy(qualified, "goals_against_avg");
    const cards = [
      ["Best GSAx", topGsax, (r) => fmtSigned(r.goals_saved_above_expected, 1), (r) => `${r.player_name} · ${r.team} · ${fmtInt(r.games_played)} GP`],
      ["Best save %", topSv, (r) => fmt(r.save_pct, 3), (r) => `${r.player_name} · ${r.team} · ${fmtInt(r.games_played)} GP`],
      ["Lowest GAA", topGaa, (r) => fmt(r.goals_against_avg, 2), (r) => `${r.player_name} · ${r.team} · ${fmtInt(r.games_played)} GP`],
    ];
    const topRows = rows.slice(0, 6).map((g, i) => `
      <div class="mini-row">
        <span class="rank-num">${i + 1}</span>
        <div class="mini-main">
          <div class="strong">${esc(g.player_name)}</div>
          <div class="mini-sub">${esc(g.team)} · ${fmtInt(g.games_played)} GP · ${fmt(g.save_pct, 3)} SV%</div>
        </div>
        <div class="mini-stat"><strong class="${signClass(g.goals_saved_above_expected)}">${fmtSigned(g.goals_saved_above_expected, 1)}</strong><span>GSAx</span></div>
      </div>`).join("");
    container.innerHTML = `
      <div class="grid-3">
        ${cards.map(([label, r, valueFn, subFn]) => `
          <div class="kpi">
            <div class="kpi-label">${esc(label)}</div>
            ${r ? `<div class="kpi-value">${esc(valueFn(r))}</div><div class="kpi-note">${esc(subFn(r))}</div>` : `<div class="kpi-value">—</div>`}
          </div>`).join("")}
      </div>
      <div class="card" style="margin-top:16px">
        <div class="card-head bordered">
          <div><div class="card-title">Top goalies by GSAx</div><div class="card-sub">${esc((data.season_row || {}).season_label || "")} · goals saved above expected</div></div>
          <button class="btn btn-sm" type="button" data-goalies-open-table>All goalies</button>
        </div>
        <div class="mini-list">${topRows || `<div class="empty-state">No goalie data.</div>`}</div>
      </div>`;
    const openTable = container.querySelector("[data-goalies-open-table]");
    if (openTable) openTable.addEventListener("click", () => setGoaliesTab("table"));
  }

  function renderGoaliesTable() {
    const stateG = state.goalies;
    const data = stateG.data;
    if (!data) return;
    const filtered = (data.rows || []).filter((r) => {
      if (Number(r.games_played || 0) < (stateG.minGp || 0)) return false;
      if (stateG.search) {
        return `${r.player_name || ""} ${r.team || ""}`.toLowerCase().includes(stateG.search);
      }
      return true;
    });
    const pageSize = stateG.pageSize || 25;
    const pages = Math.max(1, Math.ceil(filtered.length / pageSize));
    const page = Math.max(1, Math.min(pages, stateG.page || 1));
    stateG.page = page;
    const start = (page - 1) * pageSize;
    const rows = filtered.slice(start, start + pageSize);
    const columns = [
      { key: "player_name", label: "Goalie", render: (r) => `<span class="strong">${esc(r.player_name)}</span>` },
      { key: "team", label: "Team", render: (r) => teamChip(r.team, true) },
      { key: "age_at_season_start", label: "Age", align: "right", render: (r) => fmtInt(r.age_at_season_start) },
      { key: "games_played", label: "GP", align: "right", render: (r) => fmtInt(r.games_played) },
      { key: "save_pct", label: "SV%", align: "right", render: (r) => fmt(r.save_pct, 4) },
      { key: "goals_against_avg", label: "GAA", align: "right", render: (r) => fmt(r.goals_against_avg, 2) },
      { key: "goals_saved_above_expected", label: "GSAx", align: "right", render: (r) => `<span class="${signClass(r.goals_saved_above_expected)}">${fmtSigned(r.goals_saved_above_expected, 1)}</span>` },
      { key: "x_goals_against_per_60", label: "xGA/60", align: "right", render: (r) => fmt(r.x_goals_against_per_60, 2) },
      { key: "draft_label", label: "Draft", render: (r) => `<span class="small">${esc(r.draft_label || "Undrafted")}</span>` },
    ];
    $("#goalies-table").innerHTML = clientTable(rows, columns, stateG.sort, {
      emptyText: "No goalies match these filters.",
    });
    const footer = $("#goalies-footer");
    if (footer) {
      footer.innerHTML = filtered.length ? `
        <span>Showing ${fmtInt(start + 1)}–${fmtInt(Math.min(filtered.length, start + pageSize))} of ${fmtInt(filtered.length)} goalies · ${esc((data.season_row || {}).season_label || "")}</span>
        <div class="pagination">
          <button class="btn btn-sm" data-goalie-page="${page - 1}" ${page <= 1 ? "disabled" : ""}>Previous</button>
          <span>Page ${page} of ${pages}</span>
          <button class="btn btn-sm" data-goalie-page="${page + 1}" ${page >= pages ? "disabled" : ""}>Next</button>
        </div>` : `<span>No goalies match these filters.</span>`;
      $$("#goalies-footer [data-goalie-page]").forEach((btn) => {
        btn.addEventListener("click", () => {
          stateG.page = parseInt(btn.dataset.goaliePage, 10) || 1;
          renderGoaliesTable();
        });
      });
    }
    $$("#goalies-table th[data-csort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.csort;
        if (stateG.sort.key === key) stateG.sort.order = stateG.sort.order === "asc" ? "desc" : "asc";
        else { stateG.sort.key = key; stateG.sort.order = defaultOrderFor(key); }
        stateG.page = 1;
        renderGoaliesTable();
      });
    });
  }

  // ---------- Team analysis / playoff race ----------
  function initTeamAnalysisShell() {
    const tab = state.teamAnalysis.tab || "overview";
    const validation = (state.meta.team_analysis && state.meta.team_analysis.load_bearing_validation) || {};
    const oot = validation.out_of_time_corr || {};
    const splitCorr = isNum(validation.split_half_win_swing_corr) ? Number(validation.split_half_win_swing_corr).toFixed(3) : "—";
    const xgCorr = isNum(oot.xg_swing) ? Number(oot.xg_swing).toFixed(3) : "—";
    const winCorr = isNum(oot.win_swing) ? Number(oot.win_swing).toFixed(3) : "—";
    $("#teamanalysis-root").innerHTML = `
      <div class="view-tabs" id="teamanalysis-tabs">
        <button type="button" data-ta-tab="overview" class="${tab === "overview" ? "active" : ""}">Overview</button>
        <button type="button" data-ta-tab="playoffs" class="${tab === "playoffs" ? "active" : ""}">Playoff odds</button>
        <button type="button" data-ta-tab="load" class="${tab === "load" ? "active" : ""}">Load-bearing players</button>
      </div>

      <div class="tab-panel" id="ta-panel-overview" ${tab === "overview" ? "" : "hidden"}>
        <div id="ta-overview-content">${loadingHtml("Loading team analysis…")}</div>
      </div>

      <div class="tab-panel" id="ta-panel-playoffs" ${tab === "playoffs" ? "" : "hidden"}>
        <div class="toolbar">
          <div class="field">
            <label for="ta-conf">Conference</label>
            <select id="ta-conf"><option value="">All conferences</option><option value="E">Eastern</option><option value="W">Western</option></select>
          </div>
          <div class="field grow">
            <label for="ta-q">Search team</label>
            <input id="ta-q" type="search" placeholder="Team or city…" autocomplete="off">
          </div>
        </div>
        <div class="card">
          <div class="card-head bordered">
            <div>
              <div class="card-title">Playoff odds</div>
              <div class="card-sub" id="ta-playoff-sub"></div>
            </div>
            <button class="btn btn-sm" type="button" id="ta-playoff-refresh">Refresh</button>
          </div>
          <div id="ta-playoff-table">${loadingHtml("Loading playoff odds…")}</div>
        </div>
      </div>

      <div class="tab-panel" id="ta-panel-load" ${tab === "load" ? "" : "hidden"}>
        <div class="context-note" style="margin-bottom:14px">
          <span class="note-icon">i</span>
          <span><strong>Load-bearing</strong> blends on-ice vs. off-ice 5-on-5 xG, actual 5-on-5 goal differential, and the team's win% with vs. without the player, then simulates playoff odds with and without them. <strong>Historical check (2021–2025):</strong> split-half win-swing reliability was ${splitCorr}; out-of-time correlation with next-season team underperformance when out was ${xgCorr} for xG swing vs ${winCorr} for win swing. Win/loss impact is therefore included at reduced weight with heavy shrinkage — it can lift subtle role players, but xG remains the primary signal. Hits/blocks/penalties are tracked as physical context, not scored.</span>
        </div>
        <div class="toolbar">
          <div class="field">
            <label for="ta-team">Team</label>
            <select id="ta-team" data-placeholder="All teams"><option value="">All teams</option></select>
          </div>
          <div class="field grow">
            <label for="ta-player-q">Search player</label>
            <input id="ta-player-q" type="search" placeholder="Name…" autocomplete="off">
          </div>
          <div class="field">
            <label for="ta-label">Impact label</label>
            <select id="ta-label" data-placeholder="All labels"><option value="">All labels</option></select>
          </div>
          <label class="check-field"><input id="ta-injured" type="checkbox"> Injury/IR only</label>
          <div class="field" style="min-width:90px">
            <label for="ta-size">Rows</label>
            <select id="ta-size"><option value="25">25</option><option value="50">50</option><option value="100">100</option></select>
          </div>
          <button class="btn btn-ghost" type="button" id="ta-reset">Reset</button>
        </div>
        <div class="card">
          <div id="ta-load-table">${loadingHtml("Loading player impact…")}</div>
          <div class="table-footer" id="ta-load-footer"></div>
        </div>
      </div>
    `;

    $$("#teamanalysis-tabs button").forEach((btn) => {
      btn.addEventListener("click", () => setTeamAnalysisTab(btn.dataset.taTab));
    });
    const conf = $("#ta-conf");
    const q = $("#ta-q");
    const pstate = state.teamAnalysis.playoffQuery;
    conf.value = pstate.conference || "";
    q.value = pstate.q || "";
    conf.addEventListener("change", () => { pstate.conference = conf.value; pstate.page = 1; renderPlayoffTable(state.teamAnalysis.playoffData); });
    q.addEventListener("input", debounce(() => { pstate.q = q.value.trim(); renderPlayoffTable(state.teamAnalysis.playoffData); }, 180));
    $("#ta-playoff-refresh").addEventListener("click", () => { state.teamAnalysis.playoffData = null; setTeamAnalysisTab("playoffs"); });

    const iq = state.teamAnalysis.impactQuery;
    const playerQ = $("#ta-player-q");
    playerQ.value = iq.q || "";
    playerQ.addEventListener("input", debounce(() => { iq.q = playerQ.value.trim(); iq.page = 1; fetchTeamImpact(); }, 250));
    $("#ta-team").addEventListener("change", (e) => { iq.team = e.target.value; iq.page = 1; fetchTeamImpact(); });
    $("#ta-label").addEventListener("change", (e) => { iq.label = e.target.value; iq.page = 1; fetchTeamImpact(); });
    $("#ta-injured").checked = Boolean(iq.injured);
    $("#ta-injured").addEventListener("change", (e) => { iq.injured = e.target.checked ? "1" : ""; iq.page = 1; fetchTeamImpact(); });
    $("#ta-size").value = String(iq.page_size || 25);
    $("#ta-size").addEventListener("change", (e) => { iq.page_size = parseInt(e.target.value, 10) || 25; iq.page = 1; fetchTeamImpact(); });
    $("#ta-reset").addEventListener("click", () => {
      Object.assign(iq, { q: "", team: "", label: "", injured: "", page: 1, page_size: 25, sort: "est_points_swing", order: "desc" });
      playerQ.value = "";
      $("#ta-team").value = "";
      $("#ta-label").value = "";
      $("#ta-injured").checked = false;
      $("#ta-size").value = "25";
      fetchTeamImpact();
    });
  }

  function setTeamAnalysisTab(tab) {
    state.teamAnalysis.tab = tab;
    $$("#teamanalysis-tabs button").forEach((btn) => btn.classList.toggle("active", btn.dataset.taTab === tab));
    $("#ta-panel-overview").hidden = tab !== "overview";
    $("#ta-panel-playoffs").hidden = tab !== "playoffs";
    $("#ta-panel-load").hidden = tab !== "load";
    refreshTeamAnalysisTab();
  }

  async function refreshTeamAnalysisTab() {
    const tab = state.teamAnalysis.tab || "overview";
    if (tab === "overview") await fetchTeamOverview();
    else if (tab === "playoffs") await fetchPlayoffOdds();
    else await fetchTeamImpact();
  }

  async function fetchPlayoffData() {
    if (state.teamAnalysis.playoffData) return state.teamAnalysis.playoffData;
    const data = await api("/api/playoffs");
    state.teamAnalysis.playoffData = data;
    return data;
  }

  async function fetchTeamOverview() {
    const c = $("#ta-overview-content");
    if (!c) return;
    c.innerHTML = loadingHtml("Loading team analysis…");
    try {
      const data = await fetchPlayoffData();
      renderTeamOverview(c, data);
    } catch (err) {
      c.innerHTML = errorHtml(err.message);
    }
  }

  function renderTeamOverview(container, data) {
    const rows = data.rows || [];
    const summary = data.summary || {};
    const asOf = summary.as_of_date ? String(summary.as_of_date).replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3") : (state.meta.team_analysis && state.meta.team_analysis.as_of_date ? String(state.meta.team_analysis.as_of_date) : "latest");
    const favorites = rows.filter((r) => Number(r.playoff_odds) >= 0.5).length;
    const bubble = rows.filter((r) => Number(r.playoff_odds) > 0.1 && Number(r.playoff_odds) < 0.9).length;
    const irCount = summary.ir_count ?? 0;
    const injuryCount = summary.injuries ?? data.injury_count ?? 0;
    const topRows = rows.slice(0, 8).map((r, idx) => `
      <tr class="clickable" data-team-code="${esc(r.team)}">
        <td class="faint">${idx + 1}</td>
        <td><span class="strong">${esc(r.team)}</span> <span class="small muted">${esc(r.team_name || "")}</span></td>
        <td>${esc(r.conference || "")}</td>
        <td class="right">${fmtInt(r.points)}</td>
        <td class="right">${fmtInt(r.games_played)}</td>
        <td class="right">${fmtPct(r.team_xg_pct, 1)}</td>
        <td class="right strong">${fmtPct(r.playoff_odds, 1)}</td>
        <td class="right ${signClass(r.injury_odds_impact)}">${fmtDeltaPct(r.injury_odds_impact, 1)}</td>
      </tr>`).join("");
    const impact = data.top_impact || [];
    const impactRows = impact.slice(0, 8).map((pl, idx) => `
      <div class="mini-row">
        <span class="rank-num">${idx + 1}</span>
        <div class="mini-main">
          <button class="mini-name" data-player-id="${pl.player_id}">${esc(pl.player_name)}</button>${injuryBadge(pl.injury_group, pl.injury_status)}
          <div class="mini-sub">${esc(pl.team)} · ${esc(pl.position || "")} · ${esc(pl.load_bearing_label || "")} · ${esc(pl.impact_driver || "")}</div>
        </div>
        <div class="mini-stat"><strong class="${signClass(pl.est_points_swing)}">${fmtSigned(pl.est_points_swing, 1)} pts</strong><span>${isNum(pl.playoff_odds_delta) ? `${fmtDeltaPct(pl.playoff_odds_delta, 1)} odds` : "team swing"}</span></div>
      </div>`).join("");

    const biggestInjury = [...rows].sort((a, b) => Number(b.injury_odds_impact || 0) - Number(a.injury_odds_impact || 0))[0];
    container.innerHTML = `
      <div class="context-note" style="margin-bottom:14px">
        <span class="note-icon">i</span>
        <span><strong>Playoff projection through ${esc(asOf)}.</strong> Team strength blends standings points percentage with 5-on-5 xG share; remaining games are simulated 4,000 times. Current injuries and IR designations are included from ESPN.</span>
      </div>
      <div class="overview-stats four">
        <div class="overview-stat"><span>Teams</span><strong>${fmtInt(rows.length)}</strong><small>${fmtInt(favorites)} with 50%+ playoff odds</small></div>
        <div class="overview-stat"><span>Bubble teams</span><strong>${fmtInt(bubble)}</strong><small>between 10% and 90% odds</small></div>
        <div class="overview-stat"><span>Injuries listed</span><strong>${fmtInt(injuryCount)}</strong><small>${fmtInt(irCount)} on IR</small></div>
        <div class="overview-stat"><span>Biggest injury impact</span><strong>${biggestInjury ? esc(biggestInjury.team) : "—"}</strong><small>${biggestInjury ? fmtDeltaPct(biggestInjury.injury_odds_impact, 1) : ""} vs healthy</small></div>
      </div>

      <div class="overview-grid">
        <div class="card">
          <div class="card-head bordered">
            <div><div class="card-title">Playoff odds leaders</div><div class="card-sub">Top 8 teams by simulated playoff probability</div></div>
            <button class="btn btn-sm" type="button" data-ta-open="playoffs">Full table</button>
          </div>
          <div class="table-wrap">
            <table class="data compact">
              <thead><tr><th>#</th><th>Team</th><th>Conf</th><th class="right">Pts</th><th class="right">GP</th><th class="right">xG%</th><th class="right">Playoff odds</th><th class="right">Injury impact</th></tr></thead>
              <tbody>${topRows || `<tr><td colspan="8"><div class="empty-state">No team analysis yet.</div></td></tr>`}</tbody>
            </table>
          </div>
        </div>
        <div class="card">
          <div class="card-head bordered">
            <div><div class="card-title">Most load-bearing players</div><div class="card-sub">Biggest estimated team swing if removed</div></div>
            <button class="btn btn-sm" type="button" data-ta-open="load">All players</button>
          </div>
          <div class="mini-list">${impactRows || `<div class="empty-state">No player impact rows yet.</div>`}</div>
        </div>
      </div>

      <div class="overview-check">
        <div class="overview-check-copy">
          <div class="card-title">Injuries, IR, and availability</div>
          <p>Current odds already remove IR/Out players (Day-To-Day is 50% available). Adjusted player projections show current points plus available rest-of-season points; the healthy column shows how much is missing.</p>
        </div>
        <div class="check-metrics">
          <div><span>On IR</span><strong>${fmtInt(irCount)}</strong></div>
          <div><span>All injuries</span><strong>${fmtInt(injuryCount)}</strong></div>
          <div><span>As of</span><strong>${esc(asOf)}</strong></div>
        </div>
        <button class="btn btn-sm" type="button" data-ta-open="load">Load-bearing players</button>
      </div>`;
    $$("#ta-overview-content [data-ta-open]").forEach((btn) => {
      btn.addEventListener("click", () => setTeamAnalysisTab(btn.dataset.taOpen));
    });
  }

  async function fetchPlayoffOdds() {
    const container = $("#ta-playoff-table");
    if (!container) return;
    try {
      container.innerHTML = loadingHtml("Loading playoff odds…");
      const data = await fetchPlayoffData();
      renderPlayoffTable(data);
    } catch (err) {
      container.innerHTML = errorHtml(err.message);
    }
  }

  function renderPlayoffTable(data) {
    const container = $("#ta-playoff-table");
    if (!container || !data) return;
    const pstate = state.teamAnalysis.playoffQuery;
    const rows = (data.rows || []).filter((r) => {
      if (pstate.conference && r.conference !== pstate.conference) return false;
      if (pstate.q) {
        const needle = pstate.q.toLowerCase();
        return `${r.team || ""} ${r.team_name || ""}`.toLowerCase().includes(needle);
      }
      return true;
    });
    const sub = $("#ta-playoff-sub");
    if (sub) {
      const asOf = data.summary && data.summary.as_of_date ? String(data.summary.as_of_date).replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3") : "latest";
      sub.textContent = `${rows.length} teams · current injuries/IR included · as of ${asOf} · ${fmtInt(data.summary && data.summary.sims ? data.summary.sims : 0)} simulations`;
    }
    const columns = [
      { key: "team", label: "Team", render: (r) => `<span class="strong">${esc(r.team)}</span> <span class="small muted">${esc(r.team_name || "")}</span>` },
      { key: "conference", label: "Conf", render: (r) => esc(r.conference || "—") },
      { key: "division", label: "Div", render: (r) => esc(r.division || "—") },
      { key: "games_played", label: "GP", align: "right", render: (r) => fmtInt(r.games_played) },
      { key: "points", label: "Pts", align: "right", render: (r) => fmtInt(r.points) },
      { key: "point_pct", label: "Pts%", align: "right", render: (r) => fmtPct(r.point_pct, 3) },
      { key: "team_xg_pct", label: "xG%", align: "right", render: (r) => fmtPct(r.team_xg_pct, 1) },
      { key: "remaining_games", label: "Rem", align: "right", render: (r) => fmtInt(r.remaining_games) },
      { key: "playoff_odds", label: "Playoff odds", align: "right", render: (r) => probCell(r.playoff_odds) },
      { key: "playoff_odds_healthy", label: "If healthy", align: "right", render: (r) => fmtPct(r.playoff_odds_healthy, 1) },
      { key: "injury_odds_impact", label: "Injury impact", align: "right", render: (r) => `<span class="${signClass(r.injury_odds_impact)}">${fmtDeltaPct(r.injury_odds_impact, 1)}</span>` },
      { key: "top_scorer", label: "Top scorer", render: (r) => esc(r.top_scorer || "—") },
      { key: "load_bearing_player", label: "Load-bearing", render: (r) => esc(r.load_bearing_player || "—") },
    ];
    container.innerHTML = clientTable(rows, columns, pstate.sort, {
      rowClass: () => "clickable",
      rowAttrs: (r) => `data-team-code="${esc(r.team)}"`,
      emptyText: "No teams match these filters.",
    });
    $$("#ta-playoff-table th[data-csort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.csort;
        if (pstate.sort.key === key) pstate.sort.order = pstate.sort.order === "asc" ? "desc" : "asc";
        else { pstate.sort.key = key; pstate.sort.order = defaultOrderFor(key); }
        renderPlayoffTable(data);
      });
    });
  }

  async function fetchTeamImpact() {
    const container = $("#ta-load-table");
    if (!container) return;
    const q = state.teamAnalysis.impactQuery;
    container.innerHTML = loadingHtml("Loading player impact…");
    try {
      const data = await api("/api/team-analysis/players", q);
      state.teamAnalysis.impactData = data;
      setSelectOptions($("#ta-team"), data.filters.teams, q.team);
      setSelectOptions($("#ta-label"), data.filters.labels, q.label);
      renderTeamImpactTable(data);
    } catch (err) {
      container.innerHTML = errorHtml(err.message);
    }
  }

  function renderTeamImpactTable(data) {
    const q = state.teamAnalysis.impactQuery;
    const start = data.total ? (data.page - 1) * data.page_size + 1 : 0;
    const end = Math.min(data.total, data.page * data.page_size);
    const labelTone = (label) => (label === "Load-bearing" ? "red" : label === "Important" ? "amber" : label === "Depth" ? "blue" : "outline");
    const rows = data.rows.map((r, idx) => `
      <tr class="clickable" data-player-id="${r.player_id}">
        <td class="faint">${start + idx}</td>
        <td><button class="player-link" data-player-id="${r.player_id}">${esc(r.player_name)}</button></td>
        <td>${teamChip(r.team, true)}</td>
        <td>${esc(r.position || "—")}</td>
        <td class="right">${fmtInt(r.games_played)}</td>
        <td class="right">${fmt(r.toi5v5_per_game, 1)}</td>
        <td class="right">${fmtSigned(r.xg_swing_per_game, 2)}</td>
        <td class="right">${Number(r.missed_games) > 0 ? `${fmtSigned(r.win_swing, 3)}<div class="small muted">${fmtPct(r.win_with, 0)} vs ${fmtPct(r.win_without, 0)}</div>` : `<span class="faint">—</span>`}</td>
        <td class="right strong ${signClass(r.est_points_swing)}">${fmtSigned(r.est_points_swing, 1)}</td>
        <td class="right ${signClass(r.playoff_odds_delta)}">${fmtDeltaPct(r.playoff_odds_delta, 1)}</td>
        <td>${injuryBadge(r.injury_group, r.injury_status) || `<span class="faint">Healthy</span>`}</td>
        <td class="small muted">${esc(r.impact_driver || "—")}</td>
        <td>${badge(r.load_bearing_label || "—", labelTone(r.load_bearing_label))}</td>
      </tr>`).join("");
    const headers = `
      <th>#</th>
      ${sortableTh("Player", "player_name", q.sort, q.order)}
      ${sortableTh("Team", "team", q.sort, q.order)}
      <th>Pos</th>
      ${sortableTh("GP", "games_played", q.sort, q.order, "right")}
      ${sortableTh("TOI/GP", "toi5v5_per_game", q.sort, q.order, "right")}
      ${sortableTh("xG swing", "xg_swing_per_game", q.sort, q.order, "right")}
      ${sortableTh("Win swing", "win_swing", q.sort, q.order, "right")}
      ${sortableTh("Est. pts swing", "est_points_swing", q.sort, q.order, "right")}
      ${sortableTh("Odds delta", "playoff_odds_delta", q.sort, q.order, "right")}
      <th>Status</th><th>Driver</th><th>Label</th>`;
    const container = $("#ta-load-table");
    container.innerHTML = data.rows.length ? `
      <div class="table-wrap">
        <table class="data compact">
          <thead><tr>${headers}</tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>` : `<div class="empty-state"><strong>No players match these filters</strong><span>Try a different team, label, or search.</span></div>`;
    $$("#ta-load-table th[data-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.sort;
        if (q.sort === key) q.order = q.order === "asc" ? "desc" : "asc";
        else { q.sort = key; q.order = defaultOrderFor(key); }
        q.page = 1;
        fetchTeamImpact();
      });
    });
    const footer = $("#ta-load-footer");
    footer.innerHTML = `
      <span>Showing ${fmtInt(start)}–${fmtInt(end)} of ${fmtInt(data.total)} players</span>
      <div class="pagination">
        <button class="btn btn-sm" data-ta-page="${data.page - 2}" ${data.page <= 1 ? "disabled" : ""}>Previous</button>
        <span>Page ${data.page} of ${data.pages}</span>
        <button class="btn btn-sm" data-ta-page="${data.page}" ${data.page >= data.pages ? "disabled" : ""}>Next</button>
      </div>`;
    $$("#ta-load-footer [data-ta-page]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const page = parseInt(btn.dataset.taPage, 10) + 1;
        if (page >= 1 && page <= data.pages) {
          q.page = page;
          fetchTeamImpact();
        }
      });
    });
  }

  // ---------- Playoff predictor ----------
  function initPlayoffShell() {
    const tab = state.playoffAnalysis.tab || "overview";
    $("#playoffs-root").innerHTML = `
      <div class="view-tabs" id="playoff-tabs">
        <button type="button" data-pf-tab="overview" class="${tab === "overview" ? "active" : ""}">Overview</button>
        <button type="button" data-pf-tab="title" class="${tab === "title" ? "active" : ""}">Title odds</button>
        <button type="button" data-pf-tab="performers" class="${tab === "performers" ? "active" : ""}">Playoff performers</button>
      </div>
      <div class="tab-panel" id="pf-panel-overview" ${tab === "overview" ? "" : "hidden"}>
        <div id="pf-overview-content">${loadingHtml("Loading playoff predictor…")}</div>
      </div>
      <div class="tab-panel" id="pf-panel-title" ${tab === "title" ? "" : "hidden"}>
        <div class="toolbar">
          <div class="field">
            <label for="pf-conf">Conference</label>
            <select id="pf-conf"><option value="">All conferences</option><option value="E">Eastern</option><option value="W">Western</option></select>
          </div>
          <div class="field grow">
            <label for="pf-q">Search team</label>
            <input id="pf-q" type="search" placeholder="Team…" autocomplete="off">
          </div>
        </div>
        <div class="card">
          <div class="card-head bordered">
            <div><div class="card-title">Title odds</div><div class="card-sub" id="pf-title-sub"></div></div>
          </div>
          <div id="pf-title-table">${loadingHtml("Loading title odds…")}</div>
        </div>
      </div>
      <div class="tab-panel" id="pf-panel-performers" ${tab === "performers" ? "" : "hidden"}>
        <div class="context-note" style="margin-bottom:14px">
          <span class="note-icon">i</span>
          <span><strong>Historical playoff performers.</strong> Players compare playoff points/GP to regular-season points/GP in the same season; goalies compare playoff save% to regular-season save%. Clutch scores are shrunk for playoff games played. The series model uses the validated prior-playoff-experience signal; individual clutch deltas are shown for scouting context.</span>
        </div>
        <div class="toolbar">
          <div class="field" style="min-width:auto">
            <label>Group</label>
            <div class="segmented" id="pf-type">
              <button type="button" data-pf-type="skater" class="active">Players</button>
              <button type="button" data-pf-type="goalie">Goalies</button>
            </div>
          </div>
          <div class="field grow">
            <label for="pf-player-q">Search player</label>
            <input id="pf-player-q" type="search" placeholder="Name…" autocomplete="off">
          </div>
          <div class="field">
            <label for="pf-team">Last team</label>
            <select id="pf-team" data-placeholder="All teams"><option value="">All teams</option></select>
          </div>
          <div class="field" style="min-width:90px">
            <label for="pf-size">Rows</label>
            <select id="pf-size"><option value="25">25</option><option value="50">50</option><option value="100">100</option></select>
          </div>
          <button class="btn btn-ghost" type="button" id="pf-reset">Reset</button>
        </div>
        <div class="card">
          <div id="pf-performer-table">${loadingHtml("Loading playoff performers…")}</div>
          <div class="table-footer" id="pf-performer-footer"></div>
        </div>
      </div>
    `;
    $$("#playoff-tabs button").forEach((btn) => {
      btn.addEventListener("click", () => setPlayoffTab(btn.dataset.pfTab));
    });
    const pq = state.playoffAnalysis.titleQuery;
    const conf = $("#pf-conf");
    const search = $("#pf-q");
    conf.value = pq.conference || "";
    search.value = pq.q || "";
    conf.addEventListener("change", () => { pq.conference = conf.value; renderPlayoffTitleTable(state.playoffAnalysis.data); });
    search.addEventListener("input", debounce(() => { pq.q = search.value.trim(); renderPlayoffTitleTable(state.playoffAnalysis.data); }, 180));

    const iq = state.playoffAnalysis.performerQuery;
    const qInput = $("#pf-player-q");
    qInput.value = iq.q || "";
    qInput.addEventListener("input", debounce(() => { iq.q = qInput.value.trim(); iq.page = 1; fetchPlayoffPerformers(); }, 250));
    $$("#pf-type button").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (iq.type === btn.dataset.pfType) return;
        iq.type = btn.dataset.pfType;
        iq.q = "";
        iq.team = "";
        iq.page = 1;
        iq.sort = "clutch_score";
        iq.order = "desc";
        qInput.value = "";
        $$("#pf-type button").forEach((b) => b.classList.toggle("active", b.dataset.pfType === iq.type));
        fetchPlayoffPerformers();
      });
    });
    $("#pf-team").addEventListener("change", (e) => { iq.team = e.target.value; iq.page = 1; fetchPlayoffPerformers(); });
    $("#pf-size").value = String(iq.page_size || 25);
    $("#pf-size").addEventListener("change", (e) => { iq.page_size = parseInt(e.target.value, 10) || 25; iq.page = 1; fetchPlayoffPerformers(); });
    $("#pf-reset").addEventListener("click", () => {
      Object.assign(iq, { q: "", team: "", page: 1, page_size: 25, sort: "clutch_score", order: "desc" });
      qInput.value = "";
      $("#pf-team").value = "";
      $("#pf-size").value = "25";
      fetchPlayoffPerformers();
    });
  }

  function setPlayoffTab(tab) {
    state.playoffAnalysis.tab = tab;
    $$("#playoff-tabs button").forEach((btn) => btn.classList.toggle("active", btn.dataset.pfTab === tab));
    $("#pf-panel-overview").hidden = tab !== "overview";
    $("#pf-panel-title").hidden = tab !== "title";
    $("#pf-panel-performers").hidden = tab !== "performers";
    refreshPlayoffTab();
  }

  async function refreshPlayoffTab() {
    const tab = state.playoffAnalysis.tab || "overview";
    if (tab === "overview") await fetchPlayoffOverview();
    else if (tab === "title") await fetchPlayoffTitleData();
    else await fetchPlayoffPerformers();
  }

  async function fetchPlayoffPredictorData() {
    if (state.playoffAnalysis.data) return state.playoffAnalysis.data;
    const data = await api("/api/playoff-predictor");
    state.playoffAnalysis.data = data;
    return data;
  }

  async function fetchPlayoffOverview() {
    const container = $("#pf-overview-content");
    if (!container) return;
    container.innerHTML = loadingHtml("Loading playoff predictor…");
    try {
      const data = await fetchPlayoffPredictorData();
      renderPlayoffOverview(container, data);
    } catch (err) {
      container.innerHTML = errorHtml(err.message);
    }
  }

  function renderPlayoffBracketHtml(bracketRows) {
    if (!bracketRows.length) return `<div class="empty-state">No projected bracket yet.</div>`;
    const confLabels = { E: "Eastern Conference", W: "Western Conference" };
    const shortName = (name) => {
      const text = String(name || "").trim();
      const idx = text.lastIndexOf(" ");
      return idx >= 0 ? text.slice(idx + 1) : text;
    };
    const teamRow = (s, side) => {
      const team = s[`team_${side}`];
      const seed = s[`team_${side}_seed`];
      const prob = s[`team_${side}_prob`];
      const winner = s.winner === team;
      const titleOdds = s[`team_${side}_title_odds`];
      const titleAttr = isNum(titleOdds) ? ` title="Title odds: ${fmtPct(titleOdds, 1)}"` : "";
      return `<div class="matchup-team ${winner ? "winner" : "loser"} clickable" data-team-code="${esc(team)}"${titleAttr}>
        <span class="matchup-seed">${esc(seed || "")}</span>
        <span class="matchup-team-name">${esc(team)} <span class="small muted">${esc(shortName(s[`team_${side}_name`]))}</span></span>
        <span class="matchup-prob">${fmtPct(prob, 0)}</span>
      </div>`;
    };
    const conferenceHtml = (conf) => {
      const confRows = bracketRows.filter((r) => r.conference === conf);
      if (!confRows.length) return "";
      const roundHtml = [1, 2, 3].map((round) => {
        const rr = confRows.filter((r) => Number(r.round) === round).sort((a, b) => Number(a.slot) - Number(b.slot));
        const label = rr[0] ? rr[0].round_label : round === 3 ? "Conference Final" : `Round ${round}`;
        return `<div class="bracket-round">
          <div class="bracket-round-title">${esc(label)}</div>
          <div class="bracket-matchups">${rr.map((s) => `<div class="matchup">${teamRow(s, "a")}${teamRow(s, "b")}</div>`).join("")}</div>
        </div>`;
      }).join("");
      return `<div class="bracket-conference">
        <div class="bracket-conf-title">${esc(confLabels[conf] || conf)}</div>
        <div class="bracket-rounds">${roundHtml}</div>
      </div>`;
    };
    const finalRow = bracketRows.find((r) => Number(r.round) === 4) || bracketRows.find((r) => r.conference === "Final");
    let finalHtml = "";
    if (finalRow) {
      const winnerSide = finalRow.winner === finalRow.team_a ? "a" : "b";
      const winnerTitle = finalRow[`team_${winnerSide}_title_odds`];
      finalHtml = `<div class="bracket-final">
        <div class="bracket-final-title">Stanley Cup Final</div>
        <div class="matchup bracket-final-matchup">${teamRow(finalRow, "a")}${teamRow(finalRow, "b")}</div>
        <div class="bracket-champion">Projected champion: <strong>${esc(finalRow.winner)}</strong>${isNum(winnerTitle) ? ` · ${fmtPct(winnerTitle, 1)} title odds` : ""}</div>
      </div>`;
    }
    return `<div class="bracket">${conferenceHtml("E")}${conferenceHtml("W")}${finalHtml}</div>`;
  }

  function renderPlayoffMovementCard(movement) {
    if (!movement || typeof movement !== "object" || Object.keys(movement).length === 0) return "";
    const hasPrev = Boolean(movement.has_previous);
    const notable = Boolean(movement.notable);
    const previousUtc = movement.previous_snapshot_utc;
    const currentUtc = movement.current_snapshot_utc;
    const windowDays = isNum(movement.window_days) ? Number(movement.window_days) : 7;
    const windowComplete = Boolean(movement.window_complete);
    const ageDays = isNum(movement.baseline_age_days) ? Number(movement.baseline_age_days) : null;
    let windowLabel;
    if (windowComplete) windowLabel = `Last ${windowDays} days`;
    else if (ageDays !== null && ageDays >= 1) windowLabel = `Past ${Math.round(ageDays)} day${Math.round(ageDays) === 1 ? "" : "s"}`;
    else windowLabel = "Available history";
    const prettyAsOf = (value) => String(value || "").replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3");
    const asOfNote = hasPrev && movement.previous_as_of_date && movement.current_as_of_date && movement.previous_as_of_date !== movement.current_as_of_date
      ? ` · games through ${esc(prettyAsOf(movement.previous_as_of_date))} → ${esc(prettyAsOf(movement.current_as_of_date))}`
      : "";
    const sub = hasPrev
      ? `${windowLabel} · compared with ${esc(fmtLocalDateTime(previousUtc))}${asOfNote}`
      : `Baseline captured ${esc(fmtLocalDateTime(currentUtc))}`;
    let body = "";
    if (!hasPrev) {
      body = `<div class="playoff-movement-empty"><span class="badge outline">Baseline saved</span><span>Bracket and odds changes will appear here after the next update.</span></div>`;
    } else if (!notable) {
      let rangeLabel = `since ${esc(fmtLocalDateTime(previousUtc))}`;
      if (windowComplete) rangeLabel = `in the last ${windowDays} days`;
      else if (ageDays !== null && ageDays >= 1) rangeLabel = `over the past ${Math.round(ageDays)} days`;
      body = `<div class="playoff-movement-empty"><span class="badge outline">No notable changes</span><span>No projected bracket or significant odds shifts ${rangeLabel}.</span></div>`;
    } else {
      const blocks = [];
      const fieldIn = movement.field_in || [];
      const fieldOut = movement.field_out || [];
      if (fieldIn.length || fieldOut.length) {
        const chips = [
          ...fieldIn.map((item) => `<span class="move-chip up clickable" data-team-code="${esc(item.team)}">IN ${esc(item.team)}${isNum(item.current_playoff_odds) ? ` <small>${fmtPct(item.current_playoff_odds, 0)}</small>` : ""}</span>`),
          ...fieldOut.map((item) => `<span class="move-chip down clickable" data-team-code="${esc(item.team)}">OUT ${esc(item.team)}${isNum(item.current_playoff_odds) ? ` <small>${fmtPct(item.current_playoff_odds, 0)}</small>` : ""}</span>`),
        ].join("");
        blocks.push(`<div class="pm-block"><div class="pm-label">Projected field</div><div class="pm-chips">${chips}</div></div>`);
      }
      const playoffMovers = movement.playoff_movers || [];
      if (playoffMovers.length) {
        const chips = playoffMovers.map((item) => `
          <span class="move-chip ${item.delta >= 0 ? "up" : "down"} clickable" data-team-code="${esc(item.team)}" title="${esc(item.team_name || item.team)}: ${fmtPct(item.previous, 1)} → ${fmtPct(item.current, 1)}">
            ${esc(item.team)} <strong>${fmtDeltaPct(item.delta, 1)}</strong>
          </span>`).join("");
        blocks.push(`<div class="pm-block"><div class="pm-label">Playoff odds</div><div class="pm-chips">${chips}</div></div>`);
      }
      const advancementMovers = movement.advancement_movers || [];
      if (advancementMovers.length) {
        const fieldLabel = { finals_odds: "finals", title_odds: "title" };
        const chips = advancementMovers.map((item) => `
          <span class="move-chip ${item.delta >= 0 ? "up" : "down"} clickable" data-team-code="${esc(item.team)}" title="${esc(item.team_name || item.team)} ${esc(fieldLabel[item.field] || item.field)}: ${fmtPct(item.previous, 1)} → ${fmtPct(item.current, 1)}">
            ${esc(item.team)} <span class="pm-metric">${esc(fieldLabel[item.field] || item.field)}</span> <strong>${fmtDeltaPct(item.delta, 1)}</strong>
          </span>`).join("");
        blocks.push(`<div class="pm-block"><div class="pm-label">Finals / title odds</div><div class="pm-chips">${chips}</div></div>`);
      }
      const seriesChanges = movement.series_changes || [];
      if (seriesChanges.length) {
        const rows = seriesChanges.slice(0, 5).map((change) => {
          const round = `${change.round_label || `Round ${change.round}`}${change.conference && change.conference !== "Final" ? ` · ${change.conference}` : ""}`;
          if (change.type === "matchup") {
            const prevMatch = (change.previous_matchup || []).join(" vs ");
            const curMatch = (change.current_matchup || []).join(" vs ");
            return `<div class="pm-series"><span class="pm-series-meta">${esc(round)}</span><span><s>${esc(prevMatch)}</s> → <strong>${esc(curMatch)}</strong></span></div>`;
          }
          const matchup = (change.current_matchup || []).join(" vs ");
          const probability = isNum(change.winner_prob) ? ` <small>${fmtPct(change.winner_prob, 0)}</small>` : "";
          return `<div class="pm-series"><span class="pm-series-meta">${esc(round)}</span><span>${esc(matchup)} pick: ${esc(change.previous_winner || "—")} → <strong>${esc(change.current_winner || "—")}</strong>${probability}</span></div>`;
        }).join("");
        const more = seriesChanges.length > 5 ? `<div class="pm-more">+${seriesChanges.length - 5} more bracket changes</div>` : "";
        blocks.push(`<div class="pm-block pm-block-wide"><div class="pm-label">Bracket series</div><div class="pm-series-list">${rows}${more}</div></div>`);
      }
      body = `<div class="pm-body"><div class="pm-grid">${blocks.join("")}</div></div>`;
    }
    return `
      <div class="card playoff-movement-card">
        <div class="card-head bordered">
          <div>
            <div class="card-title">Playoff picture changes</div>
            <div class="card-sub">${sub}</div>
          </div>
          <span class="pm-stamp">${hasPrev && notable ? `<span class="badge green">Changed</span>` : ""} Updated ${esc(fmtLocalDateTime(currentUtc))}</span>
        </div>
        ${body}
      </div>`;
  }

  function renderPlayoffOverview(container, data) {
    const rows = data.title_odds || [];
    const bracketRows = data.bracket || [];
    const summary = data.summary || {};
    const model = data.model || {};
    const validation = model.validation || {};
    const selected = validation[model.selected_model] || {};
    const favorite = rows[0];
    const recent = data.recent_champions || [];
    const topSkaters = data.top_skaters || [];
    const seasons = summary.historical_seasons || [];
    const seasonRange = seasons.length ? `${seasons[0]}–${seasons[seasons.length - 1]}` : "—";
    const performerRows = topSkaters.slice(0, 8).map((pl, idx) => `
      <div class="mini-row">
        <span class="rank-num">${idx + 1}</span>
        <div class="mini-main">
          ${Number(pl.has_profile) === 1 ? `<button class="mini-name" data-player-id="${pl.player_id}">${esc(pl.player_name)}</button>` : `<span class="strong">${esc(pl.player_name)}</span>`}
          <div class="mini-sub">${esc(pl.last_team || "—")} · ${esc(pl.position || "")} · ${fmtInt(pl.playoff_gp)} playoff GP · ${fmt(pl.playoff_ppg, 3)} PPG</div>
        </div>
        <div class="mini-stat"><strong class="${signClass(pl.ppg_delta)}">${fmtSigned(pl.ppg_delta, 3)}</strong><span>PPG vs reg.</span></div>
      </div>`).join("");
    container.innerHTML = `
      <div class="context-note" style="margin-bottom:14px">
        <span class="note-icon">i</span>
        <span><strong>Continuously updated title odds.</strong> Remaining games use the Team-analysis simulation with current injuries; the seeded best-of-7 bracket uses the historical series model (${esc(model.selected_model || "—")}): regular-season 5v5 xG plus prior playoff experience. Historical windows: ${esc(seasonRange)} · ${fmtInt(summary.historical_series)} series.</span>
      </div>
      <div class="overview-stats four">
        <div class="overview-stat"><span>Title favorite</span><strong>${favorite ? esc(favorite.team) : "—"}</strong><small>${favorite ? `${fmtPct(favorite.title_odds, 1)} title · ${fmtPct(favorite.finals_odds, 1)} finals` : ""}</small></div>
        <div class="overview-stat"><span>Series model holdout</span><strong>${selected.holdout_brier != null ? fmt(selected.holdout_brier, 3) : "—"}</strong><small>Brier · AUC ${selected.holdout_auc != null ? fmt(selected.holdout_auc, 3) : "—"} · n=${fmtInt(selected.holdout_n)}</small></div>
        <div class="overview-stat"><span>Historical series</span><strong>${fmtInt(summary.historical_series)}</strong><small>${esc(seasonRange)} playoffs</small></div>
        <div class="overview-stat"><span>Historical performers</span><strong>${fmtInt(summary.historical_player_career_rows)}</strong><small>career playoff profiles</small></div>
      </div>
      ${renderPlayoffMovementCard(data.movement || summary.movement || {})}
      <div class="card" style="margin-top:16px">
        <div class="card-head bordered">
          <div>
            <div class="card-title">Projected playoff bracket</div>
            <div class="card-sub">Current standings field · higher simulated series win probability advances · click a team for its profile</div>
          </div>
          <button class="btn btn-sm" type="button" data-pf-open="title">Full title odds</button>
        </div>
        <div class="card-pad bracket-pad">${renderPlayoffBracketHtml(bracketRows)}</div>
      </div>
      <div class="overview-grid">
        <div class="card">
          <div class="card-head bordered">
            <div><div class="card-title">Top playoff performers</div><div class="card-sub">Player playoff PPG vs regular-season PPG</div></div>
            <button class="btn btn-sm" type="button" data-pf-open="performers">All performers</button>
          </div>
          <div class="mini-list">${performerRows || `<div class="empty-state">No historical playoff performers yet.</div>`}</div>
        </div>
        <div class="card card-pad">
          <div class="card-title">Recent champions &amp; model check</div>
          <p class="small muted" style="margin:5px 0 0">${recent.length ? recent.slice(0, 6).map((c) => `${esc(c.season_label)} ${esc(c.team)}`).join(" · ") : "No champions cached."}</p>
          <p class="small muted" style="margin:7px 0 0">The series model selected <strong>${esc(model.selected_model || "—")}</strong> (${(model.features || []).map(esc).join(", ")}) on a time-holdout validation. Title odds recompute whenever games, standings, or injuries update.</p>
          <div class="check-metrics" style="margin-top:12px">
            <div><span>50%+ playoff odds</span><strong>${fmtInt(rows.filter((r) => Number(r.playoff_odds) >= 0.5).length)}</strong></div>
            <div><span>Series model holdout</span><strong>${selected.holdout_brier != null ? `Brier ${fmt(selected.holdout_brier, 3)}` : "—"}</strong></div>
          </div>
          <button class="btn btn-sm" type="button" data-pf-open="performers" style="margin-top:14px">Playoff performers</button>
        </div>
      </div>`;
    $$("#pf-overview-content [data-pf-open]").forEach((btn) => {
      btn.addEventListener("click", () => setPlayoffTab(btn.dataset.pfOpen));
    });
  }

  async function fetchPlayoffTitleData() {
    const container = $("#pf-title-table");
    if (!container) return;
    container.innerHTML = loadingHtml("Loading title odds…");
    try {
      const data = await fetchPlayoffPredictorData();
      renderPlayoffTitleTable(data);
    } catch (err) {
      container.innerHTML = errorHtml(err.message);
    }
  }

  function renderPlayoffTitleTable(data) {
    const container = $("#pf-title-table");
    if (!container || !data) return;
    const q = state.playoffAnalysis.titleQuery;
    const rows = (data.title_odds || []).filter((r) => {
      if (q.conference && r.conference !== q.conference) return false;
      if (q.q) {
        const needle = q.q.toLowerCase();
        return `${r.team || ""} ${r.team_name || ""}`.toLowerCase().includes(needle);
      }
      return true;
    });
    const sub = $("#pf-title-sub");
    if (sub) {
      const summary = data.summary || {};
      sub.textContent = `${rows.length} teams · refreshed ${summary.built_at_utc ? fmtUtc(summary.built_at_utc) : "latest"} · current injuries included`;
    }
    const columns = [
      { key: "power_rank", label: "#", align: "right", render: (r) => fmtInt(r.power_rank) },
      { key: "team", label: "Team", render: (r) => `<span class="strong">${esc(r.team)}</span> <span class="small muted">${esc(r.team_name || "")}</span>` },
      { key: "conference", label: "Conf" },
      { key: "playoff_odds", label: "Playoff odds", align: "right", render: (r) => `<span class="strong">${fmtRatioOdds(r.playoff_odds)}</span>` },
      { key: "conference_odds", label: "Conference title", align: "right", render: (r) => fmtRatioOdds(r.conference_odds) },
      { key: "finals_odds", label: "Finals", align: "right", render: (r) => fmtRatioOdds(r.finals_odds) },
      { key: "title_odds", label: "Title", align: "right", render: (r) => `<span class="strong">${fmtRatioOdds(r.title_odds)}</span>` },
      { key: "prior_playoff_gp", label: "Prior playoff GP", align: "right", render: (r) => fmt(r.prior_playoff_gp, 1) },
      { key: "prior_playoff_clutch", label: "Playoff clutch", align: "right", render: (r) => fmtSigned(r.prior_playoff_clutch, 3) },
      { key: "goalie_prior_delta", label: "Goalie delta", align: "right", render: (r) => fmtSigned(r.goalie_prior_delta, 4) },
      { key: "points", label: "Points", align: "right", render: (r) => fmtInt(r.points) },
    ];
    container.innerHTML = clientTable(rows, columns, q.sort, {
      rowClass: () => "clickable",
      rowAttrs: (r) => `data-team-code="${esc(r.team)}"`,
      emptyText: "No teams match these filters.",
    });
    $$("#pf-title-table th[data-csort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.csort;
        if (q.sort.key === key) q.sort.order = q.sort.order === "asc" ? "desc" : "asc";
        else { q.sort.key = key; q.sort.order = defaultOrderFor(key); }
        renderPlayoffTitleTable(data);
      });
    });
  }

  async function fetchPlayoffPerformers() {
    const container = $("#pf-performer-table");
    if (!container) return;
    const q = state.playoffAnalysis.performerQuery;
    container.innerHTML = loadingHtml("Loading playoff performers…");
    try {
      const data = await api("/api/playoff-performers", q);
      state.playoffAnalysis.performerData = data;
      setSelectOptions($("#pf-team"), data.filters.teams, q.team);
      renderPlayoffPerformers(data);
    } catch (err) {
      container.innerHTML = errorHtml(err.message);
    }
  }

  function renderPlayoffPerformers(data) {
    const q = state.playoffAnalysis.performerQuery;
    const isGoalie = data.type === "goalie";
    const start = data.total ? (data.page - 1) * data.page_size + 1 : 0;
    const end = Math.min(data.total, data.page * data.page_size);
    const nameCell = (r) => Number(r.has_profile) === 1
      ? `<button class="player-link" data-player-id="${r.player_id}">${esc(r.player_name)}</button>`
      : `<span class="strong">${esc(r.player_name)}</span>`;
    const rows = data.rows.map((r, idx) => isGoalie ? `
      <tr${Number(r.has_profile) === 1 ? ` data-player-id="${r.player_id}" class="clickable"` : ""}>
        <td class="faint">${start + idx}</td>
        <td>${nameCell(r)}</td>
        <td>${teamChip(r.last_team || "—", true)}</td>
        <td class="right">${fmtInt(r.playoff_gp)}</td>
        <td class="right">${fmtInt(r.playoff_seasons)}</td>
        <td class="right">${fmt(r.playoff_sv_pct, 4)}</td>
        <td class="right">${fmt(r.regular_save_pct, 4)}</td>
        <td class="right ${signClass(r.sv_pct_delta)}">${fmtSigned(r.sv_pct_delta, 4)}</td>
        <td class="right">${fmtSigned(r.clutch_score, 4)}</td>
        <td class="right">${fmtInt(r.championships)}</td>
      </tr>` : `
      <tr${Number(r.has_profile) === 1 ? ` data-player-id="${r.player_id}" class="clickable"` : ""}>
        <td class="faint">${start + idx}</td>
        <td>${nameCell(r)}</td>
        <td>${teamChip(r.last_team || "—", true)}</td>
        <td>${esc(r.position || "—")}</td>
        <td class="right">${fmtInt(r.playoff_gp)}</td>
        <td class="right">${fmtInt(r.playoff_seasons)}</td>
        <td class="right">${fmtInt(r.goals)}</td>
        <td class="right">${fmtInt(r.assists)}</td>
        <td class="right strong">${fmtInt(r.points)}</td>
        <td class="right">${fmt(r.playoff_ppg, 3)}</td>
        <td class="right">${fmt(r.regular_ppg, 3)}</td>
        <td class="right ${signClass(r.ppg_delta)}">${fmtSigned(r.ppg_delta, 3)}</td>
        <td class="right">${fmtSigned(r.clutch_score, 3)}</td>
        <td class="right">${fmtInt(r.championships)}</td>
      </tr>`).join("");
    const headers = isGoalie ? `
      <th>#</th>${sortableTh("Player", "player_name", q.sort, q.order)}${sortableTh("Last team", "last_team", q.sort, q.order)}
      ${sortableTh("GP", "playoff_gp", q.sort, q.order, "right")}<th class="right">Seasons</th>
      ${sortableTh("Playoff SV%", "playoff_sv_pct", q.sort, q.order, "right")}<th class="right">Reg SV%</th>
      ${sortableTh("SV% delta", "sv_pct_delta", q.sort, q.order, "right")}${sortableTh("Clutch", "clutch_score", q.sort, q.order, "right")}
      ${sortableTh("Cups", "championships", q.sort, q.order, "right")}` : `
      <th>#</th>${sortableTh("Player", "player_name", q.sort, q.order)}${sortableTh("Last team", "last_team", q.sort, q.order)}<th>Pos</th>
      ${sortableTh("GP", "playoff_gp", q.sort, q.order, "right")}<th class="right">Seasons</th>
      ${sortableTh("G", "goals", q.sort, q.order, "right")}<th class="right">A</th>${sortableTh("Pts", "points", q.sort, q.order, "right")}
      ${sortableTh("PPG", "playoff_ppg", q.sort, q.order, "right")}<th class="right">Reg PPG</th>
      ${sortableTh("Delta", "ppg_delta", q.sort, q.order, "right")}${sortableTh("Clutch", "clutch_score", q.sort, q.order, "right")}
      ${sortableTh("Cups", "championships", q.sort, q.order, "right")}`;
    const container = $("#pf-performer-table");
    container.innerHTML = data.rows.length ? `
      <div class="table-wrap">
        <table class="data compact">
          <thead><tr>${headers}</tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>` : `<div class="empty-state"><strong>No performers match these filters</strong><span>Try a different search or team.</span></div>`;
    $$("#pf-performer-table th[data-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.sort;
        if (q.sort === key) q.order = q.order === "asc" ? "desc" : "asc";
        else { q.sort = key; q.order = defaultOrderFor(key); }
        q.page = 1;
        fetchPlayoffPerformers();
      });
    });
    const footer = $("#pf-performer-footer");
    footer.innerHTML = `
      <span>Showing ${fmtInt(start)}–${fmtInt(end)} of ${fmtInt(data.total)} ${isGoalie ? "goalies" : "players"}</span>
      <div class="pagination">
        <button class="btn btn-sm" data-pf-page="${data.page - 2}" ${data.page <= 1 ? "disabled" : ""}>Previous</button>
        <span>Page ${data.page} of ${data.pages}</span>
        <button class="btn btn-sm" data-pf-page="${data.page}" ${data.page >= data.pages ? "disabled" : ""}>Next</button>
      </div>`;
    $$("#pf-performer-footer [data-pf-page]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const page = parseInt(btn.dataset.pfPage, 10) + 1;
        if (page >= 1 && page <= data.pages) {
          q.page = page;
          fetchPlayoffPerformers();
        }
      });
    });
  }

  // ---------- Models & validation ----------
  function metricCard(label, value, sub = "") {
    return `
      <div class="card metric-card">
        <div class="metric-label">${esc(label)}</div>
        <div class="metric-value">${esc(value)}</div>
        ${sub ? `<div class="metric-sub">${esc(sub)}</div>` : ""}
      </div>`;
  }

  function statBox(label, value) {
    return `<div class="stat-box"><div class="s-label">${esc(label)}</div><div class="s-value">${value}</div></div>`;
  }

  function renderModels() {
    const meta = state.meta;
    const current = (meta.model && meta.model.current) || {};
    const prospect = (meta.model && meta.model.prospect) || {};
    const val = current.validation || {};
    const cv = current.cv || {};
    const prob = prospect.skater_probability || {};
    const career = prospect.career_ppg || {};
    const goalie = prospect.goalie_probability || {};
    const enrichment = prospect.enrichment || {};
    const metaP = prospect.meta || {};
    const growth = meta.model || {};

    const holdoutRows = [
      ["prior", "Naive prior (no model)"],
      ["current", "Current-season baseline"],
      ["model", "Returning / rookie model"],
      ["blend", "Blend"],
    ].map(([key, label]) => {
      const r = val[key];
      if (!r) return "";
      const highlight = key === "model" ? ` style="background:var(--ice-50)"` : "";
      return `<tr${highlight}>
        <td class="strong">${label}</td>
        <td class="right">${fmtInt(r.n)}</td>
        <td class="right">${fmt(r.rate_r2, 3)}</td>
        <td class="right">${fmt(r.rate_rmse, 3)}</td>
        <td class="right">${fmt(r.rate_mae, 3)}</td>
        <td class="right">${fmt(r.rate_spearman, 3)}</td>
        <td class="right">${fmt(r.ros_points_rmse, 2)}</td>
        <td class="right">${fmt(r.final_points_rmse, 2)}</td>
      </tr>`;
    }).join("");

    const cohortMetricRows = (source, keys) => keys.map(([key, label]) => {
      const r = source[key];
      if (!r) return "";
      return `<tr>
        <td>${label}</td>
        <td class="right">${fmtInt(r.n)}</td>
        <td class="right">${fmt(r.rate_r2, 3)}</td>
        <td class="right">${fmt(r.rate_rmse, 3)}</td>
        <td class="right">${fmt(r.rate_spearman, 3)}</td>
        <td class="right">${fmt(r.ros_points_rmse, 2)}</td>
      </tr>`;
    }).join("");

    const holdoutCohortRows = cohortMetricRows(val, [["model", "All players"], ["model_returning", "Returning"], ["model_rookie", "Rookie"]]);
    const cvCohortRows = cohortMetricRows(cv, [["model", "All players"], ["model_returning", "Returning"], ["model_rookie", "Rookie"]]);

    const calibrationRows = ["all", "returning", "rookie"].map((key) => {
      const r = (current.holdout_calibration || {})[key];
      if (!r) return "";
      return `<tr><td class="strong">${key === "all" ? "All players" : key === "returning" ? "Returning" : "Rookie"}</td><td class="right">${fmt(r.intercept, 3)}</td><td class="right">${fmt(r.slope, 3)}</td></tr>`;
    }).join("");

    const conformalRows = ["returning", "rookie"].map((key) => {
      const c = (current.conformal || {})[key] || {};
      const cov = (current.conformal_coverage || {})[key] || {};
      return `<tr>
        <td class="strong">${key === "returning" ? "Returning" : "Rookie"}</td>
        <td class="right">±${fmt(c.pi80_halfwidth, 3)}</td>
        <td class="right">±${fmt(c.pi95_halfwidth, 3)}</td>
        <td class="right">${fmtPct(cov.oof_cov80, 1)} / ${fmtPct(cov.oof_cov95, 1)}</td>
        <td class="right">${fmtPct(cov.holdout_cov80, 1)} / ${fmtPct(cov.holdout_cov95, 1)}</td>
      </tr>`;
    }).join("");

    const blockRows = (blocks) => (blocks || []).map((b) => `
      <tr>
        <td class="strong">${esc(b.block)}</td>
        <td>${(b.added_features || []).map((f) => `<code>${esc(f)}</code>`).join(" ")}</td>
        <td class="right">${fmtInt(b.df_added)}</td>
        <td class="right">${isNum(b.classic_f) ? fmt(b.classic_f, 2) : "—"}</td>
        <td class="right">${isNum(b.robust_chi2) ? fmt(b.robust_chi2, 2) : "—"}</td>
        <td class="right">${fmtP(b.robust_p)}</td>
      </tr>`).join("");

    const diagGrid = (d) => {
      if (!d) return "";
      return `<div class="stat-grid">
        ${statBox("n", fmtInt(d.n))}
        ${statBox("k / params", fmtInt(d.k || d.parameters))}
        ${statBox("R²", fmt(d.r2, 3))}
        ${statBox("Adj R²", fmt(d.adj_r2, 3))}
        ${statBox("Condition number", fmt(d.condition_number, 1))}
        ${statBox("Max VIF", fmt(d.max_vif, 2))}
        ${statBox("Breusch-Pagan p", fmtP(d.breusch_pagan_p))}
        ${statBox("Jarque-Bera p", fmtP(d.jarque_bera_p))}
        ${statBox("RESET p", fmtP(d.reset_p))}
        ${statBox("Durbin-Watson", fmt(d.durbin_watson, 2))}
        ${statBox("Cook's D max", fmt(d.cooks_max, 3))}
        ${statBox("Influence refit rows", fmtInt(d.influence_refit_rows))}
      </div>`;
    };

    const currentFeatures = Object.entries(current.features || {}).map(([cohort, feats]) => `
      <div style="margin-bottom:7px"><span class="strong small">${cohort === "returning" ? "Returning" : "Rookie"}:</span> ${feats.map((f) => `<code>${esc(f)}</code>`).join(" ")}</div>`).join("");

    const currentDiagnostics = ["returning", "rookie"].map((key) => `
      <div>
        <div class="card-title" style="margin-bottom:9px">${key === "returning" ? "Returning players" : "Rookie players"}</div>
        ${diagGrid((current.diagnostics || {})[key])}
      </div>`).join("");

    const pMeta = metaP;
    const probHoldout = prob.holdout || {};
    const probCv = prob.cv || {};
    const probComp = prob.comparison || {};
    const careerHoldout = career.holdout || {};
    const careerCv = career.cv || {};
    const careerBase = career.baseline_holdout || {};
    const careerConf = career.conformal || {};
    const goalieHoldout = goalie.holdout || {};
    const goalieCv = goalie.cv || {};

    const baseProbRow = `<tr style="background:var(--ice-50)">
      <td class="strong">Baseline (final model)</td>
      <td class="right">${fmt(probHoldout.auc, 3)}</td>
      <td class="right">${fmt(probHoldout.brier, 4)}</td>
      <td class="right">${fmt(probCv.auc, 3)}</td>
      <td class="right">${fmt(probCv.brier, 4)}</td>
      <td class="right">—</td>
      <td class="right">—</td>
    </tr>`;
    const probCandidateRows = (enrichment.probability_candidates || []).map((c) => `
      <tr>
        <td class="strong">${esc(c.name)}</td>
        <td class="right">${fmt(c.holdout && c.holdout.auc, 3)}</td>
        <td class="right">${fmt(c.holdout && c.holdout.brier, 4)}</td>
        <td class="right">${fmt(c.cv && c.cv.auc, 3)}</td>
        <td class="right">${fmt(c.cv && c.cv.brier, 4)}</td>
        <td class="right">${fmt(c.lrt_vs_base && c.lrt_vs_base.chi2, 2)}</td>
        <td class="right">${fmtP(c.lrt_vs_base && c.lrt_vs_base.p)}</td>
      </tr>`).join("");

    const baseCareerRow = `<tr style="background:var(--ice-50)">
      <td class="strong">Baseline (final model)</td>
      <td class="right">${fmt(careerHoldout.r2, 3)}</td>
      <td class="right">${fmt(careerHoldout.rmse, 4)}</td>
      <td class="right">${fmt(careerCv.r2, 3)}</td>
      <td class="right">${fmt(careerCv.rmse, 4)}</td>
      <td class="right">—</td>
      <td class="right">—</td>
    </tr>`;
    const careerCandidateRows = (enrichment.career_candidates || []).map((c) => `
      <tr>
        <td class="strong">${esc(c.name)}</td>
        <td class="right">${fmt(c.holdout && c.holdout.r2, 3)}</td>
        <td class="right">${fmt(c.holdout && c.holdout.rmse, 4)}</td>
        <td class="right">${fmt(c.cv && c.cv.r2, 3)}</td>
        <td class="right">${fmt(c.cv && c.cv.rmse, 4)}</td>
        <td class="right">${fmt(c.extra_block_f, 2)}</td>
        <td class="right">${fmtP(c.extra_block_p)}</td>
      </tr>`).join("");

    const cov = enrichment.coverage || {};
    const covStats = [
      ["Training-window player picks", cov.training_window_skaters],
      ["With pre-draft NCAA seasons", cov.training_window_with_ncaa_pre_draft],
      ["With combine perf. top-10", cov.training_window_with_combine_perf_top10],
      ["NCAA in training years", cov.ncaa_in_train_years],
      ["NCAA in holdout years", cov.ncaa_in_holdout_years],
      ["Combine in training years", cov.combine_in_train_years],
      ["Combine in holdout years", cov.combine_in_holdout_years],
      ["2026 player targets", cov.target_skaters],
      ["2026 with pre-draft NCAA", cov.target_with_ncaa_pre_draft],
      ["2026 with combine top-10", cov.target_with_combine_perf_top10],
    ].map(([label, value]) => statBox(label, fmtInt(value))).join("");

    const report = (meta.reports || []).find((r) => r.path === "reports/prediction_report.md");
    const diagImages = (meta.reports || []).filter((r) => r.extension === "png");

    const careerBlockRows = (career.block_tests || []).map((b) => `
      <tr>
        <td class="strong">${esc(b.block)}</td>
        <td>${(b.added_features || []).map((f) => `<code>${esc(f)}</code>`).join(" ")}</td>
        <td class="right">${fmtInt(b.df_added)}</td>
        <td class="right">${isNum(b.classic_f) ? fmt(b.classic_f, 2) : "—"}</td>
        <td class="right">${isNum(b.robust_chi2) ? fmt(b.robust_chi2, 2) : "—"}</td>
        <td class="right">${fmtP(b.robust_p)}</td>
      </tr>`).join("");

    const skaterDiagnostics = prob.diagnostics || {};
    const careerDiagnostics = career.diagnostics || {};
    const goalieDiagnostics = goalie.diagnostics || {};

    const tab = state.modelsTab || "overview";
    $("#models-root").innerHTML = `
      <div class="view-tabs" id="models-tabs">
        <button type="button" data-model-tab="overview" class="${tab === "overview" ? "active" : ""}">Overview</button>
        <button type="button" data-model-tab="current" class="${tab === "current" ? "active" : ""}">Current season model</button>
        <button type="button" data-model-tab="prospect" class="${tab === "prospect" ? "active" : ""}">Prospect models</button>
        <button type="button" data-model-tab="enrichment" class="${tab === "enrichment" ? "active" : ""}">NCAA &amp; combine</button>
      </div>

      <div class="tab-panel" id="models-panel-overview" ${tab === "overview" ? "" : "hidden"}>
        <div class="overview-stats four">
          <div class="overview-stat"><span>Current holdout R²</span><strong>${fmt(val.model && val.model.rate_r2, 3)}</strong><small>baseline ${fmt(val.current && val.current.rate_r2, 3)}</small></div>
          <div class="overview-stat"><span>Current rate RMSE</span><strong>${fmt(val.model && val.model.rate_rmse, 3)}</strong><small>baseline ${fmt(val.current && val.current.rate_rmse, 3)}</small></div>
          <div class="overview-stat"><span>Prospect holdout AUC</span><strong>${fmt(probHoldout.auc, 3)}</strong><small>Brier ${fmt(probHoldout.brier, 3)}</small></div>
          <div class="overview-stat"><span>Career holdout R²</span><strong>${fmt(careerHoldout.r2, 3)}</strong><small>RMSE ${fmt(careerHoldout.rmse, 3)}</small></div>
        </div>

        <div class="overview-grid">
          <div class="card card-pad">
            <div class="card-title">Current-season model</div>
            <p class="small muted" style="margin:5px 0 0;line-height:1.55">Cutoff-validated rest-of-season projections with separate returning and rookie models, conformal intervals, and assumption checks.</p>
            <div class="check-metrics" style="margin-top:14px">
              <div><span>Holdout R²</span><strong>${fmt(val.model && val.model.rate_r2, 3)}</strong></div>
              <div><span>Rate RMSE</span><strong>${fmt(val.model && val.model.rate_rmse, 3)}</strong></div>
              <div><span>Spearman</span><strong>${fmt(val.model && val.model.rate_spearman, 3)}</strong></div>
            </div>
            <button class="btn btn-sm" type="button" data-model-tab="current" style="margin-top:16px">Open current-season model</button>
          </div>
          <div class="card card-pad">
            <div class="card-title">Prospect models</div>
            <p class="small muted" style="margin:5px 0 0;line-height:1.55">Draft-slot priors for becoming a regular and career scoring, plus a separate goalie model. NCAA and combine data are context only.</p>
            <div class="check-metrics" style="margin-top:14px">
              <div><span>P(regular) AUC</span><strong>${fmt(probHoldout.auc, 3)}</strong></div>
              <div><span>Career R²</span><strong>${fmt(careerHoldout.r2, 3)}</strong></div>
              <div><span>Goalie AUC</span><strong>${fmt(goalieHoldout.auc, 3)}</strong></div>
            </div>
            <button class="btn btn-sm" type="button" data-model-tab="prospect" style="margin-top:16px">Open prospect models</button>
          </div>
        </div>

        <div class="overview-check" style="margin-top:16px">
          <div class="overview-check-copy">
            <div class="card-title">NCAA and combine enrichment test</div>
            <p>Pre-draft NCAA scoring and combine performance top-10s were tested as added features. Neither improved out-of-time validation, so the baseline models remain final and the data stay as scouting context.</p>
          </div>
          <div class="check-metrics">
            <div><span>NCAA-matched picks</span><strong>${fmtInt(cov.training_window_with_ncaa_pre_draft)}</strong></div>
            <div><span>Combine-matched picks</span><strong>${fmtInt(cov.training_window_with_combine_perf_top10)}</strong></div>
            <div><span>Decision</span><strong style="font-size:16px">Not retained</strong></div>
          </div>
          <button class="btn btn-sm" type="button" data-model-tab="enrichment">See the test</button>
        </div>

        <div style="margin-top:24px">
          <div class="section-title-row">
            <div><div class="section-title">Diagnostic plots</div><div class="section-sub">Click a chart to enlarge</div></div>
          </div>
          <div class="grid-3" style="align-items:start">
            ${diagImages.map((img) => `<div class="card chart-panel"><img src="${esc(img.url)}" alt="${esc(img.title)}" data-preview-url="${esc(img.url)}" data-preview-title="${esc(img.title)}" data-preview-ext="png"><div class="small muted" style="margin-top:8px">${esc(img.title)}</div></div>`).join("") || `<div class="empty-state">No diagnostic plots on disk.</div>`}
          </div>
        </div>

        ${report ? `<div style="margin-top:16px"><button class="btn" data-preview-url="${esc(report.url)}" data-preview-title="${esc(report.title)}" data-preview-ext="md">Open full prediction report</button></div>` : ""}
      </div>

      <div class="tab-panel" id="models-panel-current" ${tab === "current" ? "" : "hidden"}>
        <div class="grid-4">
          ${metricCard("Holdout rate R²", fmt(val.model && val.model.rate_r2, 3), `n=${fmtInt(val.model && val.model.n)} · baseline ${fmt(val.current && val.current.rate_r2, 3)}`)}
          ${metricCard("Holdout rate RMSE", fmt(val.model && val.model.rate_rmse, 3), `MAE ${fmt(val.model && val.model.rate_mae, 3)} · baseline RMSE ${fmt(val.current && val.current.rate_rmse, 3)}`)}
          ${metricCard("Holdout Spearman", fmt(val.model && val.model.rate_spearman, 3), `ROS points RMSE ${fmt(val.model && val.model.ros_points_rmse, 2)}`)}
          ${metricCard("Grouped CV rate R²", fmt(cv.model && cv.model.rate_r2, 3), `n=${fmtInt(cv.model && cv.model.n)} · RMSE ${fmt(cv.model && cv.model.rate_rmse, 3)}`)}
        </div>

        <div class="card" style="margin-top:16px">
          <div class="card-head bordered"><div><div class="card-title">Holdout comparison</div><div class="card-sub">Current-season baseline uses current PPG only; model adds prior PPG, GP, interaction, PP role, on-ice xG%, age, and position</div></div></div>
          <div class="table-wrap">
            <table class="data compact">
              <thead><tr><th>Model</th><th class="right">n</th><th class="right">Rate R²</th><th class="right">Rate RMSE</th><th class="right">Rate MAE</th><th class="right">Spearman</th><th class="right">ROS RMSE</th><th class="right">Final RMSE</th></tr></thead>
              <tbody>${holdoutRows}</tbody>
            </table>
          </div>
        </div>

        <div class="grid-2" style="margin-top:16px;align-items:start">
          <div class="card">
            <div class="card-head bordered"><div><div class="card-title">Holdout &amp; grouped CV by cohort</div><div class="card-sub">Returning players and rookies modeled separately, then combined</div></div></div>
            <div class="table-wrap">
              <table class="data compact">
                <thead><tr><th>Cohort</th><th class="right">n</th><th class="right">Rate R²</th><th class="right">RMSE</th><th class="right">Spearman</th><th class="right">ROS RMSE</th></tr></thead>
                <tbody>
                  <tr><td colspan="6" class="small muted strong">Holdout</td></tr>
                  ${holdoutCohortRows}
                  <tr><td colspan="6" class="small muted strong">Grouped CV</td></tr>
                  ${cvCohortRows}
                </tbody>
              </table>
            </div>
          </div>
          <div class="card">
            <div class="card-head bordered"><div><div class="card-title">Calibration &amp; conformal coverage</div><div class="card-sub">80% and 95% prediction intervals use out-of-fold conformal half-widths</div></div></div>
            <div class="table-wrap">
              <table class="data compact">
                <thead><tr><th>Holdout calibration</th><th class="right">Intercept</th><th class="right">Slope</th></tr></thead>
                <tbody>${calibrationRows}</tbody>
              </table>
            </div>
            <div class="table-wrap" style="border-top:1px solid var(--line-soft)">
              <table class="data compact">
                <thead><tr><th>Cohort</th><th class="right">80% half-width</th><th class="right">95% half-width</th><th class="right">OOF cov. 80/95</th><th class="right">Holdout cov. 80/95</th></tr></thead>
                <tbody>${conformalRows}</tbody>
              </table>
            </div>
          </div>
        </div>

        <div class="card" style="margin-top:16px">
          <div class="card-head bordered"><div><div class="card-title">Model inputs &amp; diagnostics</div><div class="card-sub">Assumption checks: linearity (RESET), multicollinearity (VIF), heteroskedasticity, normality, influence</div></div></div>
          <div class="card-pad">
            ${currentFeatures}
            <div class="divider"></div>
            <div class="grid-2" style="align-items:start">${currentDiagnostics}</div>
            <p class="small muted" style="margin:14px 0 0">Heteroskedasticity and non-normality are handled with robust covariance and conformal intervals rather than ignored. Train rows: returning ${fmtInt((current.train_rows || {}).returning)} · rookie ${fmtInt((current.train_rows || {}).rookie)}.</p>
          </div>
        </div>

        <details class="card acc" style="margin-top:16px">
          <summary>Sequential block tests (ANOVA / robust Wald)</summary>
          <div class="card-pad" style="padding-top:0">
            <div class="grid-2">
              <div>
                <div class="card-title" style="margin-bottom:8px">Returning players</div>
                <div class="table-wrap"><table class="data compact"><thead><tr><th>Block</th><th>Added features</th><th class="right">df</th><th class="right">Classic F</th><th class="right">Robust χ²</th><th class="right">Robust p</th></tr></thead><tbody>${blockRows((current.block_tests || {}).returning)}</tbody></table></div>
              </div>
              <div>
                <div class="card-title" style="margin-bottom:8px">Rookie players</div>
                <div class="table-wrap"><table class="data compact"><thead><tr><th>Block</th><th>Added features</th><th class="right">df</th><th class="right">Classic F</th><th class="right">Robust χ²</th><th class="right">Robust p</th></tr></thead><tbody>${blockRows((current.block_tests || {}).rookie)}</tbody></table></div>
              </div>
            </div>
          </div>
        </details>
      </div>

      <div class="tab-panel" id="models-panel-prospect" ${tab === "prospect" ? "" : "hidden"}>
        <div class="grid-4">
          ${metricCard("P(regular) holdout AUC", fmt(probHoldout.auc, 3), `n=${fmtInt(probHoldout.n)} · ${fmtInt(probHoldout.events)} events · Brier ${fmt(probHoldout.brier, 3)}`)}
          ${metricCard("P(regular) grouped CV AUC", fmt(probCv.auc, 3), `n=${fmtInt(probCv.n)} · Brier ${fmt(probCv.brier, 3)}`)}
          ${metricCard("Career PPG holdout R²", fmt(careerHoldout.r2, 3), `n=${fmtInt(careerHoldout.n)} · RMSE ${fmt(careerHoldout.rmse, 3)} · baseline R² ${fmt(careerBase.r2, 3)}`)}
          ${metricCard("Career PPG grouped CV R²", fmt(careerCv.r2, 3), `n=${fmtInt(careerCv.n)} · RMSE ${fmt(careerCv.rmse, 3)}`)}
        </div>

        <div class="stack" style="margin-top:16px">
          <div class="card">
            <div class="card-head bordered">
              <div><div class="card-title">P(100+ GP regular) · logistic model</div><div class="card-sub">Baseline prior uses centered log draft pick; extended model adds size/position</div></div>
            </div>
            <div class="card-pad">
              <div class="stat-grid" style="margin-bottom:12px">
                ${statBox("Holdout log loss", fmt(probHoldout.log_loss, 3))}
                ${statBox("CV log loss", fmt(probCv.log_loss, 3))}
                ${statBox("Holdout calibration", `${fmt((prob.holdout_calibration || {}).intercept, 3)} / ${fmt((prob.holdout_calibration || {}).slope, 3)}`)}
                ${statBox("Hosmer-Lemeshow p", fmtP((prob.holdout_hosmer_lemeshow || {}).p))}
                ${statBox("Box-Tidwell p", fmtP(skaterDiagnostics.box_tidwell_p))}
                ${statBox("Events / parameter", fmt(skaterDiagnostics.events_per_parameter, 1))}
                ${statBox("Coefficient (log pick)", fmt(skaterDiagnostics.coef_log_pick_c, 3))}
                ${statBox("p-value (log pick)", fmtP(skaterDiagnostics.p_log_pick_c))}
              </div>
              <div class="table-wrap">
                <table class="data compact">
                  <thead><tr><th>Model comparison</th><th class="right">n</th><th class="right">AUC</th><th class="right">Brier</th><th class="right">Log loss</th><th class="right">AIC</th></tr></thead>
                  <tbody>
                    <tr class="strong"><td>Base (log pick)</td><td class="right">${fmtInt((probComp.base || {}).n)}</td><td class="right">${fmt((probComp.base || {}).auc, 3)}</td><td class="right">${fmt((probComp.base || {}).brier, 4)}</td><td class="right">${fmt((probComp.base || {}).log_loss, 4)}</td><td class="right">${fmt((probComp.base || {}).aic, 1)}</td></tr>
                    <tr><td>Extended (+ defense, height, weight)</td><td class="right">${fmtInt((probComp.extended || {}).n)}</td><td class="right">${fmt((probComp.extended || {}).auc, 3)}</td><td class="right">${fmt((probComp.extended || {}).brier, 4)}</td><td class="right">${fmt((probComp.extended || {}).log_loss, 4)}</td><td class="right">${fmt((probComp.extended || {}).aic, 1)}</td></tr>
                  </tbody>
                </table>
              </div>
              <p class="small muted" style="margin:10px 0 0">Size/position likelihood-ratio test: χ² ${fmt((probComp.lrt_size_position || {}).chi2, 2)}, df ${fmtInt((probComp.lrt_size_position || {}).df)}, p ${fmtP((probComp.lrt_size_position || {}).p)}. The extended model is not retained because holdout Brier/log loss worsen despite a better in-sample AIC.</p>
            </div>
          </div>

          <div class="card">
            <div class="card-head bordered">
              <div><div class="card-title">Career PPG if regular · OLS model</div><div class="card-sub">Target: career points per game relative to league average, conditional on becoming a regular</div></div>
            </div>
            <div class="card-pad">
              <div class="stat-grid" style="margin-bottom:12px">
                ${statBox("Holdout MAE", fmt(careerHoldout.mae, 3))}
                ${statBox("Holdout Spearman", fmt(careerHoldout.spearman, 3))}
                ${statBox("CV MAE", fmt(careerCv.mae, 3))}
                ${statBox("CV Spearman", fmt(careerCv.spearman, 3))}
                ${statBox("80% PI half-width", `±${fmt(careerConf.pi80_halfwidth, 3)}`)}
                ${statBox("95% PI half-width", `±${fmt(careerConf.pi95_halfwidth, 3)}`)}
                ${statBox("OOF coverage 80/95", `${fmtPct(careerConf.oof_cov80, 1)} / ${fmtPct(careerConf.oof_cov95, 1)}`)}
                ${statBox("Baseline holdout RMSE", fmt(careerBase.rmse, 3))}
                ${statBox("Condition number", fmt(careerDiagnostics.condition_number, 1))}
                ${statBox("Max VIF", fmt(careerDiagnostics.max_vif, 2))}
                ${statBox("Breusch-Pagan p", fmtP(careerDiagnostics.breusch_pagan_p))}
                ${statBox("RESET p", fmtP(careerDiagnostics.reset_p))}
              </div>
              <div class="table-wrap">
                <table class="data compact">
                  <thead><tr><th>Extra-block tests</th><th>Added features</th><th class="right">df</th><th class="right">Classic F</th><th class="right">Robust χ²</th><th class="right">Robust p</th></tr></thead>
                  <tbody>${careerBlockRows}</tbody>
                </table>
              </div>
            </div>
          </div>

          <div class="card">
            <div class="card-head bordered">
              <div><div class="card-title">Goalie prospect model · P(50+ GP)</div><div class="card-sub">Logistic model on centered log draft pick</div></div>
            </div>
            <div class="card-pad">
              <div class="stat-grid">
                ${statBox("Holdout AUC", fmt(goalieHoldout.auc, 3))}
                ${statBox("Holdout Brier", fmt(goalieHoldout.brier, 4))}
                ${statBox("Holdout log loss", fmt(goalieHoldout.log_loss, 3))}
                ${statBox("CV AUC", fmt(goalieCv.auc, 3))}
                ${statBox("CV Brier", fmt(goalieCv.brier, 4))}
                ${statBox("CV log loss", fmt(goalieCv.log_loss, 3))}
                ${statBox("Holdout n / events", `${fmtInt(goalieHoldout.n)} / ${fmtInt(goalieHoldout.events)}`)}
                ${statBox("Hosmer-Lemeshow p", fmtP((goalie.holdout_hosmer_lemeshow || {}).p))}
                ${statBox("Holdout calibration", `${fmt((goalie.holdout_calibration || {}).intercept, 3)} / ${fmt((goalie.holdout_calibration || {}).slope, 3)}`)}
                ${statBox("Box-Tidwell p", fmtP(goalieDiagnostics.box_tidwell_p))}
                ${statBox("Events / parameter", fmt(goalieDiagnostics.events_per_parameter, 1))}
                ${statBox("Coefficient (log pick)", fmt(goalieDiagnostics.coef_log_pick_c, 3))}
              </div>
            </div>
          </div>
        </div>
      </div>

      <div class="tab-panel" id="models-panel-enrichment" ${tab === "enrichment" ? "" : "hidden"}>
        <div class="section-title-row" style="margin-top:0">
          <div><div class="section-title">NCAA &amp; combine enrichment test — not retained</div><div class="section-sub">Only pre-draft NCAA seasons and combine performance top-10s were evaluated; the final models stay at baseline</div></div>
        </div>
        <div class="context-note warn" style="margin-bottom:14px">
          <span class="note-icon">!</span>
          <span><strong>Decision:</strong> ${esc(enrichment.decision || "NCAA and combine features were tested and not retained.")}</span>
        </div>
        <div class="card card-pad" style="margin-bottom:16px">
          <div class="card-title" style="margin-bottom:10px">Coverage in the modeling window</div>
          <div class="stat-grid">${covStats}</div>
        </div>
        <div class="stack">
          <div class="card">
            <div class="card-head bordered"><div><div class="card-title">P(regular) candidate comparison</div><div class="card-sub">Baseline uses log pick only; candidates add combine score and/or NCAA pre-draft features</div></div></div>
            <div class="table-wrap">
              <table class="data compact">
                <thead><tr><th>Model</th><th class="right">Holdout AUC</th><th class="right">Holdout Brier</th><th class="right">CV AUC</th><th class="right">CV Brier</th><th class="right">LRT χ²</th><th class="right">LRT p</th></tr></thead>
                <tbody>${baseProbRow}${probCandidateRows}</tbody>
              </table>
            </div>
          </div>
          <div class="card">
            <div class="card-head bordered"><div><div class="card-title">Career PPG candidate comparison</div><div class="card-sub">Baseline uses draft slot, position, and size; candidates add combine score and/or NCAA features</div></div></div>
            <div class="table-wrap">
              <table class="data compact">
                <thead><tr><th>Model</th><th class="right">Holdout R²</th><th class="right">Holdout RMSE</th><th class="right">CV R²</th><th class="right">CV RMSE</th><th class="right">Extra-block F</th><th class="right">Extra-block p</th></tr></thead>
                <tbody>${baseCareerRow}${careerCandidateRows}</tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    `;
    $$("#models-root [data-model-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.modelsTab = btn.dataset.modelTab;
        renderModels();
        window.scrollTo({ top: 0, behavior: "auto" });
      });
    });
    state.modelsRendered = true;
  }

  // ---------- Data & sources ----------
  function renderData() {
    const data = state.data;
    const meta = data.meta;
    const clean = data.clean_report || {};
    const manifests = data.manifests || {};
    const source = meta.source || {};
    const counts = meta.counts || {};
    const tab = state.dataTab || "overview";

    const sourceCards = [
      {
        title: "MoneyPuck season data",
        sub: "Player, goalie, team, and 5-on-5 line/pairing stats",
        url: "https://moneypuck.com/data.htm",
        manifest: manifests.money_puck,
        notes: "Season files, data dictionary, and bios cached locally under data/raw/.",
      },
      {
        title: "MoneyPuck game logs",
        sub: "Player game logs for cutoff-validated current-season projections",
        url: "https://moneypuck.com/data.htm",
        manifest: manifests.game_logs,
        notes: "Six ZIP archives cached locally; the model reads game logs only for the current-season panel.",
      },
      {
        title: "NHL.com draft picks",
        sub: "Official NHL API draft classes 1979–2026",
        url: source.draft_url || "https://api-web.nhle.com/v1/draft/picks/{year}/all",
        manifest: manifests.nhl_draft,
        notes: "Matched to MoneyPuck players with name/position/age checks and name-key fallbacks.",
      },
      {
        title: "NHL historical bios",
        sub: "NHL stats bios + search index for draft-pick birth dates",
        url: "https://api.nhle.com/stats/rest/en/skater/bios",
        manifest: manifests.nhl_bios,
        notes: "Season-by-season NHL bios cover drafted players in every era; search/landing lookups fill never-played picks with draftDetails verification.",
      },
      {
        title: "NHL player details",
        sub: "NHL.com landing-page lookups for player and draft-pick bios",
        url: source.draft_url || "https://api-web.nhle.com/",
        manifest: manifests.nhl_players,
        notes: "Fills birth dates and bio fields for MoneyPuck players and draft-pick search candidates.",
      },
      {
        title: "NHL standings & injuries",
        sub: "Official NHL API standings + ESPN public injury/IR feed",
        url: "https://api-web.nhle.com/v1/standings/now",
        manifest: manifests.nhl_context,
        notes: "Used for playoff-odds simulation and injury/IR availability adjustments; refreshed by the background updater.",
      },
      {
        title: "NCAA D-I men's hockey",
        sub: "College Hockey News scoring archive · 2005-06 → 2025-26",
        url: source.ncaa_url || "https://www.collegehockeynews.com/stats/overall.php",
        manifest: manifests.ncaa,
        notes: `${fmtInt(counts.ncaa_skater_seasons)} player-seasons cached. NCAA.com exposes only recent/top-50 pages and stats.ncaa.org blocks automated requests.`,
      },
      {
        title: "NHL player headshots",
        sub: "Official NHL.com headshot assets, cached on first profile view",
        url: "https://assets.nhle.com/mugs/nhl/latest/{player_id}.png",
        manifest: manifests.headshots,
        notes: "Fetched lazily one request at a time and stored under data/raw/headshots/; served locally by /api/players/<id>/headshot.",
      },
      {
        title: "Historical playoff data",
        sub: "NHL official playoff brackets and club player/goalie stats",
        url: "https://api-web.nhle.com/v1/playoff-bracket/2026",
        manifest: manifests.playoffs,
        notes: "Cached 2016–2025 playoff brackets and team stats power performer history and the series winner model; title odds refresh continuously from current team/standings/injury data.",
      },
      {
        title: "NHL Scouting Combine",
        sub: "Topend Sports 2008–2018 top-10 lists + official NHL 2026 results PDF",
        url: source.combine_2026_source || "https://topendsports.com/sport/icehockey/nhl-combine-results-2018.htm",
        manifest: manifests.combine,
        notes: `${fmtInt(counts.combine_top10_results)} top-10 rows cached. Performance tests exclude height, weight, wingspan, body fat, and FMS.`,
      },
    ];

    const manifestInfo = (m) => {
      if (!m) return `<div class="small muted">No manifest metadata on disk.</div>`;
      const warnings = m.warnings || [];
      return `
        <div class="detail-grid" style="margin-top:10px">
          <div class="detail-kv"><div class="k">Cached files</div><div class="v">${fmtInt(m.files)}</div></div>
          <div class="detail-kv"><div class="k">Downloaded</div><div class="v" style="font-size:12px">${esc(fmtUtc(m.downloaded_at_utc))}</div></div>
          <div class="detail-kv"><div class="k">Warnings</div><div class="v">${fmtInt(warnings.length)}</div></div>
        </div>
        ${warnings.length ? `<div class="small muted" style="margin-top:8px">${warnings.slice(0, 2).map(esc).join(" · ")}</div>` : ""}`;
    };

    const countLabels = {
      players: "Players (bios)",
      player_season_analysis: "Player-season analysis",
      skater_seasons: "Raw player seasons",
      goalie_seasons: "Raw goalie seasons",
      team_seasons: "Raw team seasons",
      line_seasons: "Line/pairing seasons",
      line_members: "Line members",
      draft_picks: "Draft picks",
      nhl_player_details: "NHL player details",
      seasons: "Seasons",
      current_season_projections: "Current projections",
      draft_prospect_projections: "Prospect projections",
      ncaa_skater_seasons: "NCAA player-seasons",
      combine_top10_results: "Combine top-10 rows",
      team_playoff_odds: "Team playoff odds",
      team_player_impact: "Load-bearing player rows",
      team_injuries: "Injury / IR rows",
      playoff_series: "Playoff series",
      playoff_team_seasons: "Playoff team seasons",
      playoff_player_seasons: "Playoff player seasons",
      playoff_player_career: "Playoff performer careers",
      playoff_title_odds: "Playoff title odds",
      playoff_projected_bracket: "Projected bracket rows",
    };
    const tableCounts = Object.entries(countLabels).map(([key, label]) => `
      <div class="stat-box">
        <div class="s-label">${esc(label)}</div>
        <div class="s-value">${fmtInt(counts[key])}</div>
        <div class="small muted" style="font-size:10px;margin-top:2px"><code>${esc(key)}</code></div>
      </div>`).join("");

    const checks = clean.checks || [];
    const passed = checks.filter((c) => c.passed).length;
    const checkHtml = checks.map((c) => `
      <div class="check-item">
        <span class="check-dot ${c.passed ? "pass" : "fail"}">${c.passed ? "✓" : "!"}</span>
        <div>
          <div class="check-name">${esc(c.name)}</div>
          <div class="check-detail">${esc(c.detail || "")}</div>
        </div>
      </div>`).join("");

    const warnings = clean.warnings || [];
    const reportCards = (data.reports || []).map((r) => `
      <div class="detail-kv" style="display:flex;flex-direction:column;gap:8px;padding:13px 14px">
        <div>
          <div class="strong">${esc(r.title)}</div>
          <div class="small muted">${esc(r.path)}</div>
        </div>
        <div class="small faint">${esc(fmtBytes(r.size))} · modified ${esc(fmtUtc(r.modified))}</div>
        <div style="display:flex;gap:7px;flex-wrap:wrap">
          <button class="btn btn-sm" type="button" data-preview-url="${esc(r.url)}" data-preview-title="${esc(r.title)}" data-preview-ext="${esc(r.extension)}">Preview</button>
          <a class="btn btn-sm btn-ghost" href="${esc(r.url)}" target="_blank" rel="noopener">Open</a>
        </div>
      </div>`).join("");

    const metadataPairs = Object.entries(meta.metadata || {})
      .filter(([key]) => !key.endsWith("_summary"))
      .filter(([key]) => !["source_credit"].includes(key))
      .map(([key, value]) => `
        <tr><td class="strong nowrap">${esc(key)}</td><td style="word-break:break-word">${esc(value)}</td></tr>`).join("");

    $("#data-root").innerHTML = `
      <div class="view-tabs" id="data-tabs">
        <button type="button" data-data-tab="overview" class="${tab === "overview" ? "active" : ""}">Overview</button>
        <button type="button" data-data-tab="sources" class="${tab === "sources" ? "active" : ""}">Sources &amp; database</button>
        <button type="button" data-data-tab="validation" class="${tab === "validation" ? "active" : ""}">Validation</button>
        <button type="button" data-data-tab="reports" class="${tab === "reports" ? "active" : ""}">Reports &amp; metadata</button>
      </div>

      <div class="tab-panel" id="data-panel-overview" ${tab === "overview" ? "" : "hidden"}>
        <div class="overview-stats four">
          <div class="overview-stat"><span>Tracked tables</span><strong>${fmtInt(Object.keys(counts).length)}</strong><small>${fmtInt((meta.tables || []).length)} base tables, ${fmtInt((meta.views || []).length)} views</small></div>
          <div class="overview-stat"><span>Validation checks</span><strong>${passed}/${checks.length || 0}</strong><small>${clean.all_checks_passed ? "all passed" : "needs attention"}</small></div>
          <div class="overview-stat"><span>Cached source families</span><strong>${sourceCards.length}</strong><small>MoneyPuck, NHL, NCAA, combine</small></div>
          <div class="overview-stat"><span>Reports &amp; artifacts</span><strong>${fmtInt((data.reports || []).length)}</strong><small>previewable files</small></div>
        </div>
        <div class="overview-grid">
          <div class="card card-pad">
            <div class="card-title">Sources &amp; database</div>
            <p class="small muted" style="margin:5px 0 0;line-height:1.55">Cached source files, manifest provenance, table counts, and the views available for analysis.</p>
            <button class="btn btn-sm" type="button" data-data-tab="sources" style="margin-top:14px">Open sources &amp; database</button>
          </div>
          <div class="card card-pad">
            <div class="card-title">Data validation</div>
            <p class="small muted" style="margin:5px 0 0;line-height:1.55">${fmtInt(passed)} of ${fmtInt(checks.length)} clean-data checks passed, with ${fmtInt(warnings.length)} documented caveat${warnings.length === 1 ? "" : "s"} about known source quirks.</p>
            <button class="btn btn-sm" type="button" data-data-tab="validation" style="margin-top:14px">Open validation</button>
          </div>
        </div>
        <div class="overview-check" style="margin-top:16px">
          <div class="overview-check-copy">
            <div class="card-title">Reports &amp; generated artifacts</div>
            <p>Prediction report, CSVs, diagnostic plots, and the breakout/rookie report. Preview any file without leaving the dashboard.</p>
          </div>
          <button class="btn btn-sm" type="button" data-data-tab="reports">Open reports</button>
        </div>
      </div>

      <div class="tab-panel" id="data-panel-sources" ${tab === "sources" ? "" : "hidden"}>
        <div class="section-title-row" style="margin-top:0">
          <div><div class="section-title">Sources</div><div class="section-sub">Cached, polite scraping with manifest provenance; no network requests during UI browsing</div></div>
        </div>
        <div class="grid-auto">
          ${sourceCards.map((s) => `
            <div class="card card-pad">
              <div><div class="card-title">${esc(s.title)}</div><div class="card-sub">${esc(s.sub)}</div></div>
              <p class="small muted" style="margin:10px 0 0">${esc(s.notes)}</p>
              ${manifestInfo(s.manifest)}
              <div style="margin-top:10px"><a class="small" href="${esc(s.url)}" target="_blank" rel="noopener">Source link</a></div>
            </div>`).join("")}
        </div>
        <div class="section-title-row">
          <div><div class="section-title">Database inventory</div><div class="section-sub">SQLite snapshot: ${fmtInt(Object.keys(counts).length)} tracked tables · ${fmtInt((meta.tables || []).length)} base tables · ${fmtInt((meta.views || []).length)} views</div></div>
        </div>
        <div class="card card-pad">
          <div class="stat-grid">${tableCounts}</div>
          <div class="divider"></div>
          <div class="small muted" style="margin-bottom:6px"><strong>Views:</strong> ${(meta.views || []).map((v) => `<code>${esc(v)}</code>`).join(" ")}</div>
          <div class="small muted"><strong>Tables:</strong> ${(meta.tables || []).map((t) => `<code>${esc(t)}</code>`).join(" ")}</div>
        </div>
      </div>

      <div class="tab-panel" id="data-panel-validation" ${tab === "validation" ? "" : "hidden"}>
        <div class="section-title-row" style="margin-top:0">
          <div><div class="section-title">Data validation</div><div class="section-sub">${checks.length ? `${passed}/${checks.length} checks passed` : "No clean report on disk"}${clean.generated_at_utc ? ` · generated ${esc(fmtUtc(clean.generated_at_utc))}` : ""}</div></div>
        </div>
        <div class="stack">
          <div class="context-note ${clean.all_checks_passed ? "green" : "warn"}">
            <span class="note-icon">${clean.all_checks_passed ? "✓" : "!"}</span>
            <span>${clean.all_checks_passed ? "<strong>All clean-data checks passed.</strong>" : "<strong>Some validation checks need attention.</strong>"} ${warnings.length} documented warning${warnings.length === 1 ? "" : "s"}. Warnings describe known source quirks and caveats rather than pipeline failures.</span>
          </div>
          <div class="card card-pad"><div class="check-list">${checkHtml || `<div class="empty-state">No validation checks found.</div>`}</div></div>
          <details class="card acc">
            <summary>Known data caveats &amp; warnings (${warnings.length})</summary>
            <div class="card-pad" style="padding-top:0">
              <ul class="warn-list">${warnings.map((w) => `<li>${esc(w)}</li>`).join("") || "<li>No warnings.</li>"}</ul>
            </div>
          </details>
          ${clean.tables ? `<details class="card acc"><summary>Raw source table row counts</summary><div class="card-pad" style="padding-top:0"><div class="stat-grid">${Object.entries(clean.tables).map(([name, info]) => statBox(name, `${fmtInt(info.rows)} rows`)).join("")}</div></div></details>` : ""}
        </div>
      </div>

      <div class="tab-panel" id="data-panel-reports" ${tab === "reports" ? "" : "hidden"}>
        <div class="section-title-row" style="margin-top:0">
          <div><div class="section-title">Reports &amp; generated artifacts</div><div class="section-sub">Written by the local pipeline; preview is read-only</div></div>
        </div>
        <div class="grid-2">
          ${reportCards || `<div class="empty-state">No generated files found under reports/ or data/clean_report.json.</div>`}
        </div>
        <div class="section-title-row">
          <div><div class="section-title">Provenance metadata</div><div class="section-sub">Build timestamps, source decisions, and model caveats stored in the <code>metadata</code> table</div></div>
        </div>
        <div class="card">
          <div class="table-wrap">
            <table class="data compact">
              <thead><tr><th>Key</th><th>Value</th></tr></thead>
              <tbody>${metadataPairs || `<tr><td colspan="2">No metadata.</td></tr>`}</tbody>
            </table>
          </div>
        </div>
      </div>
    `;
    $$("#data-root [data-data-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.dataTab = btn.dataset.dataTab;
        renderData();
        window.scrollTo({ top: 0, behavior: "auto" });
      });
    });
  }

  // ---------- Markdown preview renderer ----------
  function mdToHtml(markdown) {
    const lines = String(markdown || "").replace(/\r/g, "").split("\n");
    let html = "";
    let i = 0;

    const inline = (text) => {
      let s = esc(text);
      s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
      s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
      s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_match, label, url) => {
        const safe = /^(https?:\/\/|\/)/i.test(url) ? url : "#";
        return `<a href="${safe}" target="_blank" rel="noopener">${label}</a>`;
      });
      return s;
    };

    const isTableSeparator = (line) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(line);
    const splitRow = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());

    while (i < lines.length) {
      const line = lines[i];

      if (/^\s*```/.test(line)) {
        i += 1;
        const code = [];
        while (i < lines.length && !/^\s*```/.test(lines[i])) { code.push(lines[i]); i += 1; }
        i += 1;
        html += `<pre class="preview-pre">${esc(code.join("\n"))}</pre>`;
        continue;
      }

      if (/^\s*$/.test(line)) { i += 1; continue; }

      const heading = line.match(/^(#{1,4})\s+(.*)$/);
      if (heading) {
        const level = heading[1].length;
        html += `<h${level}>${inline(heading[2])}</h${level}>`;
        i += 1;
        continue;
      }

      if (/^---+\s*$/.test(line)) { html += "<hr>"; i += 1; continue; }

      if (/^\s*\|/.test(line) && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
        const headers = splitRow(line);
        i += 2;
        const rows = [];
        while (i < lines.length && /^\s*\|/.test(lines[i])) {
          rows.push(splitRow(lines[i]));
          i += 1;
        }
        html += `<table><thead><tr>${headers.map((h) => `<th>${inline(h)}</th>`).join("")}</tr></thead><tbody>`;
        html += rows.map((cells) => `<tr>${headers.map((_h, idx) => `<td>${inline(cells[idx] || "")}</td>`).join("")}</tr>`).join("");
        html += "</tbody></table>";
        continue;
      }

      if (/^\s*[-*]\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
          items.push(lines[i].replace(/^\s*[-*]\s+/, ""));
          i += 1;
        }
        html += `<ul>${items.map((item) => `<li>${inline(item)}</li>`).join("")}</ul>`;
        continue;
      }

      if (/^\s*\d+\.\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
          items.push(lines[i].replace(/^\s*\d+\.\s+/, ""));
          i += 1;
        }
        html += `<ol>${items.map((item) => `<li>${inline(item)}</li>`).join("")}</ol>`;
        continue;
      }

      if (/^\s*>\s?/.test(line)) {
        const quoted = [];
        while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
          quoted.push(lines[i].replace(/^\s*>\s?/, ""));
          i += 1;
        }
        html += `<blockquote>${inline(quoted.join(" "))}</blockquote>`;
        continue;
      }

      const para = [line];
      i += 1;
      while (
        i < lines.length &&
        !/^\s*$/.test(lines[i]) &&
        !/^(#{1,4})\s+/.test(lines[i]) &&
        !/^\s*\|/.test(lines[i]) &&
        !/^\s*[-*]\s+/.test(lines[i]) &&
        !/^\s*\d+\.\s+/.test(lines[i]) &&
        !/^\s*>\s?/.test(lines[i]) &&
        !/^---+\s*$/.test(lines[i]) &&
        !/^\s*```/.test(lines[i])
      ) {
        para.push(lines[i]);
        i += 1;
      }
      html += `<p>${inline(para.join(" "))}</p>`;
    }
    return html;
  }

  // ---------- View orchestration ----------
  function setViewHeader(view) {
    const meta = VIEW_META[view] || VIEW_META.overview;
    $("#page-title").textContent = meta.title;
    $("#page-subtitle").textContent = meta.subtitle;
    document.title = `${meta.title} · Puck Lab`;
  }

  function closeMobileNav() {
    document.body.classList.remove("nav-open");
  }

  async function loadView(view) {
    if (view === "overview") {
      if (!state.overview) {
        $("#overview-root").innerHTML = loadingHtml("Loading snapshot…");
        try {
          state.overview = await api("/api/overview");
        } catch (err) {
          $("#overview-root").innerHTML = errorHtml(err.message);
          return;
        }
      }
      renderOverview();
      return;
    }

    if (view === "current") {
      if (!state.current) {
        state.current = {
          tab: "overview",
          query: { q: "", team: "", position: "", cohort: "", min_gp: "", page: 1, page_size: 25, sort: "projected_ros_points", order: "desc" },
        };
        initCurrentShell();
      }
      await refreshCurrentTab();
      return;
    }

    if (view === "prospects") {
      if (!state.prospects) {
        state.prospects = {
          tab: "overview",
          query: { group: "skater", q: "", position: "", country: "", league: "", flag: "", page: 1, page_size: 25, sort: "skater_prospect_rank", order: "asc" },
        };
        initProspectsShell();
      }
      if ((state.prospects.tab || "overview") === "overview") await fetchProspectsOverview();
      else await fetchProspects();
      return;
    }

    if (view === "players") {
      if (!state.players) {
        const seed = state.playerSearchSeed || "";
        state.playerSearchSeed = "";
        state.players = {
          tab: seed ? "data" : "overview",
          query: { q: seed, position: "", draft_tier: "", active: "", page: 1, page_size: 25, sort: "career_points", order: "desc" },
        };
        initPlayersShell();
      }
      if ((state.players.tab || "overview") === "overview") await fetchPlayersOverview();
      else await fetchPlayers();
      return;
    }

    if (view === "breakouts") {
      if (!state.breakouts) {
        state.breakouts = {
          tab: "overview",
          season: null,
          searchBreakouts: "",
          searchRookies: "",
          pageBreakouts: 1,
          pageRookies: 1,
          pageSize: 25,
          sortBreakouts: { key: "delta_ppg", order: "desc" },
          sortRookies: { key: "ppg", order: "desc" },
        };
        initBreakoutsShell();
      }
      await fetchBreakouts();
      return;
    }

    if (view === "teams") {
      if (!state.teams) {
        state.teams = {
          tab: "overview",
          season: null,
          search: "",
          sort: { key: "x_goals_pct", order: "desc" },
        };
        initTeamsShell();
      }
      await fetchTeams();
      return;
    }

    if (view === "goalies") {
      if (!state.goalies) {
        state.goalies = {
          tab: "overview",
          season: null,
          search: "",
          minGp: 1,
          page: 1,
          pageSize: 25,
          sort: { key: "goals_saved_above_expected", order: "desc" },
        };
        initGoaliesShell();
      }
      await fetchGoalies();
      return;
    }

    if (view === "teamanalysis") {
      if (!state.teamAnalysis) {
        state.teamAnalysis = {
          tab: "overview",
          playoffData: null,
          playoffQuery: { conference: "", q: "", sort: { key: "playoff_odds", order: "desc" } },
          impactQuery: { q: "", team: "", label: "", injured: "", page: 1, page_size: 25, sort: "est_points_swing", order: "desc" },
        };
        initTeamAnalysisShell();
      }
      await refreshTeamAnalysisTab();
      return;
    }

    if (view === "playoffs") {
      if (!state.playoffAnalysis) {
        state.playoffAnalysis = {
          tab: "overview",
          data: null,
          titleQuery: { conference: "", q: "", sort: { key: "title_odds", order: "desc" } },
          performerQuery: { type: "skater", q: "", team: "", page: 1, page_size: 25, sort: "clutch_score", order: "desc" },
        };
        initPlayoffShell();
      }
      await refreshPlayoffTab();
      return;
    }

    if (view === "models") {
      if (!state.meta) {
        $("#models-root").innerHTML = loadingHtml("Loading model validation…");
        return;
      }
      renderModels();
      return;
    }

    if (view === "data") {
      if (!state.data) {
        $("#data-root").innerHTML = loadingHtml("Loading source metadata…");
        try {
          state.data = await api("/api/data");
        } catch (err) {
          $("#data-root").innerHTML = errorHtml(err.message);
          return;
        }
      }
      renderData();
    }
  }

  function route() {
    const hash = location.hash.replace(/^#/, "") || "overview";
    const view = VIEW_META[hash] ? hash : "overview";
    $$(".nav-item").forEach((item) => item.classList.toggle("active", item.dataset.view === view));
    $$(".view").forEach((section) => { section.hidden = section.dataset.view !== view; });
    setViewHeader(view);
    closeMobileNav();
    window.scrollTo({ top: 0, behavior: "auto" });
    loadView(view);
  }

  async function init() {
    try {
      const [meta, overview] = await Promise.all([api("/api/meta"), api("/api/overview")]);
      state.meta = meta;
      state.overview = overview;
      const cutoff = meta.model && meta.model.current && meta.model.current.live_cutoff_date
        ? String(meta.model.current.live_cutoff_date).replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3")
        : fmtShortDate(meta.model && meta.model.built_at);
      $("#freshness-text").textContent = `Data ${cutoff || "loaded"}`;
      $("#side-model-built").textContent = fmtShortDate(meta.model && meta.model.built_at);
      $("#side-db-size").textContent = `${Object.keys(meta.counts || {}).length} tracked tables`;
    } catch (err) {
      $("#overview-root").innerHTML = errorHtml(err.message);
      $("#page-subtitle").textContent = "Could not connect to the local database API";
      return;
    }

    // Global listeners
    window.addEventListener("hashchange", route);
    $("#mobile-menu").addEventListener("click", () => document.body.classList.toggle("nav-open"));
    $("#drawer-close").addEventListener("click", closeDrawer);
    $("#drawer-backdrop").addEventListener("click", closeDrawer);
    $("#modal-close").addEventListener("click", closeModal);
    $("#modal-backdrop").addEventListener("click", closeModal);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        if (!$("#modal").hidden) closeModal();
        else if ($("#drawer").classList.contains("open")) closeDrawer();
        else { closeMobileNav(); hideSearchResults(); }
      }
    });

    const globalSearch = $("#global-search");
    globalSearch.addEventListener("input", (event) => runGlobalSearch(event.target.value));
    globalSearch.addEventListener("focus", (event) => {
      if (event.target.value.trim().length >= 2) runGlobalSearch(event.target.value);
    });

    document.addEventListener("click", (event) => {
      if (!event.target.closest(".global-search")) hideSearchResults();
      if (document.body.classList.contains("nav-open") && !event.target.closest(".sidebar") && !event.target.closest("#mobile-menu")) {
        closeMobileNav();
      }

      const preview = event.target.closest("[data-preview-url]");
      if (preview) {
        event.preventDefault();
        openPreview(preview.dataset.previewUrl, preview.dataset.previewTitle || "Preview", preview.dataset.previewExt || "");
        return;
      }

      const player = event.target.closest("[data-player-id]");
      if (player) {
        event.preventDefault();
        openPlayer(Number(player.dataset.playerId));
        return;
      }

      const prospect = event.target.closest("[data-prospect-pick]");
      if (prospect) {
        event.preventDefault();
        openProspect(Number(prospect.dataset.prospectPick));
        return;
      }

      const team = event.target.closest("[data-team-code]");
      if (team) {
        event.preventDefault();
        const season = team.dataset.teamSeason ? Number(team.dataset.teamSeason) : null;
        openTeam(team.dataset.teamCode, season);
        return;
      }
    });

    setupAutoUpdate();
    route();
  }

  function setupAutoUpdate() {
    const button = $("#update-now");
    if (!button) return;
    const initial = {
      model: state.meta && state.meta.model ? state.meta.model.built_at : null,
      team: state.meta && state.meta.team_analysis ? state.meta.team_analysis.built_at_utc : null,
      playoff: state.meta && state.meta.playoff_analysis ? state.meta.playoff_analysis.built_at_utc : null,
    };
    let polling = null;
    const stopPolling = () => {
      if (polling) {
        clearInterval(polling);
        polling = null;
      }
    };
    const setBusy = (busy, label) => {
      button.disabled = busy;
      button.textContent = busy ? (label || "Updating…") : "Update data";
    };
    const pollStatus = (reloadWhenDone) => {
      stopPolling();
      polling = setInterval(async () => {
        try {
          const status = await api("/api/update/status");
          if (status.running) {
            setBusy(true, "Updating…");
            return;
          }
          stopPolling();
          setBusy(false);
          if (status.state === "error" || status.error) {
            toast(`Update failed: ${status.error || "unknown error"}`);
            return;
          }
          if (reloadWhenDone) {
            toast(status.last_result && status.last_result.status === "unchanged" ? "Already up to date" : "Data updated — reloading");
            setTimeout(() => location.reload(), 700);
          } else if (status.last_status === "error") {
            toast(status.last_message || "Update failed");
          }
        } catch (_err) {
          stopPolling();
          setBusy(false);
        }
      }, 2500);
    };
    button.addEventListener("click", async () => {
      setBusy(true, "Checking…");
      try {
        const status = await apiPost("/api/update");
        if (status.running) {
          setBusy(true, "Updating…");
          pollStatus(true);
        } else {
          setBusy(false);
        }
      } catch (err) {
        setBusy(false);
        toast(`Update failed: ${err.message}`);
      }
    });
    api("/api/update/status").then((status) => {
      if (status.running) {
        setBusy(true, "Updating…");
        pollStatus(true);
      }
    }).catch(() => {});
    setInterval(async () => {
      try {
        const meta = await api("/api/meta");
        const nextModel = meta.model && meta.model.built_at;
        const nextTeam = meta.team_analysis && meta.team_analysis.built_at_utc;
        const nextPlayoff = meta.playoff_analysis && meta.playoff_analysis.built_at_utc;
        if ((initial.model && nextModel && nextModel !== initial.model) || (initial.team && nextTeam && nextTeam !== initial.team) || (initial.playoff && nextPlayoff && nextPlayoff !== initial.playoff)) {
          initial.model = nextModel;
          initial.team = nextTeam;
          initial.playoff = nextPlayoff;
          if (!document.body.classList.contains("drawer-open") && !document.body.classList.contains("modal-open")) {
            toast("New data available — refreshing");
            setTimeout(() => location.reload(), 900);
          }
        }
      } catch (_err) { /* local polling only */ }
    }, 45000);
  }

  init();
})();
