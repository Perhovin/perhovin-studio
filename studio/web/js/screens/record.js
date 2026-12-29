SCREENS.record = {
  name: () => L("Record", "Запись"),
  lead: () => L("Show the task with the leader arm. The plan says what is still missing.", "Покажи задачу рукой-leader. План говорит, чего ещё не хватает."),
  explain: () => ({
    what: L("An episode is one recorded attempt: both camera pictures, joint angles and the commands to the motors, 30 times per second.", "Эпизод это одна записанная попытка: картинки обеих камер, углы суставов и команды моторам, 30 раз в секунду."),
    why: L("The model copies what it has seen. A position without recordings is a coverage gap, and the model has to guess there.", "Модель копирует то, что видела. Положение без записей называется пробелом в покрытии, и там модели приходится угадывать."),
    example: L("If the object always lay the same way in the recordings, the model does not know what to do when it is turned.", "Если во всех записях предмет лежал одинаково, модель не знает, что делать, когда он повёрнут."),
  }),
};

// Where to put the things: the picture of the condition lies half transparent over the camera, and a ring marks the place of the object.
function Placement({ cell, live }) {
  const one = conditions()[cell], now = Boolean(live && live.cameras.front.state === "ok"), virtual = Boolean(live && live.arm === "virtual"), shown = one && one.picture && Boolean(one.virtual) === virtual;
  return html`<div class="photo"><${Picture} key=${now} name=${now ? "front" : "reference"} label=${L("Picture from above", "Картинка сверху")} />
    ${shown && html`<img class="over" src=${Link.media(one.picture)} alt=${L("Picture of the condition", "Снимок условия")} style=${{ opacity: now ? S.overlay / 100 : 1 }} />`}
    ${one && one.at && !virtual === !one.virtual && html`<svg viewBox="0 0 640 480" aria-hidden="true"><circle cx=${one.at[0]} cy=${one.at[1]} r="30" fill="none" stroke="#14272c" stroke-width="8" /><circle cx=${one.at[0]} cy=${one.at[1]} r="30" fill="none" stroke="#ffe14d" stroke-width="4" /></svg>`}
    <span class="label">${shown ? (now ? L("camera now and the picture of the condition", "камера сейчас и снимок условия") : L("picture of the condition", "снимок условия")) : now ? L("from above, now", "сверху, сейчас") : L("no camera now", "камеры сейчас нет")}</span></div>`;
}
// The words for it, and the way to a picture when there is none.
function HowTo({ cell }) {
  const one = conditions()[cell], virtual = Boolean(Link.live && Link.live.arm === "virtual"), shown = one && one.picture && Boolean(one.virtual) === virtual, ring = one && one.at && !virtual === !one.virtual;
  if (!one) return "";
  return html`<div class="stack" style="margin-top:8px;gap:6px">
    <p><b>${shown ? L("Put the things as in the picture.", "Поставь предметы как на снимке.") : ring ? L("Put the object into the ring.", "Положи предмет в кольцо.") : `${two(one.name)}.`}</b> ${two(one.about)}</p>
    ${shown && html`<div class="row small"><span>${L("Camera", "Камера")}</span><input type="range" style="flex:1" min="0" max="100" value=${S.overlay} aria-label=${L("Blend of the two pictures", "Смешать две картинки")} onInput=${(e) => update({ overlay: +e.target.value })} /><span>${L("Picture", "Снимок")}</span></div>`}
    <p class="muted small">${shown ? L("One or two centimetres of difference are good: the model learns to manage them.", "Разница в один-два сантиметра полезна: модель учится с ней справляться.") : html`${L("Do the things stand right? A picture will show this place next time.", "Предметы стоят как надо? Снимок подскажет это место в следующий раз.")} <button type="button" class="link" disabled=${!cameraNow()} onClick=${() => shootCondition(cell)}>${L("Take a picture", "Сделать снимок")}</button>`}</p></div>`;
}

function beep(high) {
  try {
    const a = beep.ctx || (beep.ctx = new AudioContext()), o = a.createOscillator(), g = a.createGain();
    o.frequency.value = high ? 880 : 520; g.gain.value = .06; o.connect(g).connect(a.destination); o.start(); o.stop(a.currentTime + .16);
  } catch { /* no sound device */ }
}

