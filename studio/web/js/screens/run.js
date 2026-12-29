SCREENS.run = {
  name: () => L("Run", "Работа"),
  lead: () => L("The model leads the arm. You can take over at any moment.", "Модель ведёт руку. В любой момент управление можно перехватить."),
  explain: () => {
    const known = Link.drive && (Link.drive.loaded[modelToRun()] || {}).answers;
    return {
      what: L("The model looks at both cameras and the joint angles and gives 100 actions at once (action chunk). They wait in a buffer and go to the arm one by one, 30 per second.", "Модель смотрит на обе камеры и углы суставов и выдаёт сразу 100 действий (пачка, action chunk). Они ждут в буфере и по одному уходят руке, 30 в секунду."),
      why: L("While the buffer is being used, the model does not see that the object has moved. If it looks more often, it reacts sooner but must answer in time.", "Пока расходуется буфер, модель не видит, что предмет сдвинулся. Если смотреть чаще, она реагирует раньше, но должна успевать отвечать."),
      example: `${L("With 100 actions the model looks at the cameras about every 3.3 seconds, with 50 twice as often.", "При 100 действиях модель смотрит на камеры примерно раз в 3,3 секунды, при 50 вдвое чаще.")} ${known ? L(`Now its usual answer takes ${fmt(known.usual)} ms, and 99 of 100 answers fit into ${fmt(known.worst)} ms (p99).`, `Сейчас её обычный ответ занимает ${fmt(known.usual)} мс, а 99 из 100 ответов укладываются в ${fmt(known.worst)} мс (p99).`) : ""}`,
    };
  },
};

const ofKind = (kind) => Object.entries(Link.program.records).filter(([id]) => id.startsWith(`${kind}/`)).sort(([, a], [, b]) => (a.made < b.made ? 1 : -1));
const canRun = (id) => { const info = Link.program.records[id]; return Boolean(info && info.facts.type === "ACT"); };
// The working model. Before the person has chosen one, it is the newest.
const mainModel = () => { const { records, settings } = Link.program; return records[settings.model] ? settings.model : (ofKind("models").find(([id]) => canRun(id)) || [null])[0]; };
const modelToRun = () => (canRun(S.runModel) ? S.runModel : mainModel());
const fits = (id) => ((Link.program.records[id] || {}).made_from || []).includes(Link.program.calibration);
const isReal = () => Boolean(Link.live && Link.live.arm === "real");
const isNew = (id) => isReal() && !Link.drive.known.includes(id);
const atStart = (model = modelToRun()) => { const q = position(), { poses, within } = Link.drive.start || {}, pose = poses && poses[model]; return Boolean(q && pose) && pose.slice(0, 5).every((v, i) => Math.abs(v - q[i]) < within); };
const toTheStart = (model) => tell("go", { model });
// The longest time of a run is counted at the speed of the recordings.
const endsAfter = ({ seconds, speed }) => seconds * 100 / speed;
const endsText = (settings) => (settings.speed === 100 ? L("After this time the arm stops by itself and holds its pose.", "Через это время рука сама остановится и удержит позу.")
  : L(`Counted at 100% speed. At ${settings.speed}% the arm stops by itself after ${fmt(endsAfter(settings))} s and holds its pose.`, `Считается при скорости 100 %. При ${settings.speed} % рука сама остановится через ${fmt(endsAfter(settings))} с и удержит позу.`));

// A screen that needs models asks for them, and again every four minutes: after ten without a question the program takes them out of the memory. A failed one is loaded again only by a button.
function useModels(ids) {
  const key = ids.join(), free = !(Link.trainer && Link.trainer.running) && !Link.drive.running, here = ids.every((id) => Link.drive.loaded[id]);
  useEffect(() => {
    const open = () => { if (ids.length && free && !Link.drive.problem) Link.tell("drive_open", { models: ids }); }, timer = setInterval(open, 240000);
    open();
    return () => clearInterval(timer);
  }, [key, free, here]);
  return here;
}

// Why a model that is needed is not here yet.
const whyNoModel = () => (Link.trainer && Link.trainer.running ? L("Start is blocked: a training uses the graphics card.", "Запуск закрыт: видеокарту занимает обучение.") : Link.drive.problem ? L("The model did not load. The reason stands above.", "Модель не загрузилась. Причина написана выше.") : L("The model is being loaded.", "Модель загружается."));

