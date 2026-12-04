(() => {
  'use strict';
  const test = window.YAMBDA_RETENTION?.test;
  if (!test) return;
  const find = (id) => document.getElementById(id);
  const number = (value, digits = 0) => value.toLocaleString('ru-RU', { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const pct = (value) => number(value, 1) + '%';
  const make = (tag, text) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const labels = [
    ['Фактически вернулись', test.actual_pct, 'artist-new'],
    ['Прогноз по активности', test.models.activity.predicted_pct, 'artist-occasional'],
    ['Прогноз с выбором за 1 и 6 часов', test.models.fresh.predicted_pct, 'artist-regular'],
  ];
  for (const [label, value, color] of labels) {
    const panel = make('div');
    panel.className = `artist-panel ${color}`;
    const rate = make('strong', pct(value));
    rate.className = 'retention-score';
    const track = make('div');
    track.className = 'artist-track';
    const bar = make('i');
    bar.style.width = `${value}%`;
    track.append(bar);
    panel.append(make('h3', label), rate, track);
    find('retention-overall').append(panel);
  }
  const [lower, upper] = test.brier_delta_fresh_minus_activity.ci95;
  const conclusion = upper < 0 ? 'Свежий выбор улучшил прогноз в этой проверке.' :
    lower > 0 ? 'Со свежим выбором прогноз в этой проверке стал хуже.' : 'Улучшение прогноза не установлено.';
  find('retention-result').textContent =
    `Поздний тест · ${number(test.n)} прогнозов для ${number(test.users)} слушателей. Ошибка вероятностей (Brier, меньше — лучше) ${number(test.models.activity.brier, 5)} без короткого сигнала и ${number(test.models.fresh.brier, 5)} с ним. ${conclusion}`;
  const table = find('retention-weeks');
  table.append(make('caption', 'Факт и прогноз по неделям · доля возврата, %'));
  const head = make('thead');
  const headings = make('tr');
  for (const label of ['Неделя теста', 'Прогнозов', 'Реальные данные, %', 'Прогноз по активности, %', 'Прогноз со свежим выбором, %']) {
    const cell = make('th', label);
    cell.scope = 'col';
    headings.append(cell);
  }
  head.append(headings);
  const body = make('tbody');
  for (const row of test.weeks) {
    const line = make('tr');
    const week = make('th', `${row.week}${row.days < 7 ? ` · ${row.days} дн.` : ''}`);
    week.scope = 'row';
    line.append(week);
    for (const value of [number(row.n), pct(row.actual_pct), pct(row.activity_pct), pct(row.fresh_pct)]) line.append(make('td', value));
    body.append(line);
  }
  table.append(head, body);
  find('retention').hidden = false;
})();