const takesNow = () => Object.entries(Link.program.records).filter(([id, info]) => id.startsWith("takes/") && info.virtual === Boolean(Link.live && Link.live.arm === "virtual"));
// Episodes of a condition: everything that was kept and the datasets that came as a whole. The virtual arm counts only its own.
const recordedCount = (id) => takesNow().filter(([, info]) => info.kept && info.label === id).length + (Link.live && Link.live.arm === "virtual" ? 0 : id === "usual" ? Object.entries(Link.program.records).filter(([one, info]) => one.startsWith("datasets/") && !info.recipe && !info.facts.virtual).reduce((sum, [, info]) => sum + info.facts.episodes, 0) : 0);
const changePlan = (plan) => tell("plan_change", { plan });

// The condition that is recorded now. Until one is chosen, it is the first gap of the plan.
function chosenCell() {
  const { plan } = Link.program.settings;
  if (!S.cell || !conditions()[S.cell]) S.cell = plan.wanted.find((c) => recordedCount(c) < plan.target) || plan.wanted[0] || "usual";
  return S.cell;
}
const byVoice = () => Boolean(Link.voice && Link.voice.free);
async function startByVoice() {
  if (!commandBy("record") || !commandBy("finish")) return say(L("The phrases for recording are not in your list. Return them on the screen “Voice”.", "Фраз для записи нет в твоём списке. Верни их на экране «Голос»."));
  await tell("voice_free", { on: true });
}
// Not every sound can be seen: with the voice on, words say what happened, otherwise a beep.
const signal = (high, text) => (Aloud.on() && Aloud.voice() ? Aloud.say(text) : beep(high));

// Not decided yet. Until the state of the program comes, a new episode is not among the records.
const undecided = (id) => Boolean(id) && !(Link.program.records[id] || {}).kept;
const waitingTakes = () => takesNow().filter(([, info]) => !info.kept).map(([id]) => id);

// An episode or a version goes to the trash, one press brings it back. The draft of the next version loses it only after a question.
async function throwAway(id, draft = false) {
  const was = draft && draftOf() ? draftOf().episodes.filter((one) => one.source === id) : [], chosen = Link.program.settings.dataset === id, answer = await Link.tell("record_delete", { record: id, draft });
  if (answer && answer.refused === "in_draft") {
    ask({
      title: L("Delete it from the draft too?", "Удалить и из черновика?"),
      body: html`<p>${L("It is in the draft of the next version. It will leave the draft and go to the trash. Versions and models that exist already do not change.", "Это есть в черновике следующей версии. Оно уйдёт из черновика и попадёт в корзину. Готовые версии и модели не изменятся.")}</p>`,
      actions: [[L("Cancel", "Отмена")], [L("Delete", "Удалить"), () => { update({ dialog: null }); throwAway(id, true); }, true]],
    });
    return false;
  }
  if (refused(answer)) return false;
  say(id.startsWith("takes/") ? L("The episode is in the trash.", "Эпизод в корзине.") : L(`${recordName(id)} is in the trash.`, `${recordName(id)} в корзине.`), async () => {
    if (!await tell("trash_return", { file: answer.trash })) return;
    if (chosen) tell("dataset_use", { record: id });
    if (!draft) return;
    const added = await Link.tell("draft_add", { records: [id], sure: true });
    if (!refused(added) && was.length) tell("draft", { episodes: was.map(({ start, end, use, label, validation }, i) => [added.first + i, { start, end, use, label, validation }]) });
  });
  return true;
}

// An episode that is being recorded. While a model leads, its launch is recorded, and that is not for this screen to end.
const recordingNow = () => (Link.live && Link.live.source === "leader" ? Link.live.recording : null);