function ModelProblem({ ids }) {
  const { problem } = Link.drive;
  return problem && !(Link.trainer && Link.trainer.running) && ids.includes(problem.id) && html`<div class="note bad" role="alert"><b>${recordName(problem.id)}. ${problemText(problem, "what")}.</b> ${problemText(problem, "why")} ${problemText(problem, "fix")}
    <div class="row wrap" style="margin-top:8px"><${Btn} kind="small" onClick=${() => tell("drive_open", { models: ids })}>${L("Try again", "Попробовать снова")}<//></div><details><summary>${L("Details", "Подробности")}</summary><p class="mono">${problem.details}</p></details></div>`;
}

const Drive = {
  async start() { if (canStart() && !Link.drive.running && await tell("drive", { model: modelToRun() })) { Live.clear(); update({ launch: null }); } },
  set: (patch) => tell("drive_set", { settings: patch }),
  finish: () => tell("finish"),
};

// The last launch as a line: ten points a second, in tenths, like the graphs of an episode.
const Live = { goal: JOINTS.map(() => []), state: JOINTS.map(() => []), on: false, clear() { Live.goal = JOINTS.map(() => []); Live.state = JOINTS.map(() => []); } };
Link.listeners.add(() => {
  const { drive, arms: { follower }, goal } = Link.live;
  if (Boolean(drive) !== Live.on) { Live.on = Boolean(drive); if (drive) Live.clear(); }
  if (!drive || !follower.position || !goal) return;
  const at = Math.round(drive.second * Logic.RATE / THIN);
  for (const [rows, values] of [[Live.goal, goal], [Live.state, follower.position]]) values.forEach((v, j) => { while (rows[j].length <= at) rows[j].push(Math.round(v * 10)); });
});

function BeforeRun({ id, loaded }) {
  const live = useLive(), today = Link.program.checked && Link.program.checked.at.slice(0, 10) === new Date().toLocaleDateString("sv"), clean = today && !Link.program.checked.results.some((r) => r.state === "bad"), info = (Link.drive.loaded[id] || {}).answers;
  const own = ((Link.program.records[id] || {}).made_from || []).find((one) => one.startsWith("calibrations/")), cameras = live ? Object.values(live.cameras).every((c) => c.state === "ok") : false;
  return html`<${Card} title=${L("Before the start", "Перед запуском")}><div class="lines">
    <${Check} state=${loaded ? "good" : "wait"} title=${loaded ? L("The model is loaded and answers", "Модель загружена и отвечает") : L("The model is not loaded yet", "Модель ещё не загружена")} value=${!loaded ? (Link.trainer && Link.trainer.running ? "" : L("this takes about 10 s", "это занимает около 10 с")) : info ? html`<span title=${L(`Measured now with the pauses of a run, ${info.count} answers.`, `Измерено сейчас с паузами, как в работе, ответов: ${info.count}.`)}>${L(`usually in ${fmt(info.usual)} ms, the worst (p99) ${fmt(info.worst)} ms`, `обычно за ${fmt(info.usual)} мс, худший ответ (p99) ${fmt(info.worst)} мс`)}</span>` : L("measuring how long an answer takes…", "измеряю, сколько занимает ответ…")} />
    <${Check} state=${fits(id) ? "good" : "bad"} title=${fits(id) ? L("Calibration fits the model", "Калибровка подходит к модели") : L("Another calibration is in use", "Используется другая калибровка")} value=${own && (fits(id) ? day(own.split("/")[1].slice(0, 10), false) : L(`The model was trained with: ${recordName(own)}`, `Модель обучена с такой: ${recordName(own)}`))}
      fix=${!fits(id) && html`${L("The angles would mean other poses.", "Углы значили бы другие позы.")} <button type="button" class="link" onClick=${() => go("arm", "calibration")}>${L("Open the calibrations", "Открыть калибровки")}</button>`} />
    <${Check} state=${cameras ? "good" : "bad"} title=${cameras ? L("Both cameras give pictures", "Обе камеры дают картинку") : L("A camera gives no picture", "Одна из камер не даёт картинки")} />
    <${Check} state=${clean ? "good" : "warn"} title=${clean ? L("The arm is checked today", "Рука сегодня проверена") : today ? L("The check of today found a problem", "Сегодняшняя проверка нашла проблему") : L("The arm is not checked today", "Сегодня руку ещё не проверяли")} fix=${!clean && html`<button type="button" class="link" onClick=${() => go("arm", "check")}>${L("Open the check", "Открыть проверку")}</button>`} />
    <${Check} state=${atStart(id) ? "good" : "warn"} title=${atStart(id) ? L("The arm stands where the episodes begin", "Рука стоит там, где начинаются эпизоды") : L("The arm stands somewhere else than at the start of the episodes", "Рука стоит не там, где начинаются эпизоды")} fix=${!atStart(id) && html`${L("The model saw only that start.", "Модель видела только такое начало.")} <button type="button" class="link" disabled=${!canStart()} title=${canStart() ? "" : whyNot()} onClick=${() => toTheStart(id)}>${L("Go to the start pose", "Встать в начальную позу")}</button>`} /></div><//>`;
}

