SCREENS.journal = {
  name: () => L("Journal", "Журнал"),
  lead: () => L("What happened, with which versions, and why something failed.", "Что произошло, с какими версиями и почему что-то не вышло."),
  explain: () => ({
    what: L("Every run, check, stop and failure is written here with its time. “Find the cause” goes from cheap questions to expensive ones.", "Каждый запуск, проверка, остановка и сбой записаны здесь со временем. «Найти причину» идёт от дешёвых вопросов к дорогим."),
    why: L("Without an order it is easy to start a new training when only the camera has moved. A saved failure is checked for every new model.", "Без порядка легко начать новое обучение, когда просто сдвинули камеру. Сохранённый сбой проверяется для каждой новой модели."),
    example: L("An attempt failed when the object was turned. No episode has this position, and the next attempts at the usual place worked. So the arm was in order, and the data was missing.", "Попытка не вышла, когда предмет был повёрнут. Такого положения нет ни в одном эпизоде, а следующие попытки на обычном месте удались. Значит, рука была исправна, не хватало данных."),
  }),
};

const KINDS = {
  all: () => L("All", "Все"), program: () => L("Program", "Программа"), arm: () => L("Arm", "Рука"), data: () => L("Data", "Данные"), train: () => L("Training", "Обучение"), trial: () => L("Trials", "Испытания"),
  model: () => L("Models", "Модели"), problem: () => L("Problems", "Проблемы"), stop: () => L("Stops", "Остановки"),
};
function eventText(e, part) {
  const params = { ...e.params }, texts = Link.texts;
  if (params.code) { const p = { code: params.code, params: e.params }; Object.assign(params, { problem: problemText(p, "what"), why: problemText(p, "why"), back: solvedText(p) }); }
  if (params.cause) params.cause = problemText({ code: params.cause, params: {} }, "what");
  if (e.code === "stopped") params.reason = fill(texts.reasons[params.reason], e.params);
  return fill(texts.events[e.code][part], params);
}
async function loadEvents(more) {
  const last = more && S.events[S.events.length - 1], answer = await Link.tell("journal", { kind: S.filter === "all" ? null : S.filter, before: last ? [last.at, last.id] : null });
  if (answer.events) update({ events: more ? [...S.events, ...answer.events] : answer.events, kinds: answer.kinds, older: answer.more });
}

const JournalTabs = () => html`<${Tabs} page="journal" items=${[["events", L("Events", "События")], ["cause", L("Find the cause", "Найти причину")], ["tests", L("Saved failures", "Сохранённые сбои")]]} />`;

function Events() {
  useEffect(() => { loadEvents(); }, [S.filter, Link.program.folder]);
  return html`<${Screen} id="journal" main=${{ label: L("Find the cause of a failure", "Найти причину сбоя"), onClick: () => go("journal", "cause") }} hint=${""}>
    <${JournalTabs} />
    <div class="row wrap" style="gap:6px">${Object.keys(KINDS).filter((k) => k === "all" || S.kinds.includes(k)).map((k) => html`<button type="button" class=${`btn small ${S.filter === k ? "on" : ""}`} aria-pressed=${S.filter === k} onClick=${() => update({ filter: k })}>${KINDS[k]()}</button>`)}</div>
    <${Card}><table class="tight events"><tbody>${S.events.map((e, i) => html`${(!i || day(S.events[i - 1].at, false) !== day(e.at, false)) && html`<tr key=${`day-${e.at.slice(0, 10)}`} class="day"><td colspan="3"><b>${day(e.at, false)}</b></td></tr>`}<tr key=${e.id}><td class="nowrap muted num" style="width:56px" title=${[day(e.at), ...Object.values(e.versions).map(recordName)].join(", ")}>${clockOf(e.at)}</td><td style="width:120px"><${Tag} tone=${{ problem: "bad", stop: "warn" }[e.kind] || "plain"}>${KINDS[e.kind]()}<//></td>
      <td><b>${eventText(e, "what")}</b> ${e.virtual && html`<${Tag} tone="sim">${L("virtual arm", "виртуальная рука")}<//>`} <span class="muted">${eventText(e, "more")}</span>${Object.values(e.versions).some((id) => id !== Link.program.calibration) && html` <span class="muted small">· ${Object.values(e.versions).map(recordName).join(", ")}</span>`}</td></tr>`)}</tbody></table>
      ${!S.events.length && html`<p class="muted">${L("There is nothing here yet.", "Здесь пока пусто.")}</p>`}
      ${S.older && html`<div style="margin-top:12px"><${Btn} onClick=${() => loadEvents(true)}>${L("Show older events", "Показать более старые")}<//></div>`}<//><//>`;
}


