SCREENS.train = {
  name: () => L("Train", "Обучение"),
  lead: () => L("Time and memory before the start, two error curves during it.", "Время и память до запуска, две кривые ошибки во время него."),
  explain: () => ({
    what: L("In one step the model looks at a batch of moments, says how the arm should move, compares it with what you did and changes its weights a little. One pass over all frames is an epoch. The error (loss) is the average miss of a joint: 1 means the usual spread of its angles in your recordings.", "За один шаг модель смотрит на группу моментов (batch), говорит, как двигать руку, сравнивает это с тем, что делал ты, и немного меняет веса. Один проход по всем кадрам называется эпохой. Ошибка (loss) показывает, на сколько модель в среднем промахивается: 1 равна обычному разбросу углов сустава в твоих записях."),
    why: L("Training loss shows how well the model repeats what it has seen. Validation loss is measured on episodes it has never seen. When the second one grows, the model may be learning by heart (overfitting). A small error still does not prove that the arm will manage: only trials show that.", "Training loss показывает, как модель повторяет виденное. Validation loss измеряется на эпизодах, которых она не видела. Когда вторая растёт, модель, возможно, заучивает (overfitting). Маленькая ошибка ещё не значит, что рука справится: это покажут только испытания."),
    example: L("With 24,000 frames and batch 8 one epoch takes 3,000 steps, so five epochs take 15,000 steps.", "При 24 000 кадров и batch 8 одна эпоха это 3000 шагов, а пять эпох 15 000 шагов."),
  }),
};

const runsNow = () => (Link.training ? Link.training.runs : {});
const infoOf = (id) => Link.program.records[id];
const newestRun = () => Object.keys(runsNow()).filter((id) => infoOf(id) && !infoOf(id).model && !infoOf(id).away).sort((a, b) => (infoOf(a).made < infoOf(b).made ? 1 : -1))[0];
const modelsOf = (id) => (infoOf(id).model ? [infoOf(id).model] : Object.keys(Link.program.records).filter((name) => name.startsWith("models/") && (infoOf(name).made_from || []).includes(id)));
const waits = (id) => Boolean(infoOf(id).away) && !runsNow()[id].starts.length;
const gigabytes = (value) => `${fmt(value, 1)} ${L("GB", "ГБ")}`;
const rateText = (rate) => rate.toExponential().replace("e", "e").replace("e-0", "e-");
const lastOf = (points) => (points.length ? points[points.length - 1][1] : null);
// How far the training is, for the menu. null: nothing runs.
function trainedPart() {
  const now = Link.trainer;
  return now && now.running && now.running !== "probe" && now.live && now.live.steps ? now.live.step / now.live.steps : null;
}

const TrainTabs = () => html`<${Tabs} page="train" items=${[["new", L("Training", "Обучение")], ["runs", L("Runs", "Запуски")]]} />`;

// The hint always comes with the sign it was made from.
function CurveHint({ run, planned }) {
  const r = Logic.readCurves(run.train, run.check, planned), p = (x) => pct(Math.abs(x)), moved = (x) => (Math.abs(x) < .005 ? L("did not change", "не изменилась") : x < 0 ? L(`fell by ${p(x)}`, `упала на ${p(x)}`) : L(`grew by ${p(x)}`, `выросла на ${p(x)}`));
  const signs = () => L(`Sign: in the last fifth training loss ${moved(r.trainChange)}, validation loss ${moved(r.checkChange)}.`, `Признак: за последнюю пятую часть training loss ${moved(r.trainChange)}, validation loss ${moved(r.checkChange)}.`);
  // The authors of ACT advise to train 3 to 4 times longer after the loss has stopped falling, and in a study with an SO-101 arm checkpoints could be compared only on the robot. The sources are in PROGRESS.md.
  const arm = () => L("Loss does not show which checkpoint does the task better: the movement can still improve long after the loss has stopped falling. Compare an early and a late checkpoint on the arm.", "Какой чекпойнт лучше справится с задачей, ошибка не показывает: движение может улучшаться ещё долго после того, как она перестала падать. Сравни на руке ранний и поздний чекпойнт.");
  const [title, text] = {
    early: () => [L("Too early to tell", "Пока рано судить"), planned ? L("Six points of training loss and four of validation loss are needed.", "Нужно шесть точек training loss и четыре точки validation loss.") : L("Six points are needed.", "Нужно шесть точек.")],
    noValidation: () => [L("Half of the picture is missing", "Не хватает половины картины"), L(`Training loss ${moved(r.trainChange)} in the last fifth. Without validation episodes nobody can see whether the model learns or memorizes.`, `За последнюю пятую часть training loss ${moved(r.trainChange)}. Без проверочных эпизодов не видно, учится модель или заучивает.`)],
    learning: () => [L("The model is learning", "Модель учится"), `${signs()} ${L("More steps can still help.", "Новые шаги ещё могут помочь.")}`],
    flat: () => [L("The loss does not fall any more", "Ошибка больше не падает"), `${signs()} ${arm()} ${L("If both do badly, more varied episodes may help.", "Если плохо справятся оба, могут помочь более разные эпизоды.")}`],
    gap: () => [L("New episodes do not get easier for it", "Новые эпизоды ей больше не даются легче"), `${signs()} ${arm()}`],
    overfit: () => [L("The model may have begun to memorize (overfitting)", "Возможно, модель начала заучивать (overfitting)"), `${L(`Sign: validation loss is ${p(r.rise)} higher than at step ${fmt(r.best[0])}, and training loss still falls.`, `Признак: validation loss на ${p(r.rise)} выше, чем на шаге ${fmt(r.best[0])}, а training loss всё падает.`)} ${arm()}`],
  }[r.state]();
  return html`<div class=${`note ${r.state === "learning" ? "good" : r.state === "early" ? "" : "warn"}`} data-hint=${r.state}><b>${title}.</b> ${text}</div>`;
}

