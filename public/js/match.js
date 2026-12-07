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

  const fixedMatchId = getQueryParam('match');

  const els = {
    roundSubpill: document.getElementById('roundSubpill'),
    teamAName: document.getElementById('teamAName'),
    teamASub: document.getElementById('teamASub'),
    teamBName: document.getElementById('teamBName'),
    teamBSub: document.getElementById('teamBSub'),
    songsA: document.getElementById('songsA'),
    songsB: document.getElementById('songsB'),
    totalBoxA: document.getElementById('totalBoxA'),
    totalBoxB: document.getElementById('totalBoxB'),
    compareOp: document.getElementById('compareOp')
  };

  function buildJacketHtml(song, idx) {
    if (song && song.jacket_url) {
      return `<img src="${escapeHtml(song.jacket_url)}" alt="" onerror="this.remove();" />`;
    }
    return `<span class="jacket-placeholder">#${idx + 1}</span>`;
  }

  function renderSongs(container, songs, side) {
    const list = Array.isArray(songs) && songs.length === 3
      ? songs
      : [
          { title: 'Song #1', jacket_url: '', score_a: null, score_b: null },
          { title: 'Song #2', jacket_url: '', score_a: null, score_b: null },
          { title: 'Song #3', jacket_url: '', score_a: null, score_b: null }
        ];

    container.innerHTML = list
      .map((song, idx) => {
        const val = side === 'a' ? song.score_a : song.score_b;
        const hasVal = val !== null && val !== undefined;
        return `
          <div class="song-row">
            <div class="jacket-box">${buildJacketHtml(song, idx)}</div>
            <div class="score-bar">
              <div class="song-name">${escapeHtml(song.title || `Song #${idx + 1}`)}</div>
              <div class="song-value ${hasVal ? '' : 'is-empty'}">${hasVal ? escapeHtml(formatScore(val)) : '—'}</div>
            </div>
            <div class="rank-diamond">#${idx + 1}</div>
          </div>
        `;
      })
      .join('');
  }

  function render(state) {
    const matchId = fixedMatchId || state.tournament?.spotlight_match_id || 'qf_1';
    const match = getMatchById(state, matchId) || state.matches?.[0];
    const teamA = getTeamById(state, match.participant_a_id);
    const teamB = getTeamById(state, match.participant_b_id);

    const statusBadge = match.status === 'complete'
      ? 'FINAL RESULT'
      : match.status === 'tie'
        ? 'TIE'
        : 'IN PROGRESS';
    els.roundSubpill.textContent = `${state.tournament?.name || 'SCORE BOARD'} · ${match.label} · ${statusBadge}`;

    els.teamAName.textContent = teamA ? teamA.display_name : 'TBD';
    els.teamASub.textContent = teamA ? teamA.short_name : 'Awaiting Qualifier';

    els.teamBName.textContent = teamB ? teamB.display_name : 'TBD';
    els.teamBSub.textContent = teamB ? teamB.short_name : 'Awaiting Qualifier';

    renderSongs(els.songsA, match.songs, 'a');
    renderSongs(els.songsB, match.songs, 'b');

    const hasA = match.score_a !== null && match.score_a !== undefined && !match.stale_a;
    const hasB = match.score_b !== null && match.score_b !== undefined && !match.stale_b;

    els.totalBoxA.textContent = match.stale_a ? 'STALE' : hasA ? formatScore(match.score_a) : '—';
    els.totalBoxB.textContent = match.stale_b ? 'STALE' : hasB ? formatScore(match.score_b) : '—';

    els.totalBoxA.className = 'total-box';
    els.totalBoxB.className = 'total-box';
    els.compareOp.className = 'compare-op';

    if (match.status === 'complete') {
      if (match.winner_team_id === match.participant_a_id) {
        els.totalBoxA.classList.add('is-leading');
        els.compareOp.textContent = '>';
      } else {
        els.totalBoxB.classList.add('is-leading');
        els.compareOp.textContent = '<';
      }
    } else if (match.status === 'tie') {
      els.totalBoxA.classList.add('is-tie');
      els.totalBoxB.classList.add('is-tie');
      els.compareOp.classList.add('is-tie');
      els.compareOp.textContent = '=';
    } else {
      els.compareOp.textContent = 'VS';
    }
  }

  connectSSE((state) => render(state));
})();