// Everything that failed: attempts of trials, and launches that did not end by themselves.
const CALM = ["you", "longest"];
function failuresNow() {
  const found = ofKind("trials").filter(([, t]) => t.state !== "open").flatMap(([trial, t]) => attemptsOf(t).map((a, number) => ({ trial, number, launch: a.launch || null, condition: a.condition, model: a.model || trialModels(t)[0], virtual: Boolean(t.virtual), at: t.made, mark: markOf(a) })).filter((f) => f.mark && !f.mark.success));
  const launches = ofKind("launches").filter(([, info]) => !info.trial && !CALM.includes(info.facts.ended)).map(([launch, info]) => ({ launch, condition: info.label, model: info.model, virtual: info.virtual, at: info.made }));
  return [...found, ...launches].sort((a, b) => (a.at < b.at ? 1 : a.at > b.at ? -1 : 0));
}
const failureId = (f) => (f.trial ? `${f.trial}/${f.number}` : f.launch);
const failureName = (f) => (f.trial ? `${recordName(f.trial)}, ${L("attempt", "попытка")} ${f.number + 1}` : recordName(f.launch));
const ofLaunch = (launch) => { const info = Link.program.records[launch]; return info && { launch, condition: info.label, model: info.model, virtual: info.virtual, at: info.made, ...(info.trial && { trial: info.trial.id, number: info.trial.number }) }; };

// Collects what the records know, Logic.causeOf concludes.
function factsOfFailure(f) {
  const { records } = Link.program, info = records[f.launch], trials = ofKind("trials").filter(([, t]) => Boolean(t.virtual) === f.virtual && t.state !== "open" && trialModels(t).includes(f.model));
  const add = (test) => trials.reduce(([a, b], [, t]) => Object.keys(conditions()).filter(test).reduce(([s, n], c) => { const [x, y] = countOf(t, f.model, c); return [s + x, n + y]; }, [a, b]), [0, 0]);
  const describe = (trial, attempt, launch) => { const t = records[trial], run = records[launch], settings = (run || t || {}).settings; return { model: run ? run.model : attempt.model || trialModels(t)[0], calibration: ((run || t).made_from || []).find((id) => id.startsWith("calibrations/")) || null, condition: attempt ? attempt.condition : run.label, ...(settings && { speed: settings.speed, every: settings.every }) }; };
  const own = describe(f.trial, f.trial && attemptsOf(records[f.trial])[f.number], f.launch), list = f.trial ? attemptsOf(records[f.trial]) : [];
  const same = list.map((a, i) => ({ a, i })).filter(({ a }) => (a.model || f.model) === f.model && markOf(a) && markOf(a).success), before = same.filter(({ i }) => i < f.number).pop() || same[0];
  const elsewhere = !before && trials.filter(([id]) => id !== f.trial).flatMap(([id, t]) => attemptsOf(t).filter((a) => (a.model || trialModels(t)[0]) === f.model && markOf(a) && markOf(a).success).map((a) => [id, a]))[0];
  const good = before ? describe(f.trial, before.a, before.a.launch) : elsewhere ? describe(elsewhere[0], elsewhere[1], elsewhere[1].launch) : null;
  const dataset = datasetOf(f.model), known = records[dataset] ? recipeOf(dataset).filter((one) => one.use && one.label === f.condition).length : null;
  return { own, good, changed: good && Object.keys(own).filter((name) => own[name] !== good[name]), here: add((c) => c === f.condition), others: add((c) => c !== f.condition), known, dataset, run: info ? info.facts : null, found: S.found[f.launch] || null, later: same.filter(({ i }) => i > f.number && i <= f.number + 3).length };
}

