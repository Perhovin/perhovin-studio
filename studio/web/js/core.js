// State of the window, two languages and the parts every screen is made of.
const { html, render, useState, useEffect, useRef, useMemo } = window.htmPreact;
const { Kin, Logic } = window;

const S = { lang: "en", page: "home", explain: false, dialog: null, toast: null, tab: {}, checking: false, overlay: 50, events: [], filter: "all", kinds: [], older: false, leadBy: "sliders", pose: "rest", movement: null, calibrate: null,
  cell: null, next: null, held: false, closing: false, review: null, through: false, discard: false, number: 0, dataStep: 1, share: 10,
  shownRun: null, against: null, fresh: false, checkpoint: null,
  runModel: null, verdict: null, launch: null, model: null, why: "", cause: null, found: {}, replays: {}, sending: null, places: null, trash: null, backup: "", trial: null, attempt: 0, plannedTrial: null, follows: null,
  point: null, plan: null, step: 10, atOnce: false, ruler: null, measuring: null, speaking: null, heard: null, adding: null, simulate: null, episode: 0, simulated: null, projects: null, opening: null, after: null, form: {}, aim: false, thing: null };
const L = (en, ru) => (S.lang === "ru" ? ru.replace(/(\d) %/g, "$1\u00a0%") : en);
let queued = false;
function update(patch) {
  if (patch) Object.assign(S, patch);
  if (queued) return;
  queued = true;
  queueMicrotask(() => { queued = false; render(html`<${App} />`, document.getElementById("app")); });
}
const go = (page, tab) => { if (tab) S.tab[page] = tab; update({ page, explain: false }); };

const locale = () => (S.lang === "ru" ? "ru-RU" : "en-US");
const fmt = (n, d = 0) => (Math.abs(n) < 0.5 / 10 ** d ? 0 : Number(n)).toLocaleString(locale(), { minimumFractionDigits: d, maximumFractionDigits: d }).replace("-", "−");
const pct = (p) => (S.lang === "ru" ? `${fmt(p * 100)}\u00a0%` : `${fmt(p * 100)}%`);
const minutes = (s) => (s < 90 ? `${fmt(s)} ${L("s", "с")}` : s < 5970 ? `${fmt(s / 60)} ${L("min", "мин")}` : `${fmt(Math.floor((s + 30) / 3600))} ${L("h", "ч")} ${fmt(Math.floor((s + 30) / 60) % 60)} ${L("min", "мин")}`);
const size = (bytes) => (bytes >= 1e9 ? `${fmt(bytes / 1e9, 1)} ${L("GB", "ГБ")}` : bytes >= 1e6 ? `${fmt(bytes / 1e6)} ${L("MB", "МБ")}` : `${fmt(Math.ceil(bytes / 1e3))} ${L("KB", "КБ")}`);
const day = (iso, clock = true) => new Date(iso).toLocaleString(locale(), { day: "numeric", month: "long", ...(clock && { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }) });
const clockOf = (iso) => new Date(iso).toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
// Russian needs three forms: 1 эпизод, 2 эпизода, 5 эпизодов.
const plural = (n, one, many, ru1, ru2, ru5) => (S.lang === "ru" ? `${fmt(n)} ${n % 10 === 1 && n % 100 !== 11 ? ru1 : [2, 3, 4].includes(n % 10) && ![12, 13, 14].includes(n % 100) ? ru2 : ru5}` : `${fmt(n)} ${n === 1 ? one : many}`);
const episodesText = (n) => plural(n, "episode", "episodes", "эпизод", "эпизода", "эпизодов");
const seconds = (n, d = 1) => `${fmt(n, d)} ${L("s", "с")}`;
const outOf = (a, b) => L(`${a} of ${b}`, `${a} из ${b}`);
const quote = (text) => L(`“${text}”`, `«${text}»`);
const JOINTS = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"];
const joint = (i) => { const name = word("joint", JOINTS[i]); return name[0].toUpperCase() + name.slice(1); };
const unit = (i) => (i === 5 ? "%" : "°");
const inner = ([lo, hi]) => [Math.ceil(lo), Math.floor(hi)];      // whole degrees inside the limits

