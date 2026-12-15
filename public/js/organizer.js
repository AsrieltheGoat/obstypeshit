(function () {
  'use strict';

  const {
    escapeHtml,
    formatScore,
    getTeamById,
    getMatchById,
    connectSSE,
    parseSong
  } = window.BoardCommon;

  let currentState = null;
  let sseConnected = false;
  let toastTimer = null;
  let overlaySongList = [];
  let overlaySongFiltered = [];
  let currentFormat = '1v1';

  // ======================= Element refs =======================
  const els = {
    ssePill: document.getElementById('ssePill'),
    ssePillText: document.getElementById('ssePillText'),
    syncPill: document.getElementById('syncPill'),
    syncPillText: document.getElementById('syncPillText'),
    modeSheetBtn: document.getElementById('modeSheetBtn'),
    modeManualBtn: document.getElementById('modeManualBtn'),
    sheetConfigForm: document.getElementById('sheetConfigForm'),
    sheetUrlInput: document.getElementById('sheetUrlInput'),
    pollIntervalSelect: document.getElementById('pollIntervalSelect'),
    syncNowBtn: document.getElementById('syncNowBtn'),
    openSheetLink: document.getElementById('openSheetLink'),
    lastSyncText: document.getElementById('lastSyncText'),
    lastChangeText: document.getElementById('lastChangeText'),
    tourneyStatusText: document.getElementById('tourneyStatusText'),
    currentFormatText: document.getElementById('currentFormatText'),
    format1v1Btn: document.getElementById('format1v1Btn'),
    format2v2Btn: document.getElementById('format2v2Btn'),
    formatNote: document.getElementById('formatNote'),
    brandMark: document.getElementById('brandMark'),
    brandSub: document.getElementById('brandSub'),
    alertStack: document.getElementById('alertStack'),
    tournamentTitleInput: document.getElementById('tournamentTitleInput'),
    tournamentTitleInput2v2: document.getElementById('tournamentTitleInput2v2'),
    sheetBody: document.getElementById('sheetBody'),
    sheetBody2v2: document.getElementById('sheetBody2v2'),
    sheetCard1v1: document.getElementById('sheetCard1v1'),
    sheetCard2v2: document.getElementById('sheetCard2v2'),
    editModeHint: document.getElementById('editModeHint'),
    clearScoresBtn: document.getElementById('clearScoresBtn'),
    resetAllBtn: document.getElementById('resetAllBtn'),
    spotlightSelect: document.getElementById('spotlightSelect'),
    spotlightGrid: document.getElementById('spotlightGrid'),
    saveSongsBtn: document.getElementById('saveSongsBtn'),
    applySongSumBtn: document.getElementById('applySongSumBtn'),
    toast: document.getElementById('toast'),
    tabBracket: document.getElementById('tabBracket'),
    tabSongControls: document.getElementById('tabSongControls'),
    tabSettings: document.getElementById('tabSettings'),
    tabpanelBracket: document.getElementById('tabpanel-bracket'),
    tabpanelSongControls: document.getElementById('tabpanel-song-controls'),
    tabpanelSettings: document.getElementById('tabpanel-settings'),
    overlayPlayerA: document.getElementById('overlayPlayerA'),
    overlayPlayerB: document.getElementById('overlayPlayerB'),
    overlayScoreA: document.getElementById('overlayScoreA'),
    overlayScoreB: document.getElementById('overlayScoreB'),
    overlayUpdateScores: document.getElementById('overlayUpdateScores'),
    overlaySwapPlayers: document.getElementById('overlaySwapPlayers'),
    overlayClearAll: document.getElementById('overlayClearAll'),
    overlaySong: document.getElementById('overlaySong'),
    overlaySongBtn: document.getElementById('overlaySongBtn'),
    overlaySongThumb: document.getElementById('overlaySongThumb'),
    overlaySongMeta: document.getElementById('overlaySongMeta'),
    overlaySongList: document.getElementById('overlaySongList'),
    overlaySongSearch: document.getElementById('overlaySongSearch'),
    overlaySongRows: document.getElementById('overlaySongRows'),
    overlayTournament: document.getElementById('overlayTournament'),
    overlayUpdateAll: document.getElementById('overlayUpdateAll'),
    reloadLists: document.getElementById('reloadLists'),
    settingsSheetConfigForm: document.getElementById('settingsSheetConfigForm'),
    settingsSheetUrlInput: document.getElementById('settingsSheetUrlInput'),
    settingsPollIntervalSelect: document.getElementById('settingsPollIntervalSelect'),
    settingsSyncNowBtn: document.getElementById('settingsSyncNowBtn'),
    settingsSyncMode: document.getElementById('settingsSyncMode'),
    settingsLastSync: document.getElementById('settingsLastSync'),
    settingsSyncStatus: document.getElementById('settingsSyncStatus'),
    reloadAllBtn: document.getElementById('reloadAllBtn'),
    bumpVersionBtn: document.getElementById('bumpVersionBtn'),
    previewSongName: document.getElementById('previewSongName'),
    previewSongArtist: document.getElementById('previewSongArtist'),
    previewSongLevel: document.getElementById('previewSongLevel'),
    previewSongLogo: document.getElementById('previewSongLogo'),
    previewJacketPlaceholder: document.getElementById('previewJacketPlaceholder'),
    previewJacketImg: document.getElementById('previewJacketImg'),
  };

  // ======================= Tabs =======================
  function showTab(tabId) {
    [els.tabBracket, els.tabSongControls, els.tabSettings].forEach(b => {
      b.classList.remove('active');
      b.setAttribute('aria-selected', 'false');
    });
    [els.tabpanelBracket, els.tabpanelSongControls, els.tabpanelSettings].forEach(p => {
      p.classList.remove('active');
    });

    const btn = document.getElementById('tab' + tabId.charAt(0).toUpperCase() + tabId.slice(1));
    const panel = document.getElementById('tabpanel-' + tabId);
    if (btn) {
      btn.classList.add('active');
      btn.setAttribute('aria-selected', 'true');
    }
    if (panel) panel.classList.add('active');
  }

  els.tabBracket.addEventListener('click', () => showTab('bracket'));
  els.tabSongControls.addEventListener('click', () => showTab('song-controls'));
  els.tabSettings.addEventListener('click', () => showTab('settings'));

  // ======================= Format Switching =======================
  function setFormat(fmt) {
    currentFormat = fmt;

    if (fmt === '1v1') {
      els.format1v1Btn.classList.add('active');
      els.format2v2Btn.classList.remove('active');
      els.sheetCard1v1.hidden = false;
      els.sheetCard2v2.hidden = true;
      els.brandMark.textContent = '1v1';
      els.brandSub.textContent = '16 Players · Single Elimination + Song Overlay Controls';
      els.formatNote.textContent = '1v1: 16 individual players, Round of 16 → Quarterfinal → Semifinal → Final → Champion';
      els.currentFormatText.textContent = '1v1';
      els.format1v1Btn.setAttribute('aria-pressed', 'true');
      els.format2v2Btn.setAttribute('aria-pressed', 'false');
    } else {
      els.format1v1Btn.classList.remove('active');
      els.format2v2Btn.classList.add('active');
      els.sheetCard1v1.hidden = true;
      els.sheetCard2v2.hidden = false;
      els.brandMark.textContent = '2v2';
      els.brandSub.textContent = '16 Players · 8 Teams · Single Elimination + Song Overlay Controls';
      els.formatNote.textContent = '2v2: 8 teams (2 players each), Quarterfinal → Semifinal → Final → Champion';
      els.currentFormatText.textContent = '2v2';
      els.format1v1Btn.setAttribute('aria-pressed', 'false');
      els.format2v2Btn.setAttribute('aria-pressed', 'true');
    }
  }

  els.format1v1Btn.addEventListener('click', async () => {
    if (currentFormat === '1v1') return;
    try {
      const updated = await apiPost('/api/tournament/update', { format: '1v1' });
      setFormat('1v1');
      renderAll(updated);
      showToast('Switched to 1v1 format — players kept');
    } catch (err) {
      showToast(err.message);
    }
  });

  els.format2v2Btn.addEventListener('click', async () => {
    if (currentFormat === '2v2') return;
    try {
      const updated = await apiPost('/api/tournament/update', { format: '2v2' });
      setFormat('2v2');
      renderAll(updated);
      showToast('Switched to 2v2 format — players kept');
    } catch (err) {
      showToast(err.message);
    }
  });

  // ======================= Utilities =======================
  function showToast(msg) {
    els.toast.textContent = msg;
    els.toast.classList.add('visible');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      els.toast.classList.remove('visible');
    }, 2400);
  }

  function formatTime(iso) {
    if (!iso) return '\u2014';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '\u2014';
    return d.toLocaleTimeString();
  }

  async function apiPost(url, body) {
    const resp = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.error || 'Request failed (' + resp.status + ')');
    }
    return data;
  }
  // ======================= Render: Bracket (leaderboard) =======================
  function renderTopStatus(state) {
    const ss = state.syncStatus || {};
    els.ssePill.className = "pill " + (sseConnected ? "live" : "error");
    els.ssePillText.textContent = sseConnected ? "Real-Time Stream: Connected" : "Real-Time Stream: Reconnecting";

    if (ss.mode === "sheet") {
      if (ss.status === "error") {
        els.syncPill.className = "pill error";
        els.syncPillText.textContent = "Google Sheet: Error";
      } else {
        els.syncPill.className = "pill live";
        els.syncPillText.textContent = "Google Sheet: Live Sync";
      }
    } else {
      els.syncPill.className = "pill manual";
      els.syncPillText.textContent = "Local Organizer Mode";
    }

    els.modeSheetBtn.classList.toggle("active", ss.mode === "sheet");
    els.modeManualBtn.classList.toggle("active", ss.mode === "manual");

    if (document.activeElement !== els.sheetUrlInput) {
      els.sheetUrlInput.value = ss.sheet_url || "";
    }
    els.pollIntervalSelect.value = String(ss.poll_interval_ms || 1500);
    els.openSheetLink.href = ss.sheet_url || "#";

    els.lastSyncText.textContent = formatTime(ss.lastSyncAt);
    els.lastChangeText.textContent = formatTime(ss.lastChangedAt);

    const statusLabel = {
      pending: "Pending",
      in_progress: "In Progress",
      complete: "Complete (Champion Crowned)"
    }[state.tournament?.status] || state.tournament?.status || "—";
    els.tourneyStatusText.textContent = statusLabel;

    const isManual = ss.mode === "manual";
    els.editModeHint.textContent = isManual
      ? "Editing enabled directly in yellow cells"
      : "Read-only mirror from Google Sheet (switch to Local Organizer Edit to type here)";
    els.clearScoresBtn.disabled = !isManual;
    els.resetAllBtn.disabled = !isManual;
    els.applySongSumBtn.disabled = !isManual;

    if (els.settingsSyncMode) els.settingsSyncMode.textContent = ss.mode === "sheet" ? "Sheet Live Sync" : "Local Manual";
    if (els.settingsLastSync) els.settingsLastSync.textContent = formatTime(ss.lastSyncAt);
    if (els.settingsSyncStatus) els.settingsSyncStatus.textContent = ss.status || (ss.mode === "manual" ? "manual" : "connecting");
  }
  function renderAlerts(state) {
    const items = [];
    const ss = state.syncStatus || {};

    if (ss.mode === "sheet" && ss.lastError) {
      items.push({ type: "error", text: "Google Sheet sync error: " + ss.lastError });
    }

    if (Array.isArray(ss.warnings)) {
      for (const w of ss.warnings) {
        items.push({ type: "warn", text: "Sheet cell warning — " + w });
      }
    }

    for (const m of state.matches || []) {
      if (m.stale_notice_a) {
        items.push({ type: "warn", text: m.stale_notice_a, matchId: m.id, side: "a", canConfirm: ss.mode === "sheet" && m.stale_a });
      }
      if (m.stale_notice_b) {
        items.push({ type: "warn", text: m.stale_notice_b, matchId: m.id, side: "b", canConfirm: ss.mode === "sheet" && m.stale_b });
      }
    }

    els.alertStack.innerHTML = items
      .map((item, idx) => {
        const actionBtn = item.matchId
          ? "<div class=\"form-row\">" +
            (item.canConfirm ? "<button type=\"button\" class=\"btn btn-sm\" data-confirm-stale=\"" + item.matchId + ":" + item.side + "\">Accept Current Participant</button>" : "") +
            "<button type=\"button\" class=\"btn btn-sm\" data-dismiss-stale=\"" + item.matchId + ":" + item.side + "\">Dismiss</button>" +
            "</div>" : "";
        return "<div class=\"alert " + (item.type === "error" ? "alert-error" : "alert-warn") + "\" data-alert-idx=\"" + idx + "\">" +
          "<span>" + escapeHtml(item.text) + "</span>" +
          actionBtn +
        "</div>";
      })
      .join("");
  }

  function renderCalcCell(match, state, opts) {
    opts = opts || {};
    var isChampion = opts.isChampion || false;
    if (!match) {
      return { cls: "is-pending", main: "TBD", badge: "Pending" };
    }
    if (match.status === "tie") {
      return { cls: "is-tie", main: "Tie", badge: "Tie — Edit Score" };
    }
    if (match.status === "complete" && match.winner_team_id) {
      const winner = getTeamById(state, match.winner_team_id);
      return {
        cls: isChampion ? "is-champion" : "",
        main: winner ? winner.display_name : "TBD",
        badge: isChampion ? "Champion" : "Winner"
      };
    }
    return { cls: "is-pending", main: "TBD", badge: "Pending" };
  }

  function yellowInputCell(opts) {
    var rowspan = opts.rowspan || 1;
    var kind = opts.kind;
    var teamId = opts.teamId || "";
    var slot = opts.slot || "";
    var matchId = opts.matchId || "";
    var side = opts.side || "";
    var value = opts.value || "";
    var placeholder = opts.placeholder || "";
    var isScore = opts.isScore || false;
    var isStale = opts.isStale || false;
    var isManual = opts.isManual || false;

    var cls = ["cell-yellow", isManual ? "" : "is-readonly", isStale ? "is-stale" : ""].filter(Boolean).join(" ");
    var attrs = ["data-kind=\"" + kind + "\"", teamId ? "data-team-id=\"" + teamId + "\"" : "", slot ? "data-slot=\"" + slot + "\"" : "", matchId ? "data-match-id=\"" + matchId + "\"" : "", side ? "data-side=\"" + side + "\"" : ""].filter(Boolean).join(" ");

    return "<td class=\"" + cls + "\" " + (rowspan > 1 ? "rowspan=\"" + rowspan + "\"" : "") + ">" +
      "<input type=\"text\" class=\"cell-input " + (isScore ? "cell-input-score" : "") + "\" value=\"" + escapeHtml(value) + "\" placeholder=\"" + escapeHtml(placeholder) + "\" " + (isManual ? "" : "readonly") + " " + attrs + " />" +
      "<span class=\"cell-inline-error\" aria-live=\"polite\"></span>" +
    "</td>";
  }
  // ======================= Render: 2v2 Bracket Table =======================
  function renderSheetTable(state) {
    const active = document.activeElement;
    if (currentFormat !== "2v2") {
      if (active && els.sheetBody2v2.contains(active) && active.tagName === "INPUT") {
        updateCalculatedCellsOnly(state);
      }
      return;
    }

    if (active && els.sheetBody.contains(active) && active.tagName === "INPUT") {
      updateCalculatedCellsOnly(state);
      return;
    }

    if (document.activeElement !== els.tournamentTitleInput) {
      els.tournamentTitleInput.value = state.tournament?.name || "SCORE BOARD";
    }
    if (els.tournamentTitleInput2v2 && document.activeElement !== els.tournamentTitleInput2v2) {
      els.tournamentTitleInput2v2.value = state.tournament?.name || "SCORE BOARD";
    }

    const isManual = (state.syncStatus && state.syncStatus.mode) === "manual";
    const qf1 = getMatchById(state, "qf_1");
    const qf2 = getMatchById(state, "qf_2");
    const qf3 = getMatchById(state, "qf_3");
    const qf4 = getMatchById(state, "qf_4");
    const sf1 = getMatchById(state, "sf_1");
    const sf2 = getMatchById(state, "sf_2");
    const fin = getMatchById(state, "final");

    const matchByTeamSlot = {
      0: { match: qf1, side: "a" },
      1: { match: qf1, side: "b" },
      2: { match: qf2, side: "a" },
      3: { match: qf2, side: "b" },
      4: { match: qf3, side: "a" },
      5: { match: qf3, side: "b" },
      6: { match: qf4, side: "a" },
      7: { match: qf4, side: "b" }
    };

    const qfWinnerMeta = {
      0: renderCalcCell(qf1, state),
      2: renderCalcCell(qf2, state),
      4: renderCalcCell(qf3, state),
      6: renderCalcCell(qf4, state)
    };

    const sfScoreMeta = {
      0: { match: sf1, side: "a" },
      2: { match: sf1, side: "b" },
      4: { match: sf2, side: "a" },
      6: { match: sf2, side: "b" }
    };

    const sfWinnerMeta = {
      0: renderCalcCell(sf1, state),
      4: renderCalcCell(sf2, state)
    };

    const finalScoreMeta = {
      0: { match: fin, side: "a" },
      4: { match: fin, side: "b" }
    };

    const championMeta = renderCalcCell(fin, state, { isChampion: true });

    let html = "";
    for (let teamIdx = 0; teamIdx < 8; teamIdx++) {
      const team = state.teams[teamIdx];
      const qfEntry = matchByTeamSlot[teamIdx];
      const qfScore = qfEntry.side === "a" ? qfEntry.match.score_a : qfEntry.match.score_b;

      html += "<tr>";
      html += yellowInputCell({
        kind: "player",
        teamId: team.id,
        slot: "1",
        value: team.player_1_name,
        placeholder: "Player " + (teamIdx * 2 + 1),
        isManual
      });

      html +=
        "<td class=\"cell-calc is-team\" rowspan=\"2\" data-calc-team=\"" + team.id + "\">" +
        "<span class=\"calc-main\">" + escapeHtml(team.display_name) + "</span>" +
        "<span class=\"calc-sub\">" + escapeHtml(team.short_name) + "</span>" +
        "</td>";

      html += yellowInputCell({
        rowspan: 2,
        kind: "score",
        matchId: qfEntry.match.id,
        side: qfEntry.side,
        value: qfScore === null ? "" : String(qfScore),
        placeholder: "—",
        isScore: true,
        isManual
      });

      if (teamIdx % 2 === 0) {
        const wMeta = qfWinnerMeta[teamIdx];
        const qfMatchId = "qf_" + (Math.floor(teamIdx / 2) + 1);
        html +=
          "<td class=\"cell-calc " + wMeta.cls + "\" rowspan=\"4\" data-calc-match=\"" + qfMatchId + "\">" +
          "<span class=\"calc-main\">" + escapeHtml(wMeta.main) + "</span>" +
          "<span class=\"calc-sub " + (wMeta.cls === "is-tie" ? "tie" : wMeta.cls === "" ? "winner" : "") + "\">" + escapeHtml(wMeta.badge) + "</span>" +
          "</td>";

        const sfEntry = sfScoreMeta[teamIdx];
        const sfScore = sfEntry.side === "a" ? sfEntry.match.score_a : sfEntry.match.score_b;
        const sfStale = sfEntry.side === "a" ? sfEntry.match.stale_a : sfEntry.match.stale_b;
        html += yellowInputCell({
          rowspan: 4,
          kind: "score",
          matchId: sfEntry.match.id,
          side: sfEntry.side,
          value: sfScore === null ? "" : String(sfScore),
          placeholder: "—",
          isScore: true,
          isStale: sfStale,
          isManual
        });
      }

      if (teamIdx % 4 === 0) {
        const sfWin = sfWinnerMeta[teamIdx];
        const sfMatchId = teamIdx === 0 ? "sf_1" : "sf_2";
        html +=
          "<td class=\"cell-calc " + sfWin.cls + "\" rowspan=\"8\" data-calc-match=\"" + sfMatchId + "\">" +
          "<span class=\"calc-main\">" + escapeHtml(sfWin.main) + "</span>" +
          "<span class=\"calc-sub " + (sfWin.cls === "is-tie" ? "tie" : sfWin.cls === "" ? "winner" : "") + "\">" + escapeHtml(sfWin.badge) + "</span>" +
          "</td>";

        const finEntry = finalScoreMeta[teamIdx];
        const finScore = finEntry.side === "a" ? finEntry.match.score_a : finEntry.match.score_b;
        const finStale = finEntry.side === "a" ? finEntry.match.stale_a : finEntry.match.stale_b;
        html += yellowInputCell({
          rowspan: 8,
          kind: "score",
          matchId: finEntry.match.id,
          side: finEntry.side,
          value: finScore === null ? "" : String(finScore),
          placeholder: "—",
          isScore: true,
          isStale: finStale,
          isManual
        });
      }

      if (teamIdx === 0) {
        html +=
          "<td class=\"cell-calc " + championMeta.cls + "\" rowspan=\"16\" data-calc-match=\"final\">" +
          "<span class=\"calc-main\">" + escapeHtml(championMeta.main) + "</span>" +
          "<span class=\"calc-sub " + (championMeta.cls === "is-tie" ? "tie" : championMeta.cls === "is-champion" ? "champion" : "") + "\">" + escapeHtml(championMeta.badge) + "</span>" +
          "</td>";
      }

      html += "</tr>";

      html += "<tr>";
      html += yellowInputCell({
        kind: "player",
        teamId: team.id,
        slot: "2",
        value: team.player_2_name,
        placeholder: "Player " + (teamIdx * 2 + 2),
        isManual
      });
      html += "</tr>";
    }

    els.sheetBody.innerHTML = html;
    if (els.sheetBody2v2) els.sheetBody2v2.innerHTML = html;
  }

  function updateCalculatedCellsOnly(state) {
    for (const team of state.teams || []) {
      const cell = els.sheetBody.querySelector("[data-calc-team=\"" + team.id + "\"]");
      if (cell) {
        cell.querySelector(".calc-main").textContent = team.display_name;
      }
    }
    for (const m of state.matches || []) {
      const cell = els.sheetBody.querySelector("[data-calc-match=\"" + m.id + "\"]");
      if (!cell) continue;
      const meta = renderCalcCell(m, state, { isChampion: m.id === "final" });
      cell.className = "cell-calc " + meta.cls;
      cell.querySelector(".calc-main").textContent = meta.main;
      const sub = cell.querySelector(".calc-sub");
      sub.textContent = meta.badge;
      sub.className = "calc-sub " + (meta.cls === "is-tie" ? "tie" : meta.cls === "is-champion" ? "champion" : meta.cls === "" ? "winner" : "");
    }
  }
  // ======================= Render: 1v1 Bracket Table =======================
  function playerLabel(state, playerId) {
    if (!playerId) return "TBD";
    const players = state.players || [];
    const p = players.find((pl) => pl.id === playerId) || null;
    if (!p) return "TBD";
    return p.display_name || p.name || "Player " + (p.seed || playerId);
  }

  function renderSheetTable1v1(state) {
    const active = document.activeElement;
    if (currentFormat !== "1v1") {
      if (active && els.sheetBody.contains(active) && active.tagName === "INPUT") {
        updateCalculatedCells1v1(state);
      }
      return;
    }

    if (active && els.sheetBody.contains(active) && active.tagName === "INPUT") {
      updateCalculatedCells1v1(state);
      return;
    }

    if (document.activeElement !== els.tournamentTitleInput) {
      els.tournamentTitleInput.value = state.tournament?.name || "SCORE BOARD";
    }

    const isManual = (state.syncStatus && state.syncStatus.mode) === "manual";
    const matches = state.matches || [];
    const getMatch = (id) => matches.find((m) => m.id === id) || null;

    const r16 = [];
    for (let i = 1; i <= 8; i++) r16.push(getMatch("r16_" + i));
    const qf1 = getMatch("qf_1");
    const qf2 = getMatch("qf_2");
    const qf3 = getMatch("qf_3");
    const qf4 = getMatch("qf_4");
    const sf1 = getMatch("sf_1");
    const sf2 = getMatch("sf_2");
    const fin = getMatch("final");

    const qfMatches = [qf1, qf2, qf3, qf4];
    const qfWinnerMeta = qfMatches.map((m) => renderCalcCell(m, state));
    const sfWinnerMeta = [renderCalcCell(sf1, state), renderCalcCell(sf2, state)];
    const championMeta = renderCalcCell(fin, state, { isChampion: true });

    const qfScoreMeta = [
      { match: sf1, side: "a" },
      { match: sf1, side: "b" },
      { match: sf2, side: "a" },
      { match: sf2, side: "b" },
    ];
    const finalScoreMeta = [
      { match: fin, side: "a" },
      { match: fin, side: "b" },
    ];

    let html = "";
    for (let i = 0; i < 8; i++) {
      const m = r16[i];
      const pA = m ? m.participant_a_id : null;
      const pB = m ? m.participant_b_id : null;
      const scoreA = m && m.score_a !== null && m.score_a !== undefined ? String(m.score_a) : "";
      const scoreB = m && m.score_b !== null && m.score_b !== undefined ? String(m.score_b) : "";

      html += "<tr>";
      html += yellowInputCell({
        kind: "player",
        teamId: pA || "",
        slot: "1",
        matchId: m ? m.id : "",
        side: "a",
        value: pA ? playerLabel(state, pA) : "",
        placeholder: "Player " + (i * 2 + 1),
        isManual,
      });
      html += yellowInputCell({
        kind: "player",
        teamId: pB || "",
        slot: "2",
        matchId: m ? m.id : "",
        side: "b",
        value: pB ? playerLabel(state, pB) : "",
        placeholder: "Player " + (i * 2 + 2),
        isManual,
      });

      if (i % 2 === 0) {
        const qfIdx = Math.floor(i / 2);
        const qf = qfMatches[qfIdx];
        const qfScore = qf ? (qfIdx % 2 === 0 ? qf.score_a : qf.score_b) : null;
        const qfStale = qf ? (qfIdx % 2 === 0 ? qf.stale_a : qf.stale_b) : false;

        html +=
          "<td class=\"cell-calc " + qfWinnerMeta[qfIdx].cls + "\" rowspan=\"2\" data-calc-match=\"" + (qf ? qf.id : "") + "\">" +
          "<span class=\"calc-main\">" + escapeHtml(qfWinnerMeta[qfIdx].main) + "</span>" +
          "<span class=\"calc-sub " + (qfWinnerMeta[qfIdx].cls === "is-tie" ? "tie" : qfWinnerMeta[qfIdx].cls === "" ? "winner" : "") + "\">" + escapeHtml(qfWinnerMeta[qfIdx].badge) + "</span>" +
          "</td>";

        html += yellowInputCell({
          rowspan: 2,
          kind: "score",
          matchId: qf ? qf.id : "",
          side: qfIdx % 2 === 0 ? "a" : "b",
          value: qfScore === null ? "" : String(qfScore),
          placeholder: "—",
          isScore: true,
          isStale: qfStale,
          isManual,
        });
      }

      if (i % 4 === 0) {
        const sfIdx = i === 0 ? 0 : 1;
        const sf = sfIdx === 0 ? sf1 : sf2;
        const sfScore = sfIdx === 0 ? sf.score_a : sf.score_b;
        const sfStale = sfIdx === 0 ? sf.stale_a : sf.stale_b;

        html +=
          "<td class=\"cell-calc " + sfWinnerMeta[sfIdx].cls + "\" rowspan=\"4\" data-calc-match=\"" + (sf ? sf.id : "") + "\">" +
          "<span class=\"calc-main\">" + escapeHtml(sfWinnerMeta[sfIdx].main) + "</span>" +
          "<span class=\"calc-sub " + (sfWinnerMeta[sfIdx].cls === "is-tie" ? "tie" : sfWinnerMeta[sfIdx].cls === "" ? "winner" : "") + "\">" + escapeHtml(sfWinnerMeta[sfIdx].badge) + "</span>" +
          "</td>";

        html += yellowInputCell({
          rowspan: 4,
          kind: "score",
          matchId: sf ? sf.id : "",
          side: sfIdx === 0 ? "a" : "b",
          value: sfScore === null ? "" : String(sfScore),
          placeholder: "—",
          isScore: true,
          isStale: sfStale,
          isManual,
        });
      }

      if (i === 0) {
        html +=
          "<td class=\"cell-calc " + championMeta.cls + "\" rowspan=\"8\" data-calc-match=\"final\">" +
          "<span class=\"calc-main\">" + escapeHtml(championMeta.main) + "</span>" +
          "<span class=\"calc-sub " + (championMeta.cls === "is-tie" ? "tie" : championMeta.cls === "is-champion" ? "champion" : "") + "\">" + escapeHtml(championMeta.badge) + "</span>" +
          "</td>";
      }

      html += "</tr>";
    }

    els.sheetBody.innerHTML = html;
  }

  function updateCalculatedCells1v1(state) {
    const matches = state.matches || [];
    for (const m of matches) {
      const cell = els.sheetBody.querySelector("[data-calc-match=\"" + m.id + "\"]");
      if (!cell) continue;
      const meta = renderCalcCell(m, state, { isChampion: m.id === "final" });
      cell.className = "cell-calc " + meta.cls;
      cell.querySelector(".calc-main").textContent = meta.main;
      const sub = cell.querySelector(".calc-sub");
      sub.textContent = meta.badge;
      sub.className = "calc-sub " + (meta.cls === "is-tie" ? "tie" : meta.cls === "is-champion" ? "champion" : meta.cls === "" ? "winner" : "");
    }
  }

  // ======================= Render: All =======================
  function renderAll(state) {
    currentState = state;
    renderTopStatus(state);
    renderAlerts(state);
    renderSheetTable(state);
    renderSheetTable1v1(state);
    renderSpotlightEditor(state);
  }
  // ======================= Render: Song Overlay Controls =======================
  async function loadNames() {
    try {
      const names = await (await fetch("/api/names", { cache: "no-store" })).json();
      const list = document.getElementById("namesList");
      list.innerHTML = "";
      names.forEach(n => list.appendChild(new Option(n, n)));
    } catch (e) { /* names are optional; inputs stay free-text */ }
  }

  async function loadOverlaySongList() {
    loadNames(); // reloaded alongside songs so "Reload txt files" refreshes both
    try {
      const songsResp = await fetch("/api/songs", { cache: "no-store" });
      if (songsResp.ok) {
        overlaySongList = await songsResp.json();
      } else {
        overlaySongList = [];
      }
    } catch (e) {
      overlaySongList = [];
    }
    overlaySongFiltered = overlaySongList;
    renderOverlaySongList();
  }

  function renderOverlaySongList() {
    const rows = overlaySongFiltered.map(s => {
      const jacketHtml = s.jacket
        ? "<img class=\"thumb\" src=\"/jacket/" + escapeHtml(s.sid) + ".png\" loading=\"lazy\" alt=\"\">"
        : "<div class=\"ph\">♪</div>";
      const meta = "<div class=\"meta\"><div class=\"t\">" + escapeHtml(s.name) + "</div>" + (s.artist ? "<small>" + escapeHtml(s.artist) + "</small>" : "") + "</div>";
      const badge = s.type ? "<span class=\"badge " + s.type.toLowerCase() + "\">" + escapeHtml(s.type) + "</span>" : "";
      const level = s.level ? "<span class=\"lv\">" + escapeHtml(s.level) + "</span>" : "";
      return "<div class=\"song-row\" data-v=\"" + escapeHtml(s.raw) + "\" data-s=\"" + escapeHtml(s.raw.toLowerCase()) + "\" onclick=\"pickOverlaySong(this)\">" +
        jacketHtml + meta + badge + level +
      "</div>";
    }).join("");
    els.overlaySongRows.innerHTML = rows;
  }

  window.filterOverlaySongs = function () {
    const q = els.overlaySongSearch.value.toLowerCase();
    overlaySongFiltered = overlaySongList.filter(s => s.raw.toLowerCase().includes(q));
    renderOverlaySongList();
  };

  window.pickOverlaySong = function (el) {
    els.overlaySong.value = el.dataset.v;
    const name = el.querySelector(".t")?.textContent || el.dataset.v;
    const meta = el.querySelector("small")?.textContent || "";
    const typeEl = el.querySelector(".badge");
    const levelEl = el.querySelector(".lv");

    els.overlaySongBtn.innerHTML = "";
    const thumb = document.createElement("div");
    thumb.className = "ph";
    thumb.textContent = "♪";
    const metaDiv = document.createElement("div");
    metaDiv.className = "meta";
    metaDiv.style.flex = "1";
    metaDiv.innerHTML = "<div class=\"t\">" + escapeHtml(name) + "</div>" + (meta ? "<small>" + escapeHtml(meta) + "</small>" : "");
    els.overlaySongBtn.appendChild(thumb);
    els.overlaySongBtn.appendChild(metaDiv);

    const typeBadge = typeEl ? typeEl.className + " " + escapeHtml(typeEl.textContent) : "";
    const levelBadge = levelEl ? "<span class=\"lv\">" + escapeHtml(levelEl.textContent) + "</span>" : "";
    els.overlaySongMeta.innerHTML = typeBadge + " " + levelBadge;

    document.querySelectorAll(".song-row.sel").forEach(r => r.classList.remove("sel"));
    el.classList.add("sel");
    els.overlaySongList.hidden = true;
  };

  window.toggleOverlaySongs = function () {
    const l = els.overlaySongList;
    l.hidden = !l.hidden;
    if (!l.hidden) {
      els.overlaySongSearch.value = "";
      filterOverlaySongs();
      els.overlaySongSearch.focus();
    }
  };

  document.addEventListener("click", e => {
    if (!els.songWrap.contains(e.target)) {
      els.overlaySongList.hidden = true;
    }
  });

  function updatePreviewFromState(state) {
    const name = state.song || "";
    const parsed = parseSong(name);
    if (parsed.name) {
      els.previewSongName.textContent = parsed.name;
      els.previewSongArtist.textContent = parsed.artist || "";
      els.previewSongLevel.textContent = parsed.level || "—";
      const typeUpper = (parsed.type || "").toUpperCase();
      els.previewSongLogo.src = typeUpper === "DX" ? "https://maimaidx-eng.com/maimai-mobile/img/music_dx.png" : "https://maimaidx-eng.com/maimai-mobile/img/music_standard.png";
      els.previewSongLogo.style.display = "block";
      if (parsed.sid) {
        const img = new Image();
        img.onload = () => {
          els.previewJacketPlaceholder.style.display = "none";
          els.previewJacketImg.src = "/jacket/" + parsed.sid + ".png";
          els.previewJacketImg.style.display = "block";
        };
        img.onerror = () => {
          els.previewJacketPlaceholder.style.display = "flex";
          els.previewJacketImg.style.display = "none";
        };
        img.src = "/jacket/" + parsed.sid + ".png";
      } else {
        els.previewJacketPlaceholder.style.display = "flex";
        els.previewJacketImg.style.display = "none";
      }
    } else {
      els.previewSongName.textContent = "— no song —";
      els.previewSongArtist.textContent = "";
      els.previewSongLevel.textContent = "—";
      els.previewSongLogo.style.display = "none";
      els.previewJacketPlaceholder.style.display = "flex";
      els.previewJacketImg.style.display = "none";
    }
  }
  // ======================= Render: Spotlight Editor =======================
  function renderSpotlightEditor(state) {
    const spotlightId = state.tournament?.spotlight_match_id || "qf_1";
    els.spotlightSelect.value = spotlightId;

    const active = document.activeElement;
    if (active && els.spotlightGrid.contains(active)) {
      return;
    }

    const match = getMatchById(state, spotlightId) || state.matches?.[0];
    const teamA = getTeamById(state, match.participant_a_id);
    const teamB = getTeamById(state, match.participant_b_id);
    const labelA = teamA ? teamA.short_name : "Side A";
    const labelB = teamB ? teamB.short_name : "Side B";

    const songs = Array.isArray(match.songs) ? match.songs : [
      { title: "Song #1", jacket_url: "", score_a: null, score_b: null },
      { title: "Song #2", jacket_url: "", score_a: null, score_b: null },
      { title: "Song #3", jacket_url: "", score_a: null, score_b: null }
    ];

    els.spotlightGrid.innerHTML = songs
      .map((song, idx) => "
        <div class=\"song-box\" data-song-idx=\"" + idx + "\">
          <div class=\"song-box-title\">Track #" + (idx + 1) + "</div>
          <div>
            <label class=\"field-label\">Song Title</label>
            <input type=\"text\" class=\"input-dark\" style=\"width:100%;\" data-song-field=\"title\" value=\"" + escapeHtml(song.title || "Song #" + (idx + 1)) + "\" />
          </div>
          <div>
            <label class=\"field-label\">Jacket Image URL (optional)</label>
            <input type=\"url\" class=\"input-dark\" style=\"width:100%;\" data-song-field=\"jacket_url\" placeholder=\"https://...\" value=\"" + escapeHtml(song.jacket_url || "") + "\" />
          </div>
          <div class=\"song-scores\">
            <div>
              <label class=\"field-label\">" + escapeHtml(labelA) + " Score</label>
              <input type=\"text\" class=\"input-dark\" style=\"width:100%;\" data-song-field=\"score_a\" placeholder=\"0\" value=\"" + (song.score_a === null || song.score_a === undefined ? "" : escapeHtml(String(song.score_a))) + "\" />
            </div>
            <div>
              <label class=\"field-label\">" + escapeHtml(labelB) + " Score</label>
              <input type=\"text\" class=\"input-dark\" style=\"width:100%;\" data-song-field=\"score_b\" placeholder=\"0\" value=\"" + (song.score_b === null || song.score_b === undefined ? "" : escapeHtml(String(song.score_b))) + "\" />
            </div>
          </div>
        </div>
      ")
      .join("");
  }

  // ======================= Event listeners: Bracket =======================
  els.modeSheetBtn.addEventListener("click", async () => {
    try {
      const updated = await apiPost("/api/sync/config", { mode: "sheet", syncNow: true });
      renderAll(updated);
      showToast("Switched to Google Sheet Live Sync");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.modeManualBtn.addEventListener("click", async () => {
    try {
      const updated = await apiPost("/api/sync/config", { mode: "manual" });
      renderAll(updated);
      showToast("Switched to Local Organizer Edit Mode");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.sheetConfigForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const updated = await apiPost("/api/sync/config", {
        mode: "sheet",
        sheet_url: els.sheetUrlInput.value,
        poll_interval_ms: Number(els.pollIntervalSelect.value),
        syncNow: true
      });
      renderAll(updated);
      showToast("Google Sheet settings saved & synced");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.syncNowBtn.addEventListener("click", async () => {
    try {
      const updated = await apiPost("/api/sync/config", { mode: "sheet", syncNow: true });
      renderAll(updated);
      if (updated.syncResult && !updated.syncResult.ok) {
        showToast(updated.syncResult.error);
      } else {
        showToast("Synced from Google Sheet");
      }
    } catch (err) {
      showToast(err.message);
    }
  });

  els.tournamentTitleInput.addEventListener("change", async () => {
    try {
      const updated = await apiPost("/api/tournament/update", {
        tournament_name: els.tournamentTitleInput.value
      });
      renderAll(updated);
      showToast("Tournament title updated");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.tournamentTitleInput2v2?.addEventListener("change", async () => {
    try {
      const updated = await apiPost("/api/tournament/update", {
        tournament_name: els.tournamentTitleInput2v2.value
      });
      renderAll(updated);
      showToast("Tournament title updated");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.sheetBody.addEventListener("click", async (e) => {
    const input = e.target.closest("input.cell-input");
    if (!input) return;
    if (input.hasAttribute("readonly")) {
      showToast("Currently in Google Sheet Live Sync. Click \"Local Organizer Edit\" above to edit cells directly.");
    }
  });

  els.sheetBody.addEventListener("change", async (e) => {
    const input = e.target.closest("input.cell-input");
    if (!input || input.hasAttribute("readonly")) return;

    const td = input.closest("td");
    const errSpan = td.querySelector(".cell-inline-error");
    const kind = input.dataset.kind;

    try {
      let updated;
      if (kind === "player") {
        updated = await apiPost("/api/tournament/update", {
          player: {
            teamId: input.dataset.teamId,
            slot: Number(input.dataset.slot),
            name: input.value
          }
        });
      } else if (kind === "score") {
        updated = await apiPost("/api/tournament/update", {
          score: {
            matchId: input.dataset.matchId,
            side: input.dataset.side,
            value: input.value
          }
        });
      }
      td.classList.remove("has-error");
      if (errSpan) errSpan.textContent = "";
      if (updated) renderAll(updated);
    } catch (err) {
      td.classList.add("has-error");
      if (errSpan) errSpan.textContent = err.message;
      showToast(err.message);
    }
  });

  els.alertStack.addEventListener("click", async (e) => {
    const confirmBtn = e.target.closest("[data-confirm-stale]");
    const dismissBtn = e.target.closest("[data-dismiss-stale]");
    const target = confirmBtn || dismissBtn;
    if (!target) return;

    const val = confirmBtn ? confirmBtn.dataset.confirmStale : dismissBtn.dataset.dismissStale;
    const [matchId, side] = val.split(":");
    try {
      const updated = await apiPost("/api/tournament/update", {
        clearNotice: {
          matchId,
          side,
          confirmCurrent: Boolean(confirmBtn)
        }
      });
      renderAll(updated);
    } catch (err) {
      showToast(err.message);
    }
  });

  els.clearScoresBtn.addEventListener("click", async () => {
    try {
      const updated = await apiPost("/api/tournament/reset", { keepPlayers: true });
      renderAll(updated);
      showToast("All match scores cleared (players kept)");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.resetAllBtn.addEventListener("click", async () => {
    try {
      const updated = await apiPost("/api/tournament/reset", { keepPlayers: false });
      renderAll(updated);
      showToast("Tournament board reset");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.spotlightSelect.addEventListener("change", async () => {
    try {
      const updated = await apiPost("/api/tournament/update", {
        spotlight_match_id: els.spotlightSelect.value
      });
      renderAll(updated);
      showToast("Spotlighted " + els.spotlightSelect.options[els.spotlightSelect.selectedIndex].text);
    } catch (err) {
      showToast(err.message);
    }
  });

  async function submitSongs(applyTotal) {
    if (!currentState) return;
    const matchId = els.spotlightSelect.value;
    const boxes = Array.from(els.spotlightGrid.querySelectorAll(".song-box"));
    const songs = boxes.map((box) => ({
      title: box.querySelector("[data-song-field=\"title\"]").value,
      jacket_url: box.querySelector("[data-song-field=\"jacket_url\"]").value,
      score_a: box.querySelector("[data-song-field=\"score_a\"]").value,
      score_b: box.querySelector("[data-song-field=\"score_b\"]").value
    }));
    try {
      const updated = await apiPost("/api/tournament/update", {
        songsUpdate: { matchId, songs, applyTotal }
      });
      renderAll(updated);
      showToast(applyTotal ? "Song sum applied to match score" : "Song breakdown saved");
    } catch (err) {
      showToast(err.message);
    }
  }

  els.saveSongsBtn.addEventListener("click", () => submitSongs(false));
  els.applySongSumBtn.addEventListener("click", () => submitSongs(true));

  document.querySelectorAll("[data-copy-path]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const fullUrl = window.location.origin + btn.dataset.copyPath;
      try {
        await navigator.clipboard.writeText(fullUrl);
        showToast("Copied: " + fullUrl);
      } catch {
        showToast(fullUrl);
      }
    });
  });
  // ======================= Event listeners: Song Overlay Controls =======================
  els.overlayUpdateScores.addEventListener("click", async () => {
    try {
      const updated = await apiPost("/api/set", {
        a: els.overlayPlayerA.value,
        b: els.overlayPlayerB.value,
        score_a: els.overlayScoreA.value,
        score_b: els.overlayScoreB.value
      });
      renderAll(updated);
      updatePreviewFromState(updated);
      showToast("Overlay players & scores updated");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.overlaySwapPlayers.addEventListener("click", async () => {
    const aVal = els.overlayPlayerA.value;
    const bVal = els.overlayPlayerB.value;
    els.overlayPlayerA.value = bVal;
    els.overlayPlayerB.value = aVal;
    try {
      const updated = await apiPost("/api/set", {
        a: els.overlayPlayerA.value,
        b: els.overlayPlayerB.value
      });
      renderAll(updated);
      updatePreviewFromState(updated);
      showToast("Players swapped");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.overlayClearAll.addEventListener("click", async () => {
    els.overlayPlayerA.value = "";
    els.overlayPlayerB.value = "";
    els.overlayScoreA.value = "0.00";
    els.overlayScoreB.value = "0.00";
    try {
      const updated = await apiPost("/api/set", {
        a: "", b: "", song: "", tournament: "", score_a: 0, score_b: 0
      });
      renderAll(updated);
      updatePreviewFromState(updated);
      showToast("Overlay state cleared");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.overlayUpdateAll.addEventListener("click", async () => {
    try {
      const updated = await apiPost("/api/set", {
        a: els.overlayPlayerA.value,
        b: els.overlayPlayerB.value,
        song: els.overlaySong.value,
        tournament: els.overlayTournament.value,
        score_a: els.overlayScoreA.value,
        score_b: els.overlayScoreB.value
      });
      renderAll(updated);
      updatePreviewFromState(updated);
      showToast("All overlay state updated");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.reloadLists.addEventListener("click", async () => {
    try {
      await apiPost("/api/reload");
      await loadOverlaySongList();
      showToast("Song lists reloaded");
    } catch (err) {
      showToast(err.message);
    }
  });

  // ======================= Event listeners: Settings =======================
  els.settingsSheetConfigForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const updated = await apiPost("/api/sync/config", {
        mode: "sheet",
        sheet_url: els.settingsSheetUrlInput.value,
        poll_interval_ms: Number(els.settingsPollIntervalSelect.value),
        syncNow: true
      });
      renderAll(updated);
      showToast("Sheet settings saved");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.settingsSyncNowBtn.addEventListener("click", async () => {
    try {
      const updated = await apiPost("/api/sync/config", { mode: "sheet", syncNow: true });
      renderAll(updated);
      showToast("Synced from Google Sheet");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.reloadAllBtn.addEventListener("click", async () => {
    try {
      await apiPost("/api/reload");
      await loadOverlaySongList();
      showToast("All files reloaded");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.bumpVersionBtn.addEventListener("click", async () => {
    try {
      await apiPost("/api/reload");
      showToast("Version bumped — overlays will reload");
    } catch (err) {
      showToast(err.message);
    }
  });

  // ======================= SSE =======================
  connectSSE(
    (state) => renderAll(state),
    (connected) => {
      sseConnected = connected;
      if (currentState) renderTopStatus(currentState);
    }
  );

  // ======================= Init =======================
  loadOverlaySongList();
})();