const Answers = ({ drive }) => html`<${Card} title=${L("Does it answer in time", "Успевает ли отвечать")}>
  <div class="grid g2" style="gap:10px">${[["usual", L("Usual answer", "Обычный ответ")], ["worst", L("Worst, p99", "Худший, p99")]].map(([key, label]) => html`<${Stat} label=${label}>${drive.answers ? html`${fmt(drive.answers[key])}<span class="small muted"> ${L("ms", "мс")}</span>` : "—"}<//>`)}</div>
  <div style="margin-top:12px"><div class="row between"><span>${L("Actions left in the buffer", "Осталось действий в буфере")}</span><b class="num">${drive.left}</b></div><${Progress} value=${Math.min(1, drive.left / 100)} label=${L("Buffer", "Буфер")} /></div>
  <div class="row between" style="margin-top:8px"><span>${L("Late actions", "Опоздания")}</span><b class="num">${fmt(drive.late)}</b></div><//>`;
// A run keeps the settings it began with.
const KeptSettings = ({ settings }) => html`<${Card} title=${L("Settings of this run", "Настройки этого запуска")}>
  <div class="kv" style="font-size:16px"><span>${L("Speed", "Скорость")}</span><b>${pct(settings.speed / 100)}</b><span>${L("Actions before looking again", "Действий до нового взгляда")}</span><b>${fmt(settings.every)}</b></div>
  <p class="muted small" style="margin-top:8px">${L("They can be changed when it is over. To slow the arm down now, stop it.", "Изменить их можно после него. Если рука идёт слишком быстро, останови её.")}</p><//>`;