// Texts from messages.json. Names of devices and joints are translated, numbers follow the language.
const word = (key, value) => {
  if (Array.isArray(value)) return value.map((v) => word(key, v)).join(", ");
  if (key === "record" || /^(takes|launches|datasets|runs|models|trials|calibrations|cases)\//.test(value)) return recordName(value);
  if (key === "condition") return conditionName(value);
  if (key === "thing") { const one = Link.program.settings.scene.things.find((t) => t.id === value); return one ? two(one.name) : value; }
  if (typeof value === "number") return value.toLocaleString(locale(), { maximumFractionDigits: 2 }).replace("-", "−");
  const name = Link.texts.names[/^(devices?|camera)$/.test(key) && value === "gripper" ? "gripper_camera" : value];
  return name ? L(...name) : String(value);
};
const fill = (texts, params = {}) => (texts ? L(...texts).replace(/\{(\w+)\}/g, (all, key) => (key in params ? word(key, params[key]) : all)) : "");
const problemText = (p, part) => fill(Link.texts.problems[p.code][part], p.params);
const solvedText = (p) => problemText(p, "back") || fill(Link.texts.solved).replace("{problem}", problemText(p, "what"));
const reasonText = (r) => fill(Link.texts.reasons[r.code], r.params);
const wayText = (no) => `${fill(Link.texts.ways[no.code], no.params)}${no.params.step ? ` ${L(`Step ${no.params.step} of the movement.`, `Шаг ${no.params.step} движения.`)}` : ""}${no.params.tilts ? ` ${L(`Here the tilt can be from ${fmt(no.params.tilts[0])}° to ${fmt(no.params.tilts[1])}°.`, `Здесь наклон может быть от ${fmt(no.params.tilts[0])}° до ${fmt(no.params.tilts[1])}°.`)}` : ""}`;
const refusedText = ({ refused, params }) => `${fill(Link.texts.refusals[refused], params)}${params && params.why ? ` ${wayText(params.why)}` : ""}`;
const refused = (answer) => { if (answer && answer.refused) say(refusedText(answer)); return Boolean(answer && answer.refused); };
const tell = async (cmd, params) => !refused(await Link.tell(cmd, params));

// Checkpoints come while a run is going, so they do not stand among the files of its record.
const bytesOf = (id) => Link.program.records[id].bytes + (((Link.training && Link.training.runs[id]) || {}).checkpoints || []).reduce((a, one) => a + one.bytes, 0);
// "datasets/1.0" is shown as "Dataset 1.0".
function recordName(id) {
  const [kind, name] = id.split("/");
  if (kind === "calibrations") {
    const date = day(name.slice(0, 10), false), number = name.slice(11) ? ` (${name.slice(11)})` : "";
    return L(`Calibration of ${date}${number}`, `Калибровка от ${date}${number}`);
  }
  if (kind === "takes" || kind === "launches") {
    const date = day(`${name.slice(0, 10)}T${name.slice(11, 13)}:${name.slice(13, 15)}:${name.slice(15, 17)}`);
    return kind === "takes" ? L(`Take of ${date}`, `Запись от ${date}`) : L(`Launch of ${date}`, `Работа от ${date}`);
  }
  return `${{ datasets: L("Dataset", "Набор"), runs: L("Run", "Запуск"), models: L("Model", "Модель"), trials: L("Trial", "Испытание"), cases: L("Case", "Случай") }[kind]} ${name.replace(/^(model|run)-/, "")}`;
}

const Icon = ({ name }) => {
  const shapes = {
    good: ["#19703f", "M6 11.5l3.4 3.4L16.5 8"], warn: ["#8a5200", "M11 6.2v6M11 15.4v.4"], bad: ["#a32020", "M7.5 7.5l7 7M14.5 7.5l-7 7"],
    none: ["#7c8f94", "M7 11h8"], wait: ["#7c8f94", "M11 7v4.2l3 1.8"],
  };
  const [color, path] = shapes[name];
  return html`<svg class="ico" viewBox="0 0 22 22" aria-hidden="true"><circle cx="11" cy="11" r="10" fill=${color} /><path d=${path} fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" /></svg>`;
};
// Thin drawings for the menu, one for every screen.
const LINES = {
  projects: "M3.500 6.500V17.500h15V7.500h-8l-2-2.500h-5zM3.500 10.500h15", task: "M11 3.500a7.500 7.500 0 1 0 7.500 7.500M11 7.500a3.500 3.500 0 1 0 3.500 3.500M11 11l7-7M15.500 3.500v3h3",
  home: "M3.5 10.5L11 4l7.5 6.5M5.5 9v9h11V9M9 18v-5h4v5", arm: "M4 18.5h7M7.5 18.5V13l3-6 5 2.5M15.5 9.5l3-1.5M15.5 9.5l2 3M10.5 7m-1.5 0a1.5 1.5 0 1 0 3 0a1.5 1.5 0 1 0-3 0",
  record: "M11 11m-7.5 0a7.5 7.5 0 1 0 15 0a7.5 7.5 0 1 0-15 0M11 11m-2.8 0a2.8 2.8 0 1 0 5.6 0a2.8 2.8 0 1 0-5.6 0", data: "M4 6c0-3.4 14-3.4 14 0v10c0 3.4-14 3.4-14 0zM4 6c0 3.4 14 3.4 14 0M4 11c0 3.4 14 3.4 14 0",
  train: "M4 4v14h14.5M7 14.5c1.5-5.5 4-7.5 10-8", trials: "M4 6l1.5 1.5L8 5M4 12l1.5 1.5L8 11M4 18l1.5 1.5L8 17M11 6.500h7.500M11 12.500h7.500M11 18.500h7.500", models: "M11 3.500l7 3.700v7.600l-7 3.700-7-3.700V7.200zM4 7.200l7 3.800 7-3.800M11 11v7.500",
  run: "M7 4.500v13l10.500-6.500z", coordinates: "M11 11m-5.500 0a5.500 5.500 0 1 0 11 0a5.500 5.500 0 1 0-11 0M11 2.500v5M11 14.500v5M2.500 11h5M14.500 11h5", simulation: "M3.500 5h15v9.500h-15zM8 18.500h6M11 14.500v4",
  voice: "M11 3.500a2.500 2.500 0 0 1 2.500 2.500v4.500a2.500 2.500 0 0 1-5 0V6a2.500 2.500 0 0 1 2.500-2.500M5.500 10.500a5.500 5.500 0 0 0 11 0M11 16v3", journal: "M5.500 3.500h11v15h-11zM8.500 7.500h5M8.500 11h5M8.500 14.500h3",
  settings: "M3.500 7h8M15.500 7h3M3.500 15h3M10.500 15h8M13.500 7m-2 0a2 2 0 1 0 4 0a2 2 0 1 0-4 0M8.500 15m-2 0a2 2 0 1 0 4 0a2 2 0 1 0-4 0", help: "M11 11m-7.500 0a7.500 7.500 0 1 0 15 0a7.500 7.500 0 1 0-15 0M8.800 9c0-3 4.400-3 4.400-.2 0 1.700-2.200 1.700-2.200 3.400M11 14.800v.2",
};
const Line = ({ name }) => html`<svg class="line-ico" viewBox="0 0 22 22" aria-hidden="true"><path d=${LINES[name]} /></svg>`;
const Tag = ({ tone = "plain", children }) => html`<span class=${`tag ${tone}`}>${children}</span>`;

const Card = ({ title, accent, right, children, id }) => html`
  <section id=${id} class=${`card ${accent ? "accent" : ""}`}>
    ${title && html`<header><h2>${title}</h2>${right && html`<span class="push">${right}</span>`}</header>`}
    ${children}
  </section>`;
// why: the reason that a button shows while it is switched off. stops: it stops the arm, see the double click in app.js
const Btn = ({ kind = "", onClick, disabled, children, title, why, stops }) => html`<button type="button" data-stops=${stops || undefined} class=${`btn ${kind}`} onClick=${onClick} disabled=${disabled} title=${(disabled && why) || title}>${children}</button>`;
const Tabs = ({ page, items }) => {
  const on = S.tab[page] || items[0][0];
  return html`<div class="tabs" role="tablist">${items.map(([id, name]) => html`<button type="button" role="tab" aria-selected=${on === id} class=${on === id ? "on" : ""} onClick=${() => go(page, id)}>${name}</button>`)}</div>`;
};
const Seg = ({ value, onChange, items, label }) => html`<div class="seg" role="group" aria-label=${label}>${items.map(([id, name]) => html`<button type="button" aria-pressed=${value === id} class=${value === id ? "on" : ""} onClick=${() => onChange(id)}>${name}</button>`)}</div>`;
const More = ({ children, label }) => html`<details><summary>${label || L("More settings", "Подробнее")}</summary>${children}</details>`;
// A card that is needed rarely: one line with its name and what is inside.
const Fold = ({ title, note, children, open }) => html`<details class="card fold" open=${open}><summary><h2>${title}</h2>${note && html`<span class="muted">${note}</span>`}</summary><div>${children}</div></details>`;
const Progress = ({ value, label }) => html`<div class="progress" role="progressbar" aria-label=${label} aria-valuenow=${Math.round(value * 100)}><i style=${{ width: `${value * 100}%` }}></i></div>`;

// What happens now, in letters that can be read from two metres away. tone: idle, good, warn, bad, or busy while the arm is led or recorded.
const Now = ({ tone = "idle", title, note, value, part, side }) => html`<section class=${`now ${tone}`}>
  <div class="line">${value !== undefined && html`<div class="timer num">${value}</div>`}<div class="grow"><h2 role="status">${title}</h2>${note && html`<p>${note}</p>`}</div>${side && html`<div class="row">${side}</div>`}</div>
  ${part !== undefined && html`<${Progress} value=${part} label=${L("Time", "Время")} />`}</section>`;

// Every setting explains what it changes and shows its unit, safe start value and limits.
function Setting({ name, value, onChange, min, max, step = 1, unitName, start, affects, digits = 0, disabled }) {
  const id = useMemo(() => `s${Math.random().toString(36).slice(2)}`, []);
  const set = (v) => { const n = Number(v); if (Number.isFinite(n)) onChange(Logic.clamp(n, min, max)); };
  return html`<div class="setting">
    <div class="top"><label for=${id}>${name}</label><span class="nowrap"><input id=${id} type="number" min=${min} max=${max} step=${step} value=${value} disabled=${disabled} onChange=${(e) => set(e.target.value)} onKeyDown=${(e) => e.key === "Enter" && e.target.blur()} /> ${unitName}</span></div>
    <div class="between-ends"><span title=${L("the least", "наименьшее")}>${fmt(min, digits)}</span><input type="range" aria-label=${name} min=${min} max=${max} step=${step} value=${value} disabled=${disabled} onInput=${(e) => set(e.target.value)} /><span title=${L("the most", "наибольшее")}>${fmt(max, digits)}</span></div>
    <div class="affects">${affects} ${Number(value) !== start && !disabled && html`<button type="button" class="link" onClick=${() => set(start)}>${L(`Back to the safe start value: ${fmt(start, digits)}`, `Вернуть безопасное начальное: ${fmt(start, digits)}`)}</button>`}</div>
  </div>`;
}
const Choice = ({ name, value, items, onChange, affects, disabled }) => {
  const id = useMemo(() => `c${Math.random().toString(36).slice(2)}`, []);
  return html`<div class="setting"><div class="top"><label for=${id}>${name}</label><select id=${id} style="max-width:60%" value=${value} disabled=${disabled} onChange=${(e) => onChange(e.target.value)}>${items.map(([key, text]) => html`<option value=${key} selected=${key === value}>${text}</option>`)}</select></div>
    ${affects && html`<div class="affects">${affects}</div>`}</div>`;
};
const Stat = ({ label, children, note }) => html`<div class="stat"><div class="k">${label}</div><div class="v">${children}</div>${note && html`<div class="k">${note}</div>`}</div>`;
const Forecast = ({ children }) => html`<span class="nowrap"><span class="fc">≈ ${children}</span> <span class="tag forecast">${L("forecast", "прогноз")}</span></span>`;
const Check = ({ state, title, value, fix }) => html`<div class="check"><${Icon} name=${state} /><div><b>${title}</b>${value && html`<div class="muted">${value}</div>`}</div>${fix && html`<div class="fix">${fix}</div>`}</div>`;

const say = (text, undo) => {
  clearTimeout(say.timer);
  say.timer = setTimeout(() => update({ toast: null }), undo ? 12000 : 6000);
  update({ toast: undo ? { text, undo } : text });
};
const ask = (dialog) => update({ dialog });
// A key belongs to a field in which somebody types or chooses. A slider that was moved last does not take it away.
const typing = (e) => /INPUT|SELECT|TEXTAREA/.test(e.target.tagName) && e.target.type !== "range";

// Nothing is wrong when a device is not plugged in yet: one line is enough, and a screen with the line "what happens now" says it there.
const missing = () => (Link.live ? Link.live.problems.find((p) => p.code === "not_connected") : null);
const missingText = () => { const p = missing(); return !p ? L("The arm is not there", "Рука не на связи") : [p.params.devices].flat().length > 3 ? L("The arm and the cameras are not connected yet", "Рука и камеры пока не подключены") : problemText(p, "what"); };
const saysItself = (id) => id === "record" || (id === "run" && S.tab.run !== "saved") || (id === "trials" && S.tab.trials === "new" && Boolean(openTrial()));

// What is wrong now. A card disappears by itself when the trouble is over.
const armless = (id) => ["projects", "task", "simulation", "voice", "data", "train", "models", "journal", "settings"].includes(id) || (id === "trials" && !openTrial());      // these screens are used without an arm, there the panel of the arm says enough
function Problems({ id }) {
  const live = useLive(), list = [...(Link.program ? Link.program.problems : []), ...(live ? live.problems.filter((p) => p.code !== "gripper_eased" && !(p.code === "not_connected" && (armless(id) || saysItself(id)))) : [])];      // the first one is usual work
  return list.map((p) => (p.code === "not_connected" ? html`<details key=${p.id} class="note calm" role="status" data-problem=${p.id}><summary><${Icon} name="wait" /><b>${missingText()}</b><span>${L("What to do", "Что сделать")}</span></summary>
    <p>${problemText(p, "fix")}</p><p class="muted">${problemText(p, "why")}</p></details>` : html`<section key=${p.id} class="card trouble" role="alert" data-problem=${p.id}>
    <${Icon} name="bad" />
    <div class="grow"><h2>${problemText(p, "what")}</h2>
      <p><b>${L("Why.", "Почему.")}</b> ${problemText(p, "why")}</p><p><b>${L("What to do.", "Что сделать.")}</b> ${problemText(p, "fix")}</p>
      ${p.details && html`<details><summary>${L("Details", "Подробности")}</summary><p class="mono">${p.details}</p></details>`}</div>
    <div class="stack">

      ${p.code === "calibration_differs" && html`<${Btn} kind="small" onClick=${() => tell("calibration_write", { role: p.params.device })}>${L("Write the calibration of the file", "Записать калибровку из файла")}<//>`}
      ${["folder_missing", "arm_down", "disk_full", "save_failed", "journal_broken", "take_failed", "record_unreadable"].includes(p.code) && html`<${Btn} kind="small" onClick=${() => tell("retry")}>${L("Try again", "Попробовать снова")}<//>`}
      ${["folder_missing", "disk_full"].includes(p.code) && html`<${Btn} kind="small" onClick=${() => go("projects", "list")}>${L("Other projects", "Другие проекты")}<//>`}
    </div></section>`));
}

// One screen: title, problems, one main button that is always in the same place, and the "Explain" panel. at: a step inside the screen, every step begins at its top.
function Screen({ id, main, more, hint, at = "", children }) {
  const info = SCREENS[id];
  return html`<main class="screen" data-screen=${id} inert=${Boolean(S.dialog)}>
    <div class="head"><h1 class="grow">${info.name()}</h1>
      <button type="button" class=${`btn quiet ${S.explain ? "on" : ""}`} aria-expanded=${S.explain} onClick=${() => update({ explain: !S.explain })}><${Line} name="help" />${L("Help", "Справка")}</button></div>
    <div class="body" key=${`${id}/${S.tab[id] || ""}/${at}`}><${Problems} id=${id} />${children}</div>
    <div class="bar"><div class="hint">${hint}</div>${more}${main && html`<button type="button" class="btn primary" data-stops=${main.stops || undefined} key=${main.key || main.label} onClick=${main.onClick} onPointerDown=${main.down} onPointerUp=${main.up} onPointerCancel=${main.up} disabled=${main.disabled}>${main.label}</button>`}</div>
    ${S.explain && html`<${Explain} name=${info.name()} lead=${info.lead()} info=${info.explain()} />`}
    ${S.toast && html`<div class="toast" role="status">${S.toast.text || S.toast}${S.toast.undo && html`<button type="button" onClick=${() => { const { undo } = S.toast; update({ toast: null }); undo(); }}>${L("Undo", "Отменить")}</button>`}</div>`}
  </main>`;
}
const Explain = ({ name, lead, info }) => html`<aside class="explain" aria-label=${L("Help", "Справка")}>
  <div class="row between"><h2>${name}</h2><${Btn} kind="small" onClick=${() => update({ explain: false })}>${L("Close", "Закрыть")}<//></div>
  <p class="muted">${lead}</p>
  <h3>${L("What it is", "Что это")}</h3><p>${info.what}</p>
  <h3>${L("Why", "Зачем")}</h3><p>${info.why}</p>
  ${info.example && html`<h3>${L("Example", "Пример")}</h3><p>${info.example}</p>`}
</aside>`;

const SCREENS = {};
// The way to a new model in the order of work, then the tools, then what looks back.
const MENU = [["projects"], ["home", "task", "arm"], ["record", "data", "train", "trials", "models", "run"], ["coordinates", "simulation", "voice"], ["journal", "settings"]], ORDER = MENU.flat();
