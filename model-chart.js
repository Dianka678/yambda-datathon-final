(() => {
  'use strict';
  const data = window.YAMBDA_MODEL_DIAGNOSTICS;
  if (!data) return;
  const find = (id) => document.getElementById(id);
  const fmt = (value, digits = 1) => value.toLocaleString('ru-RU', { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const make = (tag, text, className) => {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (className) element.className = className;
    return element;
  };
  const theme = window.YambdaCharts.theme;
  const colors = { constant: theme('neutral'), without: theme('org'), with: theme('rec'), actual: theme('actual') };
  const features = {
    seconds_since_user_start: ['Интервал', 'Время между предыдущим и текущим стартами'],
    minutes_since_listen: ['Интервал', 'Время с последнего старта до конца суток'],
    prior_user_starts_1d: ['Сутки', 'Старты за сутки'],
    starts_24h: ['Сутки', 'Старты за сутки'],
    prior_active_bins_7d: ['Бины', 'Активные пятисекундные бины за неделю'],
    prior_user_starts_30d: ['Месяц', 'Старты слушателя за месяц'],
    prior_user_organic_30d: ['Сам', 'Самостоятельные старты за месяц'],
    prior_track_starts_30d: ['Трек', 'Старты этого трека за месяц'],
    organic_24h: ['Сам', 'Самостоятельные старты за сутки'],
    starts_6h: ['6 ч', 'Старты за 6 часов'],
    starts_7d: ['7 дней', 'Старты за неделю'],
    active_days_7d: ['Дни', 'Дни со стартами за неделю'],
  };
  const descriptions = {
    depth: {
      question: 'Прослушает ли человек больше половины уже начатого рекомендованного трека?',
      axis: 'Прослушали больше половины, %',
      variants: {
        constant: ['Средняя доля на обучении', 'Один прогноз для всех'],
        without: ['Без времени между стартами', 'CatBoost без интервала между запусками.'],
        with: ['С временем между стартами', 'История слушателя и трека. Помогло время от предыдущего запуска до текущего.'],
        logistic: ['Логистическая регрессия', 'История слушателя и трека за сутки, неделю и месяц.'],
      },
      summary: [['constant', 'Базовый прогноз'], ['logistic', 'Логистическая регрессия'], ['with', 'CatBoost']],
      signal: 'Свежий самостоятельный выбор и сдвиг источников не улучшили прогноз глубины в отдельной проверке.',
      source: 'docs/ml.md',
    },
    retention: {
      question: 'Включит ли человек музыку в следующие сутки после активного дня?',
      axis: 'Вернулись слушать музыку, %',
      variants: {
        constant: ['Средняя доля на обучении', 'Один прогноз для всех'],
        without: ['Без истории за неделю', 'Давность последнего старта и активность за сутки, 1 и 6 часов.'],
        with: ['С историей за неделю', 'Добавили число стартов и число активных дней за 7 суток.'],
      },
      summary: [['constant', 'Базовый прогноз'], ['without', 'Логрег без истории за неделю'], ['with', 'Логрег с историей за неделю']],
      signal: 'Помогла недельная активность. Свежий самостоятельный выбор отдельно не дал убедительного улучшения.',
      source: 'reports/retention.md',
    },
  };
  const controls = [...find('ml-switch').querySelectorAll('button')];
  let active = location.hash === '#retention' ? 'retention' : 'depth';

  function chart(lines, xTicks, yTicks) {
    const canvas = find('ml-timeline');
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    const ctx = canvas.getContext('2d');
    ctx.scale(dpr, dpr);
    const l = 30, r = w - 14, t = 11, b = h - 25;
    const axis = (ticks, value, start, end) => start + (end - start) * (value - ticks[0]) / (ticks.at(-1) - ticks[0]);
    const x = (value) => axis(xTicks, value, l, r);
    const y = (value) => axis(yTicks, value, b, t);
    ctx.font = '11px system-ui';
    ctx.fillStyle = theme('muted');
    ctx.textBaseline = 'middle';
    ctx.textAlign = 'right';
    for (const tick of yTicks) {
      ctx.strokeStyle = theme('line');
      ctx.beginPath(); ctx.moveTo(l, y(tick)); ctx.lineTo(r, y(tick)); ctx.stroke();
      ctx.fillText(String(tick), l - 5, y(tick));
    }
    ctx.textAlign = 'center';
    for (const tick of xTicks) ctx.fillText(String(tick), x(tick), b + 14);
    for (const { color, points, fill, dashed } of lines) {
      if (fill && points.length) {
        ctx.fillStyle = fill;
        ctx.beginPath();
        ctx.moveTo(x(points[0][0]), b);
        for (const [px, py] of points) ctx.lineTo(x(px), y(py));
        ctx.lineTo(x(points.at(-1)[0]), b);
        ctx.closePath(); ctx.fill();
      }
      ctx.strokeStyle = color; ctx.fillStyle = color; ctx.lineWidth = 2;
      ctx.setLineDash(dashed ? [5, 4] : []);
      ctx.beginPath();
      points.forEach(([px, py], index) => index ? ctx.lineTo(x(px), y(py)) : ctx.moveTo(x(px), y(py)));
      ctx.stroke();
      ctx.setLineDash([]);
      for (const [px, py] of points) {
        ctx.beginPath(); ctx.arc(x(px), y(py), 4, 0, Math.PI * 2); ctx.fill();
      }
    }
  }

  function draw() {
    const info = data[active];
    const names = [['actual_pct', 'actual'], ['without_pct', 'without'], ['with_pct', 'with']];
    const all = info.weeks.flatMap((week) => names.map(([key]) => week[key]));
    const low = Math.floor(Math.min(...all) / 5) * 5;
    const high = Math.ceil(Math.max(...all) / 5) * 5;
    const ticks = Array.from({ length: Math.max(2, (high - low) / 5 + 1) }, (_, i) => low + i * 5);
    chart(names.map(([value, key]) => ({
      color: colors[key], fill: key === 'actual' ? theme('actual-soft') : null,
      dashed: key === 'without',
      points: info.weeks.map((row) => [row.week, row[value]]),
    })), info.weeks.map((row) => row.week), ticks);
  }

  function matrix(info) {
    const chart = make('table', undefined, 'ml-matrix');
    const head = make('thead');
    const first = make('tr');
    first.append(make('th'));
    for (const key of info.features) {
      const cell = make('th', features[key][0]);
      cell.scope = 'col';
      cell.title = features[key][1];
      first.append(cell);
    }
    head.append(first);
    const body = make('tbody');
    info.rows.forEach((values, i) => {
      const row = make('tr');
      const label = make('th', features[info.features[i]][0]);
      label.title = features[info.features[i]][1];
      label.scope = 'row';
      row.append(label);
      values.forEach(({ rho, n }, j) => {
        const cell = make('td', rho === null ? '—' : fmt(rho, 2));
        cell.title = `${label.title} / ${features[info.features[j]][1]} · ${fmt(n, 0)} наблюдений`;
        const color = rho < 0 ? colors.without : colors.with;
        if (rho !== null) cell.style.backgroundColor = `color-mix(in srgb,${color} ${4 + Math.abs(rho) * 33}%, var(--paper))`;
        row.append(cell);
      });
      body.append(row);
    });
    chart.append(head, body);
    return chart;
  }

  function legend(items) {
    return items.map(([key, label]) => {
      const item = make('span');
      const swatch = make('i', undefined, key === 'without' ? 'ml-dashed' : undefined);
      swatch.style.color = colors[key];
      item.append(swatch, document.createTextNode(label));
      return item;
    });
  }

  function render() {
    const info = data[active];
    const { question, axis, variants, summary, signal, source } = descriptions[active];
    controls.forEach((button) => button.setAttribute('aria-pressed', String(button.dataset.model === active)));
    find('ml-question').textContent = question;
    find('ml-context').textContent = `Поздний тест · ${fmt(info.n, 0)} прогнозов. Каждая точка — доля за одну неделю.`;
    find('ml-week-y').textContent = axis;
    find('ml-method').href = `https://github.com/Dianka678/yambda-datathon-final/blob/main/${source}`;
    const keys = ['constant', 'without', 'with'];
    const max = Math.max(...keys.map((key) => info.models[key].brier));
    find('ml-errors').replaceChildren(...keys.map((key) => {
      const value = info.models[key].brier;
      const row = make('div', undefined, 'ml-error-row');
      const bar = make('div', undefined, 'ml-error-track');
      const fill = make('i');
      fill.style.width = `${value * 100 / max}%`;
      fill.style.background = colors[key];
      bar.append(fill);
      row.append(make('span', variants[key][0]), make('strong', fmt(value, 5)), bar);
      return row;
    }));
    find('ml-models').replaceChildren(...summary.map(([key, title]) => {
      const item = make('div', undefined, 'ml-model');
      const heading = make('div', undefined, 'ml-model-heading');
      const stats = make('div', undefined, 'ml-model-stats');
      const model = info.models[key];
      stats.append(make('span', `ROC-AUC ${fmt(model.roc_auc, 3)}`), make('span', `Brier ${fmt(model.brier, 5)}`));
      heading.append(make('strong', title), stats);
      const detail = key === 'constant'
        ? `${fmt(model.calibration[0].mean_probability * 100, 2)}% · средняя доля на обучении.` : variants[key][1];
      item.append(heading, make('p', detail));
      return item;
    }));
    find('ml-signal').textContent = signal;
    find('ml-matrix').replaceChildren(matrix(info.correlations));
    find('ml-feature-key').replaceChildren(...info.correlations.features.map((key) => {
      const [short, full] = features[key];
      return make('p', `${short} · ${full}`);
    }));
    find('ml-timeline-legend').replaceChildren(...legend([
      ['actual', 'Факт'], ['without', variants.without[0]], ['with', variants.with[0]],
    ]));
    find('ml-timeline').setAttribute('aria-description', info.weeks.map((row) =>
      `Неделя ${row.week}. Факт ${fmt(row.actual_pct)}%, ${variants.without[0]} ${fmt(row.without_pct)}%, ${variants.with[0]} ${fmt(row.with_pct)}%.`).join(' '));
    draw();
  }

  controls.forEach((button) => button.addEventListener('click', () => {
    active = button.dataset.model;
    render();
  }));
  window.addEventListener('hashchange', () => {
    if (location.hash === '#retention') {
      active = 'retention';
      render();
    }
  });
  const observer = new ResizeObserver(draw);
  observer.observe(find('ml-timeline'));
  find('retention').hidden = false;
  render();
})();