const CHANGED = { model: () => L("model", "модель"), calibration: () => L("calibration", "калибровка"), condition: () => L("position of the objects", "положение предметов"), speed: () => L("speed", "скорость"), every: () => L("actions before looking again", "действий до нового взгляда") };
const jointList = (names) => names.map((name) => word("joint", name)).join(", ");

// Question, answer and proofs for every step. The program answers from the records and says plainly where it cannot.
const QUESTIONS = {
  changed: (s, f, c) => [L("What changed?", "Что изменилось?"), !c.changed ? L("There was no success to compare with.", "Не с чем сравнить: удач ещё не было.") : s.besides.length ? L(`Not only the position: ${s.besides.map((n) => CHANGED[n]()).join(", ")}.`, `Не только положение: ${s.besides.map((n) => CHANGED[n]()).join(", ")}.`) : s.names.length ? L("Only the position of the objects.", "Только положение предметов.") : L("Nothing that the program knows about.", "Ничего, о чём знает программа."),
    [c.good && L("Compared with the last success of the same model", "Сравнили с последней удачей той же модели"), `${L("Model", "Модель")}: ${recordName(f.model)}`, c.own.calibration && recordName(c.own.calibration), c.own.speed && L(`Speed ${c.own.speed}%, a new look after ${c.own.every} actions`, `Скорость ${c.own.speed} %, новый взгляд через ${c.own.every} действий`),
      ...s.besides.filter((n) => n === "speed" || n === "every").map((n) => L(`${CHANGED[n]()}: was ${c.good[n]}, now ${c.own[n]}`, `${CHANGED[n]()}: было ${c.good[n]}, стало ${c.own[n]}`))]],
  conditions: (s, f, c) => [L("One condition or all?", "Одно условие или все?"), { one: L("One condition: elsewhere the model mostly succeeds.", "Одно условие: в других модель обычно справляется."), sometimes: L("Sometimes: in this condition it also succeeds.", "Иногда: в этом же условии бывают и удачи."), all: L("It fails in other conditions too.", "Не выходит и в других условиях."), only: L("It was tried only in this condition.", "Пробовали только в этом условии."), none: L("There are no marked attempts of this model.", "Отмеченных попыток этой модели нет.") }[s.answer],
    [c.here[1] > 0 && `${conditionName(f.condition)}: ${outOf(...c.here)}`, c.others[1] > 0 && L(`Other conditions: ${outOf(...c.others)}`, `Другие условия: ${outOf(...c.others)}`), s.few && c.here[1] > 0 && L("These are few attempts. Five of them say more.", "Попыток мало. Пять скажут больше.")]],
  input: (s, f, c) => [L("Is the input right?", "Верный ли вход?"), s.wrong.length || s.frozen ? L("The pictures differ from the training.", "Картинки отличаются от обучающих.") : s.known === 0 ? L("The model never saw such a position.", "Такого положения модель никогда не видела.") : s.poses ? L("The arm came to poses that are not in the episodes.", "Рука попадала в позы, которых нет в эпизодах.") : s.state === "none" ? L("Cannot be checked.", "Проверить нельзя.") : L("Nothing unusual was found.", "Ничего необычного не нашлось."),
    [s.known !== null && L(`Episodes with this condition in ${recordName(c.dataset)}: ${s.known}`, `Эпизодов с таким условием в наборе ${c.dataset && c.dataset.split("/")[1]}: ${s.known}`), ...(c.found && c.found.pictures ? c.found.pictures.map(checkLine) : []), s.frozen && L("A camera repeated the same picture for a while", "Камера какое-то время повторяла одну картинку"),
      c.found && !c.found.pictures && L("Pictures of the virtual arm are drawn, there is nothing to compare", "Картинки виртуальной руки нарисованы, сравнивать нечего"), c.found && c.found.usual && L(`Unusual poses: ${outOf(s.poses, c.found.looks.length)} moments`, `Непривычных поз: ${outOf(s.poses, c.found.looks.length)} моментов`), !f.launch && L("The cameras of the arm were not recorded in this attempt", "Камеры руки в этой попытке не записывались")]],
  answer: (s, f, c) => [L("Is the answer sensible?", "Разумный ли ответ?"), s.state === "none" ? L("Cannot be checked: the answers were not recorded.", "Проверить нельзя: ответы не записывались.") : s.strange ? L(`${outOf(s.strange, s.looks)} answers are unlike what you did in similar poses.`, `Не похожи на твои движения в таких позах: ${outOf(s.strange, s.looks)} ответов.`) : L("The answers are like your movements in similar poses.", "Ответы похожи на твои движения в таких же позах."),
    [c.found && c.found.usual && c.found.looks.length > 0 && L(`Distance to your episodes: up to ${fmt(Math.max(...c.found.looks.map((l) => l.answer)), 1)}°. Your episodes among themselves: ${fmt(c.found.usual[1], 1)}° in 99 of 100 moments`, `Расстояние до твоих эпизодов: до ${fmt(Math.max(...c.found.looks.map((l) => l.answer)), 1)}°. Между самими эпизодами: ${fmt(c.found.usual[1], 1)}° в 99 моментах из 100`),
      s.beyond.length > 0 && L(`It asked for angles that the joint cannot reach: ${jointList(s.beyond)}. The safety module cut them`, `Просила углы, до которых сустав не достаёт: ${jointList(s.beyond)}. Модуль безопасности их обрезал`), !f.launch && L("The program records every run, and then this step answers by itself", "Программа записывает каждый запуск, и тогда этот шаг отвечает сам")]],
  time: (s, f, c) => [L("Did it come in time?", "Пришёл ли вовремя?"), s.state === "none" ? L("Cannot be checked: delays were not recorded.", "Проверить нельзя: задержки не записывались.") : s.state === "bad" ? L("No, actions were late.", "Нет, действия опаздывали.") : L("Yes, nothing was late.", "Да, опозданий не было."),
    [c.run && c.run.answers && L(`Usual answer ${fmt(c.run.answers.usual)} ms, worst ${fmt(c.run.answers.worst)} ms, late actions: ${s.late}`, `Обычный ответ ${fmt(c.run.answers.usual)} мс, худший ${fmt(c.run.answers.worst)} мс, опозданий: ${s.late}`)]],
  arm: (s, f, c) => [L("Is the arm itself fine?", "Исправна ли рука?"), s.halted ? L("The arm stopped by itself.", "Рука остановилась сама.") : s.lag.length ? L("The arm stayed behind its commands.", "Рука отставала от команд.") : s.state === "none" ? L("There is nothing to judge by.", "Судить не по чему.") : c.found ? L("Yes: it followed the commands like in the episodes.", "Да: шла за командами так же, как в эпизодах.") : L("Yes: it worked right after.", "Да: сразу после этого она работала."),
    [s.halted && endedText(c.run), ...s.lag.map(([now, was, j]) => L(`${joint(j)}: ${fmt(now, 1)}${unit(j)} behind, in the episodes ${fmt(was, 1)}${unit(j)}`, `${joint(j)}: отставание ${fmt(now, 1)}${unit(j)}, в эпизодах ${fmt(was, 1)}${unit(j)}`)), s.later > 0 && L(`Successful attempts right after it: ${s.later}`, `Удачных попыток сразу после неё: ${s.later}`), s.state === "none" && L("Check the arm on its screen", "Проверь руку на её экране")]],
};
const checkLine = (r) => `${fill(Link.texts.checks[r.code].what, r.params)}${Link.texts.checks[r.code].value ? `: ${fill(Link.texts.checks[r.code].value, r.params)}` : ""}`;

