(() => {
  'use strict';
  const data = window.YAMBDA_ARTIST_INTEREST;
  const find = (id) => document.getElementById(id);
  if (!data) { find('artist-error').hidden = false; return; }
  const groups = [
    ['new', 'Без недавней истории', '0 дней', 'artist-new'],
    ['occasional', 'Выбирали иногда', '1–2 дня', 'artist-occasional'],
    ['regular', 'Выбирали регулярно', '3 дня и больше', 'artist-regular'],
  ];
  const reachWindows = ['За сутки', 'За 3 суток', 'За 7 суток'];
  const depthWindows = ['Первые сутки', 'От 1 до 3 суток', 'От 3 до 7 суток'];
  const fmt = (n, digits = 0) => n.toLocaleString('ru-RU', { maximumFractionDigits: digits });
  const percent = (n, denominator) => denominator ? 100 * n / denominator : null;
  const artist = find('artist-choice');
  for (const row of data.artists) {
    const count = Object.values(row.groups).reduce((total, group) => total + group.episodes, 0);
    const option = node('option', `Артист ${fmt(row.artist_id)} · ${fmt(count)} пар`);
    option.value = String(row.artist_id);
    artist.append(option);
  }

  function node(tag, text, className) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  function panels(container, titles, getMetric, unit, cap) {
    container.replaceChildren(...titles.map((title, i) => {
      const panel = node('section', undefined, 'artist-panel');
      panel.append(node('h3', title));
      for (const [key, name, , color] of groups) {
        const { value, n, total } = getMetric(key, i);
        const row = node('div', undefined, `artist-measure ${color}`);
        const heading = node('div', undefined, 'artist-measure-head');
        heading.append(node('span', name), node('strong', value === null ? '—' : `${fmt(value, 1)}${unit}`));
        const track = node('div', undefined, 'artist-track');
        const bar = node('i');
        bar.style.width = `${Math.min(100, 100 * (value ?? 0) / cap)}%`;
        track.append(bar);
        track.setAttribute('aria-hidden', 'true');
        const scope = total === null ? `${fmt(n)} с известной глубиной` : `${fmt(n)} из ${fmt(total)}`;
        row.append(heading, track, node('small', scope));
        panel.append(row);
      }
      return panel;
    }));
  }

  function render() {
    const selected = data.artists.find((row) => String(row.artist_id) === artist.value)?.groups ?? data.all;
    find('artist-cohorts').replaceChildren(...groups.map(([key, label, definition, color]) => {
      const card = node('article', undefined, `card artist-cohort ${color}`);
      const group = selected[key];
      const rate = percent(group.reach[2], group.episodes);
      card.append(node('h3', label), node('p', `${definition} с глубоким самостоятельным прослушиванием до старта`, 'muted'),
        node('strong', rate === null ? '—' : `${fmt(rate, 1)}%`, 'number'),
        node('p', `Другой трек артиста за 7 суток · ${fmt(group.reach[2])} из ${fmt(group.episodes)}`, 'muted'));
      return card;
    }));
    const reach = (key, i) => ({ value: percent(selected[key].reach[i], selected[key].episodes),
      n: selected[key].reach[i], total: selected[key].episodes });
    const reachCap = Math.min(100, Math.max(10, ...Object.values(selected).map((group) =>
      Math.ceil((percent(group.reach[2], group.episodes) ?? 0) / 10) * 10)));
    panels(find('artist-return'), reachWindows, reach, '%', reachCap);
    find('artist-return-note').textContent = `Общая шкала полос 0–${fmt(reachCap)}%. Окна накопительные, все исходные пары остаются в знаменателе.`;
    const measure = find('depth-measure').value;
    const depth = (key, i) => {
      const group = selected[key];
      switch (measure) {
        case 'seconds': return { value: group.median_seconds[i], n: group.depth_n[i], total: null };
        case 'starts': return { value: percent(group.starts[i], group.episodes), n: group.starts[i], total: group.episodes };
        default: return { value: percent(group.plus[i], group.depth_n[i]), n: group.plus[i], total: group.depth_n[i] };
      }
    };
    const depthCap = measure === 'seconds' ? Math.max(1, ...Object.values(selected).flatMap((group) => group.median_seconds.map((n) => n ?? 0))) : 100;
    panels(find('artist-depth'), depthWindows, depth, measure === 'seconds' ? ' с' : '%', depthCap);
    find('artist-depth-note').textContent = measure === 'starts' ? 'Каждый отрезок считается отдельно. В знаменателе все исходные пары.'
      : `Глубина считается для начатых прослушиваний с известной глубиной. Шкала полос 0–${fmt(depthCap, 1)}${measure === 'seconds' ? ' с' : '%'}.`;
  }

  find('artist-results').hidden = false;
  artist.addEventListener('change', render);
  find('depth-measure').addEventListener('change', render);
  render();
})();
