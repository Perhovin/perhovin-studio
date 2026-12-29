// Recorded episodes on both screens "Record" and "Data": conditions, checks, graphs and the player.
const conditions = () => Object.fromEntries((projectNow() ? projectNow().conditions : []).map((one) => [one.id, one]));
const conditionName = (id) => { const one = conditions()[id]; return one ? two(one.name) : id; };
const factsOf = (one) => (one.source.startsWith("takes/") ? (Link.program.records[one.source] || {}).facts : ((Link.data && Link.data.looked[one.source]) || [])[one.episode]);
const isVirtual = (one) => Boolean((Link.program.records[one.source] || {}).virtual);
const VirtualTag = () => html`<${Tag} tone="sim">${L("virtual", "виртуальная")}<//>`;
const entryName = (one) => {
  if (one.source.startsWith("takes/")) return recordName(one.source);
  const mixed = new Set(((Link.data && Link.data.draft) || { episodes: [] }).episodes.map((e) => e.source).filter((id) => id.startsWith("datasets/"))).size > 1;
  return `${L("Episode", "Эпизод")} ${one.episode}${mixed ? ` · ${one.source.split("/")[1]}` : ""}`;
};

// Every finding has a short name with its value and one sentence why it matters.
const FINDINGS = {
  motionless: () => [L("the arm does not move", "рука не двигается"), L("There is nothing to learn from this episode.", "Учиться по этому эпизоду нечему.")],
  still_end: (v) => [L(`still at the end: ${seconds(v)}`, `простой в конце: ${seconds(v)}`), L("After the task the arm stands. The model learns to stand instead of working.", "После задачи рука стоит. Модель учится стоять вместо того, чтобы работать.")],
  still_start: (v) => [L(`late start: ${seconds(v)}`, `поздний старт: ${seconds(v)}`), L("The arm waits before the task. The model may learn to wait too.", "Рука ждёт перед задачей. Модель может научиться ждать.")],
  jerk: (v) => [L(`jerk: ${fmt(v, 1)}° per frame²`, `рывок: ${fmt(v, 1)}° за кадр²`), L("A joint changed its speed sharply. Usually this is an exchange error or a push.", "Сустав резко изменил скорость. Обычно это ошибка обмена или толчок.")],
  missed: (v) => [L(`missed frames, the longest gap is ${fmt(v)} ms`, `пропуски кадров, самый долгий ${fmt(v)} мс`), L("The computer was late. In the episode the arm jumps over this time.", "Компьютер опоздал. В эпизоде рука перескакивает через это время.")],
  frozen: (v) => [L(`frozen camera: ${fmt(v)} equal pictures`, `застыла камера: одинаковых картинок ${fmt(v)}`), L("The picture did not change while the arm moved.", "Картинка не менялась, пока рука двигалась.")],
  short: (v) => [L(`unusually short: ${seconds(v)}`, `необычно короткий: ${seconds(v)}`), L("It differs strongly from the others. Look whether the task was finished.", "Сильно отличается от остальных. Посмотри, закончена ли задача.")],
  long: (v) => [L(`unusually long: ${seconds(v)}`, `необычно длинный: ${seconds(v)}`), L("It differs strongly from the others. Look for extra tries and pauses.", "Сильно отличается от остальных. Посмотри, нет ли лишних попыток и пауз.")],
  cut_off: () => [L("cut off by the time limit", "обрезан пределом времени"), L("The arm still moved when the time was over. Look whether the task was finished. If not, record it again and make “Longest episode” longer.", "Когда время вышло, рука ещё двигалась. Посмотри, закончена ли задача. Если нет, перепиши и увеличь «Самый длинный эпизод».")],
  outside: () => [L("the object is not at the goal at the end", "в конце предмет не у цели"), L("In the last picture from above the object lies outside the goal. If it is so, do not keep the episode: the model would learn the miss.", "На последней картинке сверху предмет лежит вне цели. Если так и есть, не оставляй эпизод: модель научится промаху.")],
  repeat: (v) => [L(`almost the same as ${v}`, `почти повторяет: ${v}`), L("A repeat adds no new position. In training and validation at once it makes the score look better than it is.", "Повтор не добавляет нового положения. А если он сразу и в обучении, и в проверке, оценка выглядит лучше, чем есть.")],
};
const FINDING_NAMES = {
  still_end: () => L("still at the end", "простой в конце"), still_start: () => L("late start", "поздний старт"), jerk: () => L("jerks", "рывки"), missed: () => L("missed frames", "пропуски кадров"),
  frozen: () => L("frozen camera", "застывшая камера"), cut_off: () => L("cut off by the time limit", "обрезаны пределом времени"), unusual: () => L("unusual length", "необычная длина"), repeat: () => L("repeats", "повторы"), motionless: () => L("no movement", "без движения"),
};

