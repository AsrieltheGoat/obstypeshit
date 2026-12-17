(function () {
  "use strict";

  const {
    escapeHtml,
    formatScore,
    getTeamById,
    getMatchById,
    connectSSE
  } = window.BoardCommon;

  const els = {
    bracketWrap: document.getElementById("bracketWrap"),
    connectorSvg: document.getElementById("connectorSvg"),
    championCard: document.getElementById("championCard"),
    championCard_2v2: document.getElementById("championCard_2v2"),
    bracket1v1: document.getElementById("bracket1v1"),
    bracket2v2: document.getElementById("bracket2v2")
  };

  let latestState = null;
  let prevSignatures = {};
  let currentFormat = "2v2";

  // Placeholder for unfilled bracket slots — cleaner than "TBD" on a transparent overlay.
  const TBD = "\u2014";

  function buildParticipantRow(name, score, isStale, isWinner, isEliminated, isTie, slotSide) {
    const rowClasses = ["team-row"];
    if (isWinner) rowClasses.push("is-winner");
    if (isEliminated) rowClasses.push("is-eliminated");
    if (isTie) rowClasses.push("is-tie");

    const isTbd = !name || name === TBD;
    const hasScore = score !== null && score !== undefined && !isStale;
    const scoreText = isStale ? "STALE" : hasScore ? formatScore(score) : "\u2014";

    return `
      <div class="${rowClasses.join(" ")}" data-slot="${slotSide}">
        <div class="team-name ${isTbd ? "is-tbd" : ""}">${escapeHtml(name || TBD)}</div>
        <div class="team-score ${hasScore ? "" : "is-blank"}">${escapeHtml(scoreText)}</div>
      </div>
    `;
  }

  function renderMatchCard(match, state) {
    const el = document.getElementById(
      currentFormat === "1v1" ? `card-${match.id}` : `card-${match.id}_2v2`
    );
    if (!el) return;

    const is1v1 = currentFormat === "1v1";
    const pA = getTeamById(state, match.participant_a_id);
    const pB = getTeamById(state, match.participant_b_id);
    const getName = (p) => !p ? TBD : (is1v1 ? (p.player_1_name || p.display_name || TBD) : (p.display_name || TBD));
    const nameA = getName(pA);
    const nameB = getName(pB);

    const winnerId = is1v1 ? match.winner_player_id : match.winner_team_id;
    const sig = JSON.stringify([
      match.participant_a_id,
      match.participant_b_id,
      match.score_a,
      match.score_b,
      match.status,
      winnerId,
      match.stale_a,
      match.stale_b,
      nameA,
      nameB
    ]);

    const changed = prevSignatures[match.id] && prevSignatures[match.id] !== sig;
    prevSignatures[match.id] = sig;

    const isComplete = match.status === "complete";
    const isTie = match.status === "tie";

    el.className = `match-card status-${match.status}${changed ? " is-updated" : ""}`;
    el.innerHTML =
      buildParticipantRow(
        nameA,
        match.score_a,
        match.stale_a,
        isComplete && match.participant_a_id && winnerId === match.participant_a_id,
        isComplete && match.participant_a_id && winnerId !== match.participant_a_id,
        isTie,
        "a"
      ) +
      buildParticipantRow(
        nameB,
        match.score_b,
        match.stale_b,
        isComplete && match.participant_b_id && winnerId === match.participant_b_id,
        isComplete && match.participant_b_id && winnerId !== match.participant_b_id,
        isTie,
        "b"
      );
  }

  function renderChampion(state) {
    const finalMatch = getMatchById(state, "final");
    const bracket = state.bracket || state.tournament || {};
    const is1v1 = currentFormat === "1v1";

    const champId = is1v1 ? (bracket.champion_player_id || bracket.champion_team_id) : bracket.champion_team_id;
    const champ = champId ? getTeamById(state, champId) : null;

    let cardCls = "champion-card";
    let teamTitle = TBD;
    let statusText = "Awaiting Final";

    if (finalMatch && finalMatch.status === "tie") {
      cardCls = "champion-card is-tie";
      teamTitle = "TIE";
      statusText = "Tiebreaker Needed";
    } else if (champ) {
      cardCls = "champion-card is-crowned";
      teamTitle = is1v1 ? (champ.player_1_name || champ.display_name) : champ.display_name;
      statusText = "CHAMPION";
    }

    const card = is1v1 ? els.championCard : els.championCard_2v2;
    if (!card) return;
    card.className = cardCls;
    card.innerHTML = `
      <div class="champion-emblem" aria-hidden="true">
        <svg viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg">
          <path d="M20 10h24v16c0 11-5 18-12 18s-12-7-12-18V10Z" fill="currentColor"/>
          <path d="M20 15H9v9c0 8 5 12 14 12M44 15h11v9c0 8-5 12-14 12" stroke="currentColor" stroke-width="5" stroke-linejoin="round"/>
          <path d="M32 44v10M22 56h20" stroke="currentColor" stroke-width="5" stroke-linecap="round"/>
        </svg>
      </div>
      <div class="champion-team">${escapeHtml(teamTitle)}</div>
      <div class="champion-status">${escapeHtml(statusText)}</div>
    `;
  }

  function drawConnectors() {
    if (!latestState) return;
    const wrapRect = els.bracketWrap.getBoundingClientRect();
    if (wrapRect.width === 0 || wrapRect.height === 0) return;

    const bracket = currentFormat === "1v1" ? els.bracket1v1 : els.bracket2v2;
    for (const column of bracket.querySelectorAll(".round-col")) {
      const heading = column.querySelector(".round-heading");
      const firstCard = column.querySelector(".match-card, .champion-card");
      if (!heading || !firstCard) continue;
      heading.style.transform = "";
      const gap = firstCard.getBoundingClientRect().top - heading.getBoundingClientRect().bottom;
      heading.style.transform = `translateY(${Math.max(0, gap - 8)}px)`;
    }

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

    if (currentFormat === "1v1") {
      drawConnectors1v1(cardRect, wrapRect);
    } else {
      drawConnectors2v2(cardRect, wrapRect);
    }
  }

  function elbow(from, to, offset = 0) {
    const midX = (from.right + to.left) / 2;
    const y2 = to.midY + offset;
    return `M ${from.right} ${from.midY} L ${midX} ${from.midY} L ${midX} ${y2} L ${to.left} ${y2}`;
  }

  function isDone(id) {
    const m = getMatchById(latestState, id);
    return m && m.status === "complete";
  }

  function drawConnectors1v1(cardRect, wrapRect) {
    const r16_1 = cardRect("card-r16_1");
    const r16_2 = cardRect("card-r16_2");
    const r16_3 = cardRect("card-r16_3");
    const r16_4 = cardRect("card-r16_4");
    const r16_5 = cardRect("card-r16_5");
    const r16_6 = cardRect("card-r16_6");
    const r16_7 = cardRect("card-r16_7");
    const r16_8 = cardRect("card-r16_8");
    const qf1 = cardRect("card-qf_1");
    const qf2 = cardRect("card-qf_2");
    const qf3 = cardRect("card-qf_3");
    const qf4 = cardRect("card-qf_4");
    const sf1 = cardRect("card-sf_1");
    const sf2 = cardRect("card-sf_2");
    const fin = cardRect("card-final");
    const champ = cardRect("championCard");

    if (!r16_1 || !r16_2 || !r16_3 || !r16_4 || !r16_5 || !r16_6 || !r16_7 || !r16_8 ||
        !qf1 || !qf2 || !qf3 || !qf4 || !sf1 || !sf2 || !fin || !champ) return;

    const paths = [
      { d: elbow(r16_1, qf1, -14), cls: isDone("r16_1") ? "active" : "" },
      { d: elbow(r16_2, qf1, 14), cls: isDone("r16_2") ? "active" : "" },
      { d: elbow(r16_3, qf2, -14), cls: isDone("r16_3") ? "active" : "" },
      { d: elbow(r16_4, qf2, 14), cls: isDone("r16_4") ? "active" : "" },
      { d: elbow(r16_5, qf3, -14), cls: isDone("r16_5") ? "active" : "" },
      { d: elbow(r16_6, qf3, 14), cls: isDone("r16_6") ? "active" : "" },
      { d: elbow(r16_7, qf4, -14), cls: isDone("r16_7") ? "active" : "" },
      { d: elbow(r16_8, qf4, 14), cls: isDone("r16_8") ? "active" : "" },
      { d: elbow(qf1, sf1, -16), cls: isDone("qf_1") ? "active" : "" },
      { d: elbow(qf2, sf1, 16), cls: isDone("qf_2") ? "active" : "" },
      { d: elbow(qf3, sf2, -16), cls: isDone("qf_3") ? "active" : "" },
      { d: elbow(qf4, sf2, 16), cls: isDone("qf_4") ? "active" : "" },
      { d: elbow(sf1, fin, -16), cls: isDone("sf_1") ? "active" : "" },
      { d: elbow(sf2, fin, 16), cls: isDone("sf_2") ? "active" : "" },
      {
        d: `M ${fin.right} ${fin.midY} L ${champ.left} ${champ.midY}`,
        cls: isDone("final") ? "champion" : ""
      }
    ];

    els.connectorSvg.setAttribute("viewBox", `0 0 ${wrapRect.width} ${wrapRect.height}`);
    els.connectorSvg.innerHTML = paths
      .map((p) => `<path d="${p.d}" class="connector-path ${p.cls}" />`)
      .join("");
  }

  function drawConnectors2v2(cardRect, wrapRect) {
    const qf1 = cardRect("card-qf_1_2v2");
    const qf2 = cardRect("card-qf_2_2v2");
    const qf3 = cardRect("card-qf_3_2v2");
    const qf4 = cardRect("card-qf_4_2v2");
    const sf1 = cardRect("card-sf_1_2v2");
    const sf2 = cardRect("card-sf_2_2v2");
    const fin = cardRect("card-final_2v2");
    const champ = cardRect("championCard_2v2");

    if (!qf1 || !qf2 || !qf3 || !qf4 || !sf1 || !sf2 || !fin || !champ) return;

    const paths = [
      { d: elbow(qf1, sf1, -16), cls: isDone("qf_1") ? "active" : "" },
      { d: elbow(qf2, sf1, 16), cls: isDone("qf_2") ? "active" : "" },
      { d: elbow(qf3, sf2, -16), cls: isDone("qf_3") ? "active" : "" },
      { d: elbow(qf4, sf2, 16), cls: isDone("qf_4") ? "active" : "" },
      { d: elbow(sf1, fin, -16), cls: isDone("sf_1") ? "active" : "" },
      { d: elbow(sf2, fin, 16), cls: isDone("sf_2") ? "active" : "" },
      {
        d: `M ${fin.right} ${fin.midY} L ${champ.left} ${champ.midY}`,
        cls: isDone("final") ? "champion" : ""
      }
    ];

    els.connectorSvg.setAttribute("viewBox", `0 0 ${wrapRect.width} ${wrapRect.height}`);
    els.connectorSvg.innerHTML = paths
      .map((p) => `<path d="${p.d}" class="connector-path ${p.cls}" />`)
      .join("");
  }

  function render(state) {
    latestState = state;
    const bracket = state.bracket || state.tournament || {};
    const newFormat = (state.format || bracket.format || "2v2").toLowerCase();

    if (newFormat !== currentFormat) {
      currentFormat = newFormat;
      els.bracket1v1.style.display = currentFormat === "1v1" ? "grid" : "none";
      els.bracket2v2.style.display = currentFormat === "1v1" ? "none" : "grid";
      prevSignatures = {};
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

  connectSSE((state) => render(state));
})();