// The line on top: what happens now with this model and what stands in the way.
function RunNowLine({ live, id, settings, speed, loaded, fresh }) {
  const drive = live && live.drive, name = recordName(id), who = drive && drive.who, takes = `${name}, ${L("speed", "скорость")} ${pct(speed / 100)}`, long = L(`Stops by itself after ${fmt(drive ? drive.longest : endsAfter({ ...settings, speed }))} s`, `Остановится сама через ${fmt(drive ? drive.longest : endsAfter({ ...settings, speed }))} с`);
  if (drive) return html`<${Now} tone=${who === "meet" ? "warn" : "busy"} value=${Math.floor(drive.second)} part=${Math.min(1, drive.second / drive.longest)} title=${who === "meet" ? L("The arm waits for the leader", "Рука ждёт leader") : html`<i class="live"></i>${who === "you" ? L("You lead", "Ведёшь ты") : L("The model leads", "Ведёт модель")}`}
    note=${who === "meet" ? (drive.apart ? html`${L("The leader is away from the pose of the arm by:", "Leader отличается от позы руки на:")} <b>${apartText(drive.apart) || L("almost nothing", "почти ничего")}</b>` : L("The leader does not answer.", "Leader не отвечает.")) : html`${takes}<br />${long}`} />`;
  if (Link.drive.running) return html`<${Now} title=${L("Saving the recording…", "Запись сохраняется…")} note=${name} />`;
  if (!live || missing() || !position()) return html`<${Now} title=${missingText()} note=${missing() ? problemText(missing(), "fix") : offHint()} />`;
  if (live.stopped) return html`<${Now} tone="bad" title=${L("The arm has stopped", "Рука остановлена")} note=${reasonText(live.stopped)} />`;
  if (!fits(id)) return html`<${Now} tone="bad" title=${L("The calibration does not fit", "Калибровка не подходит")} note=${L("This model learned with another one, so it cannot lead the arm now.", "Эта модель училась с другой, поэтому сейчас вести руку не может.")} />`;
  if (Link.trainer && Link.trainer.running) return html`<${Now} tone="warn" title=${L("A training uses the graphics card", "Видеокарту занимает обучение")} note=${L("A model can lead the arm when it is over or stopped.", "Модель сможет вести руку, когда оно закончится или остановится.")} />`;
  if (!loaded) return html`<${Now} tone=${Link.drive.problem ? "bad" : "idle"} title=${Link.drive.problem ? L("The model did not load", "Модель не загрузилась") : L("The model is being loaded…", "Модель загружается…")} note=${name} />`;
  if (!live.power) return html`<${Now} title=${L("The motors are off", "Моторы выключены")} note=${`${L("Next", "Дальше")}: ${takes}`} />`;
  if (live.source) return html`<${Now} tone="warn" title=${SOURCES[live.source]()} note=${L("The model can start when this is over.", "Модель можно запустить, когда это закончится.")} />`;
  if (!atStart(id)) return html`<${Now} tone="warn" title=${L("The arm is not at the start", "Рука не в начальной позе")} note=${L("The model saw only episodes that begin in one pose.", "Модель видела только эпизоды, которые начинаются в одной позе.")} side=${html`<${Btn} disabled=${!canStart()} why=${whyNot()} onClick=${() => toTheStart(id)}>${L("Go to the start pose", "Встать в начальную позу")}<//>`} />`;
  return html`<${Now} tone="good" title=${fresh ? L("Ready for the first, slow run", "Готово к первому, медленному запуску") : L("Ready to run", "Готово к запуску")} note=${`${takes}. ${long}`} />`;
}

function LiveChart({ frames, second }) {
  return html`<${Card} title=${L("Where the model leads and where the arm is", "Куда ведёт модель и где рука")}><${JointLanes} frames=${frames} time=${second} onSeek=${() => {}} rows=${[{ name: L("Goal", "Цель"), color: ORANGE, data: Live.goal }, { name: L("Real position", "Где рука на самом деле"), color: BLUE, data: Live.state }]} /><//>`;
}

// What the model asked for beyond the joints. The safety module has cut it.
function Beyond({ beyond }) {
  const list = Object.entries(beyond), limits = Link.live && Link.live.limits;
  return list.length > 0 && html`<div class="row" style="align-items:flex-start;margin-top:10px"><${Icon} name="warn" /><span class="small">${L("The model asked for angles the joint cannot reach:", "Модель просила углы, до которых сустав не достаёт:")} ${list.map(([name, [times, most]], i) => { const j = JOINTS.indexOf(name); return `${i ? "; " : ""}${joint(j).toLowerCase()} ${plural(times, "time", "times", "раз", "раза", "раз")}, ${L("up to", "до")} ${fmt(most)}${unit(j)}${limits ? ` ${L("with a limit of", "при пределе")} ${fmt(limits[j][most < limits[j][0] ? 0 : 1])}${unit(j)}` : ""}`; })}. ${L("The safety module cuts such commands to the limit.", "Модуль безопасности обрезает такие команды до предела.")}</span></div>`;
}

