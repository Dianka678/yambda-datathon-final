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
        constant: ['Одна вероятность для всех', 'Средняя доля глубоких прослушиваний на обучении.'],
        without: ['Без времени между стартами', 'Переобучили CatBoost без этого интервала. Остальные признаки истории слушателя и трека сохранили.'],
        with: ['С временем между стартами', 'CatBoost знает, сколько прошло от предыдущего запуска музыки до текущего. Например, старты в 12:00 и 12:03 дают 3 минуты, даже если всё это время звучала музыка.'],
        logistic: ['Логистическая регрессия', 'Те же расширенные признаки истории слушателя и трека.'],
        core: ['CatBoost · базовые признаки', 'Время с последнего старта, число стартов слушателя и трека за 30 суток.'],
      },
      source: 'docs/ml.md',
    },
    retention: {
      question: 'Включит ли человек музыку в следующие сутки после активного дня?',
      axis: 'Вернулись слушать музыку, %',
      variants: {
        constant: ['Одна вероятность для всех', 'Средняя доля возвратов на обучении.'],
        without: ['Без истории за неделю', 'Логистическая регрессия. Время с последнего старта до конца суток и активность за сутки, 1 и 6 часов.'],
        with: ['С историей за неделю', 'Та же модель. Добавили число стартов и число активных дней за 7 суток.'],
      },
      source: 'reports/retention.md',
    },
  };
  const controls = [...find('ml-switch').querySelectorAll('button')];
  let active = location.hash === '#retention' ? 'retention' : 'depth';

  function table(heading, rows) {
    const grid = make('table');
    const head = make('thead');
    const title = make('tr');
    for (const label of heading) {
      const cell = make('th', label);
      cell.scope = 'col';
      title.append(cell);
    }
    head.append(title);
    const body = make('tbody');
    for (const row of rows) {
      const line = make('tr');
      row.forEach((value, index) => {
        const cell = make(index ? 'td' : 'th', value);
        if (!index) cell.scope = 'row';
        line.append(cell);
      });
      body.append(line);
    }
    grid.append(head, body);
    return grid;
  }

  function chart(id, lines, xTicks, yTicks, diagonal) {
    const canvas = find(id);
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
    if (diagonal) {
      ctx.setLineDash([4, 4]); ctx.strokeStyle = colors.constant;
      ctx.beginPath(); ctx.moveTo(l, b); ctx.lineTo(r, t); ctx.stroke();
      ctx.setLineDash([]);
    }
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
    const axes = [0, 25, 50, 75, 100];
    chart('ml-calibration', ['constant', 'without', 'with'].map((key) => ({
      color: colors[key],
      points: info.models[key].calibration.filter((row) => row.n >= 100).map((row) => [
        row.mean_probability * 100, row.observed_share * 100,
      ]),
    })), axes, axes, true);
    const names = [['actual_pct', 'actual'], ['without_pct', 'without'], ['with_pct', 'with']];
    const all = info.weeks.flatMap((week) => names.map(([key]) => week[key]));
    const low = Math.floor(Math.min(...all) / 5) * 5;
    const high = Math.ceil(Math.max(...all) / 5) * 5;
    const ticks = Array.from({ length: Math.max(2, (high - low) / 5 + 1) }, (_, i) => low + i * 5);
    chart('ml-timeline', names.map(([value, key]) => ({
      color: colors[key], fill: key === 'actual' ? theme('actual-soft') : null,
      dashed: key === 'without',
      points: info.weeks.map((row) => [row.week, row[value]]),
    })), info.weeks.map((row) => row.week), ticks, false);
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
    const { question, axis, variants, source } = descriptions[active];
    controls.forEach((button) => button.setAttribute('aria-pressed', String(button.dataset.model === active)));
    find('ml-question').textContent = question;
    find('ml-context').textContent = `Поздний тест · ${fmt(info.n, 0)} прогнозов. Каждая точка — доля за одну неделю.`;
    find('ml-week-y').textContent = axis;
    find('ml-method').href = `https://github.com/Dianka678/yambda-datathon-final/blob/main/${source}`;
    const keys = ['constant', 'without', 'with'];
    find('ml-legend').replaceChildren(...legend(keys.map((key) => [key, variants[key][0]])));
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
    find('ml-models').replaceChildren(...['without', 'with'].map((key) => {
      const item = make('div', undefined, 'ml-model');
      const [title, copy] = variants[key];
      item.append(make('strong', title), make('p', copy));
      return item;
    }));
    find('ml-metrics').replaceChildren(table(['Вариант', 'Ошибка ↓', 'ROC-AUC ↑', 'AP ↑', 'Признаки'],
      Object.entries(variants).map(([key, [label, copy]]) => [
        label, fmt(info.models[key].brier, 5), fmt(info.models[key].roc_auc, 3), fmt(info.models[key].average_precision, 3), copy,
      ])));
    find('ml-matrix').replaceChildren(matrix(info.correlations));
    find('ml-feature-key').replaceChildren(...info.correlations.features.map((key) => {
      const [short, full] = features[key];
      return make('p', `${short} · ${full}`);
    }));
    find('ml-cal-values').replaceChildren(table(['Вариант', 'Прогноз, %', 'Факт, %', 'Эпизодов'],
      keys.flatMap((key) => info.models[key].calibration.map((row) => [
        variants[key][0], fmt(row.mean_probability * 100), fmt(row.observed_share * 100), fmt(row.n, 0),
      ]))));
    find('ml-timeline-legend').replaceChildren(...legend([
      ['actual', 'Факт'], ['without', variants.without[0]], ['with', variants.with[0]],
    ]));
    find('ml-week-values').replaceChildren(table(['Неделя', 'Факт, %', `${variants.without[0]}, %`, `${variants.with[0]}, %`],
      info.weeks.map((row) => [
        String(row.week) + (row.partial || row.days < 7 ? ' · неполная' : ''), fmt(row.actual_pct), fmt(row.without_pct), fmt(row.with_pct),
      ])));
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
  ['ml-calibration', 'ml-timeline'].forEach((id) => observer.observe(find(id)));
  find('retention').hidden = false;
  render();
})();