// How many episodes of each condition there are. count(id) comes from the screen.
function Coverage({ count, selected, onSelect }) {
  const { wanted, target } = Link.program.settings.plan, all = Object.keys(conditions());
  return html`<div class=${`cover ${all.length > 6 ? "" : "few"}`}>${all.map((id) => {
    const n = count(id), goal = wanted.includes(id) ? target : 0, tone = goal && n >= goal ? "full" : n ? "part" : goal ? "gap" : "none";
    const word = { full: L("enough", "хватает"), part: goal ? L("in progress", "в работе") : L("not planned", "не в плане"), gap: L("none yet", "пока нет"), none: L("not planned", "не в плане") }[tone];
    return html`<button type="button" data-cell=${id} class=${`${tone} ${id === selected ? "sel" : ""}`} aria-pressed=${id === selected} disabled=${!onSelect} onClick=${() => onSelect(id)}><span>${conditionName(id)}</span><span class="n"><b>${n}</b>${goal ? ` ${L("of", "из")} ${goal}` : ""}<div class="small muted">${word}</div></span></button>`;
  })}</div>`;
}

// Graphs of an episode. They are loaded when somebody looks at it.
const Signals = { kept: new Map(), async load(source, episode) {
  const id = `${source}/${episode}`, known = Signals.kept.get(id);
  if (known === null || (known && !known.refused)) return;      // it is on its way or here
  Signals.kept.set(id, null);
  update();
  Signals.kept.set(id, await Link.tell("episode", { source, episode }));
  if (Signals.kept.size > 40) Signals.kept.delete(Signals.kept.keys().next().value);
  update();
}, get: (source, episode) => Signals.kept.get(`${source}/${episode}`) };

// Known when the graphs of the episode are here: the last picture comes with them.
const goalMissed = (one) => (Signals.get(one.source, one.episode) || {}).end === "out";

