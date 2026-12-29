SCREENS.home = {
  name: () => L("Home", "Главная"),
  lead: () => L("What is done and what comes next.", "Что уже сделано и что делать дальше."),
  explain: () => ({
    what: L("The whole way from the arm to a tested model. The program looks into the records and says which step comes next.", "Весь путь от руки до проверенной модели. Программа смотрит в записи и говорит, какой шаг следующий."),
    why: L("Each step uses the result of the one before. If you skip a step, the next one gives an answer you cannot trust.", "Каждый шаг использует результат предыдущего. Если шаг пропустить, следующему нельзя верить."),
    example: L("A model does well at the usual place but often misses when the objects are moved. Then the next step is to record these positions, not to train longer.", "На обычном месте модель справляется, а когда предметы сдвинуты, часто промахивается. Тогда следующий шаг: записать такие положения, а не обучать дольше."),
  }),
};

const countStates = (results) => { const n = (...states) => results.filter((r) => states.includes(r.state)).length; return { good: n("good"), attention: n("warn", "bad"), skipped: n("none") }; };
const attempts = (record) => { const a = record.facts.attempts; return [a.filter((x) => x.success).length, a.length]; };

// On which step of the way the next piece of work lies.
const PLACE_OF = { review: "record", record: "record", prepare: "data", train: "train", training: "train", choose: "train", check: "check", trial: "run", started: "trials", decide: "models", cause: "journal", setup: "task" };

function PathTable({ next }) {
  const checked = Link.program.checked, n = checked && checked.results && countStates(checked.results), { records, settings } = Link.program;
  const takes = Object.entries(records).filter(([id, info]) => id.startsWith("takes/") && info.kept && !info.virtual).length, visit = (place) => (place === "journal" ? go("journal", "cause") : SCREENS[place] ? go(place) : go("arm", place));
  const made = (kind) => Object.entries(records).filter(([id, info]) => id.startsWith(`${kind}/`) && !info.virtual).length, none = html`<span class="muted">${L("not yet", "ещё нет")}</span>`, count = (kind) => made(kind) || none;
  const { project } = settings, photos = project.conditions.filter((one) => one.picture || one.at).length;
  const rows = [
    [L("Describe the task", "Описать задачу"), project.view || photos ? html`<span class="row" style="display:inline-flex;gap:6px"><${Icon} name="good" />${plural(project.conditions.length, "condition", "conditions", "условие", "условия", "условий")}</span>` : none, "task"],
    [L("Check the arm", "Проверить руку"), n ? html`<span class="row" style="display:inline-flex;gap:6px"><${Icon} name=${n.attention ? "warn" : "good"} />${outOf(n.good, checked.results.length)}, ${day(checked.at, false)}</span>` : none, "check"],
    [L("Calibrate", "Откалибровать"), Link.program.calibration ? day(Link.program.calibration.slice(13, 23), false) : none, "calibration"], [L("Move the arm", "Подвигать рукой"), Object.keys(settings.stops).length ? html`<${Icon} name="good" />` : none, "control"],
    [L("Record episodes", "Записать эпизоды"), takes || none, "record"], [L("Prepare the data", "Подготовить данные"), records[settings.dataset] ? recordName(settings.dataset) : none, "data"],
    [L("Train a model", "Обучить модель"), count("runs"), "train"], [L("Test it", "Испытать её"), count("trials"), "trials"],
    [L("Choose the working model", "Выбрать рабочую модель"), records[settings.model] ? recordName(settings.model) : none, "models"],
    [L("Let it work", "Запустить в работу"), count("launches"), "run"], [L("Find causes of failures", "Найти причины неудач"), count("cases"), "journal"],
  ];
  return html`<table class="tight way"><tbody>
    ${rows.map(([name, now, open]) => html`<tr class=${`pick ${open === next ? "on" : ""}`} onClick=${() => visit(open)}><td class="nowrap"><button type="button" class="link">${name}</button>${open === next ? html` <${Tag} tone="warn">${trainedPart() !== null && open === "train" ? L("now", "идёт") : L("next", "дальше")}<//>` : ""}</td><td class="r">${now}</td></tr>`)}</tbody></table>`;
}