function Curves({ id, height = 270 }) {
  const run = runsNow()[id], { settings, held } = infoOf(id), stops = run.starts.filter((step) => step > 0);
  if (!run.train.length) return html`<p class="muted">${waits(id) ? L("The curves will come with the result.", "Кривые появятся вместе с результатом.") : L("The first numbers appear after the first steps.", "Первые числа появятся после первых шагов.")}</p>`;
  return html`<div class="stack"><${LineChart} logScale digits=${3} height=${height} from=${0} to=${settings.steps} xName=${L("Step", "Шаг")} yName="loss" refs=${stops.map((x) => ({ x, name: L("continued", "продолжено") }))}
    series=${[{ name: L("Training loss", "Training loss (обучение)"), color: BLUE, points: run.train }, ...(run.check.length ? [{ name: L("Validation loss", "Validation loss (проверка)"), color: ORANGE, points: run.check }] : [])]} />
    <${CurveHint} run=${run} planned=${held > 0} /></div>`;
}

const PHASES = {
  starting: () => L("The training is being prepared. The first step can take a minute.", "Обучение готовится. Первый шаг может занять минуту."),
  training: () => L("The model is learning.", "Модель учится."),
  checking: () => L("The model is being checked on the validation episodes. It learns nothing from them.", "Модель проверяется на отложенных эпизодах. На них она не учится."),
  saving: () => L("A checkpoint is being saved.", "Сохраняется чекпойнт."),
};
const phaseText = (live) => (live.stopping ? L("Stopping: the present work is finished and a checkpoint is saved.", "Останавливается: закончит начатое и сохранит чекпойнт.") : PHASES[live.phase]());

// What the graphics card and the power say, in words. need: GB that the training takes.
function CardNotes({ need }) {
  const { card, plugged, running } = Link.trainer, free = card ? card.total - card.used : null;
  return html`${!plugged && html`<div class="note warn">${L("The laptop runs on its battery. The card is slower then, and training can end in the middle. Connect the charger.", "Ноутбук работает от батареи. Видеокарта тогда медленнее, а обучение может оборваться посередине. Подключи зарядку.")}</div>`}
    ${!running && card && need && free < need ? html`<div class="note warn">${L(`Other programs hold ${gigabytes(card.used)} of the graphics memory, ${gigabytes(free)} is free, and about ${gigabytes(need)} is needed. Close games and other heavy programs.`, `Другие программы заняли ${gigabytes(card.used)} памяти видеокарты, свободно ${gigabytes(free)}, а нужно около ${gigabytes(need)}. Закрой игры и другие тяжёлые программы.`)}</div>` : ""}
    ${running && card && card.slows && card.heat >= card.slows ? html`<div class="note warn">${L(`The card is at ${card.heat} °C. From ${card.slows} °C it slows itself down. Let air get under the laptop.`, `Видеокарта нагрелась до ${card.heat} °C. С ${card.slows} °C она сама замедляется. Пусти воздух под ноутбук.`)}</div>` : ""}`;
}

function CardStats({ run, live }) {
  const { card } = Link.trainer, speed = live && live.seconds ? 1 / live.seconds : run.speeds.length ? 1 / run.speeds[run.speeds.length - 1] : null, saved = run.checkpoints[run.checkpoints.length - 1];
  return html`<div class="stats5">
    ${!live && html`<${Stat} label=${L("Worked", "Проработало")}>${minutes(run.worked)}<//>`}
    <${Stat} label=${L("Speed", "Скорость")}>${speed ? html`${fmt(speed, 1)}<span class="small muted"> ${L("steps/s", "шага/с")}</span>` : "–"}<//>
    <${Stat} label=${L("Graphics memory", "Память видеокарты")}>${run.memory ? html`${fmt(run.memory, 1)}<span class="small muted"> ${card ? L(`of ${fmt(card.total, 0)} GB`, `из ${fmt(card.total, 0)} ГБ`) : L("GB", "ГБ")}</span>` : "–"}<//>
    <${Stat} label=${live ? L("Graphics card", "Видеокарта") : L("Hottest", "Самая горячая")}>${live ? (card ? `${card.heat} °C` : "–") : run.heat ? `${run.heat} °C` : "–"}<//>
    <${Stat} label=${L("Last checkpoint", "Последний чекпойнт")}>${saved ? fmt(saved.step) : L("none yet", "ещё нет")}<//></div>`;
}

const Failure = ({ problem, named }) => html`<div class="note bad" role="alert" data-failure=${problem.code}>${!named && html`<b>${problemText({ code: problem.code, params: {} }, "what")}.</b>`}
  <p><b>${L("Why.", "Почему.")}</b> ${problemText({ code: problem.code, params: {} }, "why")}</p><p><b>${L("What to do.", "Что сделать.")}</b> ${problemText({ code: problem.code, params: {} }, "fix")}</p>
  ${problem.details && html`<details><summary>${L("Details", "Подробности")}</summary><p class="mono">${problem.details}</p></details>`}</div>`;