const ENDS = {
  late: () => [L("The answers of the model came too late.", "Ответы модели приходили слишком поздно."), L("Close programs that use the graphics card, or let the model use more actions before it looks again. Then repeat the attempt.", "Закрой программы, которые занимают видеокарту, или дай модели больше действий до нового взгляда. Потом повтори попытку."), [L("Open “Run”", "Открыть «Работу»"), () => go("run", "now")]],
  arm: () => [L("Most likely the arm itself.", "Скорее всего, дело в самой руке."), L("The model asked for a movement that the arm did not do. Check motors, cables and the voltage first: training does not help here.", "Модель просила движение, которого рука не сделала. Сначала проверь моторы, кабели и напряжение: обучение здесь не поможет."), [L("Check the arm", "Проверить руку"), () => go("arm", "check")]],
  view: () => [L("Most likely the pictures: they are not like in the training.", "Скорее всего, картинки: они не такие, как при обучении."), L("Put the camera and the light back as they were, then repeat the attempt. If this is their new place, record new episodes with it.", "Верни камеру и свет как было и повтори попытку. Если теперь они всегда стоят так, запиши новые эпизоды."), [L("Check the cameras", "Проверить камеры"), () => go("arm", "check")]],
  settings: () => [L("Something else was changed besides the position.", "Кроме положения изменилось что-то ещё."), L("Return the old settings and repeat the attempt. Change one thing at a time, otherwise nobody can tell which one it was.", "Верни прежние настройки и повтори попытку. Меняй что-то одно, иначе не понять, что именно подействовало."), [L("Plan a trial", "Составить испытание"), () => go("trials", "new")]],
  gap: (f) => [L(`Most likely the data have a gap: ${quote(conditionName(f.condition))} is in none of the episodes the model learned from.`, `Скорее всего, пробел в данных: условия ${quote(conditionName(f.condition))} нет ни в одном эпизоде, по которым училась модель.`), L("Longer training would not help: the model has nothing to learn it from. Record this position, train a new version and repeat the attempt at least five times.", "Долгое обучение не помогло бы: модели не на чем этому научиться. Запиши это положение, обучи новую версию и повтори попытку хотя бы пять раз."), [L("Record this position", "Записать это положение"), () => { S.cell = f.condition; go("record"); }]],
  unlike: (f) => [L("The model came into a situation that the episodes do not show.", "Модель попала в ситуацию, которой нет в эпизодах."), L("Such a condition is in the data, but not this pose or movement. Take over at this moment next time: your correction becomes an episode for the next version.", "Такое условие в данных есть, но этой позы или движения нет. В следующий раз перехвати управление в этот момент: исправление станет эпизодом для следующей версии."), [L("Open “Run”", "Открыть «Работу»"), () => go("run", "now")]],
  unknown: () => [L("The cause is not found.", "Причина не найдена."), L("The records show nothing unusual. Repeat this position five times in a trial: then it is visible whether this was a single case.", "В записях ничего необычного нет. Повтори это положение пять раз в испытании: станет видно, был ли это единичный случай."), [L("Plan a trial", "Составить испытание"), () => go("trials", "new")]],
};