// What the records say about the way to the next version. Logic.nextStep chooses.
function nextFacts() {
  const { records, settings, checked, releases } = Link.program, plan = settings.plan, all = (kind) => Object.entries(records).filter(([id, info]) => id.startsWith(`${kind}/`) && !info.virtual), today = new Date().toLocaleDateString("sv");
  const takes = all("takes"), kept = takes.filter(([, t]) => t.kept), datasets = all("datasets"), inData = new Set(datasets.flatMap(([, d]) => (d.recipe ? d.recipe.episodes.map((e) => e.source) : [])));
  const missing = plan.wanted.find((c) => kept.filter(([, t]) => t.label === c).length < plan.target), newestFirst = (list) => list.sort(([, a], [, b]) => (a.made < b.made ? 1 : -1)), decided = releases ? releases.decisions : [];
  const trials = newestFirst(all("trials")), over = trials.filter(([, t]) => t.state !== "open").map(([, t]) => ({ models: trialModels(t), whole: t.state === "finished", counts: Object.fromEntries(trialModels(t).map((m) => [m, countOf(t, m)])) }));
  const meet = Logic.nextTrial(newestFirst(all("models")).map(([id]) => ({ id, run: runOf(id) })).filter(({ id }) => canRun(id)), settings.model, over), last = decided.length ? decided[0].at : "", pair = trials.find(([, t]) => t.state === "finished" && t.models && t.models.length === 2 && t.models.includes(settings.model));
  const other = pair && pair[1].models.find((id) => id !== settings.model), data = settings.dataset, fresh = records[data] && !records[data].facts.virtual && (!all("models").length || (records[data].recipe && records[data].recipe.episodes.some((e) => e.source.startsWith("takes/")))) && !all("runs").some(([, r]) => r.settings && r.settings.dataset === data);
  const failure = Link.drive && failuresNow().find((f) => !f.virtual && !sameCase(f)), busy = Link.trainer && Link.trainer.running, run = newestRun(), training = busy && busy !== "probe" ? busy : null;
  return { missing, other, meet, started: (trials.find(([, t]) => t.state === "open") || [])[0], failure, data, training, choose: !training && run && !modelsOf(run).length ? run : null, setup: !takes.length && !datasets.length && !settings.project.view, check: !checked || checked.at.slice(0, 10) !== today || checked.arm !== "real", review: takes.length - kept.length, decide: Boolean(pair && pair[1].made > last && records[other]),
    trial: Boolean(meet), train: Boolean(fresh), untried: meet && meet.find((id) => !Link.drive || !Link.drive.known.includes(id)), record: Boolean(missing), prepare: kept.some(([id]) => !inData.has(id)), cause: Boolean(failure), kept: kept.length };
}

const STEPS = {
  setup: () => [L("Set up the table and describe the task", "Расставь стол и опиши задачу"), L("Remember the camera view and take a picture of each condition. Then recording goes without guessing.", "Запомни вид камер и сделай снимок каждого условия. Тогда при записи не придётся гадать."), () => go("task")],
  review: (f) => [L(`Decide about new recordings: ${f.review}`, `Реши, что делать с новыми записями: ${f.review}`), L("Only recordings that you keep go into a dataset.", "В набор попадают только те записи, которые ты решишь оставить."), () => go("record")],
  decide: (f) => [L(`Decide whether ${recordName(f.other)} becomes the working one`, `Реши, станет ли рабочей ${recordName(f.other).toLowerCase()}`), L("Both models have gone through one plan, and nothing was decided after it.", "Обе модели прошли один план, а решения после него ещё нет."), () => { S.model = f.other; go("models"); }],
  started: ({ started }) => { const { attempts, plan } = Link.program.records[started], done = attempts.filter(Logic.markOf).length;
    return [L(`Go on with ${recordName(started).toLowerCase()}`, `Продолжи: ${recordName(started).toLowerCase()}`), L(`${done} of ${plan.length} attempts are done. The others of the plan wait, and the result comes after the last one.`, `Сделано попыток: ${done} из ${plan.length}. Остальные по плану ждут, итог будет после последней.`), () => go("trials", "new")]; },
  trial: (f) => (!f.untried ? STEPS.compare(f) : [L(`Try ${recordName(f.untried)} on the arm`, `Испытай на руке: ${recordName(f.untried).toLowerCase()}`), L("It has not led the arm yet, and only a real run shows whether it manages the task. The first run goes slowly.", "Она ещё не вела руку, и только настоящий запуск покажет, справится ли она с задачей. Первый запуск идёт медленно."), () => { S.runModel = f.untried; go("run", "now"); }]),
  compare: ({ meet: [one, rival] }) => [L(`Compare ${recordName(one)} with ${recordName(rival)}`, `Сравни: ${recordName(one).toLowerCase()} и ${recordName(rival).toLowerCase()}`), L("Both have led the arm. Now they go through one plan with the same conditions, and only this shows which one is better.", "Обе уже вели руку. Теперь они проходят один план с одинаковыми условиями, и только это показывает, какая лучше."),
    () => { S.plannedTrial = { conditions: [...new Set(["usual", ...Link.program.settings.plan.wanted])], per: 3, threshold: 80, first: rival, second: one }; go("trials", "new"); }],
  training: ({ training }) => [L(`${recordName(training)} is training`, `Идёт обучение: ${recordName(training).toLowerCase()}`), L(`Step ${fmt(runsNow()[training].step)} of ${fmt(infoOf(training).settings.steps)}. When it is over, you choose the checkpoint that becomes a model. Until then the graphics card is busy, so no model can lead the arm.`,
    `Шаг ${fmt(runsNow()[training].step)} из ${fmt(infoOf(training).settings.steps)}. Когда оно закончится, ты выберешь чекпойнт, из которого получится модель. До тех пор видеокарта занята, и вести руку модель не может.`), () => go("train", "new")],
  choose: ({ choose }) => { const { state, step } = runsNow()[choose], name = recordName(choose).toLowerCase(), open = () => { S.fresh = false; go("train", "new"); };
    return state === "finished" ? [L(`Choose a checkpoint of ${name}`, `Выбери чекпойнт: ${name}`), L("The training is over, and nothing was made of it yet. The checkpoint you choose becomes a model, then you can try it on the arm.", "Обучение закончено, но модели из него ещё нет. Выбранный чекпойнт станет моделью, и её можно будет испытать на руке."), open]
      : [L(`Finish the training of ${name}`, `Закончи обучение: ${name}`), L(`It stopped at step ${fmt(step)} of ${fmt(infoOf(choose).settings.steps)}. It can go on from its last checkpoint, or you make a model of a checkpoint that is there.`, `Оно остановилось на шаге ${fmt(step)} из ${fmt(infoOf(choose).settings.steps)}. Его можно продолжить с последнего чекпойнта или сделать модель из готового.`), open]; },
  train: (f) => [L(`Train a model on ${recordName(f.data)}`, `Обучи модель на наборе ${f.data.split("/")[1]}`), L("New episodes are in this version, and no model has learned from them yet.", "В этой версии есть новые эпизоды, а модели, которая на них училась, ещё нет."), () => go("train")],
  check: () => [L("Check the real arm", "Проверь настоящую руку"), L("It has not been checked today. The check takes some seconds and only reads.", "Сегодня её ещё не проверяли. Проверка занимает несколько секунд и только читает."), () => { go("arm", "check"); runChecks(); }],
  record: (f) => [L(`Record: ${conditionName(f.missing).toLowerCase()}`, `Запиши: ${conditionName(f.missing).toLowerCase()}`), L(`The plan is ${episodesText(Link.program.settings.plan.target)} for each missing condition. Where a model has seen no episodes, it can only guess.`, `План на каждое недостающее условие: ${episodesText(Link.program.settings.plan.target)}. Там, где модель не видела эпизодов, она только угадывает.`), () => { S.cell = f.missing; go("record"); }],
  prepare: () => [L("Prepare a new version of the dataset", "Подготовь новую версию набора"), L("Kept recordings are not in any dataset yet, so a model cannot learn from them.", "Оставленных записей ещё нет ни в одном наборе, поэтому модель не может на них учиться."), () => go("data")],
  cause: (f) => [L("Find the cause of the last failure", "Найди причину последней неудачи"), L(`${failureName(f.failure)}. The cause says what to record next.`, `${failureName(f.failure)}. Причина подскажет, что записывать дальше.`), () => { S.cause = { id: failureId(f.failure), step: 0 }; go("journal", "cause"); }],
  done: () => [L("Compare the models once more", "Сравни модели ещё раз"), L("Everything recorded is used. More attempts make the difference between the models clearer.", "Всё записанное использовано. Чем больше попыток, тем яснее разница между моделями."), () => go("trials", "new")],
};