const STATES = {
  running: () => ["good", L("is training", "учится")], finished: () => ["good", L("finished", "закончен")], stopped: () => ["plain", L("stopped", "остановлен")], failed: () => ["bad", L("cut off", "прерван")],
};
const StateTag = ({ id }) => {
  const [tone, text] = waits(id) ? ["plain", L("waits for its result", "ждёт результата")] : STATES[runsNow()[id].state]();
  return html`<${Tag} tone=${tone}>${text}<//>`;
};
// Why an order has to wait.
const waitsFor = () => ({ model: L("A model is being saved. It takes some seconds.", "Сохраняется модель. Это займёт несколько секунд."), package: L("A package is being made.", "Собирается пакет."), result: L("A result is being read and compared.", "Результат читается и сверяется.") }[Link.training.busy]
  || (Link.trainer.running === "probe" ? L("The probe is running.", "Идёт проба.") : Link.trainer.running ? L(`${recordName(Link.trainer.running)} is training.`, `Идёт обучение: ${recordName(Link.trainer.running).toLowerCase()}.`) : ""));
const freshRun = () => { S.tab.train = "new"; update({ fresh: true, checkpoint: null }); };

const askTrash = (id) => ask({ title: L(`Move ${recordName(id)} to the trash?`, `Убрать ${recordName(id)} в корзину?`), body: html`<p>${L("Its curves and checkpoints go to the trash folder and stay there until you empty it.", "Его кривые и чекпойнты уйдут в корзину и пролежат там, пока ты её не очистишь.")}</p>`,
  actions: [[L("Cancel", "Отмена")], [L("Move to the trash", "Убрать в корзину"), async () => { update({ dialog: null }); if (await tell("run_delete", { run: id })) update({ shownRun: null, against: null }); }]] });

async function saveModel(id, step) {
  const answer = await Link.tell("model_save", { run: id, step });
  if (refused(answer) || !answer) return;
  S.tab.train = "runs";
  update({ shownRun: id, fresh: true, checkpoint: null });
  say(L(`${recordName(answer.id)} is saved. Try it on the arm on the screen “Run”.`, `${recordName(answer.id)} сохранена. Запусти её на руке на экране «Работа».`));
}

const madeOf = (id, step) => modelsOf(id).find((one) => infoOf(one).facts.steps === step);
// Which checkpoint becomes the model. The person decides, the lowest validation loss is only marked.
function Checkpoints({ id }) {
  const run = runsNow()[id], check = new Map(run.check), near = (step) => lastOf(run.train.filter(([at]) => at <= step)), chosen = chosenCheckpoint(id), values = run.checkpoints.map((one) => check.get(one.step)).filter((v) => v !== undefined), best = Math.min(...values);
  return html`<table class="tight"><thead><tr><th>${L("Checkpoint", "Чекпойнт")}</th><th class="r">Training loss</th><th class="r">Validation loss</th><th class="r">${modelsOf(id).length ? L("Model", "Модель") : L("Size", "Размер")}</th></tr></thead><tbody>
    ${run.checkpoints.map(({ step, bytes }) => html`<tr class=${`pick ${step === chosen ? "on" : ""}`} onClick=${() => update({ checkpoint: step })}><td><label class="row" style="gap:8px"><input type="radio" name="checkpoint" checked=${step === chosen} onChange=${() => update({ checkpoint: step })} /> ${L(`step ${fmt(step)}`, `шаг ${fmt(step)}`)}</label></td>
      <td class="r">${near(step) === null ? "–" : fmt(near(step), 3)}</td><td class="r">${check.has(step) ? fmt(check.get(step), 3) : "–"}${values.length > 1 && check.get(step) === best ? html` <${Tag} tone="good">${L("lowest", "меньше всех")}<//>` : ""}</td><td class="r">${!modelsOf(id).length ? size(bytes) : madeOf(id, step) ? recordName(madeOf(id, step)) : "–"}</td></tr>`)}</tbody></table>`;
}
const chosenCheckpoint = (id) => { const steps = runsNow()[id].checkpoints.map((one) => one.step); return steps.includes(S.checkpoint) ? S.checkpoint : steps[steps.length - 1]; };

