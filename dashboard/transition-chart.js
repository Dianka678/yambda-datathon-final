(() => {
  'use strict';

  const data = window.YAMBDA_TRANSITIONS;
  if (!data) return;
  const find = (id) => document.getElementById(id);
  const number = (value) => value.toLocaleString('ru-RU');
  const pct = (count, total) => total ? (count * 100 / total).toLocaleString('ru-RU', { maximumFractionDigits: 1 }) + '%' : '—';
  const totalOf = (rows) => rows.reduce((sum, row) => sum + row.n, 0);
  const routes = [
    ['recommendation', 'Включили из рекомендаций', '#096b67'], ['organic', 'Выбрали сами', '#b04d31'],
    ['none', 'Нового старта за сутки нет', '#9aa9ae'], ['ambiguous', 'Порядок стартов неизвестен', '#596875'],
  ];
  const artistRows = [['same_track', 'Тот же трек'], ['same_artist', 'Другой трек того же артиста'],
    ['different_artist', 'Другой артист'], ['unknown', 'Артист неизвестен']];
  const soundRows = [['similar', 'Похожее звучание'], ['different', 'Другое звучание'], ['unknown', 'Звучание неизвестно']];
  const periods = find('journey-period');
  const signals = window.YAMBDA_RECOMMENDATION_SIGNALS ?? new Map();

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function drawDetails(rows) {
    const detail = rows.filter((row) => row.next_source === find('journey-next').value);
    const otherArtists = totalOf(detail.filter((row) => row.artist === 'different_artist'));
    const comparable = detail.filter((row) => row.artist === 'different_artist' && row.sound !== 'unknown');
    const nDifferent = totalOf(comparable.filter((row) => row.sound === 'different'));
    const nComparable = totalOf(comparable);
    find('journey-highlight').textContent = nComparable
      ? `Для переходов к другому артисту удалось сравнить ${number(nComparable)} из ${number(otherArtists)} пар. Из сопоставимых пар ${number(nDifferent)} звучали по-разному (${pct(nDifferent, nComparable)}).`
      : 'Для выбранного маршрута нет переходов к другому артисту с двумя доступными аудиоэмбеддингами.';
    const selectedTotal = totalOf(detail);
    find('journey-detail-size').textContent = `Доли среди ${number(selectedTotal)} следующих стартов выбранного источника.`;
    const audio = [];
    find('journey-detail').replaceChildren(...artistRows.map(([artist, label]) => {
      const group = detail.filter((row) => row.artist === artist);
      const count = totalOf(group);
      const node = element('div', undefined, 'journey-row');
      const title = element('div', undefined, 'journey-row-head');
      title.append(element('span', label), element('strong', pct(count, selectedTotal)));
      const track = element('div', undefined, 'journey-track');
      const fill = element('i');
      fill.style.width = selectedTotal ? `${100 * count / selectedTotal}%` : '0%';
      track.append(fill);
      node.append(title, track, element('small', number(count)));
      if (artist !== 'same_track' && count) {
        const audioRow = element('div', undefined, 'journey-row');
        audioRow.append(element('strong', label));
        const breakdown = element('div', undefined, 'sound-breakdown');
        for (const [sound, soundLabel] of soundRows) {
          const n = totalOf(group.filter((row) => row.sound === sound));
          breakdown.append(element('span', `${soundLabel} · ${number(n)}`, `sound-${sound}`));
        }
        audioRow.append(breakdown);
        audio.push(audioRow);
      }
      return node;
    }));
    find('journey-sound').replaceChildren(...audio);
  }

  function render() {
    const current = periods.value;
    const chosen = current === 'overall' ? data.distribution : data.weekly[current];
    const delta = signals.get(Number(current));
    const note = find('journey-week-note');
    note.hidden = !delta;
    if (delta) {
      const points = (n) => Math.abs(n).toLocaleString('ru-RU', { maximumFractionDigits: 1 });
      note.textContent = `Неделя ${Number(current) + 1}, точка спада. К предыдущей неделе доля глубоких рекомендованных прослушиваний снизилась на ${points(delta.depth)} п. п., а доля самостоятельных стартов выросла на ${points(delta.organic)} п. п. Диаграмма показывает, что включали дальше после стартов этой недели.`;
    }
    const rows = chosen[find('journey-start').value];
    const total = totalOf(rows);
    find('journey-size').textContent = `Проверили ${number(total)} исходных прослушиваний, после которых в логе есть полные сутки наблюдения.`;
    const bar = find('journey-bar');
    const summary = find('journey-summary');
    bar.replaceChildren();
    summary.replaceChildren();
    for (const [key, label, color] of routes) {
      const n = totalOf(rows.filter((row) => row.next_source === key));
      const segment = element('i');
      segment.style.width = total ? `${100 * n / total}%` : '0';
      segment.style.background = color;
      bar.append(segment);
      const stat = element('div', undefined, 'journey-stat');
      const dot = element('i');
      dot.style.background = color;
      dot.setAttribute('aria-hidden', 'true');
      stat.append(dot, element('span', label), element('strong', pct(n, total)), element('small', number(n)));
      summary.append(stat);
    }
    drawDetails(rows);
  }

  find('transition').hidden = false;
  for (const index of [...signals.keys()].sort((a, b) => b - a)) {
    if (!data.weekly?.[index]) continue;
    const option = element('option', `Неделя ${index + 1} · меньше глубоких прослушиваний из рекомендаций`);
    option.value = String(index);
    periods.append(option);
  }
  const week = new URLSearchParams(location.search).get('week');
  if (week && signals.has(Number(week) - 1) && data.weekly?.[Number(week) - 1]) periods.value = String(Number(week) - 1);
  document.addEventListener('yambda-week-signal', ({ detail }) => {
    periods.value = detail !== null && data.weekly?.[detail] ? String(detail) : 'overall';
    render();
  });
  periods.addEventListener('change', render);
  find('journey-start').addEventListener('change', render);
  find('journey-next').addEventListener('change', render);
  render();
})();
