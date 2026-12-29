// Line chart with a crosshair and a table.
function useWidth(ref) {
  const [width, set] = useState(600);
  useEffect(() => { const o = new ResizeObserver(([e]) => set(Math.max(240, Math.round(e.contentRect.width)))); o.observe(ref.current); return () => o.disconnect(); }, []);
  return width;
}
function niceTicks(lo, hi, count = 5) {
  const raw = (hi - lo) / count, power = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((m) => m * power).find((s) => s >= raw);
  const ticks = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-6; v += step) ticks.push(Math.abs(v) < step * 1e-6 ? 0 : v);
  return ticks;
}

// series: [{ name, color, points: [[x, y]] }]; refs: [{ y or x, name }]
function LineChart({ series, refs = [], xName, yName, height = 260, logScale, digits = 2, from, to, label }) {
  const box = useRef(), width = useWidth(box), [at, setAt] = useState(null), [table, setTable] = useState(false);
  const all = series.flatMap((s) => s.points), left = 58, right = 14, bottom = 44, top = 10;
  if (!all.length) return html`<div ref=${box} class="chart"></div>`;
  const xs = all.map((p) => p[0]), ys = all.map((p) => p[1]).concat(refs.filter((r) => r.y !== undefined).map((r) => r.y));
  const x0 = from ?? Math.min(...xs), x1 = to ?? Math.max(...xs), scale = logScale ? Math.log10 : (v) => v;
  let y0 = Math.min(...ys), y1 = Math.max(...ys);
  if (logScale) { y0 *= .85; y1 *= 1.15; } else { const pad = (y1 - y0 || 1) * .07; y0 = y0 >= 0 && y0 < y1 * .4 ? 0 : y0 - pad; y1 += pad; }
  const X = (v) => left + (v - x0) / (x1 - x0 || 1) * (width - left - right), Y = (v) => top + (scale(y1) - scale(v)) / (scale(y1) - scale(y0)) * (height - top - bottom);
  const yTicks = logScale ? [.05, .1, .2, .5, 1, 2, 5, 10, 20].filter((v) => v >= y0 && v <= y1) : niceTicks(y0, y1, 4);
  const xTicks = niceTicks(x0, x1, Math.max(3, Math.floor(width / 130)));
  const nearest = (points, x) => points.reduce((b, p) => (Math.abs(p[0] - x) < Math.abs(b[0] - x) ? p : b), points[0]);
  const move = (e) => { const r = e.currentTarget.getBoundingClientRect(), x = x0 + (e.clientX - r.left - left) / (width - left - right) * (x1 - x0); setAt(x < x0 || x > x1 ? null : nearest(series[0].points, x)[0]); };
  const short = (v) => fmt(v, logScale && v < 1 ? (v < .1 ? 2 : 1) : Number.isInteger(v) ? 0 : 1);
  return html`<div class="chart" ref=${box}>
    <div class="row between wrap">${series.length > 1 ? html`<div class="legend">${series.map((s) => html`<span><i style=${{ borderColor: s.color }}></i>${s.name}</span>`)}</div>` : html`<div class="legend"><span>${series[0].name}</span></div>`}${logScale && html`<span class="muted small">${L("logarithmic scale", "логарифмическая шкала")}</span>`}
      <button type="button" class="link small" onClick=${() => setTable(!table)}>${table ? L("Show the chart", "Показать график") : L("Show as a table", "Показать таблицей")}</button></div>
    ${table ? html`<div style="max-height:260px;overflow:auto"><table><thead><tr><th>${xName}</th>${series.map((s) => html`<th class="r">${s.name}</th>`)}</tr></thead><tbody>
      ${Logic.chartTable(series.map((s) => s.points)).map(([x, ...values]) => html`<tr><td class="num">${fmt(x)}</td>${values.map((v) => html`<td class="r">${v === undefined ? "–" : fmt(v, digits)}</td>`)}</tr>`)}</tbody></table></div>`
    : html`<svg viewBox=${`0 0 ${width} ${height}`} height=${height} role="img" aria-label=${label || yName} onPointerMove=${move} onPointerLeave=${() => setAt(null)}>
      ${yTicks.map((v) => html`<g><line x1=${left} x2=${width - right} y1=${Y(v)} y2=${Y(v)} stroke="#e7ecec" /><text x=${left - 8} y=${Y(v) + 5} text-anchor="end">${short(v)}</text></g>`)}
      <line x1=${left} x2=${width - right} y1=${height - bottom} y2=${height - bottom} stroke="#b9c8ca" />
      ${xTicks.map((v) => html`<text x=${X(v)} y=${height - bottom + 18} text-anchor="middle">${fmt(v)}</text>`)}
      <text x=${(left + width - right) / 2} y=${height - 4} text-anchor="middle">${xName}</text>
      ${refs.map((r) => (r.y !== undefined
        ? html`<g><line x1=${left} x2=${width - right} y1=${Y(r.y)} y2=${Y(r.y)} stroke="#54676c" stroke-width="1.5" stroke-dasharray="6 4" /><text x=${width - right} y=${Y(r.y) - 6} text-anchor="end">${r.name}</text></g>`
        : html`<g><line x1=${X(r.x)} x2=${X(r.x)} y1=${top} y2=${height - bottom} stroke="#54676c" stroke-width="1.5" stroke-dasharray="6 4" /><text x=${X(r.x) + 6} y=${top + 14}>${r.name}</text></g>`))}
      ${series.map((s) => s.points.length > 0 && html`<g><path d=${s.points.map((p, i) => `${i ? "L" : "M"}${X(p[0]).toFixed(1)} ${Y(p[1]).toFixed(1)}`).join("")} fill="none" stroke=${s.color} stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />
        <circle cx=${X(s.points[s.points.length - 1][0])} cy=${Y(s.points[s.points.length - 1][1])} r="4" fill=${s.color} stroke="#fff" stroke-width="2" /></g>`)}
      ${at !== null && html`<line x1=${X(at)} x2=${X(at)} y1=${top} y2=${height - bottom} stroke="#14272c" />`}
    </svg>`}
    ${at !== null && !table && html`<div class="tip" style=${{ left: `${X(at) > width / 2 ? X(at) - 12 : X(at) + 12}px`, top: "44px", transform: X(at) > width / 2 ? "translateX(-100%)" : "none" }}>
      <div class="muted">${xName}: ${fmt(at)}</div>${series.map((s) => [s, nearest(s.points, at)]).map(([s, p]) => p && html`<div><span class="legend" style="display:inline"><i style=${{ borderColor: s.color }}></i></span><b>${fmt(p[1], digits)}</b> <span class="muted">${s.name}${p[0] !== at && `, ${xName.toLowerCase()} ${fmt(p[0])}`}</span></div>`)}</div>`}
  </div>`;
}
