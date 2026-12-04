(() => {
  'use strict';

  const sources = ['recommendation', 'organic'];
  const names = ['Рекомендации', 'Самостоятельный выбор'];
  const style = getComputedStyle(document.documentElement);
  const theme = (name) => style.getPropertyValue(`--${name}`).trim();
  const palette = [theme('rec'), theme('org')];
  const pct = (value, digits = 1) => value.toLocaleString('ru-RU', { minimumFractionDigits: digits, maximumFractionDigits: digits }) + '%';
  const valueOf = (row) => row ? 100 * row.n_listen_plus / row.n_events : null;

  function create(tag, text, className) {
    const item = document.createElement(tag);
    if (text !== undefined) item.textContent = text;
    if (className) item.className = className;
    return item;
  }

  function renderWeeks(rows, onFocus = () => {}, flagged = new Set()) {
    const canvas = document.getElementById('weekly-chart');
    const choice = document.getElementById('week-choice');
    const focus = document.getElementById('week-focus');
    const note = document.getElementById('week-note');
    const table = document.getElementById('week-table');
    const byWeek = new Map();
    for (const row of rows) {
      if (!byWeek.has(row.week_index)) byWeek.set(row.week_index, {});
      byWeek.get(row.week_index)[row.source] = row;
    }
    const keys = [...byWeek.keys()].sort((a, b) => a - b);
    const previous = choice.value;
    const partial = (week) => Object.values(byWeek.get(week)).some((row) => row.is_partial_week);
    choice.replaceChildren(...keys.map((week) => {
      const option = create('option', `${week + 1}${partial(week) ? ' · неполная' : ''}${flagged.has(week) ? ' · точка для разбора' : ''}`);
      option.value = String(week);
      return option;
    }));
    if (keys.includes(Number(previous)) && previous !== '') choice.value = previous;
    else if (keys.length) choice.value = String(keys.findLast((week) => !partial(week)) ?? keys.at(-1));

    const weekX = (week, width) => keys.at(-1) === keys[0] ? (width + 21) / 2
      : 39 + (width - 57) * (week - keys[0]) / (keys.at(-1) - keys[0]);
    function markedWeek(event) {
      const bounds = canvas.getBoundingClientRect();
      const offset = event.clientX - bounds.left;
      return [...flagged].map((week) => [week, Math.abs(weekX(week, bounds.width) - offset)])
        .filter(([, distance]) => distance <= 12).sort((a, b) => a[1] - b[1])[0]?.[0];
    }

    function draw() {
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      if (!width || !height || !keys.length) return;
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      const ctx = canvas.getContext('2d');
      ctx.scale(dpr, dpr);
      const left = 39, right = width - 18, top = 12, bottom = height - 33;
      const low = keys[0], high = keys.at(-1);
      const x = (week) => weekX(week, width);
      const y = (rate) => bottom - (bottom - top) * rate / 100;
      ctx.font = '12px system-ui';
      ctx.fillStyle = theme('muted');
      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
      for (let tick = 0; tick <= 100; tick += 25) {
        ctx.strokeStyle = theme('line');
        ctx.beginPath(); ctx.moveTo(left, y(tick)); ctx.lineTo(right, y(tick)); ctx.stroke();
        ctx.fillText(String(tick), left - 8, y(tick));
      }
      for (const week of flagged) {
        ctx.fillStyle = theme('signal-mark');
        ctx.fillRect(x(week) - 3, top, 6, bottom - top);
        ctx.fillStyle = theme('signal');
        ctx.beginPath(); ctx.arc(x(week), top, 4, 0, Math.PI * 2); ctx.fill();
      }
      const focused = Number(choice.value);
      ctx.strokeStyle = theme('selection');
      ctx.setLineDash([3, 4]);
      ctx.beginPath(); ctx.moveTo(x(focused), top); ctx.lineTo(x(focused), bottom); ctx.stroke();
      ctx.setLineDash([]);
      ctx.textAlign = 'center';
      const tickEvery = Math.max(1, Math.ceil((high - low) / Math.max(1, Math.floor((right - left) / 56))));
      for (let week = low; week <= high; week += tickEvery) ctx.fillText(String(week + 1), x(week), bottom + 15);
      for (const [index, source] of sources.entries()) {
        ctx.lineWidth = 2.1;
        ctx.strokeStyle = palette[index];
        ctx.fillStyle = palette[index];
        ctx.beginPath();
        let previousWeek = -Infinity;
        for (const week of keys) {
          const rate = valueOf(byWeek.get(week)[source]);
          if (rate === null) continue;
          const start = week !== previousWeek + 1;
          if (start) ctx.moveTo(x(week), y(rate));
          else ctx.lineTo(x(week), y(rate));
          previousWeek = week;
        }
        ctx.stroke();
        for (const week of keys) {
          const rate = valueOf(byWeek.get(week)[source]);
          if (rate === null) continue;
          ctx.beginPath(); ctx.arc(x(week), y(rate), week === focused ? 5 : 2.6, 0, Math.PI * 2); ctx.fill();
        }
      }
    }

    function refreshFocus() {
      const week = Number(choice.value);
      const row = byWeek.get(week);
      focus.replaceChildren();
      if (!row) {
        focus.append(create('p', 'Для выбранного среза нет недельных данных.'));
        onFocus(null);
        return;
      }
      focus.append(create('strong', `Неделя ${week + 1}${partial(week) ? ' · неполная' : ''}`));
      for (const [index, source] of sources.entries()) {
        const count = row[source];
        const detail = count ? `${pct(valueOf(count))} · ${count.n_listen_plus.toLocaleString('ru-RU')} из ${count.n_events.toLocaleString('ru-RU')}` : 'нет данных';
        focus.append(create('span', `${names[index]} ${detail}`));
      }
      onFocus(week);
      draw();
    }

    const grid = create('table');
    const header = create('tr');
    for (const heading of ['Неделя', ...names]) header.append(create('th', heading));
    const thead = create('thead'); thead.append(header); grid.append(thead);
    const body = create('tbody');
    for (const week of keys) {
      const row = create('tr');
      row.append(create('th', `${week + 1}${partial(week) ? '*' : ''}`));
      for (const source of sources) {
        const count = byWeek.get(week)[source];
        row.append(create('td', count ? `${pct(valueOf(count))} (${count.n_listen_plus} из ${count.n_events})` : '—'));
      }
      body.append(row);
    }
    grid.append(body);
    table.replaceChildren(grid);
    note.textContent = keys.some(partial) ? '* Неполная неделя пересекает границу выбранного окна или лога.' : '';
    choice.disabled = !keys.length;
    canvas.hidden = !keys.length;
    choice.onchange = refreshFocus;
    canvas.onmousemove = flagged.size ? (event) => {
      canvas.style.cursor = markedWeek(event) === undefined ? '' : 'pointer';
    } : null;
    canvas.onclick = flagged.size ? (event) => {
      const week = markedWeek(event);
      if (week === undefined) return;
      choice.value = String(week);
      refreshFocus();
    } : null;
    if (canvas.weekObserver) canvas.weekObserver.disconnect();
    canvas.weekObserver = new ResizeObserver(draw);
    canvas.weekObserver.observe(canvas);
    refreshFocus();
  }

  function comparison(target, groups, digits = 1) {
    target.replaceChildren(...groups.map(({ title, values }) => {
      const group = create('div', undefined, 'mini-group');
      group.append(create('strong', title));
      for (const { name, value, color } of values) {
        const row = create('div', undefined, 'mini-row');
        row.append(create('span', name));
        const track = create('span', undefined, 'mini-track');
        track.setAttribute('aria-hidden', 'true');
        const bar = create('i');
        bar.style.backgroundColor = color;
        bar.style.width = `${value}%`;
        track.append(bar);
        row.append(track, create('strong', pct(value, digits)));
        group.append(row);
      }
      return group;
    }));
  }

  window.YambdaCharts = { renderWeeks, comparison, theme };
})();