// The model gets the recorded pictures once more. No arm takes part.
function Replay({ f }) {
  const key = `${failureId(f)}/${f.model}`, again = S.replays[key], [busy, setBusy] = useState(false), source = f.launch || datasetOf(f.model), episode = f.launch ? 0 : 12;
  const run = async () => { setBusy(true); const answer = await Link.tell("replay", { model: f.model, source, episode }); setBusy(false); if (!refused(answer)) update({ replays: { ...S.replays, [key]: answer } }); };
  if (!Link.program.records[source] || (!f.launch && Link.program.records[source].facts.episodes <= episode)) return null;
  if (!again) return html`<div style="margin-top:12px"><${Btn} disabled=${busy} why=${L("The answer takes some seconds.", "Ответ займёт несколько секунд.")} onClick=${run}>${busy ? L("The model is answering…", "Модель отвечает…") : f.launch ? L("Repeat without the arm", "Повторить без руки") : L("Repeat episode 12 without the arm", "Повторить эпизод 12 без руки")}<//></div>`;
  const asked = again.moments.filter((m) => "before" in m), moved = again.moments.filter((m) => (f.launch ? m.person : true)), part = (key) => asked.reduce((a, m) => a + m[key], 0) / asked.length, mean = (list) => JOINTS.map((_, j) => list.reduce((a, m) => a + m.recorded[j], 0) / list.length);
  return html`<div class="note" style="margin-top:12px">
    ${asked.length > 0 && html`<p>${L(`The recorded pictures were shown once more, ${asked.length} times. The answers differ from those of the launch by ${fmt(part("before"), 1)}° on average.`, `Записанные кадры показаны ещё раз, вопросов: ${asked.length}. Ответы отличаются от тех, что были в работе, в среднем на ${fmt(part("before"), 1)}°.`)} ${L(`One more compression of the video alone changes them by ${fmt(part("packed"), 1)}°.`, `Одно только лишнее сжатие видео меняет их на ${fmt(part("packed"), 1)}°.`)}${" "}
      <b>${part("before") <= 2 * part("packed") + 1 ? L("The compression is enough to explain this. Nothing suggests that the model got other pictures.", "Сжатия хватает, чтобы это объяснить. Признаков, что модель видела другие кадры, нет.") : L("This is more than the compression explains: the model may have got something else than what was recorded.", "Это больше, чем объясняет сжатие: возможно, модель получала не то, что записано.")}</b></p>`}
    ${moved.length > 0 && html`<p>${f.launch ? L("Mean difference from your correction in the next second:", "Средняя разница с твоим исправлением за следующую секунду:") : L("Mean difference from your movement in the next second:", "Средняя разница с твоим движением за следующую секунду:")} <b>${mean(moved).map((v, j) => `${joint(j).toLowerCase()} ${fmt(v, 1)}${unit(j)}`).join(", ")}</b></p>`}
    ${!f.launch && html`<p class="muted small">${L("The model learned on this episode, so a small difference only shows that it remembers it.", "На этом эпизоде модель училась, поэтому маленькая разница показывает только то, что она его помнит.")}</p>`}</div>`;
}

