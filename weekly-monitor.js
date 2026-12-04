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

  function weekSummary(index) {
    const current = byWeek.get(index);
    const previous = byWeek.get(index - 1);
    if (!current || !previous || [current, previous].some((week) =>
      !week.organic || !week.recommendation || Object.values(week).some((row) => row.is_partial_week))) {
      find('monitor-summary').textContent = 'Сравнение с предыдущей неделей показываем, когда обе недели полные и доступны оба источника.';
      return;
    }
    const organic = (week) => week.organic.n_events / all(week);
    const depth = (week) => week.recommendation.n_listen_plus / week.recommendation.n_events;
    find('monitor-summary').textContent = `К предыдущей неделе: доля самостоятельных стартов ${change(100 * (organic(current) - organic(previous)))}; глубина рекомендаций ${change(100 * (depth(current) - depth(previous)))}`;
  }

  function render() {
    const mix = find('weekly-mode').value === 'source';
    find('monitor-title').textContent = mix ? 'Откуда пришли первые прослушивания, %' : 'Первые прослушивания больше половины трека, %';
    find('monitor-description').textContent = mix ? 'Делим первые старты каждого источника на сумму стартов обоих источников за неделю.'
      : 'Для каждого источника делим глубокие первые старты на все его первые старты за неделю.';
    const display = mix ? rows.map((row) => ({ ...row, n_listen_plus: row.n_events, n_events: all(byWeek.get(row.week_index)) })) : rows;
    window.YambdaCharts.renderWeeks(display, weekSummary);
  }

  find('weekly').hidden = false;
  find('weekly-mode').addEventListener('change', render);
  render();
})();