const endedText = ({ ended, why }) => fill(Link.texts.reasons[ended], why);
function LaunchCard({ id }) {
  const info = Link.program.records[id];
  if (!info) return html`<div class="note">${L("This run is not here any more.", "Этого запуска здесь больше нет.")}</div>`;
  return html`<${Card} title=${recordName(id)} right=${html`<span class="muted">${recordName(info.model)} ${info.virtual && html`<${VirtualTag} />`}</span>`}><${LaunchParts} id=${id} /><//>`;
}
// The run that has just ended: one line, everything else inside.
function LastRun({ id }) {
  const info = Link.program.records[id];
  if (!info) return null;
  const { facts } = info;
  return html`<${Fold} title=${L("The last run", "Прошлый запуск")} note=${html`${seconds(facts.frames / Logic.RATE)}. ${endedText(facts)}${facts.answers ? L(`. Answers ${fmt(facts.answers.usual)} ms, late ${fmt(facts.late)}`, `. Ответ ${fmt(facts.answers.usual)} мс, опозданий ${fmt(facts.late)}`) : ""}${facts.corrections ? L(`, corrections ${fmt(facts.corrections)}`, `, исправлений ${fmt(facts.corrections)}`) : ""} ${info.virtual && html`<${VirtualTag} />`}`}><${LaunchParts} id=${id} /><//>`;
}
function LaunchParts({ id }) {
  const info = Link.program.records[id], { facts, settings } = info, made = Object.keys(Link.program.records).filter((one) => one.startsWith("takes/") && Link.program.records[one].made_from.includes(id)), inTrial = info.trial;
  const drop = () => ask({ title: L("Throw this run away?", "Удалить этот запуск?"), body: html`<p>${L("It goes to the trash folder.", "Он уйдёт в корзину.")}</p>`, actions: [[L("Cancel", "Отмена")], [L("To the trash", "В корзину"), async () => { update({ dialog: null }); if (await tell("launch_delete", { launch: id })) update({ launch: null }); }, true]] });
  return html`<div class="stats5"><${Stat} label=${L("Lasted", "Длилась")} note=${endedText(facts)}>${seconds(facts.frames / Logic.RATE)}<//><${Stat} label=${L("Usual answer", "Обычный ответ")} note=${facts.answers && L(`${facts.answers.count} answers`, `ответов: ${facts.answers.count}`)}>${facts.answers ? `${fmt(facts.answers.usual)} ${L("ms", "мс")}` : "—"}<//>
      <${Stat} label=${L("Worst, p99", "Худший, p99")}>${facts.answers ? `${fmt(facts.answers.worst)} ${L("ms", "мс")}` : "—"}<//><${Stat} label=${L("Late actions", "Опоздания")}>${fmt(facts.late)}<//><${Stat} label=${L("Corrections", "Исправления")}>${fmt(facts.corrections)}<//></div>
    ${made.length > 0 && html`<div class="note good">${L("Your corrections became new episodes for the next version:", "Твои исправления стали новыми эпизодами для следующей версии:")} <b>${fmt(made.length)}</b>. <button type="button" class="link" onClick=${() => update({ page: "record", review: made[0], explain: false })}>${L("Look at them", "Посмотреть")}</button></div>`}
    <div style="margin-top:12px"><${EpisodePlayer} source=${id} /></div><${Beyond} beyond=${facts.beyond} />
    <p class="muted small">${L(`Speed ${settings.speed}%, looked at the cameras after ${settings.every} actions, ${recordName(info.made_from.find((one) => one.startsWith("calibrations/"))).toLowerCase()}.`, `Скорость ${settings.speed} %, взгляд на камеры через ${settings.every} действий, ${recordName(info.made_from.find((one) => one.startsWith("calibrations/"))).toLowerCase()}.`)}</p>
    <div class="row wrap" style="margin-top:8px"><${Btn} kind="small" onClick=${() => { S.cause = inTrial ? { id: `${info.trial.id}/${info.trial.number}`, step: 0, launch: id } : { id, step: 0, launch: id }; go("journal", "cause"); }}>${L("Find the cause", "Найти причину")}<//>${!Link.program.records[(inTrial || {}).id] && html`<${Btn} kind="small" onClick=${drop} disabled=${made.length > 0} title=${made.length ? L("Its episodes are in use.", "Его эпизоды используются.") : ""}>${L("Delete", "Удалить")}<//>`}</div>`;
}

