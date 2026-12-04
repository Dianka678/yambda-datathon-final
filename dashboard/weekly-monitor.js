(() => {
  'use strict';
  const release = window.YAMBDA_WEEKS;
  if (!release) return;
  const find = (id) => document.getElementById(id);
  const rows = release.rows.filter((row) => row.period_key === 'overall' && row.length_segment === 'all');
  const byWeek = new Map();
  for (const row of rows) {
    if (!byWeek.has(row.week_index)) byWeek.set(row.week_index, {});
    byWeek.get(row.week_index)[row.source] = row;
  }
  const all = (week) => (week.recommendation?.n_events ?? 0) + (week.organic?.n_events ?? 0);
  const change = (value) => `${value > 0 ? '+' : ''}${value.toLocaleString('ru-RU', { maximumFractionDigits: 1 })} п. п.`;

  function weekChanges(index) {
    const current = byWeek.get(index);
    const previous = byWeek.get(index - 1);
    if (!current || !previous || [current, previous].some((week) =>
      !week.organic?.n_events || !week.recommendation?.n_events || Object.values(week).some((row) => row.is_partial_week))) return null;
    const organic = (week) => week.organic.n_events / all(week);
    const depth = (week) => week.recommendation.n_listen_plus / week.recommendation.n_events;
    return { organic: 100 * (organic(current) - organic(previous)), depth: 100 * (depth(current) - depth(previous)) };
  }

  const flagged = new Set([...byWeek.keys()].filter((index) => {
    const delta = weekChanges(index);
    return delta && delta.organic > 0 && delta.depth < 0;
  }));
  const flagDetails = new Map([...flagged].map((index) => [index, weekChanges(index)]));
  window.YAMBDA_RECOMMENDATION_SIGNALS = flagDetails;
  const artistWeeks = new Map((window.YAMBDA_WEEKLY_ARTIST?.rows ?? []).map((row) => [row.week_index, row]));

  function artistContinuation(index) {
    const current = artistWeeks.get(index);
    const previous = artistWeeks.get(index - 1);
    find('weekly-artist').hidden = !current;
    if (!current) return;
    const samples = previous ? [previous, current] : [current];
    const week = (row) => `Неделя ${row.week_index + 1}${row.partial ? ' · неполная' : ''}`;
    window.YambdaCharts.comparison(find('weekly-artist-chart'), [
      ['any', 'Продолжили слушать артиста'], ['recommendation', 'Включили из рекомендаций'], ['organic', 'Включили самостоятельно'],
    ].map(([key, title]) => ({
      title,
      values: samples.map((row) => ({
        name: week(row), value: 100 * row[key] / row.episodes,
        color: row === current ? '#096b67' : '#77949c',
      })),
    })));
    find('weekly-artist-note').textContent = samples.map((row) =>
      `${week(row)}: ${row.any.toLocaleString('ru-RU')} из ${row.episodes.toLocaleString('ru-RU')} эпизодов с продолжением`).join(' · ');
  }

  function weekSummary(index) {
    artistContinuation(index);
    const delta = weekChanges(index);
    const link = find('selected-week-journey');
    link.hidden = !flagged.has(index);
    if (!link.hidden) link.textContent = `Что слушали дальше на ${index + 1}-й неделе ↓`;
    document.dispatchEvent(new CustomEvent('yambda-week-signal', { detail: flagged.has(index) ? index : null }));
    const summary = find('monitor-summary');
    summary.classList.toggle('signal-highlight', flagged.has(index));
    if (!delta) {
      find('monitor-summary').textContent = 'Сравнение с предыдущей неделей показываем, когда обе недели полные и доступны оба источника.';
      return;
    }
    const prefix = flagged.has(index) ? 'Точка для разбора. ' : '';
    summary.textContent = `${prefix}К предыдущей неделе доля самостоятельных стартов изменилась на ${change(delta.organic)}, доля глубоких стартов из рекомендаций — на ${change(delta.depth)}`;
  }

  function render() {
    const mix = find('weekly-mode').value === 'source';
    find('monitor-title').textContent = mix ? 'Откуда пришли первые прослушивания, %' : 'Первые прослушивания больше половины трека, %';
    find('monitor-description').textContent = mix ? 'Делим первые старты каждого источника на сумму стартов обоих источников за неделю.'
      : 'Для каждого источника делим глубокие первые старты на все его первые старты за неделю.';
    const display = mix ? rows.map((row) => ({ ...row, n_listen_plus: row.n_events, n_events: all(byWeek.get(row.week_index)) })) : rows;
    window.YambdaCharts.renderWeeks(display, weekSummary, flagged);
  }

  find('weekly').hidden = false;
  find('weekly-mode').addEventListener('change', render);
  render();
  const latest = Math.max(...flagged);
  if (Number.isFinite(latest)) {
    const button = find('latest-week-signal');
    button.textContent = `Открыть последнюю отмеченную неделю · ${latest + 1}`;
    button.hidden = false;
    button.addEventListener('click', () => {
      const choice = find('week-choice');
      choice.value = String(latest);
      choice.dispatchEvent(new Event('change'));
    });
  }
  const requestedWeek = new URLSearchParams(location.search).get('week');
  if (requestedWeek && flagged.has(Number(requestedWeek) - 1)) {
    const choice = find('week-choice');
    choice.value = String(Number(requestedWeek) - 1);
    choice.dispatchEvent(new Event('change'));
  }
})();