const BLUE = "#257de0", ORANGE = "#ea6526", THIN = 3;      // every third frame is drawn
// Six joints under each other. rows: [{ name, color, data: six rows of tenths }]. cut: frames at both ends.
function JointLanes({ rows, time, onSeek, cut, onCut, frames }) {
  const over = useRef(), length = rows[0].data[0].length, whole = frames / Logic.RATE, at = Logic.clamp(Math.round(time * Logic.RATE / THIN), 0, length - 1);
  const path = (values, lo, hi) => values.map((v, i) => `${i ? "L" : "M"}${(i * THIN / (frames - 1) * 1000).toFixed(1)} ${(36 - (v / 10 - lo) / (hi - lo) * 34).toFixed(1)}`).join("");
  const where = (e) => { const r = over.current.getBoundingClientRect(); return Logic.clamp((e.clientX - r.left) / r.width, 0, 1) * whole; };
  const drag = (fn) => (e) => {
    e.preventDefault(); e.stopPropagation(); fn(where(e), false);
    let last = where(e);
    const move = (m) => fn(last = where(m), false), end = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", end); fn(last, true); };
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", end);
  };
  const set = (side, value, done) => onCut({ ...cut, [side]: Logic.clamp(Math.round(value), 0, frames - Logic.RATE - cut[side === "start" ? "end" : "start"]) }, done);
  const key = (side) => (e) => { const d = { ArrowLeft: -THIN, ArrowRight: THIN }[e.key]; if (d) { e.preventDefault(); set(side, cut[side] + (side === "start" ? d : -d), true); } };
  const handle = (side, label, left) => html`<button type="button" class="handle" data-side=${side} aria-label=${label} style=${{ left: `${left * 100}%` }} onPointerDown=${drag((t, done) => set(side, side === "start" ? t * Logic.RATE : frames - t * Logic.RATE, done))} onKeyDown=${key(side)}></button>`;
  return html`<div>
    <div class="legend" style="margin-bottom:4px">${rows.map((r) => html`<span><i style=${{ borderColor: r.color }}></i>${r.name}</span>`)}</div>
    <div class="lanes">
      ${JOINTS.map((name, j) => {
        const values = rows.flatMap((r) => r.data[j]).map((v) => v / 10), lo = Math.min(...values) - 1, hi = Math.max(...values) + 1;
        return html`<div class="lane" title=${name}><span>${joint(j)}</span><svg viewBox="0 0 1000 38" preserveAspectRatio="none" aria-hidden="true">${rows.map((r) => html`<path d=${path(r.data[j], lo, hi)} fill="none" stroke=${r.color} stroke-width="2" vector-effect="non-scaling-stroke" />`)}</svg>
          <span class="val">${rows.map((r) => fmt(r.data[j][at] / 10)).join(" / ")}${unit(j)}</span></div>`;
      })}
      <div class="over" ref=${over} onPointerDown=${drag(onSeek)}>
        ${cut && html`<div class="cut" style=${{ left: 0, width: `${cut.start / frames * 100}%` }}></div><div class="cut" style=${{ right: 0, width: `${cut.end / frames * 100}%` }}></div>`}
        <div class="playhead" style=${{ left: `${Logic.clamp(time / whole, 0, 1) * 100}%` }}></div>
        ${cut && onCut && html`${handle("start", L("Start of the episode", "Начало эпизода"), cut.start / frames)}${handle("end", L("End of the episode", "Конец эпизода"), 1 - cut.end / frames)}`}
      </div>
    </div>
    <div class="lane muted" style="height:26px;border:0"><span>${L("Time", "Время")}</span><span class="row between num"><span>0</span><span>${seconds(whole / 2)}</span><span>${seconds(whole)}</span></span><span class="val"><b style="color:var(--ink)">${seconds(time)}</b></span></div>
  </div>`;
}

// One recorded episode, or why it cannot be shown.
function EpisodePlayer(props) {
  const { source, episode = 0 } = props, signals = Signals.get(source, episode), load = () => { Signals.load(source, episode); };
  useEffect(load, [source, episode]);
  if (!signals) return html`<div class="note">${L("The episode is loading…", "Эпизод загружается…")}</div>`;
  if (signals.refused) return html`<div class="note bad row between"><span>${refusedText(signals)}</span><${Btn} kind="small" onClick=${load}>${L("Try again", "Попробовать снова")}<//></div>`;
  return html`<${Player} ...${props} signals=${signals} />`;
}