function SavedRuns() {
  const list = ofKind("launches"), shown = Link.program.records[S.launch] ? S.launch : list.length ? list[0][0] : null;
  return html`<${Screen} id="run" main=${{ label: L("New run", "Новый запуск"), onClick: () => go("run", "now") }} hint=${L("Every run is saved: pictures of both cameras, angles and answers of the model.", "Каждый запуск сохраняется: картинки обеих камер, углы и ответы модели.")}>
    <${RunTabs} />
    ${!list.length ? html`<div class="note">${L("There are no saved runs yet.", "Сохранённых запусков ещё нет.")}</div>` : html`<${Card} title=${L("Saved runs", "Сохранённые запуски")}><div class="attempts"><table><thead><tr><th>${L("When", "Когда")}</th><th>${L("Model", "Модель")}</th><th class="r">${L("Lasted", "Длилась")}</th><th>${L("How it ended", "Чем закончился")}</th></tr></thead><tbody>
      ${list.map(([id, info]) => html`<tr key=${id} class=${`pick ${id === shown ? "on" : ""}`} onClick=${() => update({ launch: id })}><td class="nowrap"><button type="button" class="link">${day(info.made)}</button></td><td>${recordName(info.model)}${info.trial ? `, ${recordName(info.trial.id).toLowerCase()}` : ""} ${info.virtual && html`<${VirtualTag} />`}</td><td class="r nowrap">${seconds(info.facts.frames / Logic.RATE)}</td><td>${endedText(info.facts)}</td></tr>`)}</tbody></table></div><//>
    <${LaunchCard} key=${shown} id=${shown} />`}<//>`;
}
const RunTabs = () => html`<${Tabs} page="run" items=${[["now", L("Run", "Запуск")], ["saved", L("Saved runs", "Сохранённые запуски")]]} />`;

const apartText = (apart) => apart.map((v, j) => [v, j]).filter(([v, j]) => Math.abs(v) >= (j === 5 ? 15 : 4)).map(([v, j]) => `${joint(j).toLowerCase()} ${v > 0 ? "+" : ""}${fmt(v)}${unit(j)}`).join(", ");