const Rec = {
  on: false, began: 0, saved: 0, since: 0, at: 0, shown: 0,
  look(id) { Rec.at = document.querySelector(".body").scrollTop; update({ review: id, through: false }); },
  // From the end of an episode until the program has put it in its place, about a second. A key pressed meanwhile must not start the next one or touch the one before.
  closes() { Rec.since = Date.now(); update({ closing: true }); },
  follow() {
    const now = recordingNow();
    if (now) Rec.began = Date.now() - now.second * 1000;
    if (Rec.on && !now && !S.closing && Rec.saved < Rec.began) Rec.closes();      // a short episode may be saved before the window hears that it is over
    Rec.on = Boolean(now);
    if (S.closing && Date.now() - Rec.since > 30000) update({ closing: false });      // nobody has answered
    if (S.held && (!following() || byVoice())) Series.end();
  },
  async start() {
    if (S.closing || !canStart() || !following() || Link.live.recording || Link.live.leader.seconds === null) return;
    if (await tell("take", { label: chosenCell() })) { signal(true, "Recording started."); update({ discard: false, review: null, through: false }); }
  },
  // A second press right after the start is taken for a mistake: an episode is never shorter than a second.
  async finish() {
    const now = recordingNow();
    if (!now || S.closing || (now.second < 1 && !S.discard)) return;
    Rec.closes();
    if (!await tell("record_end")) update({ closing: false });
  },
  // R: while it records or saves, this episode goes to the trash. Afterwards the one that is shown goes there.
  again() {
    if (S.closing || recordingNow()) { S.discard = true; Rec.finish(); } else if (undecided(S.review)) Rec.drop(S.review);
  },
  async drop(id) {
    const { review } = S;
    update({ review: null });      // the player lets the videos go before they are moved
    if (!await throwAway(id)) return update({ review, discard: false });
    update({ discard: false, review: Rec.next(id) });
    if (byVoice()) Aloud.say("Deleted.");
  },
  // Who looks through the undecided ones gets the next one at once.
  next(id) { Rec.shown = Date.now(); return (S.through && waitingTakes().find((one) => one !== id)) || null; },
  async keep() {
    const id = S.review;
    if (!Link.program.records[id]) return;
    if (!undecided(id)) return update({ review: null });
    const { label } = Link.program.records[id], { target, wanted } = Link.program.settings.plan;
    if (!await tell("take_keep", { take: id })) return;
    const count = recordedCount(label) + (Link.program.records[id].kept ? 0 : 1), full = (cell) => (cell === label ? count : recordedCount(cell)) >= target;
    const next = full(label) ? wanted.find((cell) => !full(cell)) || label : label;
    update({ review: Rec.next(id), cell: next });
    if (byVoice()) Aloud.say("Saved.");
    say(L("Saved.", "Сохранён."));
  },
};
Link.listeners.add(Rec.follow);
// Without the voice the next recording can start by itself after a break. The arm does nothing new then, it follows the leader all the time.
const Series = {
  timer: null,
  left: () => Math.max(0, Math.ceil((S.next - Date.now()) / 1000)),
  end() { clearInterval(Series.timer); if (S.next || S.held) update({ next: null, held: false }); },
  begin() {
    const { pause } = Link.program.settings.plan;
    Series.end();
    if (!pause || byVoice() || !following()) return;
    update({ next: Date.now() + pause * 1000 });
    Series.timer = setInterval(Series.look, 200);
  },
  look() {
    if (byVoice() || !following() || Link.live.recording) return Series.end();
    const left = Series.left();
    if (left > 0) return update();
    Series.start();
  },
  // More time for the objects. The person starts the next recording, after that the series goes on.
  wait() { if (S.next) { clearInterval(Series.timer); update({ next: null, held: true }); } },
  // Episodes that wait for a decision count too, otherwise one condition would be recorded without end.
  start() {
    const { wanted, target } = Link.program.settings.plan, done = (cell) => recordedCount(cell) + takesNow().filter(([, info]) => !info.kept && info.label === cell).length >= target;
    Series.end();
    if (S.dialog) return say(L("The series stopped, because a question is open.", "Серия остановлена: открыт вопрос."));
    if (wanted.includes(chosenCell()) && done(S.cell)) {
      const cell = wanted.find((one) => !done(one));
      if (!cell) return say(L("The plan is complete. The series is over.", "План выполнен. Серия закончена."));
      S.cell = cell;
    }
    return Rec.start();
  },
};
const startNext = () => (S.next || S.held ? Series.start() : Rec.start());
const SeriesButtons = () => html`<${Btn} kind="small" onClick=${Series.start}>${L("Start now", "Начать сейчас")}<//><${Btn} kind="small" onClick=${Series.wait}>${L("Wait (P)", "Подождать (P)")}<//>`;
// The series goes on while the last episode still waits for a decision.
const NextOne = () => (S.held ? html`<div class="note on">${L("The series waits for you. Decide about this episode, then the space bar starts the next recording.", "Серия ждёт тебя. Реши, что с этим эпизодом, потом следующую запись начнёт пробел.")}</div>`
  : html`<div class="note on row between"><span>${L("The next recording starts by itself in", "Следующая запись начнётся сама через")} <b class="num">${seconds(Series.left(), 0)}</b>. ${L("Without a decision this episode waits in the list.", "Без решения этот эпизод подождёт в списке.")}</span><span class="row nowrap" style="flex:none"><${SeriesButtons} /></span></div>`);