// Both cameras and all joints on a common time axis.
function Player({ source, signals, cut, onCut, atEnd, children }) {
  const front = useRef(), gripper = useRef(), edge = useRef(), [time, setTime] = useState(0), [playing, setPlaying] = useState(false), [dragged, drag] = useState(null);
  const now = dragged || cut || { start: 0, end: 0 }, { frames } = signals, last = (frames - now.end) / Logic.RATE;
  edge.current = { from: now.start / Logic.RATE, last };
  const begin = (name) => signals.videos[name].from;
  const seek = (t) => { for (const [ref, name] of [[front, "front"], [gripper, "gripper"]]) if (ref.current) ref.current.currentTime = begin(name) + t + .001; setTime(t); };
  useEffect(() => { drag(null); setPlaying(false); seek(atEnd ? edge.current.last : edge.current.from); }, [signals]);
  useEffect(() => {
    if (!playing) return;
    let frame;
    const videos = [front.current, gripper.current];
    videos.forEach((v) => v.play().catch(() => {}));
    const loop = () => {
      const t = videos[0].currentTime - begin("front"), apart = videos[1].currentTime - begin("gripper") - t;
      if (Math.abs(apart) > .1) videos[1].currentTime = begin("gripper") + t;
      if (t >= edge.current.last) { setPlaying(false); seek(Math.max(0, edge.current.last)); return; }
      setTime(Math.max(0, t));
      frame = requestAnimationFrame(loop);
    };
    frame = requestAnimationFrame(loop);
    return () => { cancelAnimationFrame(frame); videos.forEach((v) => v.pause()); };
  }, [playing]);
  const toggle = () => { if (!playing && (time >= last - .1 || time < edge.current.from)) seek(edge.current.from); setPlaying(!playing); };
  const video = (ref, name, label) => html`<div class="cam"><video ref=${ref} src=${Link.media(`${source}/${signals.videos[name].file}`)} preload="auto" muted playsinline onLoadedMetadata=${(e) => { e.target.currentTime = begin(name) + time + .001; }}></video><span>${label}</span></div>`;
  return html`<div class="stack">
    <div class="grid g2" style="gap:10px">${video(front, "front", L("from above", "сверху"))}${video(gripper, "gripper", L("from the gripper", "с захвата"))}</div>
    ${children}
    <div class="row"><${Btn} kind="small" onClick=${toggle}>${playing ? L("Pause", "Пауза") : L("Play", "Смотреть")}<//>
      <span class="muted small">${onCut ? L("Click the curves to move in time. Drag the teal handles to cut the start and the end.", "Щёлкни по графикам, чтобы перейти во времени. Тяни бирюзовые ручки, чтобы обрезать начало и конец.") : L("Click the curves to move in time.", "Щёлкни по графикам, чтобы перейти во времени.")}</span></div>
    <${JointLanes} frames=${frames} time=${time} onSeek=${(t) => { setPlaying(false); seek(t); }} cut=${cut && now} onCut=${onCut && ((next, done) => { drag(done ? null : next); if (done) onCut(next); })}
      rows=${[{ name: L("Command to the motors", "Команда моторам"), color: ORANGE, data: signals.action }, { name: L("Follower: measured", "Follower: измерено"), color: BLUE, data: signals.state }]} />
  </div>`;
}

// The arm repeats an episode. The real one needs a clear yes, because it goes where it went that time.
async function repeatEpisode(one, rate = .5) {
  const live = Link.live, run = async () => {
    update({ dialog: null });
    if (Link.live.source) await tell("finish");
    if (await tell("repeat", { source: one.source, episode: one.episode || 0, cut: [one.start || 0, one.end || 0], rate })) say(L("The arm goes slowly to the first pose, then it repeats the episode.", "Рука медленно идёт в первую позу, потом повторит эпизод."));
  };
  if (!live) return;
  if (!live.power) { await powerOn(); return say(L("The motors were off. When they are on, press once more.", "Моторы были выключены. Когда включатся, нажми ещё раз.")); }
  if (live.arm === "virtual") return run();
  ask({
    title: L("Repeat this episode on the real arm?", "Повторить этот эпизод на настоящей руке?"),
    body: html`<div class="stack"><p>${L("The arm goes slowly to the first pose and then makes the same movement, the first time at half speed.", "Рука медленно встанет в первую позу и сделает то же движение, в первый раз вдвое медленнее.")}</p>
      <p>${L("It does not see the objects. The table and the things must stand as they did then, and nothing else may be in the way. Keep your hands away and STOP at hand.", "Предметов она не видит. Стол и предметы должны стоять как тогда, на пути не должно быть ничего лишнего. Убери руки и держи СТОП под рукой.")}</p></div>`,
    actions: [[L("Cancel", "Отмена")], [L("Repeat", "Повторить"), run, true]],
  });
}