SCREENS.home.view = () => {
  const { records, arm_running: running } = Link.program;
  const works = Link.program.settings && Link.program.settings.model, model = records[works], ready = Link.program.settings && Link.program.releases, facts = ready ? nextFacts() : null, which = facts && Logic.nextStep(facts), step = facts && STEPS[which](facts), trained = trainedPart(), left = trained !== null ? Link.trainer.live.left : null;
  const byCondition = model ? Object.keys(conditions()).map((c) => [c, ofKind("trials").filter(([, t]) => !t.virtual && t.state !== "open" && trialModels(t).includes(works)).reduce(([a, b], [, t]) => { const [s, n] = countOf(t, works, c); return [a + s, b + n]; }, [0, 0])]).filter(([, [, n]]) => n) : [];
  return html`<${Screen} id="home" main=${{ label: L("Go to the next step", "К следующему шагу"), disabled: !running || !step || !step[2], onClick: () => step[2]() }}
    hint=${running ? "" : L("The arm is starting.", "Рука запускается.")}>
    ${step && html`<${Card} accent><h2 class="step">${which === "training" ? "" : html`<span class="muted">${L("Next:", "Дальше:")}</span> `}${step[0]}</h2>
      ${trained !== null && html`<div class="row" style="margin:6px 0;gap:14px"><div style="flex:1"><${Progress} value=${trained} label=${L("Progress of the training", "Ход обучения")} /></div><b class="num">${pct(trained)}</b>${left !== null && html`<span>${L("left", "осталось")} <${Forecast}>${minutes(left)}<//></span>`}</div>`}<p>${step[1]}</p><//>`}
    <div class="grid side">
      <${Card} title=${L("The way to a new model", "Путь к новой модели")}><${PathTable} next=${PLACE_OF[which]} /><//>
      ${model && html`<${Card} title=${L("Working model", "Рабочая модель")}><div class="stack">
            <p><b>${recordName(works)}</b></p>
            ${byCondition.length ? html`<table class="tight"><tbody>${byCondition.map(([c, n]) => html`<tr><td>${conditionName(c)}</td><td class="r"><b>${outOf(...n)}</b></td></tr>`)}</tbody></table>` : html`<p class="muted">${L("No attempts with the real arm yet.", "Попыток с настоящей рукой ещё нет.")}</p>`}</div><//>`}
    </div><//>`;
};