const sameCase = (f) => casesNow().find(([, c]) => (f.trial ? c.trial === f.trial && c.number === f.number : !c.trial && c.launch === f.launch));

function Cause() {
  const list = failuresNow(), chosen = S.cause && (list.find((x) => failureId(x) === S.cause.id) || (S.cause.launch && ofLaunch(S.cause.launch))), f = chosen || list[0], [problem, setProblem] = useState(null), step = S.cause && chosen ? S.cause.step : 0;
  const has = f && f.launch && Link.program.records[f.launch], found = has ? S.found[f.launch] : null;
  // Measured once for every launch, it takes some seconds.
  useEffect(() => {
    if (!has || found || step < 1) return;
    setProblem(null);
    Link.tell("cause", { launch: f.launch }).then((answer) => (answer && answer.refused ? setProblem(answer) : update({ found: { ...S.found, [f.launch]: answer } })));
  }, [f && failureId(f), step > 0]);
  if (!f) return html`<${Screen} id="journal" main=${{ label: L("Plan a trial", "Составить испытание"), onClick: () => go("trials", "new") }}><${JournalTabs} /><${Card}><p>${L("There are no failures. A failed attempt of a trial appears here by itself.", "Неудач нет. Неудачная попытка испытания появится здесь сама.")}</p><//><//>`;
  const facts = factsOfFailure(f), { steps, end } = Logic.causeOf(facts), count = steps.length, waits = has && !found && !problem && step > 0, over = step > count, [title, advice, [label, open]] = ENDS[end](f), saved = sameCase(f);
  const set = (id, value) => update({ cause: { id, step: value, launch: f.launch && !f.trial ? f.launch : null } }), next = () => set(failureId(f), step + 1);
  const main = step === 0 ? { label: L("Start the search", "Начать поиск"), onClick: next } : over ? { label, onClick: open } : { label: step === count ? L("Show the conclusion", "Показать вывод") : L("Next question", "Следующий вопрос"), onClick: next, disabled: waits };
  const keep = async () => { if (await tell("case_save", f.trial ? { trial: f.trial, number: f.number } : { launch: f.launch })) say(L("Saved. Every new model goes through this case.", "Сохранено. Каждая новая модель проходит этот случай.")); };
  const row = (s, i) => { const [question, answer, proof] = QUESTIONS[s.code](s, f, facts); return html`<${Card} key=${s.code} title=${`${i + 1}. ${question}`}><div class="row" style="align-items:flex-start"><${Icon} name=${s.state} /><div><b>${answer}</b><ul class="proof">${proof.filter(Boolean).map((p) => html`<li class="muted">${p}</li>`)}</ul></div></div>${s.code === "answer" && html`<${Replay} key=${failureId(f)} f=${f} />`}<//>`; };
  return html`<${Screen} id="journal" main=${main} more=${over && html`<${Btn} disabled=${Boolean(saved)} why=${L("It is in the list already.", "Он уже есть в списке.")} onClick=${keep}>${saved ? L("Saved", "Сохранено") : L("Save this failure", "Сохранить этот сбой")}<//>`}
    hint=${step === 0 ? L("Choose a failure. The program goes through six questions.", "Выбери неудачу. Программа пройдёт по шести вопросам.") : over ? L("A conclusion from records is advice, a trial proves it.", "Вывод по записям это совет, доказывает его испытание.") : L(`Question ${step} of ${count}. The answers come from the records.`, `Вопрос ${step} из ${count}. Ответы взяты из записей.`)}>
    <${JournalTabs} />
    <div class="grid cause">
      <div class="stack"><${Card} title=${L("Which failure", "Какая неудача")}><div class="stack attempts">${(list.some((x) => failureId(x) === failureId(f)) ? list : [f, ...list]).map((x) => html`<button type="button" key=${failureId(x)} class=${`btn ${failureId(x) === failureId(f) ? "on" : ""}`} style="text-align:left" onClick=${() => set(failureId(x), 0)}>${failureName(x)}<div class="muted small" style="font-weight:400">${conditionName(x.condition)}${x.mark && x.mark.reason ? `, ${REASONS[x.mark.reason]().toLowerCase()}` : ""} ${x.virtual && html`<${VirtualTag} />`}</div></button>`)}</div><//></div>
      <div class="stack">
        ${step === 0 && (f.trial ? html`<${AttemptCard} key=${failureId(f)} trial=${f.trial} number=${f.number} />` : html`<${Card} title=${failureName(f)}><${EpisodePlayer} source=${f.launch} /><//>`)}
        ${problem && html`<div class="note bad">${refusedText(problem)}</div>`}
        ${waits ? html`<${Card}><p>${L("The recording is being compared with your episodes…", "Запись сравнивается с твоими эпизодами…")}</p><//>` : steps.slice(0, step).map(row)}
        ${over && html`<${Card} accent title=${L("Conclusion", "Вывод")}><p><b>${title}</b> ${advice}</p>${f.virtual && html`<p class="muted small" style="margin-top:8px"><${VirtualTag} /> ${L("This was the virtual arm. It says nothing about the real one.", "Это была виртуальная рука. О настоящей это ничего не говорит.")}</p>`}<//>`}
        ${step <= count && html`<${Card} title=${step ? L("Still to check", "Осталось проверить") : L("Questions, from cheap to expensive", "Вопросы, от дешёвых к дорогим")}><ol start=${step + 1} style="margin:0;padding-left:24px">${steps.slice(step).map((s) => html`<li style="padding:3px 0">${QUESTIONS[s.code](s, f, facts)[0]}</li>`)}<li style="padding:3px 0">${L("Conclusion", "Вывод")}</li></ol><//>`}
      </div>
    </div><//>`;
}