// The question after an episode, with the phrases of the list. Only when the answer can be said too.
function askAloud() {
  if (!Aloud.on() || !Aloud.voice()) { Aloud.tell(); return beep(false); }
  const answers = !byVoice() ? "" : speech() === "en" ? ["keep", "again"].map(phraseOf).filter(Boolean).join(", or ") : "save it, or record again";
  Aloud.say(`Recording finished.${answers && ` ${answers[0].toUpperCase()}${answers.slice(1)}?`}`);
}
Link.onTake = (id) => {
  Rec.saved = Date.now();
  update({ closing: false });
  if (!id) {
    beep(false);
    if (!S.discard) say(L("This episode was not saved.", "Этот эпизод не сохранён."));
    return update({ discard: false });
  }
  Series.begin();
  if (S.discard) { if (!Aloud.on()) beep(false); return Rec.drop(id); }
  update({ review: id });
  askAloud();
  if (S.page !== "record") say(L("The episode is saved. Its check is on the screen “Record”.", "Эпизод сохранён. Его проверка на экране «Запись»."));
};

// Conditions whose place is nearer to the object than the one the episode is marked with.
const elsewhere = (label, seen) => (seen ? Logic.nearer(projectNow().conditions, label, seen) : []);

function takeChecks(id, { facts, label, virtual }) {
  const found = Object.fromEntries(Logic.findings(facts)), lost = Object.values(facts.lost).reduce((a, b) => a + b, 0), missed = facts.missed + facts.old, stopped = !["you", "longest"].includes(facts.ended);
  const other = virtual ? [] : elsewhere(label, facts.cap), warn = (title, code) => ["warn", title, ...FINDINGS[code]()];
  return [
    !stopped && goalMissed({ source: id, episode: 0 }) && warn(L("Goal", "Цель"), "outside"), "cut_off" in found && warn(L("End", "Конец"), "cut_off"),
    other.length > 0 && ["warn", L("Condition", "Условие"), L(`the object lies nearer to: ${other.map(conditionName).join(", ")}`, `предмет ближе к: ${other.map(conditionName).join(", ")}`), other.length === 1 ? html`<${Btn} kind="small" onClick=${() => tell("take_label", { take: id, label: other[0] })}>${L("Change to", "Исправить на")} ${quote(conditionName(other[0]))}<//>` : L("If so, choose the right condition below.", "Если так, выбери ниже верное условие.")],
    stopped && ["bad", L("How it ended", "Чем закончился"), facts.ended === "program_closed" ? L("the program was closed", "программа закрылась") : fill(Link.texts.reasons[facts.ended], facts.why), L("The recording ended before you finished it. Usually such an episode is recorded again.", "Запись прервалась раньше времени. Обычно такой эпизод переписывают.")],
    [facts.moves ? "good" : "bad", L("Length", "Длина"), `${seconds(facts.frames / Logic.RATE)}, ${plural(facts.frames, "frame", "frames", "кадр", "кадра", "кадров")}`, facts.moves ? null : FINDINGS.motionless()[1]],
    [found.missed !== undefined || missed || lost ? "warn" : "good", L("Missed frames", "Пропущенные кадры"), missed || lost || found.missed !== undefined ? L(`${fmt(missed + lost)}, the longest gap is ${fmt(facts.gap)} ms`, `${fmt(missed + lost)}, самый долгий перерыв ${fmt(facts.gap)} мс`) : L("none", "нет"), missed || lost || found.missed !== undefined ? FINDINGS.missed(facts.gap)[1] : null],
    [found.frozen ? "bad" : "good", L("Frozen camera", "Застывшая камера"), L(`${found.frozen ? "yes" : "no"}, the longest repeat: ${fmt(Math.max(...Object.values(facts.same)))} pictures`, `${found.frozen ? "да" : "нет"}, самый длинный повтор: ${plural(Math.max(...Object.values(facts.same)), "", "", "картинка", "картинки", "картинок")}`), found.frozen ? FINDINGS.frozen(found.frozen)[1] : null],
    [found.jerk ? "warn" : "good", L("Jerks", "Рывки"), `${found.jerk ? L("yes", "есть") : L("none", "нет")}, ${L("the fastest joint turned at", "самый быстрый сустав:")} ${fmt(facts.speed)}${L("°/s", "°/с")}`, found.jerk ? FINDINGS.jerk(found.jerk)[1] : null],
    [found.still_end ? "warn" : "good", L("Still part at the end", "Простой в конце"), seconds(facts.tail / Logic.RATE), found.still_end ? L("The arm stood after the task. Finish the recording sooner, or cut the end later on the screen “Data”.", "После задачи рука стояла. Заканчивай запись раньше или обрежь конец потом на экране «Данные».") : null],
  ].filter(Boolean);
}

