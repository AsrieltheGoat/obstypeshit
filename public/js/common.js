(function (global) {
  'use strict';

  function escapeHtml(value) {
    if (value === null || value === undefined) return '';
    return String(value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/\"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatScore(num) {
    if (num === null || num === undefined || num === '') return '';
    const n = Number(num);
    if (!Number.isFinite(n)) return '';
    return new Intl.NumberFormat('en-US', { maximumFractionDigits: 6 }).format(n);
  }

  function getTeamById(state, teamId) {
    if (!state || !Array.isArray(state.teams) || !teamId) return null;
    return state.teams.find((t) => t.id === teamId) || null;
  }

  function getMatchById(state, matchId) {
    if (!state || !Array.isArray(state.matches) || !matchId) return null;
    return state.matches.find((m) => m.id === matchId) || null;
  }

  function formatTeamRoster(team) {
    if (!team) return { primary: 'TBD', players: [] };
    const p1 = (team.player_1_name || '').trim();
    const p2 = (team.player_2_name || '').trim();
    const players = [];
    if (p1) players.push(p1);
    if (p2) players.push(p2);
    return {
      primary: team.display_name || `Team ${team.seed} — TBD`,
      shortName: team.short_name || `Team ${team.seed}`,
      p1: p1 || null,
      p2: p2 || null,
      hasPlayers: players.length > 0
    };
  }

  function connectSSE(onState, onConnectionChange) {
    let es = null;
    let retryTimer = null;

    function start() {
      if (es) {
        es.close();
      }
      es = new EventSource('/api/events');
      es.addEventListener('state', (evt) => {
        try {
          const data = JSON.parse(evt.data);
          onState(data);
          if (onConnectionChange) onConnectionChange(true);
        } catch (err) {
          console.error('Failed to parse SSE state:', err);
        }
      });
      es.onopen = () => {
        if (onConnectionChange) onConnectionChange(true);
      };
      es.onerror = () => {
        if (onConnectionChange) onConnectionChange(false);
        es.close();
        clearTimeout(retryTimer);
        retryTimer = setTimeout(start, 2000);
      };
    }

    start();
    return () => {
      clearTimeout(retryTimer);
      if (es) es.close();
    };
  }

  function getQueryParam(name) {
    const params = new URLSearchParams(window.location.search);
    return params.get(name);
  }

  function isTransparentMode() {
    const t = getQueryParam('transparent');
    const bg = getQueryParam('bg');
    return t === '1' || t === 'true' || bg === 'transparent';
  }

  global.BoardCommon = {
    escapeHtml,
    formatScore,
    getTeamById,
    getMatchById,
    formatTeamRoster,
    connectSSE,
    getQueryParam,
    isTransparentMode
  };
})(window);