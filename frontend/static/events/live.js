/* 赛事直播：嵌入 B站官方播放器，视频流由 B站 CDN 直连浏览器，本服务器零转发。
   官方播放器通过 postMessage 广播 playerOperation- 事件，这里据此更新状态提示；
   标题/对阵/比分则轮询轻量赛事接口，与裁判录入的场地和实时比分保持同步。 */
(function () {
  'use strict';
  var read = function(url, options) { return globalThis.EventSync ? globalThis.EventSync.read(url, options) : fetch(url, options); };
  var panel = document.getElementById('live-panel');
  if (!panel) return;
  var root = document.getElementById('event-runtime');
  var badge = document.getElementById('live-badge');
  var statusText = document.getElementById('live-status-text');
  var frame = document.getElementById('live-frame');
  var fallback = document.getElementById('live-fallback');
  var requestId = 0;
  var loading = false;
  var requestedCourt = panel.dataset.requestedCourt || panel.dataset.selectedCourt || '';
  var introduced = new Set();
  var introTimer = null;
  var introKey = '';
  var observedGames = new Map();
  var celebrated = new Set();
  var outroCourt = '';
  var initializedCourts = new Set();
  var lastScores = null;
  var seenSetResults = new Set();
  var seriesCache = {revision:null, items:[]};
  var resultCache = {revision:null, items:[]};
  var breakCache = {revision:null, items:[]};

  function applyBreakData(data, items) {
    if (data.matchup) {
      var state = items.find(function (item) { return item.project_id === data.matchup.project_id; });
      data.matchup.break_started_at = state ? state.break_started_at : null;
    }
    return data;
  }
  var displayedWins = new Map();
  var currentSeriesKey = '';
  var pendingAward = null;
  var awardTimer = null;
  var endingSequence = null;

  function seriesKey(court, series) {
    return JSON.stringify([court, series.match_id, series.project_id]);
  }

  function finishAward(animate) {
    if (!pendingAward || pendingAward.committed) return;
    var award = pendingAward;
    award.committed = true;
    displayedWins.set(award.key, award.target);
    if (currentSeriesKey === award.key) {
      ['a','b'].forEach(function (side) {
        var node = panel.querySelector('[data-live-series="' + side + '"]');
        if (!node) return;
        node.textContent = award.target[side];
        node.setAttribute('aria-label', '小局胜场 ' + award.target[side]);
        if (animate && side === award.side) {
          node.classList.remove('is-awarded');
          void node.offsetWidth;
          node.classList.add('is-awarded');
          node.addEventListener('animationend', function () { node.classList.remove('is-awarded'); }, {once:true});
        }
      });
    }
    if (animate && award.overlay.isConnected) award.overlay.classList.add('has-award-impact');
  }

  function startAward(outro, series, round, matchup) {
    var key = seriesKey(outroCourt, series);
    var target = {a:series.wins_a, b:series.wins_b};
    if (!displayedWins.has(key)) {
      displayedWins.set(key, {a:target.a - (round.winner === 'a' ? 1 : 0), b:target.b - (round.winner === 'b' ? 1 : 0)});
    }
    pendingAward = {key:key, court:outroCourt, matchup:matchup, round:round.number, target:target, side:round.winner, overlay:outro, committed:false};
    var cup = outro.querySelector('.live-outro-cup').getBoundingClientRect();
    var bounds = outro.getBoundingClientRect();
    var y = bounds.height ? (cup.top + cup.height / 2 - bounds.top) / bounds.height * 100 : 35;
    var scoreNode = panel.querySelector('[data-live-series="' + round.winner + '"]');
    var scoreBounds = scoreNode && scoreNode.getBoundingClientRect();
    var edge = bounds.width && scoreBounds && scoreBounds.width
      ? Math.max(3, Math.min(97, (scoreBounds.left + scoreBounds.width / 2 - bounds.left) / bounds.width * 100))
      : (round.winner === 'a' ? 3 : 97);
    var width = bounds.width || 320, height = bounds.height || 180;
    var startX = width / 2, startY = height * y / 100;
    var endX = width * edge / 100, endY = height * .96;
    var controlY = Math.max(height * .05, startY - height * .35);
    outro.style.setProperty('--award-y', y + '%');
    outro.style.setProperty('--award-edge', edge + '%');
    outro.style.setProperty('--award-end-y', '96%');
    outro.style.setProperty('--award-path', 'path("M ' + startX + ' ' + startY + ' Q ' + (startX + endX) / 2 + ' ' + controlY + ' ' + endX + ' ' + endY + '")');
    outro.style.setProperty('--award-turn', round.winner === 'a' ? '-180deg' : '180deg');
    var star = document.createElement('div');
    star.className = 'live-award-star';
    star.setAttribute('aria-hidden', 'true');
    star.innerHTML = '<svg viewBox="0 0 100 100"><path d="M50 3 62 34 96 36 70 58 79 92 50 73 21 92 30 58 4 36 38 34Z"/></svg><span>✦</span>';
    var impact = document.createElement('div');
    impact.className = 'live-award-impact';
    impact.setAttribute('aria-hidden', 'true');
    impact.innerHTML = '<i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i>';
    outro.append(star, impact);
    var award = pendingAward;
    awardTimer = setTimeout(function () {
      if (pendingAward !== award) return;
      awardTimer = null;
      finishAward(true);
      if (award.onAward) award.onAward();
    }, 2700);
  }

  function clearScoreEffects() {
    panel.querySelectorAll('.live-score-fire').forEach(function (effect) { effect.remove(); });
    panel.querySelectorAll('[data-live-score-value]').forEach(function (node) { node.classList.remove('is-scoring'); });
  }

  function animateScore(side) {
    var scoreboard = document.getElementById('live-scoreboard');
    var score = scoreboard.querySelector('[data-live-score-value="' + side + '"]');
    if (!score) return;
    var old = scoreboard.querySelector('.live-score-fire.is-' + side);
    if (old) old.remove();
    var effects = scoreboard.querySelector('.live-score-effects');
    if (!effects) {
      effects = document.createElement('div');
      effects.className = 'live-score-effects';
      effects.setAttribute('aria-hidden', 'true');
      scoreboard.appendChild(effects);
    }
    score.classList.remove('is-scoring');
    void score.offsetWidth;
    score.classList.add('is-scoring');
    score.addEventListener('animationend', function () { score.classList.remove('is-scoring'); }, {once:true});
    var fire = document.createElement('div');
    fire.className = 'live-score-fire is-' + side;
    fire.setAttribute('aria-hidden', 'true');
    fire.innerHTML = '<svg viewBox="0 0 240 90" preserveAspectRatio="none"><path class="fire-outer" d="M0 88V26Q24 64 41 24Q42 54 72 12Q66 52 105 6Q99 44 135 26Q154 12 162 0Q151 43 185 31Q204 26 218 18Q204 44 240 46Q216 55 204 71Q173 57 154 81Q140 57 107 88Q92 65 62 90Q43 67 0 88Z"/><path class="fire-inner" d="M0 87V57Q28 80 52 45Q51 71 87 39Q83 67 117 45Q139 36 146 23Q141 62 176 49L224 47Q190 59 181 72Q153 62 137 81Q111 69 96 88Q65 71 48 89Z"/><path class="fire-core" d="M0 88V74Q29 89 58 66Q69 83 97 65Q118 81 144 62L198 50Q170 69 153 78Q132 73 115 87Q88 77 69 90Z"/></svg>';
    effects.appendChild(fire);
    fire.addEventListener('animationend', function () { fire.remove(); }, {once:true});
  }

  function updateStreak(matchup) {
    var center = panel.querySelector('.live-score-center');
    if (!center) return;
    var streak = matchup && matchup.streak;
    var count = streak && Number(streak.count);
    var active = count >= 2 && Number.isInteger(count) && (streak.side === 'a' || streak.side === 'b') ? streak.side : '';
    ['a','b'].forEach(function (side) {
      var slot = center.querySelector('[data-live-streak="' + side + '"]');
      if (!slot) {
        slot = document.createElement('span');
        slot.className = 'live-streak-slot is-' + side;
        slot.dataset.liveStreak = side;
        slot.setAttribute('aria-hidden', 'true');
        if (side === 'a') center.prepend(slot); else center.appendChild(slot);
      }
      var level = active === side ? Math.min(5, count - 1) : 0;
      var fire = slot.querySelector('.live-streak-fire');
      if (!level) { if (fire) fire.remove(); return; }
      if (!fire) {
        fire = document.createElement('span');
        fire.className = 'live-streak-fire';
        fire.innerHTML = '<svg class="live-streak-art" viewBox="0 0 80 110" preserveAspectRatio="none" aria-hidden="true">' +
          '<ellipse class="streak-halo" cx="40" cy="87" rx="27" ry="14"/>' +
          '<g class="streak-tongues">' +
          '<g class="streak-shape is-level-1"><path class="streak-shell" d="M40 102C22 102 20 85 29 66C38 47 44 31 39 8C60 34 57 49 53 67C66 89 58 102 40 102Z"/><path class="streak-inner" d="M41 101C29 99 29 89 35 76C41 66 45 55 43 45C56 66 47 76 51 86C56 97 48 102 41 101Z"/><path class="streak-core" d="M40 99C33 96 36 88 41 81C42 88 49 94 45 98Z"/></g>' +
          '<g class="streak-shape is-level-2"><path class="streak-shell" d="M39 103C16 104 12 85 21 68C28 57 28 48 23 36C38 43 34 58 39 63C38 40 54 25 46 7C69 31 61 49 57 65C72 88 63 103 39 103Z"/><path class="streak-inner" d="M39 101C24 100 23 87 31 74L35 61L41 77C39 57 52 48 51 35C64 59 47 71 54 84C61 98 49 103 39 101Z"/><path class="streak-core" d="M40 101C28 96 36 86 40 78L44 66C51 77 44 86 49 91C53 98 46 102 40 101Z"/></g>' +
          '<g class="streak-shape is-level-3"><path class="streak-shell" d="M40 103C13 105 5 88 16 66C24 53 23 38 18 29C34 37 32 52 36 59C31 36 51 23 43 5C64 18 64 38 57 53C69 45 69 35 66 27C85 49 65 65 70 79C77 99 57 105 40 103Z"/><path class="streak-inner" d="M40 101C19 101 19 83 30 68L34 49C43 61 35 69 39 76C40 57 55 45 51 29C70 50 47 65 54 79L65 64C70 89 59 104 40 101Z"/><path class="streak-core" d="M40 101C26 97 31 84 38 75L42 59C54 72 40 84 49 90C57 99 46 103 40 101Z"/></g>' +
          '<g class="streak-shape is-level-4"><path class="streak-fin is-left" d="M26 98C1 88 10 71 5 52C25 64 12 75 32 86Z"/><path class="streak-fin is-right" d="M54 99C82 88 69 69 76 48C56 63 68 72 49 85Z"/><path class="streak-shell" d="M40 105C11 106 2 88 11 67C17 51 12 41 12 28C31 40 29 53 32 58C27 31 48 24 40 5C67 16 70 34 59 53C70 48 73 36 68 22C90 46 69 63 72 78C79 99 59 106 40 105Z"/><path class="streak-inner" d="M40 103C14 104 18 86 25 74L26 57L38 76C31 54 55 47 51 25C72 48 48 62 51 78C57 74 61 64 60 55C77 83 63 105 40 103Z"/><path class="streak-core" d="M40 102C24 100 29 85 35 76L33 66L43 78C39 60 52 54 49 44C62 59 47 79 53 88C60 101 47 104 40 102Z"/></g>' +
          '<g class="streak-shape is-level-5"><path class="streak-fin is-left" d="M31 102C-1 98 2 76 1 58C16 68 8 78 22 81C10 60 21 47 9 32C35 43 20 66 35 75Z"/><path class="streak-fin is-right" d="M50 102C82 102 79 78 79 58C63 66 73 78 59 82C72 58 61 44 73 29C46 42 64 66 46 76Z"/><path class="streak-shell" d="M40 105C11 106 4 89 14 66C19 53 13 40 15 24C35 37 28 47 35 53C26 29 48 22 40 5C68 14 73 31 59 51C70 43 70 33 68 18C91 40 70 63 72 78C82 101 59 106 40 105Z"/><path class="streak-inner" d="M40 104C15 103 17 87 24 74L22 53L37 73C29 45 54 43 50 21C73 44 48 59 51 75L64 50C76 81 63 105 40 104Z"/><path class="streak-core" d="M40 103C22 102 27 88 33 78L30 63L41 74C35 54 52 47 48 33C67 51 47 72 52 84L60 74C63 96 52 105 40 103Z"/><path class="streak-hot-split" d="M31 93L37 77L38 89L44 66L44 88L51 81L46 99Z"/></g></g>' +
          '<g class="streak-embers"><circle cx="20" cy="70" r="2"/><circle cx="58" cy="67" r="1.8"/><circle cx="34" cy="61" r="1.6"/><circle cx="65" cy="82" r="1.4"/><circle cx="12" cy="84" r="1.4"/><circle cx="47" cy="52" r="1.7"/><circle cx="28" cy="87" r="1.3"/><circle cx="71" cy="69" r="1.6"/><circle cx="8" cy="60" r="1.5"/></g></svg>';
        slot.appendChild(fire);
      }
      fire.dataset.level = level;
    });
  }

  function updateScores(data, baseline) {
    var matchup = data.matchup;
    var line = panel.querySelector('[data-live-score-line]');
    if (!matchup || !data.selected || !line) {
      lastScores = null;
      clearScoreEffects();
      return;
    }
    var parts = String(matchup.score_line || '').split(':');
    var values = {a:Number(matchup.score_a !== undefined ? matchup.score_a : parts[0]),
      b:Number(matchup.score_b !== undefined ? matchup.score_b : parts[1])};
    if (!Number.isFinite(values.a) || !Number.isFinite(values.b)) return;
    if (!line.querySelector('[data-live-score-value]')) {
      line.replaceChildren();
      ['a','b'].forEach(function (side, index) {
        if (index) line.appendChild(document.createTextNode(' : '));
        var node = document.createElement('span');
        node.dataset.liveScoreValue = side;
        line.appendChild(node);
      });
    }
    ['a','b'].forEach(function (side) {
      line.querySelector('[data-live-score-value="' + side + '"]').textContent = values[side];
    });
    var key = JSON.stringify([data.selected.id || data.selected.court, matchup.match_id, matchup.project_id, matchup.meta]);
    var comparable = lastScores && lastScores.key === key && !baseline && !document.hidden;
    if (comparable && values.a >= lastScores.a && values.b >= lastScores.b) {
      ['a','b'].forEach(function (side) { if (values[side] > lastScores[side]) animateScore(side); });
    } else clearScoreEffects();
    lastScores = {key:key, a:values.a, b:values.b};
  }

  function hideIntro() {
    if (awardTimer !== null) clearTimeout(awardTimer);
    awardTimer = null;
    finishAward(false);
    pendingAward = null;
    endingSequence = null;
    if (introTimer !== null) clearTimeout(introTimer);
    introTimer = null;
    introKey = '';
    outroCourt = '';
    var intro = panel.querySelector('.live-intro');
    if (intro) intro.remove();
  }

  function showMatchIntro(data, baseline) {
    var matchup = data.matchup;
    if (!data.selected || !matchup) { hideIntro(); return; }
    var key = JSON.stringify([data.selected.id || data.selected.court,
      matchup.match_id, matchup.project_id || [matchup.sequence, matchup.kind, matchup.label_a, matchup.label_b]]);
    // 进入页面或切换现场只记录当前比赛，不补播已经开始的开场。
    if (baseline) { introduced.add(key); hideIntro(); return; }
    if (key === introKey) return;
    hideIntro();
    // 比分轮询、切回已看过的同一场比赛时不重复遮挡直播。
    if (introduced.has(key)) return;
    introduced.add(key);
    introKey = key;
    var intro = document.createElement('div');
    intro.className = 'live-intro';
    intro.setAttribute('role', 'status');
    intro.setAttribute('aria-live', 'polite');
    intro.innerHTML = '<div class="live-intro-rays" aria-hidden="true"></div>' +
      '<div class="live-intro-caption"></div>' +
      '<div class="live-intro-side is-red"><span class="live-intro-label"></span><strong></strong><span class="live-intro-members"></span></div>' +
      '<div class="live-intro-versus" aria-hidden="true"><span>VS</span></div>' +
      '<div class="live-intro-side is-blue"><span class="live-intro-label"></span><strong></strong><span class="live-intro-members"></span></div>';
    intro.querySelector('.live-intro-caption').textContent = matchup.kind || '比赛接入';
    ['a', 'b'].forEach(function (side, index) {
      var info = intro.querySelector(index === 0 ? '.is-red' : '.is-blue');
      info.querySelector('.live-intro-label').textContent = matchup.is_team ? '参赛队伍' : '参赛选手';
      info.querySelector('strong').textContent = matchup['label_' + side] || '待定';
      info.querySelector('.live-intro-members').textContent = (matchup['members_' + side] || []).join(' / ');
    });
    document.getElementById('live-stage').appendChild(intro);
    introTimer = setTimeout(hideIntro, 2000);
  }

  function showOutcome(result, caption, scoreLine, series, round, matchup) {
    var outro = document.createElement('div');
    outro.className = 'live-intro live-outro ' + (series ? 'is-set-ending ' : 'is-match-ending ') + (result.winner === 'a' ? 'is-red' : 'is-blue');
    outro.setAttribute('role', 'status');
    outro.setAttribute('aria-live', 'polite');
    outro.innerHTML = '<div class="live-intro-rays" aria-hidden="true"></div>' +
      '<div class="live-outro-confetti" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i></div>' +
      '<span class="live-outro-caption">比赛结束</span>' +
      '<svg class="live-outro-cup" aria-hidden="true" viewBox="0 0 64 64"><path d="M20 8h24v18c0 9-5 16-12 16s-12-7-12-16V8Zm0 6H8v10c0 9 7 14 16 14M44 14h12v10c0 9-7 14-16 14M32 42v12M20 56h24"/></svg>' +
      '<span class="live-outro-label">胜者是</span><strong class="live-outro-name"></strong><span class="live-outro-members"></span>';
    outro.querySelector('.live-outro-name').textContent = result.winner_name;
    outro.querySelector('.live-outro-members').textContent = (result.members || []).join(' / ');
    outro.dataset.coverScore = String(!result.adjudicated);
    if (!series) positionMatchOutcome(outro);
    (series ? document.getElementById('live-stage') : panel).appendChild(outro);
    introTimer = setTimeout(function () { if (outro.isConnected) hideIntro(); }, 4000);
    outro.querySelector('.live-outro-caption').textContent = caption;
    if (scoreLine) {
      var score = document.createElement('span');
      score.className = 'live-outro-score';
      score.textContent = '小局得分 ' + scoreLine;
      outro.appendChild(score);
    }
    if (series && round) startAward(outro, series, round, matchup);
    return outro;
  }

  function positionMatchOutcome(target) {
    var outro = target || panel.querySelector('.is-match-ending');
    var stage = document.getElementById('live-stage');
    if (!outro || !stage) return;
    var bounds = stage.getBoundingClientRect(), parent = panel.getBoundingClientRect();
    var panelStyle = getComputedStyle(panel);
    var scoreboard = document.getElementById('live-scoreboard');
    var bottom = bounds.bottom;
    if (outro.dataset.coverScore === 'true' && scoreboard && !scoreboard.hidden) bottom = Math.max(bottom, scoreboard.getBoundingClientRect().bottom);
    outro.style.top = (bounds.top - parent.top - parseFloat(panelStyle.borderTopWidth || 0) + panel.scrollTop) + 'px';
    outro.style.left = (bounds.left - parent.left - parseFloat(panelStyle.borderLeftWidth || 0) + panel.scrollLeft) + 'px';
    outro.style.width = bounds.width + 'px';
    outro.style.height = (bottom - bounds.top) + 'px';
  }

  function queueMatchEnding(sequence) {
    if (endingSequence !== sequence || sequence.phase !== 'set') return;
    sequence.phase = 'hold';
    if (introTimer !== null) clearTimeout(introTimer);
    introTimer = setTimeout(function () {
      if (endingSequence !== sequence) return;
      hideIntro();
      endingSequence = sequence;
      sequence.phase = 'match';
      introKey = sequence.key;
      outroCourt = sequence.court;
      var outro = showOutcome(sequence.result, 'BO' + sequence.series.best_of + ' · 对局结束');
      var total = document.createElement('span');
      total.className = 'live-outro-series';
      total.textContent = '总比分 ' + sequence.series.wins_a + ' : ' + sequence.series.wins_b;
      outro.appendChild(total);
    }, 1000);
  }

  function showSeriesEnding(court, result, series, round, matchup, freshRound) {
    var sequence = {court:court, result:result, series:series, phase:'set',
      key:'winner:' + JSON.stringify([court,result.match_id,result.project_id]),
      matchup:Object.assign({}, matchup, {score_a:round.score_a, score_b:round.score_b,
        score_line:round.score_a + ' : ' + round.score_b, break_started_at:null})};
    var activeAward = pendingAward && pendingAward.key === seriesKey(court, series) && pendingAward.round === round.number;
    if (!activeAward) hideIntro();
    endingSequence = sequence;
    introKey = sequence.key;
    outroCourt = court;
    if (!activeAward && freshRound) {
      var winner = round.winner;
      showOutcome({winner:winner,winner_name:matchup['label_' + winner],members:matchup['members_' + winner] || []},
        'BO' + series.best_of + ' · 第' + round.number + '小局结束',
        round.score_a + ' : ' + round.score_b, series, round, matchup);
      activeAward = true;
    }
    if (activeAward) {
      pendingAward.overlay.classList.add('is-final-set');
      pendingAward.onAward = function () { queueMatchEnding(sequence); };
      if (!pendingAward.committed) return;
    }
    // 若正式结果稍后才到达，沿用已经完成的飞星，不补播小局动画。
    queueMatchEnding(sequence);
  }

  function showMatchPresentation(data, baseline) {
    var court = data.selected && (data.selected.id || data.selected.court);
    if (!court) { hideIntro(); return; }
    baseline = baseline || !initializedCourts.has(court) || document.hidden;
    initializedCourts.add(court);
    if (outroCourt && outroCourt !== court) hideIntro();
    if (endingSequence && endingSequence.court === court) {
      if (data.matchup) observedGames.set(court, data.matchup);
      return;
    }
    var previous = observedGames.get(court);
    var roundInfo = (data.series || []).find(function (item) { return previous && item.project_id === previous.project_id && item.match_id === previous.match_id; });
    var completedSet = null;
    (data.series || []).forEach(function (item) {
      (item.sets || []).forEach(function (round) {
        var roundKey = JSON.stringify([court,item.match_id,item.project_id,round.number]);
        if (!baseline && item === roundInfo && !seenSetResults.has(roundKey)) completedSet = round;
        seenSetResults.add(roundKey);
      });
    });
    var result = previous && (data.results || []).find(function (item) {
      return item.project_id === previous.project_id && item.match_id === previous.match_id &&
        (item.winner === 'a' || item.winner === 'b');
    });
    if (data.matchup) observedGames.set(court, data.matchup);
    if (result) {
      var key = JSON.stringify([court, result.match_id, result.project_id]);
      if (!celebrated.has(key)) {
        celebrated.add(key);
        if (!data.matchup || data.matchup.project_id === previous.project_id) observedGames.delete(court);
        var finalSet = !result.adjudicated && roundInfo && roundInfo.sets[roundInfo.sets.length - 1];
        if (finalSet) {
          showSeriesEnding(court, result, roundInfo, finalSet, previous, completedSet && completedSet.number === finalSet.number);
          return;
        }
        hideIntro();
        introKey = 'winner:' + key;
        outroCourt = court;
        var caption = result.adjudicated ? '比赛结束 · ' + (result.result_kind === 'withdrawn' ? '退赛判定' : '弃权判定') : '比赛结束';
        showOutcome(result, caption);
        return;
      }
    }
    if (completedSet) {
      hideIntro();
      introKey = 'set:' + JSON.stringify([court,previous.project_id,completedSet.number]);
      outroCourt = court;
      var winner = completedSet.winner;
      showOutcome({winner:winner,winner_name:previous['label_' + winner],members:previous['members_' + winner] || []},
        'BO' + roundInfo.best_of + ' · 第' + completedSet.number + '小局结束',
        completedSet.score_a + ' : ' + completedSet.score_b, roundInfo, completedSet, previous);
      return;
    }
    // 结束画面保留完整四秒，轮询不重播，也不被下一场开场提前覆盖。
    if (outroCourt === court && introTimer !== null) return;
    showMatchIntro(data, baseline);
  }

  function updatePlayer(selected) {
    var stage = document.getElementById('live-stage');
    if (!selected || !selected.room) {
      if (frame) frame.remove();
      frame = null;
      if (fallback) fallback.parentElement.remove();
      fallback = statusText = null;
      panel.dataset.room = '';
      if (!stage.querySelector('.live-placeholder')) {
        var placeholder = document.createElement('div');
        placeholder.className = 'live-placeholder';
        var message = document.createElement('p');
        message.textContent = '该现场尚未配置直播画面，请选择其他现场。';
        placeholder.appendChild(message);
        stage.replaceChildren(placeholder);
      }
      setStatus('', 'off');
      return;
    }
    if (!frame) {
      frame = document.createElement('iframe');
      frame.id = 'live-frame';
      frame.setAttribute('allow', 'autoplay; encrypted-media; fullscreen');
      frame.setAttribute('allowfullscreen', 'true');
      frame.setAttribute('referrerpolicy', 'no-referrer-when-downgrade');
      stage.replaceChildren(frame);
    }
    if (!fallback) {
      var footer = document.createElement('p');
      footer.className = 'muted';
      fallback = document.createElement('a');
      fallback.id = 'live-fallback';
      fallback.target = '_blank';
      fallback.rel = 'noopener';
      fallback.textContent = '在 B站官网打开此直播间 ↗';
      statusText = document.createElement('span');
      statusText.id = 'live-status-text';
      footer.append(fallback, ' · ', statusText);
      panel.appendChild(footer);
    }
    if (panel.dataset.room !== String(selected.room) || !frame.getAttribute('src')) {
      frame.src = 'https://www.bilibili.com/blackboard/live/live-activity-player.html?cid=' + encodeURIComponent(selected.room) + '&danmaku=1&logo=0&entrance=0';
      setStatus('正在连接直播画面…', 'off');
    }
    fallback.href = 'https://live.bilibili.com/' + selected.room;
    panel.dataset.room = selected.room;
  }

  function setStatus(text, kind) {
    if (statusText) statusText.textContent = text;
    if (!badge) return;
    if (!text) { badge.hidden = true; return; }
    badge.hidden = false;
    badge.textContent = text;
    badge.style.color = kind === 'live' ? 'var(--red)' : 'var(--muted)';
  }

  function setText(selector, value) {
    var node = panel.querySelector(selector);
    if (node) node.textContent = value === null || value === undefined ? '' : String(value);
  }

  function setMembers(side, value) {
    var node = panel.querySelector('[data-live-members="' + side + '"]');
    if (!node) return;
    var names = (Array.isArray(value) ? value : []).map(function (name) { return String(name); });
    node.textContent = names.join(' / ');
    node.hidden = names.length === 0;
  }

  function applyContext(data, baseline) {
    if (!data || typeof data !== 'object') return;
    if (typeof data.title === 'string') setText('#live-title', data.title);
    var scoreboard = document.getElementById('live-scoreboard');
    var matchup = data.matchup;
    var courtKey = data.selected && (data.selected.id || data.selected.court);
    var ending = endingSequence && endingSequence.court === courtKey ? endingSequence : null;
    var prior = (ending && ending.matchup) || observedGames.get(courtKey) || (pendingAward && pendingAward.court === courtKey ? pendingAward.matchup : null);
    var series = ending ? ending.series : (data.series || []).find(function (item) { return (matchup || prior) && item.project_id === (matchup || prior).project_id; });
    var adjudicated = prior && (data.results || []).some(function (item) { return item.project_id === prior.project_id && item.match_id === prior.match_id && item.adjudicated; });
    if (adjudicated && !matchup) series = null;
    if (!matchup && prior && series && ['running','finished'].includes(series.state) && series.sets.length) {
      var last = series.sets[series.sets.length - 1];
      matchup = Object.assign({}, prior, {score_a:last.score_a,score_b:last.score_b,score_line:last.score_a + ' : ' + last.score_b});
    }
    currentSeriesKey = series ? seriesKey(courtKey, series) : '';
    var selected = data.selected;
    updatePlayer(selected);
    showMatchPresentation(data, baseline);
    if (endingSequence && endingSequence.court === courtKey) {
      matchup = endingSequence.matchup;
      series = endingSequence.series;
      currentSeriesKey = seriesKey(courtKey, series);
    }
    var winsValue = series ? {a:series.wins_a,b:series.wins_b} : null;
    if (series) {
      if (pendingAward && pendingAward.key === currentSeriesKey && !pendingAward.committed) {
        winsValue = displayedWins.get(currentSeriesKey);
      } else displayedWins.set(currentSeriesKey, winsValue);
    }
    ['a','b'].forEach(function (side) {
      var wins = panel.querySelector('[data-live-series="' + side + '"]');
      if (!wins) return;
      wins.hidden = !series || !matchup;
      if (series) { wins.textContent = winsValue[side]; wins.setAttribute('aria-label', '小局胜场 ' + winsValue[side]); }
    });
    if (scoreboard) scoreboard.hidden = !matchup;
    if (matchup) {
      setText('[data-live-name="a"]', matchup.label_a);
      setText('[data-live-name="b"]', matchup.label_b);
      // 团体赛显示本局出场队员，个人赛只保留参赛者姓名。
      setMembers('a', matchup.members_a);
      setMembers('b', matchup.members_b);
    }
    updateScores(Object.assign({}, data, {matchup:matchup}), baseline || !data.matchup || Boolean(matchup && matchup.break_started_at));
    updateStreak(endingSequence && endingSequence.court === courtKey ? null : data.matchup);
    window.RefereeBreak?.syncLive(panel, matchup && matchup.break_started_at);
    positionMatchOutcome();
    panel.dataset.selectedCourt = selected ? selected.court : '';
    document.querySelectorAll('[data-live-feed-court]').forEach(function (chip) {
      var active = !!selected && chip.dataset.liveFeedCourt === selected.court;
      chip.classList.toggle('is-active', active);
      if (active) chip.setAttribute('aria-current', 'page');
      else chip.removeAttribute('aria-current');
    });
  }

  window.addEventListener('resize', function () { positionMatchOutcome(); });
  if (window.ResizeObserver) {
    var outcomeResize = new ResizeObserver(function () { positionMatchOutcome(); });
    [panel, document.getElementById('live-stage'), document.getElementById('live-scoreboard')].forEach(function (node) {
      if (node) outcomeResize.observe(node);
    });
  }

  var initial = document.getElementById('live-initial-context');
  if (initial) {
    try { var initialData = JSON.parse(initial.textContent); var embedded = document.getElementById('live-series-data'); if (embedded) { seriesCache = {revision:initialData.revision,items:JSON.parse(embedded.textContent)}; initialData.series = seriesCache.items; } var embeddedBreak = document.getElementById('live-break-data'); if (embeddedBreak) { breakCache = {revision:initialData.revision,items:JSON.parse(embeddedBreak.textContent)}; applyBreakData(initialData, breakCache.items); } applyContext(initialData, true); } catch (_) { /* 后续接口继续同步 */ }
  }
  var syncUrl = root && root.dataset.syncUrl;
  if (syncUrl) {
    var ensureResults = function (data, court) {
      if (!data || !data.selected) return data;
      var selectedCourt = data.selected.id || data.selected.court;
      var previous = observedGames.get(selectedCourt) || (pendingAward && pendingAward.court === selectedCourt ? pendingAward.matchup : null);
      var needsSeries = !Array.isArray(data.series) && ((data.matchup && /小局比分/.test(data.matchup.meta || '')) || seriesCache.items.some(function (item) { return (data.matchup || previous) && item.project_id === (data.matchup || previous).project_id; }));
      if (needsSeries && seriesCache.revision === data.revision) { data.series = seriesCache.items; needsSeries = false; }
      var departed = previous && (!data.matchup || data.matchup.project_id !== previous.project_id);
      var hasResult = previous && (data.results || []).some(function (item) { return item.project_id === previous.project_id && item.match_id === previous.match_id; });
      if (departed && !hasResult && resultCache.revision === data.revision) {
        data.results = (data.results || []).concat(resultCache.items);
        hasResult = data.results.some(function (item) { return item.project_id === previous.project_id && item.match_id === previous.match_id; });
      }
      var needsResults = departed && !hasResult && (!Array.isArray(data.results) || data.result_schema !== 2) && resultCache.revision !== data.revision;
      var needsBreak = data.matchup && !Object.prototype.hasOwnProperty.call(data.matchup, 'break_started_at');
      if (needsBreak && breakCache.revision === data.revision) { applyBreakData(data, breakCache.items); needsBreak = false; }
      if (!needsSeries && !needsResults && !needsBreak) return data;
      // 兼容旧进程：BO 数据按赛事版本读取，普通单局仅在项目离场时确认结果。
      var pageUrl = new URL(location.href);
      if (court) pageUrl.searchParams.set('court', court);
      return read(pageUrl, {credentials:'same-origin', cache:'no-store'})
        .then(function (response) {
          if (!response.ok) throw new Error('无法确认比赛结果');
          return response.text();
        })
        .then(function (html) {
          var snapshot = new DOMParser().parseFromString(html, 'text/html');
          var results = snapshot.getElementById('live-completed-results');
          data.results = results ? JSON.parse(results.textContent) : [];
          resultCache = {revision:data.revision,items:data.results};
          var breakData = snapshot.getElementById('live-break-data');
          if (breakData) { breakCache = {revision:data.revision,items:JSON.parse(breakData.textContent)}; applyBreakData(data, breakCache.items); }
          var series = snapshot.getElementById('live-series-data');
          if (series) { seriesCache = {revision:data.revision,items:JSON.parse(series.textContent)}; data.series = seriesCache.items; }
          return data;
        });
    };
    var load = function (court, destination, baseline) {
      var stamp = ++requestId;
      loading = true;
      if (destination) panel.setAttribute('aria-busy', 'true');
      var url = new URL(syncUrl, location.href);
      if (court) url.searchParams.set('court', court);
      return read(url, {credentials: 'same-origin', cache: 'no-store'})
        .then(function (response) {
          if (!response.ok) throw new Error('无法获取直播画面');
          return response.json();
        })
        .then(function (data) { return stamp === requestId ? ensureResults(data, court) : null; })
        .then(function (data) {
          if (stamp !== requestId) return;
          if (!data || !Array.isArray(data.feeds)) throw new Error('无效直播信息');
          applyContext(data, baseline || !!destination);
          globalThis.EventSync?.success();
          requestedCourt = court;
          panel.dataset.requestedCourt = court;
          if (destination && destination.href !== location.href) history.pushState(null, '', destination.href);
        })
        .catch(function () {
          if (stamp === requestId) globalThis.EventSync?.failure();
          if (stamp === requestId && destination) setStatus('切换失败，请重试', 'off');
        })
        .finally(function () {
          if (stamp !== requestId) return;
          loading = false;
          panel.removeAttribute('aria-busy');
        });
    };
    var sync = function (baseline) {
      if (!loading) return load(requestedCourt, null, baseline === true);
    };
    document.addEventListener('click', function (event) {
      var chip = event.target.closest('a[data-live-feed-court]');
      if (!chip || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || chip.target === '_blank') return;
      var destination = new URL(chip.href, location.href);
      if (destination.origin !== location.origin || destination.pathname !== location.pathname) return;
      event.preventDefault();
      load(chip.dataset.liveFeedCourt, destination);
    });
    window.addEventListener('popstate', function () {
      requestedCourt = new URL(location.href).searchParams.get('court') || '';
      load(requestedCourt, null, true);
    });
    document.addEventListener('event-sync-retry', function () { sync(true); });
    setInterval(sync, 2500);
    document.addEventListener('visibilitychange', function () { if (!document.hidden) sync(true); });
    window.addEventListener('focus', function () { sync(true); });
    sync();
  }

  function onMessage(e) {
    if (!frame || e.source && e.source !== frame.contentWindow) return;
    // 只接受来自 B站域名的消息
    var origin = String((e && e.origin) || '');
    if (origin && origin.indexOf('bilibili.com') === -1) return;

    var data = e && e.data;
    if (typeof data !== 'string' || data.indexOf('playerOperation-') !== 0) return;
    var payload;
    try { payload = JSON.parse(data.slice('playerOperation-'.length)); }
    catch (err) { return; }
    if (!payload || !payload.type) return;

    var type = payload.type;
    if (type === 'playing') {
      setStatus('直播中', 'live');
    } else if (type === 'liveStateChange') {
      var s = (payload.value && payload.value.status);
      if (s === 1) setStatus('直播中', 'live');
      else if (s === 2) setStatus('轮播中', 'replay');
      else if (s === 0) setStatus('已关播', 'off');
    } else if (type === 'MutePlay') {
      setStatus('直播中', 'live');
    } else if (type === 'NotAutoPlay') {
      setStatus('点画面开始播放', 'live');
    } else if (type === 'paused') {
      setStatus('已暂停', 'off');
    }
  }

  window.addEventListener('message', onMessage, false);
})();
