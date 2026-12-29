// The window: menu, current screen and the arm panel that is always visible.
const setLanguage = (lang) => { S.lang = lang; document.documentElement.lang = lang; update({ toast: null }); tell("language", { value: lang }); };

const Nav = () => html`<nav class="nav" inert=${Boolean(S.dialog)} aria-label=${L("Menu", "Меню")}><div class="brand">Perhovin Studio<small translate="no">${projectNow() && projectNow().name}</small></div>
  ${(projectNow() ? MENU : [["projects"]]).map((group) => html`<div class="group">${group.map((id) => html`<button type="button" class=${`item ${S.page === id ? "on" : ""}`} aria-current=${S.page === id ? "page" : undefined} onClick=${() => go(id)}><${Line} name=${id} /><span class="grow">${SCREENS[id].name()}</span>${id === "train" && trainedPart() !== null ? html`<span class="later">${pct(trainedPart())}</span>` : ""}</button>`)}</div>`)}</nav>`;

const CAMERA_STATES = {
  never: () => L("not connected", "не подключена"), opening: () => L("opening, about 5 s", "открывается, около 5 с"), cable: () => L("cable is out", "вынут кабель"),
  busy: () => L("does not open", "не открывается"), frozen: () => L("picture stands still", "картинка застыла"),
};
const CameraNow = ({ name, title, camera }) => html`<div class=${`cam ${camera.state === "ok" ? "" : camera.state === "never" ? "off none" : "off"}`}><${Picture} name=${name} label=${title} /><span>${title}${camera.state === "ok" ? "" : `: ${CAMERA_STATES[camera.state]()}`}</span></div>`;

