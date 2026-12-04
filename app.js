(() => {
  'use strict';

  const release = window.YAMBDA_RELEASE;
  const weekly = window.YAMBDA_WEEKS;
  const charts = window.YambdaCharts;
  const el = (id) => document.getElementById(id);
  if (!release) {
    el('failure').hidden = false;
    return;
  }

  const sources = ['recommendation', 'organic'];
  const names = { recommendation: 'Рекомендации', organic: 'Самостоятельный выбор' };
  const styles = { recommendation: 'rec', organic: 'org' };
  const segments = { lt120: 'Меньше 120 с', '120_to_lt240': '120–239 с', ge240: 'От 240 с', unknown: 'Неизвестная длина' };
  const rows = new Map(release.rows.map((row) => [[row.period_key, row.length_segment, row.source].join('/'), row]));
  const get = (period, segment, source) => rows.get([period, segment, source].join('/'));
  const fmt = (value, digits = 0) => new Intl.NumberFormat('ru-RU', { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value);
  const signed = (value, digits = 2) => `${value > 0 ? '+' : ''}${fmt(value, digits)}`;
  const share = (row) => row?.n_events ? 100 * row.n_listen_plus / row.n_events : null;
  const median = (row) => row?.median_seconds ?? null;

  function node(tag, text, className) {
    const item = document.createElement(tag);
    if (text !== undefined) item.textContent = text;
    if (className) item.className = className;
    return item;
  }

  function metric(title, value, description, flavor = '') {
    const card = node('article', undefined, `card kpi ${flavor}`);
    card.append(node('h3', title), node('strong', value, 'number'), node('p', description, 'muted'));
    return card;
  }

  function chart(container, period, active, getValue, cap, unit) {
    const bins = Object.entries(segments).filter(([key]) =>
      key !== 'unknown' || active === key || sources.some((source) => get(period, key, source)));
    container.replaceChildren(...bins.map(([key, title]) => {
      const group = node('section', undefined, `segment${key === active ? ' active' : ''}`);
      group.append(node('h4', title));
      for (const source of sources) {
        const value = getValue(get(period, key, source));
        const label = value === null ? 'нет данных' : `${fmt(value, 1)}${unit}`;
        const row = node('div', undefined, 'bar');
        row.setAttribute('aria-label', `${names[source]}, ${label}`);
        const track = node('span', undefined, 'track');
        track.setAttribute('aria-hidden', 'true');
        if (value !== null) {
          const fill = node('i', undefined, styles[source]);
          fill.style.width = `${Math.min(100, 100 * value / cap)}%`;
          track.append(fill);
        }
        row.append(track, node('span', label));
        group.append(row);
      }
      return group;
    }));
  }

  function render() {
    const period = el('period').value;
    const segment = el('length').value;
    const selected = sources.map((source) => get(period, segment, source));
    const [rec, org] = selected.map(share);
    const scope = selected.find(Boolean);
    const cards = selected.map((row, i) => {
      const source = sources[i];
      return metric(names[source], row ? `${fmt(share(row), 2)}%` : '—',
        row ? `${fmt(row.n_listen_plus)} из ${fmt(row.n_events)} · ${fmt(row.n_users)} слушателей` : 'Нет пригодных событий',
        `${styles[source]}-kpi`);
    });
    cards.push(metric('Разница по событиям', rec !== null && org !== null ? `${signed(rec - org)} п. п.` : '—',
      scope?.paired_gap_pp != null ? `Внутри слушателей ${signed(scope.paired_gap_pp)} п. п. · ${fmt(scope.n_paired_users)} с обоими источниками` : 'Для парного сравнения недостаточно данных'));
    el('selection').textContent = `${el('period').selectedOptions[0].text} · ${el('length').selectedOptions[0].text}`;
    el('metrics').replaceChildren(...cards);
    el('scope').textContent = scope ? `Охват среза · ${fmt(scope.n_users_union)} уникальных слушателей` : '';
    const secondsCap = Math.max(1, ...Object.keys(segments).flatMap((key) => sources.map((source) => median(get(period, key, source)) ?? 0)));
    chart(el('ratio-chart'), period, segment, share, 100, '%');
    chart(el('time-chart'), period, segment, median, secondsCap * 1.05, ' с');
    if (weekly?.analysis_run_id === release.analysis_run_id) {
      charts.renderWeeks(weekly.rows.filter((row) => row.period_key === period && row.length_segment === segment));
    } else {
      el('dynamics').hidden = true;
    }
  }

  el('artist-value').textContent = `${signed(release.h16.lift_pp)} п. п.`;
  el('artist-detail').textContent = `Разница в доле стартов, где прослушали больше половины. Сравнили треки сопоставимой длины у одних и тех же ${fmt(release.h16.users)} слушателей. Интервал 95% от ${signed(release.h16.ci[0])} до ${signed(release.h16.ci[1])} п. п.`;
  el('slot-value').textContent = `${fmt(release.h19.baseline_pct, 2)}% → ${fmt(release.h19.one_slot_pct, 2)}%`;
  el('slot-detail').textContent = `Так изменилась доля дней, когда в смоделированном топ‑3 был недавно выбранный артист. Проверили ${fmt(release.h19.days)} пользовательских дней. Улучшение глубины прослушивания пока не установлено.`;
  charts.comparison(el('slot-chart'), [{ title: 'Дни с недавно выбранным артистом в топ‑3', values: [
    { name: 'Базовый список', value: release.h19.baseline_pct, color: 'var(--neutral)' },
    { name: 'С одним слотом', value: release.h19.one_slot_pct, color: 'var(--rec)' },
  ] }], 2);
  if (weekly?.analysis_run_id === release.analysis_run_id && weekly.taste) {
    const { taste } = weekly;
    charts.comparison(el('taste-chart'), ['Первые 24 часа', 'Следующие 24 часа'].map((title, index) => ({ title, values: [
      { name: 'Редкое звучание', value: taste.rare[index], color: 'var(--org)' },
      { name: 'Привычное звучание', value: taste.habitual[index], color: 'var(--rec)' },
    ] })));
    el('taste-detail').textContent = `У ${fmt(taste.users)} слушателей доля повторного самостоятельного выбора редкого звучания упала на ${fmt(taste.drop_difference_pp, 1)} п. п. сильнее. В позднем окне всего ${fmt(taste.late_users)} слушателей. Для глубины рекомендаций данных недостаточно.`;
  } else {
    el('taste-chart').closest('article').hidden = true;
  }
  el('release').textContent = `Релиз PostgreSQL ${release.analysis_run_id} · ${release.metric_version} · ${release.cohort}`;
  el('period').addEventListener('change', render);
  el('length').addEventListener('change', render);
  render();
})();