function Review({ id }) {
  const info = Link.program.records[id], live = useLive();
  useEffect(() => {      // it begins at its top, and afterwards the list stands where it was
    const body = document.querySelector(".body"), { at } = Rec;
    Rec.at = body.scrollTop = 0;
    return () => requestAnimationFrame(() => { if (!S.review) body.scrollTop = at; });
  }, []);
  if (!info) return html`<div class="note">${L("The episode is not here any more.", "Этого эпизода здесь больше нет.")}</div>`;
  const checks = takeChecks(id, info), wrong = checks.filter(([state]) => state !== "good"), good = checks.filter(([state]) => state === "good"), show = (list) => list.map(([state, title, value, fix]) => html`<${Check} state=${state} title=${title} value=${value} fix=${fix} />`);
  return html`<div class="grid record review">
    <${Card}><${EpisodePlayer} source=${id} atEnd=${true} /><//>
    <${Card} title=${wrong.length ? L("Look at this", "Обрати внимание") : L("Nothing found", "Замечаний нет")}>
      ${show(wrong)}<details><summary>${L(`In order: ${good.length} of ${checks.length} checks`, `В порядке: ${good.length} из ${checks.length} проверок`)}</summary>${show(good)}</details>
      <div class="stack" style="margin-top:12px"><label class="stack" style="gap:4px"><span>${L("Condition", "Условие")}</span><select value=${info.label} onChange=${(e) => { tell("take_label", { take: id, label: e.target.value }); if (!e.target.matches(":focus-visible")) e.target.blur(); }}>${Object.keys(conditions()).map((c) => html`<option value=${c}>${conditionName(c)}</option>`)}</select></label>
        <${Btn} kind="small" key=${live && live.source} stops=${live && live.source === "episode"} disabled=${!live || !position() || Boolean(live.stopped)} why=${whyNot()} onClick=${() => (live.source === "episode" ? tell("finish") : repeatEpisode({ source: id }))}>${live && live.source === "episode" ? L("Stop here", "Остановиться здесь") : L("Repeat on the arm at half speed", "Повторить на руке, вдвое медленнее")}<//></div><//></div>`;
}

// Recording that listens without the key: what stands in the way, the language, and the way out.
function ByVoice({ on, review }) {
  useEffect(() => { Aloud.tell(); }, [review, Boolean(on)]);      // an episode that waits for an answer keeps the microphone open
  const { voice } = Link;
  return html`<${VoiceProblem} /><div class="note row between"><span>${voice.problem ? L("Not listening now. The space bar works.", "Сейчас не слушаю. Пробел работает.") : voice.watching ? L("Listening, without the key.", "Слушаю, без клавиши.") : L("The voice is getting ready…", "Голос готовится…")}</span>
    <span class="row nowrap" style="flex:none"><button type="button" class="link" onClick=${() => go("voice", "speak")}>${L("Language and phrases", "Язык и фразы")}</button><${Btn} kind="small" onClick=${() => tell("voice_free", { on: false })}>${L("Do not listen", "Не слушать")}<//></span></div>`;
}
const listens = () => byVoice() && Link.voice.watching && !Link.voice.problem;
const phrase = (id) => html`<b>${commandBy(id) ? quote(phraseOf(id)) : "–"}</b>`;