// A run that is going, or the newest one that still needs a decision.
function OneRun({ id }) {
  const { trainer, training } = Link, run = runsNow()[id], info = infoOf(id), live = trainer.running === id ? trainer.live : null, busy = Boolean(training.busy), saved = run.checkpoints.length;
  const step = live ? Math.max(live.step, run.starts[run.starts.length - 1] || 0) : run.step, total = info.settings.steps, other = trainer.running && !live;
  const next = saved ? L("Continue from the checkpoint", "Продолжить с чекпойнта") : L("Start it again", "Начать его заново");
  const main = live ? { label: L("Stop and keep a checkpoint", "Остановить, сохранив чекпойнт"), disabled: live.stopping, onClick: () => tell("train_stop") }
    : run.state === "finished" ? { label: L(`Make a model of step ${fmt(chosenCheckpoint(id))}`, `Сделать модель из шага ${fmt(chosenCheckpoint(id))}`), disabled: busy, onClick: () => saveModel(id, chosenCheckpoint(id)) }
      : { label: next, disabled: other || busy, onClick: () => tell("train_continue", { run: id }) };
  const hint = !live && (busy || other) ? waitsFor() : live ? L("The laptop does not fall asleep while it trains. Other screens can be used. If you close the program, it saves a checkpoint and stops.", "Пока идёт обучение, ноутбук не заснёт. Другими экранами можно пользоваться. Если закрыть программу, она сохранит чекпойнт и остановится.")
    : run.state === "finished" ? L("The errors only suggest a checkpoint. Which model is better is decided by trials on the arm.", "Ошибки только подсказывают чекпойнт. Какая модель лучше, решат испытания на руке.")
      : saved ? L(`The step, the state of the optimizer and of the random numbers are saved at step ${fmt(run.checkpoints[saved - 1].step)}, so it goes on from there.`, `На шаге ${fmt(run.checkpoints[saved - 1].step)} сохранены номер шага, состояние оптимизатора и случайных чисел, поэтому обучение пойдёт дальше оттуда.`)
        : L("No checkpoint was saved, so it can only begin again.", "Чекпойнта ещё нет, поэтому можно только начать заново.");
  return html`<${Screen} id="train" main=${main} hint=${hint} more=${!live && html`<${Btn} onClick=${freshRun}>${L("Set up a new run", "Настроить новый запуск")}<//>`}>
    <${TrainTabs} />
    <${Now} tone=${live ? "idle" : { finished: "good", failed: "bad" }[run.state] || "idle"} part=${step / total}
      title=${live ? (live.left === null ? L("The training is starting…", "Обучение запускается…") : html`${L("Left", "Осталось")} <${Forecast}>${minutes(live.left)}<//>`) : { finished: L("The training is over, choose a checkpoint", "Обучение закончено, выбери чекпойнт"), failed: run.problem ? problemText({ code: run.problem.code, params: {} }, "what") : L("The training was cut off", "Обучение прервалось") }[run.state] || L("The training is stopped", "Обучение остановлено")}
      note=${html`<b>${recordName(id)}</b>, ${L(`step ${fmt(step)} of ${fmt(total)}`, `шаг ${fmt(step)} из ${fmt(total)}`)}${live ? html`. <span>${phaseText(live)}</span>` : ""}`} />
    ${!live && run.problem && html`<${Failure} problem=${run.problem} named=${run.state === "failed"} />`}
    <${CardNotes} />
    ${run.state === "finished" && !live && html`<${Card} title=${L("Which checkpoint becomes the model", "Какой чекпойнт станет моделью")}><${Checkpoints} id=${id} /><//>`}
    <${Card}><${CardStats} run=${run} live=${live} /><${Curves} id=${id} height=${230} /><//>
    <${Fold} title=${L("Settings of this run", "Настройки этого запуска")} note=${`${settingText("dataset", info.settings.dataset)} · ${settingText("model", info.settings.model)} · batch ${info.settings.batch}`}><${RunDetails} id=${id} /><//><//>`;
}

const SETTING_NAMES = { dataset: () => L("Dataset", "Набор"), model: () => L("Model", "Модель"), steps: () => L("Steps", "Шаги"), batch: () => "Batch", rate: () => "Learning rate", seed: () => "Seed" };
const settingText = (name, value) => (name === "dataset" ? recordName(value) : name === "model" ? Link.training.models[value].name : name === "rate" ? rateText(value) : name === "seed" ? String(value) : fmt(value));