function Dock() {
  const live = useLive(), { settings, problems } = Link.program;
  if (!live) return html`<aside class="dock" aria-label=${L("Arm", "Рука")}><div class="which">${L("Arm", "Рука")}</div><div class="state"><span class="dot"></span>${!Link.program.folder ? L("Starts with a project", "Запустится с проектом") : problems.length ? L("Not available", "Недоступна") : L("Starting…", "Запускается…")}</div></aside>`;
  const real = live.arm === "real", { leader, follower } = live.arms, halted = live.stopped, held = holdsFromBefore(), volts = (arm) => (arm.volts ? `${fmt(arm.volts.slice().sort((a, b) => a - b)[3], 1)} ${L("V", "В")}` : "–");
  const heat = [leader, follower].flatMap((arm) => arm.heat || []);
  const state = halted ? L("Stopped, holds the pose", "Стоит, держит позу") : live.source ? SOURCES[live.source]() : live.power ? L("Holds the pose", "Держит позу") : live.calibrating ? L("Calibration by hand", "Калибровка рукой")
    : follower.state !== "ok" ? L("Follower is not there", "Follower не на связи") : held ? L("Holds the pose from last time", "Держит позу с прошлого раза") : L("Motors are off", "Моторы выключены");
  return html`<aside class="dock" aria-label=${L("Arm", "Рука")}>
    <div class=${`which ${!real ? "" : follower.state === "ok" ? "real" : "real away"}`}>${real ? L("Real arm", "Настоящая рука") : L("Virtual arm", "Виртуальная рука")}</div>
    <button type="button" class="stop" onPointerDown=${press} onClick=${press}>${L("STOP", "СТОП")}<small>${L(`${settings.stop_key} key, from any window`, `клавиша ${settings.stop_key}, из любого окна`)}</small></button>
    ${live.recording && html`<button type="button" class="note bad rec" onClick=${() => go(live.source === "model" ? (openTrial() ? "trials" : "run") : "record")}>● ${L("Recording", "Идёт запись")}, ${seconds(live.recording.second, 0)}</button>`}
    <div class="state" role="status"><span class=${`dot ${halted ? "halt" : live.source ? "move" : live.power ? "hold" : ""}`}></span>${state}</div>
    ${halted && html`<div class="note bad small why"><span>${reasonText(halted)}</span><${Btn} kind="small" onClick=${() => tell("resume")}>${L("Continue", "Продолжить")}<//></div>`}
    ${live.problems.filter((p) => p.code === "gripper_eased").map((p) => html`<div class="note warn small" title=${`${problemText(p, "why")} ${problemText(p, "fix")}`}>${problemText(p, "what")}</div>`)}
    <${CameraNow} name="front" title=${L("from above", "сверху")} camera=${live.cameras.front} /><${CameraNow} name="gripper" title=${L("from the gripper", "с захвата")} camera=${live.cameras.gripper} />
    <div class="kv"><span>${L("Voltage", "Напряжение")}</span><b>${volts(follower)}</b><span>${L("Motors", "Моторы")}</span><b>${heat.length ? `${[...new Set([Math.min(...heat), Math.max(...heat)])].join("–")} °C` : "–"}</b></div>
    <details class="small"><summary>${L("Connection", "Связь")}</summary><div class="kv"><span>Follower</span><b>${follower.port || "–"}</b><span>Leader</span><b>${leader.port || "–"}${leader.volts ? `, ${volts(leader)}` : ""}</b><span>${L("Cycles per second", "Циклов в секунду")}</span><b>${live.rate}</b><span>${L("Late cycles", "Опозданий")}</span><b>${fmt(live.late)}</b></div></details>
    <div class="stack" style="gap:6px;margin-top:auto">${(live.power || held) && html`<${Btn} kind="small" onClick=${releaseMotors}>${L("Release the motors…", "Освободить моторы…")}<//>`}<${Btn} kind="small quiet" key=${live.arm} disabled=${!!live.source} why=${whyNot()} onClick=${() => chooseArm(real ? "virtual" : "real")}>${real ? L("Use the virtual arm", "Перейти на виртуальную") : L("Use the real arm", "Перейти на настоящую")}<//></div>
  </aside>`;
}

function Dialog({ dialog }) {
  const box = useRef();
  useEffect(() => box.current.focus(), [dialog]); // no button gets the focus: a stray key must not start the motors
  return html`<div class="shade"><div class="dialog" role="dialog" aria-modal="true" aria-label=${dialog.title} tabindex="-1" ref=${box}>
    <h2>${dialog.title}</h2>${typeof dialog.body === "function" ? dialog.body() : dialog.body}
    <div class="actions">${dialog.actions.map(([label, act, primary]) => html`<button type="button" class=${`btn ${primary ? "primary" : ""}`} onClick=${() => (act ? act() : update({ dialog: null }))}>${label}</button>`)}</div></div></div>`;
}

// The page lost the program. The arm has already been stopped by its own process.
const Lost = () => html`<div class="lost" role="alert"><div class="dialog"><h2>${L("The window lost the program", "Окно потеряло связь с программой")}</h2>
  <p>${L("If the arm was moving, it has stopped by itself. The window tries to connect again.", "Если рука двигалась, она уже остановилась сама. Окно пробует подключиться снова.")}</p>
  <p style="margin-top:8px">${L("If this does not go away in ten seconds, close the window and open Perhovin Studio again.", "Если это не пройдёт за десять секунд, закрой окно и открой Perhovin Studio снова.")}</p></div></div>`;

function App() {
  if (!Link.program) return html`<div class="wait">${Link.lostAt ? html`<${Lost} />` : ""}</div>`;
  if (!Link.program.settings) S.page = "projects";
  else if (S.after && S.after.folder === Link.program.folder) { S.page = S.after.page; S.after = null; }      // the chosen project is open now
  const View = SCREENS[S.page].view;
  return html`<div class="frame"><${Nav} /><${View} key=${`${S.page} ${Link.program.folder}`} /><${Dock} /></div>${S.dialog && html`<${Dialog} key=${S.dialog.title} dialog=${S.dialog} />`}${S.speaking && html`<${Speaking} />`}${!Link.connected && html`<${Lost} />`}`;
}

Link.onProgram = () => {
  const p = Link.program;
  if (p && !Link.greeted) { Link.greeted = true; S.lang = p.settings ? p.settings.language : p.projects.language; document.documentElement.lang = S.lang; }
  if (p && p.table) Object.assign(Kin.arm, { zero: p.table.zero, jaw: p.table.jaw });
  if (p && S.checking && (p.checked ? p.checked.at : null) !== S.checkedAt) S.checking = false;
  S.checkedAt = p && p.checked ? p.checked.at : null;
  if (!Link.connected) S.checking = S.closing = false;
  if (p && !p.arm_running) S.checking = false;
  update();
};
Link.onEvent = (event) => {
  if (["motors_lost", "calibrated", "calibration_rehearsed", "calibration_written"].includes(event.code) || (event.code === "leader_finished" && event.params.errors > 0) || (event.code === "stop_measured" && !event.virtual)) say(`${eventText(event, "what")}. ${eventText(event, "more")}`);
  if (["point_reached", "episode_simulated", "ruler_point", "zero_corrected"].includes(event.code)) say(`${eventText(event, "what")}. ${eventText(event, "more")}`);
  if (["training_finished", "training_failed"].includes(event.code)) say(`${eventText(event, "what")}. ${eventText(event, "more")}`);
  if (event.code === "point_reached" || event.code === "movement_finished") cameTo(event);
  if (event.code === "episode_simulated") S.simulated = event;
  if (event.code === "problem") update({ toast: null });      // "Back again" is not true any more
  if (S.page === "journal" && (S.filter === "all" || S.filter === event.kind)) update({ events: [event, ...S.events].sort((a, b) => (a.at < b.at ? 1 : a.at > b.at ? -1 : b.id - a.id)), kinds: [...new Set([...S.kinds, event.kind])] });
};
Link.onData = Link.onTraining = () => update();
Link.onSolved = (p) => say(solvedText({ code: p.code, params: p }));

// The second click of a double click belongs to the button that got the first one. What has taken its place meanwhile could delete the next recording or begin a new one. A button that stops the arm always works.
let clicked = null;
document.addEventListener("click", (e) => {
  const button = e.target.closest("button");
  if (e.detail < 2) clicked = button;
  else if (button && button !== clicked && !button.matches(".stop, [data-stops]")) { e.preventDefault(); e.stopPropagation(); }
}, true);

// While the arm moves, Windows gives the key to the process of the arm. This is only a second way.
const KEY_NAMES = { Escape: "Esc", Pause: "Pause", F8: "F8", F9: "F9" };
window.addEventListener("keydown", (e) => {
  const stops = Link.program && Link.program.settings && KEY_NAMES[e.key] === Link.program.settings.stop_key;
  if (stops && Link.live && Link.live.source) tell("stop", pressedAt(e));
  else if (e.key === "Escape") update({ explain: false, dialog: null });
});