// The line on top: what happens now and what comes next, for every moment of the recording.
function RecordNow({ live, cell, on, review, saving }) {
  const { plan } = Link.program.settings, name = conditionName(cell), n = recordedCount(cell) + 1, which = `${name}, ${plan.wanted.includes(cell) && n <= plan.target ? L(`episode ${n} of ${plan.target}`, `эпизод ${n} из ${plan.target}`) : L(`episode ${n}`, `эпизод ${n}`)}`;
  if (on) return html`<${Now} tone="busy" value=${Math.floor(on.second)} part=${Math.min(1, on.second / on.longest)} title=${html`<i class="live"></i>${L("Recording", "Идёт запись")}`}
    note=${html`${listens() ? html`${L("At the end say", "В конце скажи")} ${phrase("finish")}` : name}<br />${L(`Ends by itself after ${on.longest} s`, `Закончится сама через ${on.longest} с`)}${on.lost ? ` · ${L("lost pictures", "потеряно картинок")}: ${on.lost}` : ""}`} />`;
  if (saving) return html`<${Now} title=${L("Saving…", "Сохраняется…")} note=${L("One moment.", "Секунду.")} />`;
  if (review) {
    const info = Link.program.records[review], seen = Signals.get(review, 0);
    if (!info) return "";
    const wrong = takeChecks(review, info).filter(([state]) => state !== "good"), worst = wrong.some(([state]) => state === "bad");
    return html`<${Now} tone=${!seen ? "idle" : worst ? "bad" : wrong.length ? "warn" : "good"} title=${!seen ? L("Looking at the episode…", "Проверяю эпизод…") : wrong.length ? `${L("Look at", "Проверь")}: ${wrong.map(([, title]) => title.toLowerCase()).join(", ")}` : L("The episode is in order", "Эпизод в порядке")}
      note=${html`${undecided(review) && listens() ? html`${L("Say", "Скажи")} ${phrase("keep")} ${L("or", "или")} ${phrase("again")}<br />` : ""}${conditionName(info.label)} · ${day(info.made)} · ${seconds(info.facts.frames / Logic.RATE)} ${info.virtual ? html`<${VirtualTag} />` : ""}`} />`;
  }
  if (!live || missing() || !position()) return html`<${Now} title=${missingText()} note=${missing() ? problemText(missing(), "fix") : offHint()} />`;
  if (live.stopped) return html`<${Now} tone="bad" title=${L("The arm has stopped", "Рука остановлена")} note=${reasonText(live.stopped)} />`;
  if (!live.power) return html`<${Now} title=${L("The motors are off", "Моторы выключены")} note=${`${L("Next", "Дальше")}: ${which.toLowerCase()}`} />`;
  if (live.source && live.source !== "leader") return html`<${Now} tone="warn" title=${SOURCES[live.source]()} note=${L("Recording needs the leader. First stop what the arm is doing now.", "Для записи нужен leader. Сначала останови то, что рука делает сейчас.")} />`;
  if (!live.source) return html`<${Now} title=${L("The arm holds its pose", "Рука держит позу")} note=${`${L("Next", "Дальше")}: ${which.toLowerCase()}`} />`;
  if (live.leader.seconds === null) return html`<${Now} tone="warn" title=${L("Hold the leader still", "Подержи leader неподвижно")} note=${L("The follower is taking the same pose.", "Follower встаёт в ту же позу.")} />`;
  if (S.next) return html`<${Now} value=${Series.left()} title=${L("seconds to the next recording", "секунд до следующей записи")} note=${which} side=${html`<${SeriesButtons} />`} />`;
  if (S.held) return html`<${Now} tone="warn" title=${L("The series waits for you", "Серия ждёт тебя")} note=${html`${which}<br />${L("The space bar starts the next recording.", "Следующую запись начнёт пробел.")}`} />`;
  return html`<${Now} tone="good" title=${L("Ready to record", "Готово к записи")} note=${html`${which}${listens() ? html`<br />${L("Say", "Скажи")} ${phrase("record")}${L(", and at the end", ", а в конце")} ${phrase("finish")}` : ""}`} />`;
}