function RunDetails({ id }) {
  const info = infoOf(id), run = runsNow()[id], models = modelsOf(id), { code } = info, versions = run.versions || {};
  const quoted = (word) => (/[\s"{]/.test(word) ? `"${word.replace(/"/g, '\\"')}"` : word);
  return html`<p>${Logic.SETTINGS.map((name, i) => html`${i ? " · " : ""}${SETTING_NAMES[name]()}: <b>${settingText(name, info.settings[name])}</b>`)}</p>
    <${More} label=${L("Technical details", "Технические подробности")}><div class="stack">
      <p>${L("Made", "Создан")}: ${day(info.made)}. ${L("Models made of it", "Сделанные из него модели")}: ${models.length ? models.map(recordName).join(", ") : L("none yet", "пока нет")}.</p>
      <p>${L("Code of the program", "Код программы")}: ${code && code.commit ? html`<span class="mono">${code.commit}</span>${code.changed ? L(" with later changes", " с правками после него") : ""}` : L("not known", "неизвестен")}. ${L("Libraries", "Библиотеки")}: <span class="mono">${[`LeRobot ${versions.lerobot || "–"}`, versions.torch && `PyTorch ${versions.torch}`, versions.device].filter(Boolean).join(", ")}</span>.</p>
      ${info.arguments.length ? html`<p>${L("The same training by hand:", "Такое же обучение вручную:")}</p><p class="mono small" style="overflow-wrap:anywhere">lerobot-train ${info.arguments.map(quoted).join(" ")}</p>` : ""}
    </div><//>`;
}

const ResultBack = { file: "", no: null };
async function takeResult() {
  ResultBack.no = null;
  const answer = await Link.tell("result_take", { file: ResultBack.file });
  if (answer && answer.refused) { ResultBack.no = answer; return askResult(); }
  S.tab.train = "runs";
  update({ dialog: null, shownRun: answer.id });
  say(L(`The result of ${recordName(answer.id)} is here.`, `Результат на месте: ${recordName(answer.id)}.`));
}
const askResult = () => ask({ title: L("Take the result back", "Забрать результат"), body: () => html`<div class="stack"><p>${L("The other computer leaves the file result.zip in the folder of the package. The program compares the checksums, the dataset and the settings with the package. Code from outside is never taken.", "Другой компьютер оставляет в папке пакета файл result.zip. Программа сверит контрольные суммы, набор и настройки с пакетом. Код извне она не берёт.")}</p>
  <label class="stack" style="gap:4px">${L("File", "Файл")}<input type="text" class="mono" value=${ResultBack.file} placeholder="D:\\run-2\\result.zip" onInput=${(e) => { ResultBack.file = e.target.value; }} /></label>
  ${Link.training.busy === "result" && html`<p role="status">${L("The file is being read and compared…", "Файл читается и сверяется…")}</p>`}
  ${ResultBack.no && html`<div class="note bad" role="alert">${refusedText(ResultBack.no)}</div>`}</div>`, actions: [[L("Close", "Закрыть")], [L("Take it", "Забрать"), takeResult, true]] });

async function makePackage() {
  const answer = await Link.tell("package");
  if (refused(answer) || !answer) return;
  ask({ title: L("The package is ready", "Пакет готов"), body: html`<div class="stack"><p class="mono" style="overflow-wrap:anywhere">${answer.file}</p><p>${L("Copy it to the other computer, unpack it and open START.txt: every step is written there. It has no keys and nothing about this laptop.", "Скопируй его на другой компьютер, распакуй и открой START.txt: там записан каждый шаг. Ключей и сведений об этом ноутбуке в нём нет.")}</p></div>`,
    actions: [[L("Close", "Закрыть")], [L("Open the folder", "Открыть папку"), () => { tell("open_packages"); update({ dialog: null }); }, true]] });
}

function Probing({ probing }) {
  const { live } = Link.trainer;
  if (probing.problem) return html`<${Failure} problem=${probing.problem} />`;
  return html`<${Card} accent title=${L("The probe is running", "Идёт проба")} right=${live ? `${fmt(live.step)} / ${fmt(live.steps)}` : ""}><div class="stack"><${Progress} value=${live && live.steps ? live.step / live.steps : 0} label=${L("Progress", "Ход")} />
    <p class="muted" role="status">${live ? phaseText(live) : ""}</p><p class="muted">${L("A hundred real steps, one check and one checkpoint show the speed and the memory on this laptop. The result is thrown away.", "Сто настоящих шагов, одна проверка и один чекпойнт покажут скорость и память на этом ноутбуке. Сам результат выбрасывается.")}</p></div><//>`;
}

function NewRun() {
  const { training, trainer } = Link, { settings: t, forecast: f, probing, models, limits, start, busy } = training, set = (settings) => tell("train_set", { settings }), model = models[t.model], { probe } = f;
  const working = Boolean(trainer.running || busy), datasets = Object.keys(Link.program.records).filter((id) => id.startsWith("datasets/")), need = probe && probe.reserved ? probe.reserved + .2 : null;
  const choose = (name) => set({ model: name, rate: t.rate === model.rate ? models[name].rate : t.rate });
  const main = !model.here ? { label: busy === "package" ? L("The package is being made…", "Пакет собирается…") : L("Prepare a package", "Собрать пакет"), disabled: working || !f.split, onClick: makePackage }
    : trainer.running === "probe" ? { label: L("Stop the probe", "Остановить пробу"), disabled: trainer.live && trainer.live.stopping, onClick: () => tell("train_stop") }
      : probe ? { label: L("Start training", "Начать обучение"), disabled: working || !f.split, onClick: startTraining } : { label: L("Short probe: 100 steps", "Короткая проба: 100 шагов"), disabled: working || !f.split, onClick: () => tell("train_probe") };
  const hint = working && trainer.running !== "probe" ? waitsFor() : !f.split ? L("This version cannot be used for training. The reason stands below.", "Эту версию нельзя взять для обучения. Причина написана ниже.") : !model.here ? L("This model needs more graphics memory than this laptop has. The package has everything for another computer.", "Для этой модели нужно больше памяти видеокарты, чем есть у ноутбука. В пакете будет всё для другого компьютера.")
    : probe ? L("The laptop stays awake while it trains. You can stop at any time and go on later.", "Пока идёт обучение, ноутбук не заснёт. Остановить можно в любой момент, а потом продолжить.") : L("The probe is optional. It measures the speed and the memory with this dataset and batch, so the time is known before the start.", "Проба не обязательна. Она измеряет скорость и память с этим набором и batch, чтобы время было известно до запуска.");
  return html`<${Screen} id="train" main=${main} hint=${hint} more=${model.here && trainer.running !== "probe" && (probe ? html`<${Btn} disabled=${working || !f.split} why=${hint} onClick=${() => tell("train_probe")} title=${L("A hundred steps with the card as it is now", "Сто шагов с видеокартой в её нынешнем состоянии")}>${L("Measure again", "Измерить заново")}<//>` : html`<${Btn} disabled=${working || !f.split} why=${hint} onClick=${startTraining}>${L("Start without a probe", "Начать без пробы")}<//>`)}>
    <${TrainTabs} />
    ${probing && html`<${Probing} probing=${probing} />`}
    <div class="grid train">
      <${Card} title=${L("Settings", "Настройки")}>
        <${Choice} name=${L("Dataset version", "Версия набора")} value=${t.dataset} items=${datasets.map((id) => [id, recordName(id)])} onChange=${(dataset) => set({ dataset })} />
        <${Setting} name=${L("Steps", "Шаги")} value=${t.steps} onChange=${(steps) => set({ steps })} min=${limits.steps[0]} max=${limits.steps[1]} step=${500} start=${start.steps} unitName="" affects=${L("How long the model learns. Too few: it does not learn. Too many: it may begin to memorize.", "Как долго учится модель. Мало: не научится. Много: может начать заучивать.")} />
        <${Setting} name="Batch" value=${t.batch} onChange=${(batch) => set({ batch })} min=${limits.batch[0]} max=${limits.batch[1]} start=${start.batch} unitName=${L("moments", "моментов")} affects=${L("Moments for one step. More of them need more graphics memory and time.", "Сколько моментов модель видит за один шаг. Чем больше, тем больше нужно памяти видеокарты и времени.")} />
        <${More}>
          <${Choice} name=${L("Model", "Модель")} value=${t.model} items=${Object.entries(models).map(([id, one]) => [id, one.here ? one.name : L(`${one.name}, on another computer`, `${one.name}, на другом компьютере`)])} onChange=${choose} affects=${L(`Graphics memory they need with batch 8: ${Object.values(models).map((one) => `${one.name} ${one.memory.join("–")} GB`).join(", ")}.`, `Сколько памяти видеокарты им нужно при batch 8: ${Object.values(models).map((one) => `${one.name} ${one.memory.join("–")} ГБ`).join(", ")}.`)} />
          <${Choice} name="Learning rate" value=${String(t.rate)} items=${training.rates.map((rate) => [String(rate), `${rateText(rate)}${rate === model.rate ? L(" (start value)", " (начальное)") : ""}`])} onChange=${(rate) => set({ rate: Number(rate) })} affects=${L("How strongly the weights change in one step. Too large: the error jumps or breaks. Too small: it hardly falls.", "Насколько сильно веса меняются за шаг. Слишком большой: ошибка скачет или ломается. Слишком маленький: почти не падает.")} />
          <${Setting} name="Seed" value=${t.seed} onChange=${(seed) => set({ seed })} min=${limits.seed[0]} max=${limits.seed[1]} start=${start.seed} unitName="" affects=${L("The start of the random numbers. Two runs with different seeds show how large a difference by chance is.", "Начало случайных чисел. Два запуска с разными seed покажут, какой бывает случайная разница.")} />
          <${Setting} name=${L("Checkpoint every", "Чекпойнт через каждые")} value=${f.every} onChange=${(save) => set({ save })} min=${limits.save[0]} max=${Math.max(limits.save[0], t.steps)} step=${500} start=${2500} unitName=${L("steps", "шагов")} affects=${L(`A model can be made only of a checkpoint. The validation error is measured at each one and once in between. More of them give a finer choice but take more disk and time.`, `Модель можно сделать только из чекпойнта. Ошибка на проверочных эпизодах измеряется на каждом из них и один раз между ними. Если делать их чаще, выбор точнее, но нужно больше места и времени.`)} />
          <div class="row wrap">${model.here && html`<${Btn} kind="small" disabled=${working || !f.split} why=${hint} onClick=${makePackage}>${L("Package for another computer", "Пакет для другого компьютера")}<//>`}<${Btn} kind="small" onClick=${() => { ResultBack.no = null; askResult(); }}>${L("Take the result", "Забрать результат")}<//></div><//>
      <//>
      <${Card} title=${L("What will come out", "Что получится")}><div class="stack">
        <div class="grid g2" style="gap:14px"><${Stat} label=${L("Epochs", "Эпохи")} note=${`${fmt(t.steps)} × ${fmt(t.batch)} ÷ ${plural(f.frames, "frame", "frames", "кадр", "кадра", "кадров")}${f.validation ? L(" of the training part", " обучающей части") : ""}`}>${fmt(f.epochs, 1)}<//>
          <${Stat} label=${L("Time", "Время")} note=${probe ? L(`measured here: ${fmt(probe.step, 2)} s for a step${f.validation ? `, ${fmt(probe.check)} s for a check` : ""}`, `измерено здесь: ${fmt(probe.step, 2)} с на шаг${f.validation ? `, ${fmt(probe.check)} с на проверку` : ""}`) : model.here ? L("after the probe", "после пробы") : L("depends on the other computer", "зависит от другого компьютера")}>${f.seconds ? html`<${Forecast}>${minutes(f.seconds)}<//>` : "–"}<//>
          <${Stat} label=${L("Graphics memory", "Память видеокарты")} note=${probe ? L("the largest in the probe", "наибольшая в пробе") : model.here ? L("after the probe", "после пробы") : L("with batch 8", "при batch 8")}>${probe && probe.memory ? gigabytes(probe.memory) : model.here ? "–" : `${model.memory.join("–")} ${L("GB", "ГБ")}`}<//>
          <${Stat} label=${L("Disk", "Диск")} note=${`${plural(f.saves, "checkpoint", "checkpoints", "чекпойнт", "чекпойнта", "чекпойнтов")}, ${L(`one every ${fmt(f.every)} steps`, `через каждые ${fmt(f.every)} шагов`)}`}>${size(f.bytes)}<//></div>
        <${CardNotes} need=${need} />
        ${!f.split ? html`<div class="note bad">${refusedText({ refused: "split_impossible" })}</div>` : !f.validation && html`<div class="note warn">${L("This version has no validation episodes, so there will be only one curve.", "В этой версии нет проверочных эпизодов, поэтому кривая будет только одна.")} <button type="button" class="link" onClick=${() => { S.dataStep = 3; go("data"); }}>${L("Choose them in “Data”", "Выбрать их в «Данных»")}</button></div>`}
        ${f.epochs < 5 && html`<div class="note">${L("5–10 epochs are usually enough. For five take", "Обычно хватает 5–10 эпох. Для пяти нужно")} <button type="button" class="link" onClick=${() => set({ steps: f.enough })}>${L(`${fmt(f.enough)} steps`, `${fmt(f.enough)} шагов`)}</button>.</div>`}
        ${model.here && f.split && f.validation > 0 && f.epochs >= 5 && f.epochs <= 10 && html`<div class="note good">${L("These settings are good to start with.", "С такими настройками можно начинать.")}</div>`}
      </div><//>
    </div><//>`;
}
async function startTraining() {
  if (await tell("train_start")) update({ fresh: false, checkpoint: null });
}

function Runs() {
  const runs = runsNow(), ids = Object.keys(runs).filter(infoOf).sort((a, b) => (infoOf(a).made < infoOf(b).made ? 1 : -1)), id = ids.includes(S.shownRun) ? S.shownRun : ids[0], run = runs[id], error = (value) => (value === null ? "–" : fmt(value, 3));
  const others = ids.filter((one) => one !== id), against = others.includes(S.against) ? S.against : others[0], free = id && !infoOf(id).model && !modelsOf(id).length && Link.trainer.running !== id, used = id && madeOf(id, chosenCheckpoint(id));
  if (!id) return html`<${Screen} id="train" main=${{ label: L("Set up a new run", "Настроить новый запуск"), onClick: freshRun }}><${TrainTabs} /><${Card}><p class="muted">${L("There are no runs yet.", "Запусков пока нет.")}</p><//><//>`;
  return html`<${Screen} id="train" main=${{ label: L("Set up a new run", "Настроить новый запуск"), onClick: freshRun }} hint=${""}>
    <${TrainTabs} />
    <${Card}><div style="overflow-x:auto"><table class="tight"><thead><tr><th>${L("Run", "Запуск")}</th><th></th><th>${L("Dataset", "Набор")}</th><th class="r">${L("Steps", "Шаги")}</th><th class="r">Training loss</th><th class="r">Validation loss</th><th class="r">${L("Time", "Время")}</th><th>${L("Model", "Модель")}</th></tr></thead><tbody>
      ${ids.map((one) => html`<tr class=${`pick ${one === id ? "on" : ""}`} onClick=${() => update({ shownRun: one })}><td class="nowrap"><button type="button" class="link">${recordName(one)}</button> <span class="muted">${day(infoOf(one).made, false)}</span></td><td><${StateTag} id=${one} /></td><td class="nowrap">${recordName(infoOf(one).settings.dataset)}</td>
        <td class="r">${fmt(runs[one].step)}</td><td class="r">${error(lastOf(runs[one].train))}</td><td class="r">${error(lastOf(runs[one].check))}</td><td class="r nowrap">${runs[one].worked ? minutes(runs[one].worked) : "–"}</td><td class="nowrap">${modelsOf(one).map(recordName).join(", ") || "–"}</td></tr>`)}</tbody></table></div><//>
    <div class="grid train">
      <${Card} title=${recordName(id)} right=${html`<${StateTag} id=${id} />`}><div class="stack">
        ${run.problem && html`<${Failure} problem=${run.problem} />`}<${Curves} id=${id} height=${250} /><${RunDetails} id=${id} />
        ${run.checkpoints.length > 0 && Link.trainer.running !== id && html`<${More} label=${modelsOf(id).length ? L("Checkpoints: make another model", "Чекпойнты: сделать ещё одну модель") : L("Checkpoints", "Чекпойнты")}><${Checkpoints} id=${id} /><div class="row wrap" style="margin-top:8px"><${Btn} kind="small" disabled=${Boolean(Link.training.busy || used)} why=${used ? L(`${recordName(used)} is made of it already.`, `Из него уже сделана ${recordName(used).toLowerCase()}.`) : waitsFor()} onClick=${() => saveModel(id, chosenCheckpoint(id))}>${L(`Make a model of step ${fmt(chosenCheckpoint(id))}`, `Сделать модель из шага ${fmt(chosenCheckpoint(id))}`)}<//>
          ${["stopped", "failed"].includes(run.state) && !infoOf(id).away && !infoOf(id).model && html`<${Btn} kind="small" disabled=${Boolean(Link.trainer.running || Link.training.busy)} why=${waitsFor()} onClick=${async () => { if (await tell("train_continue", { run: id })) { S.tab.train = "new"; update({ fresh: false }); } }}>${L("Continue", "Продолжить")}<//>`}</div><//>`}
        ${free && html`<div><${Btn} kind="small" onClick=${() => askTrash(id)}>${L("To the trash", "В корзину")}<//></div>`}</div><//>
      <${Card} title=${L("What was changed", "Что изменено")} right=${against && html`<label class="row small">${L("compare with", "сравнить с")} <select value=${against} onChange=${(e) => update({ against: e.target.value })}>${others.map((one) => html`<option value=${one} selected=${one === against}>${recordName(one)}</option>`)}</select></label>`}>
        ${against ? html`<${Compare} a=${against} b=${id} />` : html`<p class="muted">${L("The next run will be compared with this one: what was changed and what came out.", "Следующий запуск сравнится с этим: что изменено и что получилось.")}</p>`}<//>
    </div><//>`;
}

// Two versions of a dataset may differ only in the augmentation: then the episodes, also those that check the model, are the same.
const episodesOf = (id) => (Link.program.records[id] ? JSON.stringify(recipeOf(id).filter((one) => one.use).map((one) => [one.source, one.episode, one.start, one.end, one.validation])) : id);
const augmented = (id) => { const { recipe } = Link.program.records[id] || {}; return Boolean(recipe && recipe.augmentation.on); };

function Compare({ a, b }) {
  const runs = runsNow(), [one, two] = [infoOf(a), infoOf(b)], changed = Logic.changes(one.settings, two.settings), value = (points) => (points.length ? fmt(lastOf(points), 3) : "–"), dash = (v) => v || "–";
  const results = [["Training loss", value(runs[a].train), value(runs[b].train)], ["Validation loss", value(runs[a].check), value(runs[b].check)], [L("Steps done", "Сделано шагов"), fmt(runs[a].step), fmt(runs[b].step)],
    [L("Time", "Время"), dash(runs[a].worked && minutes(runs[a].worked)), dash(runs[b].worked && minutes(runs[b].worked))]];
  const [first, second] = [one.settings.dataset, two.settings.dataset], sameEpisodes = first === second || episodesOf(first) === episodesOf(second), both = runs[a].check.length > 0 && runs[b].check.length > 0, onOff = (id) => (augmented(id) ? L("on", "включена") : L("off", "выключена"));
  // ACT learns at a constant rate, so the length of the run changes nothing in the steps before its end.
  const counted = changed.filter((name) => name !== "steps"), length = changed.length === 2 && counted.length === 1 && one.settings.model === "act", only = length ? counted : changed, what = only[0] === "dataset" && sameEpisodes ? L("augmentation", "аугментация") : only.length ? SETTING_NAMES[only[0]]().toLowerCase() : "";
  return html`<div class="stack"><table class="tight"><thead><tr><th></th><th class="r">${recordName(a)}</th><th class="r">${recordName(b)}</th></tr></thead><tbody>
    ${Logic.SETTINGS.map((name) => html`<tr class=${changed.includes(name) ? "on" : ""}><td>${SETTING_NAMES[name]()}</td><td class="r">${settingText(name, one.settings[name])}</td><td class="r">${settingText(name, two.settings[name])}</td></tr>${name === "dataset" && first !== second && html`<tr class=${augmented(first) !== augmented(second) ? "on" : ""}><td>${L("Augmentation", "Аугментация")}</td><td class="r">${onOff(first)}</td><td class="r">${onOff(second)}</td></tr>`}`)}
    ${results.map(([name, x, y]) => html`<tr><td class="muted">${name}</td><td class="r">${x}</td><td class="r">${y}</td></tr>`)}</tbody></table>
    <div class=${`note ${only.length > 1 ? "warn" : ""}`} data-changed=${only.length}>${length ? L(`Compare checkpoints of the same step: then only one thing was changed, ${what}. The length of the run does not count there.`, `Сравнивай чекпойнты одного шага: тогда изменено только одно, ${what}. Длина запуска на них не влияет.`) : changed.length > 1 ? L(`${changed.length} settings were changed at once. If the result differs, nobody can say which of them is the reason.`, `Изменено сразу несколько настроек: ${changed.length}. Если результат другой, назвать причину нельзя.`)
      : changed.length ? L(`Only one setting was changed: ${what}. A difference comes from it or from chance.`, `Изменена только одна настройка: ${what}. Разница из-за неё или случайна.`) : L("The settings are the same. A difference is chance.", "Настройки одинаковые. Разница случайна.")}
      ${both && !sameEpisodes ? ` ${L("Validation losses of different dataset versions are measured on different episodes, so they cannot be compared directly.", "Validation loss у разных версий набора измерена на разных эпизодах, напрямую её сравнивать нельзя.")}` : ""}</div></div>`;
}

SCREENS.train.view = () => {
  useEffect(() => { tell("training"); }, []);
  if (!Link.training || !Link.trainer || !Link.training.settings) return html`<${Screen} id="train" main=${{ label: L("Prepare the data", "Подготовить данные"), onClick: () => go("data") }}><div class="note">${L("There is no dataset yet. It is made of your recordings.", "Набора ещё нет. Он собирается из записей.")}</div><//>`;
  if (S.tab.train === "runs") return html`<${Runs} key="runs" />`;
  const { running } = Link.trainer, newest = newestRun(), open = newest && !S.fresh && !modelsOf(newest).length ? newest : null, id = running && running !== "probe" ? running : running === "probe" ? null : open;
  return id && infoOf(id) && runsNow()[id] ? html`<${OneRun} key=${id} id=${id} />` : html`<${NewRun} key="new" />`;
};