function RunNow() {
  const live = useLive(), { limits, running, last, now } = Link.drive, id = now ? now.model : modelToRun(), settings = now || Link.drive.settings, loaded = useModels([id]), drive = live && live.drive, trial = openTrial(), power = live && live.power;
  const who = drive ? drive.who : null, fresh = !now && isNew(id), slow = fresh && settings.speed > 50, speed = slow ? 50 : settings.speed, can = loaded && fits(id) && canStart() && !running;
  useEffect(() => { if (last && !running) S.launch = last; }, [last, running]);
  const main = drive ? (who === "model" ? { label: L("Take over with the leader", "Перехватить рукой-leader"), onClick: () => tell("take_over") } : { label: L("Give back to the model", "Вернуть управление модели"), onClick: () => tell("give_back") })
    : !power ? { label: L("Turn the motors on", "Включить моторы"), onClick: powerOn, disabled: !position() } : live.source ? { label: L("Stop here", "Остановиться здесь"), onClick: Drive.finish, stops: true }
      : { label: speed < 100 ? L("Start slowly", "Запустить медленно") : L("Start", "Запустить"), onClick: Drive.start, disabled: !can };
  const hint = who === "meet" ? L("The arm holds its pose. Bring the leader to the same pose, then you lead.", "Рука держит позу. Приведи leader в ту же позу, и поведёшь ты.") : who === "you" ? L("The follower repeats the leader. This part becomes an episode of its own.", "Follower повторяет за leader. Этот кусок станет отдельным эпизодом.") : drive ? L("If something is wrong, take over or press STOP.", "Если что-то не так, перехвати управление или нажми СТОП.")
    : live && live.stopped ? stoppedHint() : !fits(id) ? L("Start is blocked: the calibration does not fit.", "Запуск закрыт: калибровка не подходит.") : running ? L("The recording is being saved…", "Запись сохраняется…") : !loaded ? whyNoModel() : !power ? offHint() : fresh ? L(`Keep your hands away. The first run on the real arm is slow. It counts if it lasts at least ${Link.drive.counts} s without a STOP.`, `Держи руки подальше. Первый запуск на настоящей руке медленный. Он засчитывается, если продлился хотя бы ${Link.drive.counts} с без СТОП.`) : L("Keep your hands away from the arm.", "Держи руки подальше от руки робота.");
  const shown = !drive && !running && S.launch === last && last;
  const models = ofKind("models").filter(([one]) => canRun(one));
  return html`<${Screen} id="run" main=${main} hint=${hint} more=${drive && html`<${Btn} stops=${true} onClick=${Drive.finish}>${L("Finish", "Закончить")}<//>`}>
    <${RunTabs} />
    ${trial && html`<div class="note warn row between"><span>${L("A trial is not over yet. Its attempts are started on the screen “Trials”.", "Испытание ещё не закончено. Его попытки запускаются на экране «Испытания».")}</span><${Btn} kind="small" onClick=${() => go("trials", "new")}>${L("Open", "Открыть")}<//></div>`}
    ${live && live.arm === "virtual" && html`<div class="note"><${VirtualTag} /> ${L("The virtual arm has drawn pictures, and the model has learned from real ones. Such a run does not show how well the model works.", "У виртуальной руки картинки нарисованы, а модель училась на настоящих. Такой запуск не показывает, насколько модель хороша.")}</div>`}
    <${RunNowLine} live=${live} id=${id} settings=${settings} speed=${speed} loaded=${loaded} fresh=${fresh} />
    <${ModelProblem} ids=${[id]} />
    ${shown && html`<${LastRun} key=${shown} id=${shown} />`}
    <div class="grid side">
      <div class="stack" style="gap:14px">
        ${drive ? html`<${LiveChart} frames=${drive.longest * Logic.RATE} second=${drive.second} />` : html`<${BeforeRun} id=${id} loaded=${loaded} />`}
      </div>
      <div class="stack" style="gap:14px">
        ${drive ? html`<${Answers} drive=${drive} /><${KeptSettings} settings=${settings} />` : html`<${Card} title=${L("Settings", "Настройки")}>
          <${Choice} disabled=${Boolean(now)} name=${L("Model", "Модель")} value=${id} items=${models.map(([one]) => [one, recordName(one)])} onChange=${(one) => update({ runModel: one })} />
          <${Setting} disabled=${Boolean(now)} name=${L("Speed", "Скорость")} value=${settings.speed} onChange=${(speed) => Drive.set({ speed })} min=${limits.speed[0]} max=${limits.speed[1]} step=${10} start=${50} unitName="%" affects=${`${L("100% is the speed of your recordings.", "100 % это скорость твоих записей.")} ${slow ? L("The first run of this model goes at 50% at most.", "Первый запуск этой модели идёт не быстрее 50 %.") : ""}`} />
          <${More}>
          <${Setting} disabled=${Boolean(now)} name=${L("Actions before looking again", "Действий до нового взгляда")} value=${settings.every} onChange=${(every) => Drive.set({ every })} min=${limits.every[0]} max=${limits.every[1]} step=${5} start=${100} unitName="" affects=${L(`The model looks at the cameras once in ${fmt(settings.every / 30 / (speed / 100), 1)} s.`, `Модель смотрит на камеры раз в ${fmt(settings.every / 30 / (speed / 100), 1)} с.`)} />
          <${Setting} disabled=${Boolean(now)} name=${L("Longest run", "Наибольшая длительность")} value=${settings.seconds} onChange=${(seconds) => Drive.set({ seconds })} min=${limits.seconds[0]} max=${limits.seconds[1]} step=${5} start=${30} unitName=${L("s", "с")} affects=${endsText({ ...settings, speed })} /><//><//>`}
      </div>
    </div><//>`;
}
const NotReady = ({ id }) => html`<${Screen} id=${id}><div class="note">${L("The data folder is not available now.", "Папка данных сейчас недоступна.")}</div><//>`;
const NoModel = ({ id, children }) => html`<${Screen} id=${id} main=${{ label: L("Go to training", "Перейти к обучению"), onClick: () => go("train") }}>${children}<div class="note">${L("There is no model yet. It comes out of the training.", "Модели ещё нет. Она получается после обучения.")}</div><//>`;
SCREENS.run.view = () => (!Link.drive ? html`<${NotReady} id="run" />` : !mainModel() ? html`<${NoModel} id="run" />` : S.tab.run === "saved" ? html`<${SavedRuns} key="saved" />` : html`<${RunNow} key="now" />`);