// Every episode of the chosen condition. One press is enough to delete, because the trash gives it back.
function Recorded({ cell }) {
  const found = takesNow().filter(([, info]) => info.label === cell).sort(([a], [b]) => (a < b ? 1 : -1)), short = (iso) => new Date(iso).toLocaleString(locale(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  if (!found.length) return html`<p class="muted small">${L("Nothing is recorded for this condition yet.", "Для этого условия пока ничего не записано.")}</p>`;
  return html`<div class="recorded"><table class="tight"><tbody>${found.map(([id, info]) => html`<tr key=${id}><td class="small">${short(info.made)}${info.kept ? "" : html` <${Tag} tone="warn">${L("not decided yet", "ещё не решено")}<//>`}${!info.virtual && elsewhere(info.label, info.facts.cap).length ? html` <${Tag} tone="warn">${L("near another condition", "ближе к другому условию")}<//>` : ""}</td><td class="small nowrap num">${seconds(info.facts.frames / Logic.RATE)}</td>
    <td class="r nowrap"><${Btn} kind="small" onClick=${() => Rec.look(id)}>${L("Look", "Смотреть")}<//> <${Btn} kind="small" onClick=${() => throwAway(id)}>${L("Delete", "Удалить")}<//></td></tr>`)}</tbody></table></div>`;
}

function RecordSettings() {
  const { plan } = Link.program.settings;
  return html`<${Fold} title=${L("Settings of recording", "Настройки записи")} note=${`${L(`up to ${plan.longest} s`, `до ${plan.longest} с`)} · ${plan.pause ? L(`the next one by itself after ${plan.pause} s`, `следующая сама через ${plan.pause} с`) : L("you start each one", "каждую начинаешь ты")} · ${L(`${plan.target} for a condition`, `${plan.target} на условие`)}`}>
    <div class="grid pair">
      <${Setting} name=${L("Episodes for each condition", "Эпизодов на каждое условие")} value=${plan.target} onChange=${(target) => changePlan({ target })} min=${1} max=${50} start=${10} unitName="" affects=${L("More episodes cover the condition better but take longer to record.", "Чем больше эпизодов, тем лучше покрыто условие, но дольше запись.")} />
      <${Setting} name=${L("Longest episode", "Самый длинный эпизод")} value=${plan.longest} onChange=${(longest) => changePlan({ longest })} min=${5} max=${120} step=${5} start=${25} unitName=${L("s", "с")} affects=${L("The recording finishes by itself after this time.", "Через это время запись закончится сама.")} />
      <${Setting} name=${L("Break before the next recording", "Перерыв до следующей записи")} value=${plan.pause || 0} onChange=${(pause) => changePlan({ pause })} min=${0} max=${120} start=${0} unitName=${L("s", "с")} affects=${L("So long after an episode the next one starts by itself. 0 means that you start each one. When you record by voice there is no timer: the next one waits for your phrase.", "Через столько секунд после эпизода следующий начнётся сам. 0: каждый начинаешь ты. При записи голосом таймера нет: следующая запись ждёт твоей фразы.")} />
    </div><//>`;
}

SCREENS.record.view = () => {
  const live = useLive(), { plan } = Link.program.settings;
  const cell = chosenCell(), on = recordingNow(), review = !on && S.review, inPlan = plan.wanted.includes(cell), virtual = live && live.arm === "virtual", joined = live && live.leader && live.leader.seconds !== null;
  const total = plan.wanted.reduce((sum, c) => sum + Math.min(recordedCount(c), plan.target), 0), waiting = waitingTakes(), open = undecided(review), saving = S.closing && !on;
  useEffect(() => {
    const key = (e) => {
      if (e.repeat || typing(e) || S.dialog || S.explain) return;
      const busy = recordingNow(), unseen = S.through && Date.now() - Rec.shown < 700;      // a key pressed twice must not decide about the next one too
      if (e.code === "Space") { e.preventDefault(); if (busy) Rec.finish(); else if (!S.review) startNext(); }
      if (e.code === "KeyR" && !unseen) Rec.again();
      if (e.code === "KeyP") Series.wait();
      if (e.code === "Enter" && !busy && !S.closing && S.review && !unseen) { e.preventDefault(); Rec.keep(); }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  const main = on ? { label: L("Finish (Space)", "Закончить (пробел)"), onClick: Rec.finish } : saving ? { label: L("Saving…", "Сохраняется…"), disabled: true }
    : review ? { label: open ? L("Keep (Enter)", "Оставить (Enter)") : L("Back (Enter)", "Назад (Enter)"), key: review, onClick: Rec.keep, disabled: !Link.program.records[review] }
    : !live || !live.power ? { label: L("Turn the motors on", "Включить моторы"), onClick: powerOn, disabled: !position() }
      : live.source === "leader" ? { label: L("Start recording (Space)", "Начать запись (пробел)"), onClick: startNext, disabled: !joined || !canStart() }
        : live.source ? { label: L("Stop here", "Остановиться здесь"), onClick: () => tell("finish"), stops: true } : { label: L("Follow the leader", "Повторять за leader"), onClick: () => tell("follow"), disabled: !canStart() };
  const hint = on ? L("Lead the arm with the leader. A sound marks the start and the end.", "Веди руку рукой-leader. Начало и конец отмечает звук.") : saving ? L("One moment.", "Секунду.")
    : review ? (open ? L("Keep the episode or record it again: then it goes to the trash.", "Оставь эпизод или перепиши: тогда он уйдёт в корзину.") : L("You have kept this episode.", "Этот эпизод ты уже оставил."))
    : live && live.stopped ? stoppedHint() : !position() ? offHint() : !live.power ? L("First the motors get power, then the follower repeats the leader, then you record.", "Сначала моторы получают питание, потом follower повторяет за leader, потом запись.")
      : live.source === "leader" && !joined ? L("Hold the leader still until the follower has the same pose.", "Подержи leader неподвижно, пока follower не встанет в ту же позу.")
        : live.source === "leader" ? L("Bring the arm to its start pose first.", "Сначала приведи руку в начальную позу.")
          : L("The follower will take the pose of the leader. Hold the leader near the pose of the follower.", "Follower встанет в позу leader. Держи leader примерно в позе follower.");
  const kept = takesNow().filter(([, info]) => info.label === cell).length;
  return html`<${Screen} id="record" main=${main} hint=${hint} more=${on || open ? html`<${Btn} onClick=${Rec.again}>${on ? L("Start over (R)", "Начать заново (R)") : L("Record again (R)", "Переписать (R)")}<//>` : review ? html`<${Btn} onClick=${() => Rec.drop(review)}>${L("Delete", "Удалить")}<//>` : saving ? "" : live && live.source === "leader" && html`<${Btn} stops=${true} onClick=${() => tell("finish")}>${L("Stop following", "Перестать повторять")}<//>${!byVoice() && html`<${Btn} disabled=${!joined || !canStart()} why=${L("First the follower has to reach the pose of the leader.", "Сначала follower должен встать в позу leader.")} onClick=${startByVoice}>${L("Start by voice", "Начать голосом")}<//>`}`}>
    <${RecordNow} live=${live} cell=${cell} on=${on} review=${review} saving=${saving} />
    ${(S.next || S.held) && !on && review && html`<${NextOne} />`}
    ${byVoice() && live && (open || (live.source === "leader" && (on || joined))) && html`<${ByVoice} on=${on} review=${open} />`}
    ${virtual && html`<div class="note"><${VirtualTag} /> ${L("Episodes of the virtual arm are marked and do not count for the plan of the real arm.", "Эпизоды виртуальной руки помечаются и в план настоящей руки не идут.")}</div>`}
    ${on ? html`<div class="grid g2">${["front", "gripper"].map((name, i) => html`<div class="cam"><${Picture} name=${name} label=${name} /><span>${i ? L("from the gripper", "с захвата") : L("from above", "сверху")}</span></div>`)}</div>`
      : saving ? "" : review ? html`<${Review} key=${review} id=${review} />` : html`
    ${waiting.length > 0 && html`<div class="note warn row between"><span>${L("Recorded, but not decided yet:", "Записаны, но ещё не решено, оставлять ли:")} <b>${episodesText(waiting.length)}</b></span><${Btn} kind="small" onClick=${() => update({ review: waiting[0], through: true })}>${L("Look", "Посмотреть")}<//></div>`}
    <div class="grid record">
      <${Card}>
        <${Placement} cell=${cell} live=${live} /><${HowTo} cell=${cell} /><//>
      <${Card} title=${L("Plan of conditions", "План условий")} right=${html`<span><b>${total}</b> ${L("of", "из")} ${plan.target * plan.wanted.length}</span> <button type="button" class="link small" onClick=${() => go("task")}>${L("Change conditions", "Изменить условия")}</button>`}>
        <${Coverage} count=${recordedCount} selected=${cell} onSelect=${(c) => update({ cell: c })} />
        <div class="row between" style="margin:10px 0 4px"><h3>${conditionName(cell)}: ${kept}</h3>${html`<button type="button" class="link small" onClick=${() => changePlan({ wanted: inPlan ? plan.wanted.filter((c) => c !== cell) : [...plan.wanted, cell] })}>${inPlan ? L("Take it out of the plan", "Убрать из плана") : L("Add it to the plan", "Добавить в план")}</button>`}</div>
        <${Recorded} cell=${cell} /><//>
    </div>
    <${RecordSettings} />`}<//>`;
};
