(function () {
  'use strict';

  const {
    escapeHtml,
    formatScore,
    getTeamById,
    getMatchById,
    connectSSE,
    getQueryParam,
    isTransparentMode
  } = window.BoardCommon;

  if (isTransparentMode()) {
    document.body.classList.add('transparent');
  }
  if (getQueryParam('hud') === '0') {
    const hud = document.getElementById('liveHud');
    if (hud) hud.style.display = 'none';
  }

  const els = {
    obsTitle: document.getElementById('obsTitle'),
    liveHud: document.getElementById('liveHud'),
    liveHudText: document.getElementById('liveHudText'),
    bracketWrap: document.getElementById('bracketWrap'),
    connectorSvg: document.getElementById('connectorSvg'),
    championCard: document.getElementById('championCard')
  };

  let latestState = null;
  let prevSignatures = {};

  function buildTeamRow(teamId, score, isStale, match, state, slotSide) {
    const team = getTeamById(state, teamId);
    const isComplete = match.status === 'complete';
    const isTie = match.status === 'tie';
    const isWinner = isComplete && teamId && match.winner_team_id === teamId;
    const isEliminated = isComplete && teamId && match.winner_team_id !== teamId;

    const rowClasses = ['team-row'];
    if (isWinner) rowClasses.push('is-winner');
    if (isEliminated) rowClasses.push('is-eliminated');
    if (isTie) rowClasses.push('is-tie');

    let primaryName = 'TBD';
    let subPlayers = 'Awaiting winner';
    let seedTag = slotSide === 'a' ? 'A' : 'B';

    if (team) {
      seedTag = `T${team.seed}`;
      primaryName = team.display_name;
      const p1 = team.player_1_name || '';
      const p2 = team.player_2_name || '';
      if (p1 && p2) {
        subPlayers = `${p1} · ${p2}`;
        primaryName = `${team.short_name} — ${p1} & ${p2}`;
      } else if (p1 || p2) {
        subPlayers = `${p1 || 'TBD'} · ${p2 || 'TBD'}`;
      } else {
        subPlayers = 'Player 1 & Player 2 TBD';
      }
    }

    const hasScore = score !== null && score !== undefined && !isStale;
    const scoreText = isStale ? 'STALE' : hasScore ? formatScore(score) : '—';

    return `
      <div class="${rowClasses.join(' ')}" data-slot="${slotSide}">
        <div class="team-info">
          <div class="team-label-line">
            <span class="seed-badge">${escapeHtml(seedTag)}</span>
            <span class="team-name">${escapeHtml(team ? team.display_name : 'TBD')}</span>
          </div>
          <div class="team-players">${escapeHtml(team ? `${team.short_name} · ${subPlayers}` : 'Awaiting previous match')}</div>
        </div>
        <div class="team-score ${hasScore ? '' : 'is-blank'}">${escapeHtml(scoreText)}</div>
      </div>
    `;
  }

  function renderMatchCard(match, state) {
    const el = document.getElementById(`card-${match.id}`);
    if (!el) return;

    const sig = JSON.stringify([
      match.participant_a_id,
      match.participant_b_id,
      match.score_a,
      match.score_b,
      match.status,
      match.winner_team_id,
      match.stale_a,
      match.stale_b,
      getTeamById(state, match.participant_a_id)?.display_name,
      getTeamById(state, match.participant_b_id)?.display_name
    ]);

    const changed = prevSignatures[match.id] && prevSignatures[match.id] !== sig;
    prevSignatures[match.id] = sig;

    const tagClass = match.status === 'complete' ? 'complete' : match.status === 'tie' ? 'tie' : 'pending';
    const tagText = match.status === 'complete' ? 'COMPLETE' : match.status === 'tie' ? 'TIE' : 'PENDING';

    el.className = `match-card status-${match.status}${changed ? ' is-updated' : ''}`;
    el.innerHTML = `
      <div class="match-meta">
        <span>${escapeHtml(match.label)}</span>
        <span class="state-tag ${tagClass}">${tagText}</span>
      </div>
      ${buildTeamRow(match.participant_a_id, match.score_a, match.stale_a, match, state, 'a')}
      ${buildTeamRow(match.participant_b_id, match.score_b, match.stale_b, match, state, 'b')}
    `;
  }

  function renderChampion(state) {
    const finalMatch = getMatchById(state, 'final');
    const champ = state.tournament.champion_team_id
      ? getTeamById(state, state.tournament.champion_team_id)
      : null;

    let statusText = 'Awaiting Final Result';
    let cardCls = 'champion-card';
    let teamTitle = 'TBD';
    let playersText = 'Tournament Winner';

    if (finalMatch && finalMatch.status === 'tie') {
      cardCls += ' is-tie';
      teamTitle = 'Tie';
      playersText = 'Final Tied — Score Update Required';
      statusText = 'TIE';
    } else if (champ) {
      cardCls += ' is-crowned';
      teamTitle = champ.display_name;
      const p1 = champ.player_1_name || 'Player 1 TBD';
      const p2 = champ.player_2_name || 'Player 2 TBD';
      playersText = `${champ.short_name} · ${p1} & ${p2}`;
      statusText = 'CHAMPION';
    }

    els.championCard.className = cardCls;
    els.championCard.innerHTML = `
      <div class="trophy-icon" aria-hidden="true">🏆</div>
      <div class="champion-kicker">2v2 Champion</div>
      <div class="champion-team">${escapeHtml(teamTitle)}</div>
      <div class="champion-players">${escapeHtml(playersText)}</div>
      <div class="champion-status">${escapeHtml(statusText)}</div>
    `;
  }

  function drawConnectors() {
    if (!latestState) return;
    const wrapRect = els.bracketWrap.getBoundingClientRect();
    if (wrapRect.width === 0 || wrapRect.height === 0) return;

    const cardRect = (id) => {
      const node = document.getElementById(id);
      if (!node) return null;
      const r = node.getBoundingClientRect();
      return {
        left: r.left - wrapRect.left,
        right: r.right - wrapRect.left,
        midY: r.top - wrapRect.top + r.height / 2
      };
    };

    const qf1 = cardRect('card-qf_1');
    const qf2 = cardRect('card-qf_2');
    const qf3 = cardRect('card-qf_3');
    const qf4 = cardRect('card-qf_4');
    const sf1 = cardRect('card-sf_1');
    const sf2 = cardRect('card-sf_2');
    const fin = cardRect('card-final');
    const champ = cardRect('championCard');

    if (!qf1 || !qf2 || !qf3 || !qf4 || !sf1 || !sf2 || !fin || !champ) return;

    const elbow = (from, to, offset = 0) => {
      const midX = (from.right + to.left) / 2;
      const y2 = to.midY + offset;
      return `M ${from.right} ${from.midY} L ${midX} ${from.midY} L ${midX} ${y2} L ${to.left} ${y2}`;
    };

    const isDone = (id) => {
      const m = getMatchById(latestState, id);
      return m && m.status === 'complete';
    };

    const paths = [
      { d: elbow(qf1, sf1, -18), cls: isDone('qf_1') ? 'active' : '' },
      { d: elbow(qf2, sf1, 18), cls: isDone('qf_2') ? 'active' : '' },
      { d: elbow(qf3, sf2, -18), cls: isDone('qf_3') ? 'active' : '' },
      { d: elbow(qf4, sf2, 18), cls: isDone('qf_4') ? 'active' : '' },
      { d: elbow(sf1, fin, -18), cls: isDone('sf_1') ? 'active' : '' },
      { d: elbow(sf2, fin, 18), cls: isDone('sf_2') ? 'active' : '' },
      {
        d: `M ${fin.right} ${fin.midY} L ${champ.left} ${champ.midY}`,
        cls: isDone('final') ? 'champion' : ''
      }
    ];

    els.connectorSvg.setAttribute('viewBox', `0 0 ${wrapRect.width} ${wrapRect.height}`);
    els.connectorSvg.innerHTML = paths
      .map((p) => `<path d="${p.d}" class="connector-path ${p.cls}" />`)
      .join('');
  }

  function render(state) {
    latestState = state;
    els.obsTitle.textContent = state.tournament.name || 'SCORE BOARD';

    const ss = state.syncStatus || {};
    if (ss.mode === 'sheet') {
      els.liveHudText.textContent = ss.status === 'error' ? 'SHEET SYNC RETRY' : 'LIVE SHEET SYNC';
      els.liveHud.classList.toggle('offline', ss.status === 'error');
    } else {
      els.liveHudText.textContent = 'LIVE SCOREBOARD';
      els.liveHud.classList.remove('offline');
    }

    for (const m of state.matches) {
      renderMatchCard(m, state);
    }
    renderChampion(state);
    requestAnimationFrame(drawConnectors);
  }

  const ro = new ResizeObserver(() => {
    requestAnimationFrame(drawConnectors);
  });
  ro.observe(els.bracketWrap);

  // Use SSE for real-time updates (from leaderboard)
  connectSSE(
    (state) => render(state),
    (connected) => {
      if (!connected) {
        els.liveHud.classList.add('offline');
        els.liveHudText.textContent = 'RECONNECTING...';
      }
    }
  );

  // Also poll /api/state as fallback (from main app pattern)
  const version = (() => {
    try {
      return JSON.parse(document.currentScript.getAttribute('data-initial-state') || '{}').version || 0;
    } catch {
      return 0;
    }
  })();

  setInterval(async () => {
    try {
      const r = await fetch("/api/state?t=" + Date.now(), {
        cache: "no-store"
      });
      const s = await r.json();
      if (s.version !== version) {
        location.reload();
      }
    } catch(e) {}
  }, 1000);
})();