function Tests() {
  const cases = casesNow(), working = workingModel(), models = [working, ...ofKind("models").map(([id]) => id).filter((id) => id !== working && canRun(id))].slice(0, 3), waiting = models.find((id) => unseenBy(id).length), { checking } = Link.program;
  const drop = (id) => ask({ title: L(`Move ${recordName(id)} to the trash?`, `Убрать в корзину: ${recordName(id).toLowerCase()}?`), body: html`<p>${L("New models will not go through it any more. The recording itself stays.", "Новые модели больше не будут его проходить. Сама запись останется.")}</p>`, actions: [[L("Cancel", "Отмена")], [L("Move to the trash", "В корзину"), async () => { update({ dialog: null }); await tell("case_delete", { case: id }); }, true]] });
  return html`<${Screen} id="journal" main=${waiting ? { label: L(`Let ${recordName(waiting)} go through them`, `Пройти: ${recordName(waiting).toLowerCase()}`), onClick: () => checkCases(waiting), disabled: Boolean(checking) } : { label: L("Add a failure", "Добавить сбой"), onClick: () => go("journal", "cause") }} hint=${L("A new model goes through them by itself. Before that it cannot become the working one.", "Новая модель проходит их сама. До этого рабочей ей не стать.")}>
    <${JournalTabs} />
    ${checking && html`<div class="note">${L(`${recordName(checking.model)}: ${outOf(checking.done, checking.count)}`, `${recordName(checking.model)}: ${outOf(checking.done, checking.count)}`)}</div>`}
    <${Card} title=${L("Cases every new model goes through", "Случаи, которые проходит каждая новая модель")}>
      ${cases.length ? html`<table><thead><tr><th>${L("Case", "Случай")}</th>${models.map((m) => html`<th>${recordName(m)}</th>`)}<th></th></tr></thead><tbody>
        ${cases.map(([id, c]) => html`<tr key=${id}><td><b>${recordName(id)}</b> ${c.virtual && html`<${VirtualTag} />`}<div class="muted small">${conditionName(c.condition)}${c.trial ? `, ${recordName(c.trial).toLowerCase()}, ${L("attempt", "попытка")} ${c.number + 1}` : ""}</div></td>
          ${models.map((m) => html`<td>${caseResult(c, m)}<div class="muted small">${onArm(c, m)[1] ? L(`on the arm ${outOf(...onArm(c, m))}`, `на руке ${outOf(...onArm(c, m))}`) : L("not tried on the arm", "на руке не пробовали")}</div></td>`)}<td class="r"><${Btn} kind="small" onClick=${() => drop(id)}>${L("Remove", "Убрать")}<//></td></tr>`)}</tbody></table>
        <p class="muted small" style="margin-top:10px">${L("Without the arm the model answers to the recorded pictures. This shows how its answers have changed, not whether the task succeeds: that is shown only by attempts on the arm in the same position.", "Без руки модель отвечает на записанные кадры. Так видно, как изменились её ответы, но не видно, выйдет ли задача: это показывают только попытки на руке в том же положении.")}</p>`
        : html`<p class="muted">${L("Failures that you save in “Find the cause” appear here.", "Здесь появятся сбои, которые ты сохранишь в «Найти причину».")}</p>`}<//><//>`;
}

SCREENS.journal.view = () => { const tab = S.tab.journal || "events"; return !Link.drive && tab !== "events" ? html`<${NotReady} id="journal" />` : html`<${{ events: Events, cause: Cause, tests: Tests }[tab]} key=${tab} />`; };
