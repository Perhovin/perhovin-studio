const datasetOf = (id) => ((Link.program.records[id] || {}).made_from || []).find((one) => one.startsWith("datasets/"));
const runOf = (id) => (Object.entries(Link.program.records).find(([run, info]) => run.startsWith("runs/") && info.model === id) || [((Link.program.records[id] || {}).made_from || []).find((one) => one.startsWith("runs/"))])[0];
const workingModel = () => Link.program.settings.model;
const casesNow = () => Object.entries(Link.program.records).filter(([id]) => id.startsWith("cases/"));
const unseenBy = (model) => casesNow().filter(([, info]) => Link.program.records[info.launch] && !info.checks[model]);
// The newest trial in which both models went through one plan.
const comparison = (a, b) => ofKind("trials").find(([, info]) => !info.virtual && info.state !== "open" && info.models && info.models.includes(a) && info.models.includes(b) && countOf(info, a)[1] && countOf(info, b)[1]);

SCREENS.models = {
  name: () => L("Models", "Модели"),
  lead: () => L("Where each model comes from, which one works and why.", "Откуда взялась каждая модель, какая рабочая и почему."),
  explain: () => ({
      what: L("The working model is the one the screen “Run” starts. The one before it is kept, so you can return it with one button (rollback).", "Рабочую модель запускает экран «Работа». Прежняя хранится, поэтому её можно вернуть одной кнопкой (откат, rollback)."),
      why: L("A new model may be better on average and worse at the usual place. So it replaces the old one only after the same trial, and the way back stays open.", "Новая модель может быть лучше в среднем и хуже на обычном месте. Поэтому она заменяет старую только после одинакового испытания, а путь назад остаётся открытым."),
      example: L("Imagine that a new model manages 10 of 10 at the usual place but only 4 of 10 at the others, where the old one did 7 of 10. Then the old one stays the working one.", "Представь: новая модель на обычном месте справляется 10 раз из 10, а в других условиях только 4 из 10, и прежняя там справлялась 7 из 10. Тогда рабочей остаётся прежняя."),
  }),
};

// All models at one look. A click chooses the one that is shown below.
function ModelTable({ models, id, working }) {
  return html`<${Card}><table class="tight models"><thead><tr><th>${L("Model", "Модель")}</th><th>${L("Made", "Сделана")}</th><th>${L("Dataset", "Набор")}</th><th class="r">${L("Steps", "Шаги")}</th><th class="r">${L("On the real arm", "На настоящей руке")}</th></tr></thead><tbody>
    ${models.map((m) => { const info = Link.program.records[m], data = datasetOf(m), [s, n] = marked(m); return html`<tr key=${m} class=${`pick ${m === id ? "on" : ""}`} onClick=${() => update({ model: m })}><td class="nowrap"><button type="button" class="link" aria-pressed=${m === id}>${recordName(m)}</button> ${working === m && html`<${Tag} tone="good">${L("working", "рабочая")}<//>`}</td>
      <td>${day(info.made)}</td><td>${data ? data.split("/")[1] : "–"}</td><td class="r">${fmt(info.facts.steps)}</td><td class="r">${n ? html`<b>${outOf(s, n)}</b>` : html`<span class="muted">${L("not tried yet", "ещё не пробовали")}</span>`}</td></tr>`; })}</tbody></table>
    ${models.length < 2 && html`<p class="muted small" style="margin-top:8px">${L("The next model appears here after a training.", "Следующая модель появится здесь после обучения.")}</p>`}<//>`;
}

// Failures that were kept: what this model answers to their recordings.
function caseResult(info, model) {
  const check = info.checks[model];
  if (!check) return Link.program.records[info.launch] ? html`<span class="muted">${L("not checked yet", "ещё не проверяли")}</span>` : html`<span class="muted">${L("no recording", "записи нет")}</span>`;
  const person = check.moments.filter((m) => m.person), mean = (m) => m.recorded.reduce((a, b) => a + b, 0) / m.recorded.length;
  if (person.length) return L(`${fmt(person.reduce((a, m) => a + mean(m), 0) / person.length, 1)}° from your correction`, `${fmt(person.reduce((a, m) => a + mean(m), 0) / person.length, 1)}° от твоего исправления`);
  const strange = check.usual ? check.moments.filter((m) => m.answer > check.usual[1]).length : 0;
  return L(`unlike your episodes: ${outOf(strange, check.moments.length)} answers`, `не похожи на твои эпизоды: ${outOf(strange, check.moments.length)} ответов`);
}
const onArm = (info, model) => ofKind("trials").filter(([, t]) => Boolean(t.virtual) === info.virtual && t.state !== "open" && trialModels(t).includes(model)).reduce(([a, b], [, t]) => { const [s, n] = countOf(t, model, info.condition); return [a + s, b + n]; }, [0, 0]);

const checkCases = async (model) => { if (await tell("cases_check", { model })) say(L("Done. The answers are in the table of cases.", "Готово. Ответы стоят в таблице случаев.")); };

function releaseModel(id) {
  const old = workingModel(), back = id === Link.program.releases.previous, both = comparison(old, id), waiting = () => !back && unseenBy(id).length;
  S.why = "";
  const body = () => html`<div class="stack">
    ${both ? html`<p>${L("One plan, both models:", "Один план, обе модели:")} <b>${recordName(old)}: ${outOf(...countOf(both[1], old))}</b>, <b>${recordName(id)}: ${outOf(...countOf(both[1], id))}</b>. ${recordName(both[0])}.</p>`
      : !back && html`<div class="note warn">${L("These two models have not gone through one plan with the real arm yet. You can release the model, but nothing shows that it is better.", "Эти две модели ещё не проходили один план с настоящей рукой. Выпустить модель можно, но ничто не показывает, что она лучше.")}</div>`}
    ${waiting() > 0 && html`<div class="note warn">${L(`Saved failures that it has not gone through: ${waiting()}.`, `Сохранённых сбоев, которые она ещё не прошла: ${waiting()}.`)}</div>`}
    <p>${back ? L(`${recordName(old)} stays in the list and can be used again.`, `${recordName(old)} останется в списке, её можно включить снова.`) : L(`${recordName(old)} stays and can be returned with one button. The first run of a new model on the real arm is slow.`, `${recordName(old)} останется, её можно вернуть одной кнопкой. Первый запуск новой модели на настоящей руке будет медленным.`)}</p>
    <label class="stack" style="gap:4px">${L("Why? It is saved with the decision", "Почему? Сохранится вместе с решением")}<input type="text" maxlength="300" value=${S.why} placeholder=${back ? L("for example: drops the object at the usual place", "например: роняет предмет на обычном месте") : L("for example: better when the object is turned", "например: лучше, когда предмет повёрнут")} onInput=${(e) => { S.why = e.target.value; }} /></label></div>`;
  const release = async () => {
    if (waiting()) { update({ dialog: null }); await checkCases(id); return releaseModel(id); }
    if (await tell("release", { model: id, why: S.why })) { update({ dialog: null, runModel: null }); say(L(`${recordName(id)} works now.`, `Теперь рабочая ${recordName(id).toLowerCase()}.`)); }
  };
  ask({ title: back ? L(`Return ${recordName(id)}?`, `Вернуть: ${recordName(id).toLowerCase()}?`) : L(`Make ${recordName(id)} the working one?`, `Сделать рабочей: ${recordName(id).toLowerCase()}?`), body,
    actions: [[L("Cancel", "Отмена")], [waiting() ? L("Go through the cases first", "Сначала пройти случаи") : back ? L("Return", "Вернуть") : L("Make it working", "Сделать рабочей"), release, true]] });
}

const FOUND = {
  key: () => L("an access key: this file can never be sent", "ключ доступа: этот файл отправить нельзя"), path: () => L("folder paths of this computer", "пути к папкам этого компьютера"),
  name: () => L("your Windows name or the name of the computer", "твоё имя в Windows или имя компьютера"), address: () => L("an e-mail address", "адрес почты"),
};
async function publishModel(id) {
  const seen = await Link.tell("publish_look", { model: id });
  if (refused(seen)) return;
  const it = { page: seen.page, private: true, key: "", chosen: seen.files.filter((f) => !f.found.length).map((f) => f.file) };
  const name = (file) => file.split("/").pop(), wanted = (f) => it.chosen.includes(f.file), personal = seen.files.filter((f) => f.found.length);
  const body = () => html`<div class="stack">
    <p>${L("Nothing is sent until you press the button below.", "Пока ты не нажмёшь кнопку внизу, ничего не отправится.")} ${recordName(id)}, ${L("to your page on Hugging Face:", "на твою страницу Hugging Face:")}</p>
    <table class="tight"><tbody>${seen.files.map((f) => html`<tr class=${wanted(f) ? "" : "muted"}><td><label class="row"><input type="checkbox" checked=${wanted(f)} disabled=${f.found.includes("key")} onChange=${(e) => { it.chosen = seen.files.map((x) => x.file).filter((x) => (x === f.file ? e.target.checked : it.chosen.includes(x))); update(); }} /><span class="mono">${name(f.file)}</span></label></td><td class="r nowrap">${wanted(f) ? size(f.bytes) : L("stays here", "останется здесь")}</td></tr>`)}
      <tr><td><span class="mono">README.md</span></td><td class="r nowrap">${L("page of the model", "страница модели")}</td></tr></tbody></table>
    ${personal.length ? personal.map((f) => html`<div class="row" style="align-items:flex-start"><${Icon} name="warn" /><div><b>${name(f.file)}</b>: ${f.found.map((one) => FOUND[one]()).join("; ")}. ${name(f.file) === "train_config.json" ? L("The model works without this file.", "Модель работает и без этого файла.") : ""}</div></div>`)
      : html`<div class="row"><${Icon} name="good" /><span>${L("No keys and no personal data were found in the files.", "Ключей и личных данных в файлах не найдено.")}</span></div>`}
    <${More} label=${L("What the page will say", "Что будет написано на странице")}><pre class="mono small" style="white-space:pre-wrap">${seen.card}</pre><//>
    <label class="stack" style="gap:4px">${L("Page: your name on Hugging Face / name of the model", "Страница: твоё имя на Hugging Face / имя модели")}<input type="text" class="mono" value=${it.page} onInput=${(e) => { it.page = e.target.value; }} /></label>
    <label class="row"><input type="checkbox" checked=${it.private} onChange=${(e) => { it.private = e.target.checked; update(); }} />${L("Only I can see the page", "Страницу вижу только я")}</label>
    ${seen.key ? html`<p class="muted small">${L("The key that Hugging Face saved on this computer is used. The program does not show or copy it.", "Используется ключ, который Hugging Face сохранил на этом компьютере. Программа его не показывает и не копирует.")}</p>`
      : html`<label class="stack" style="gap:4px">${L("Access key with the right to write. It is used once and not saved", "Ключ доступа с правом записи. Используется один раз и не сохраняется")}<input type="password" autocomplete="off" onInput=${(e) => { it.key = e.target.value; }} /></label>`}</div>`;
  ask({ title: L("What would go to the internet", "Что уйдёт в интернет"), body, actions: [[L("Cancel", "Отмена")], [L("Publish these files", "Опубликовать эти файлы"), async () => {
    if (!it.chosen.length) return say(L("No file is chosen.", "Не выбран ни один файл."));
    update({ dialog: null });
    const answer = await Link.tell("publish", { model: id, page: it.page, private: it.private, files: it.chosen, key: it.key });
    it.key = "";
    if (!refused(answer)) say(L(`Published: ${answer.page}`, `Опубликовано: ${answer.page}`));
  }, true]] });
}

function Origin({ id }) {
  const info = Link.program.records[id], calibration = info.made_from.find((one) => one.startsWith("calibrations/")), data = datasetOf(id), dataset = Link.program.records[data], run = runOf(id), [s, n] = marked(id);
  const steps = [
    [L("Calibration", "Калибровка"), calibration ? day(calibration.slice(13, 23), false) : "—", () => go("arm", "calibration")],
    [L("Episodes", "Эпизоды"), dataset ? fmt(dataset.facts.episodes) : "—", () => go("data")],
    [L("Dataset", "Набор"), data ? data.split("/")[1] : "—", () => go("data")],
    [L("Training", "Обучение"), run ? recordName(run) : "—", () => { S.shownRun = run; go("train", "runs"); }],
    [L("Trials", "Испытания"), n ? outOf(s, n) : L("none yet", "ещё нет"), () => go("trials", n ? "history" : "new")],
  ];
  return html`<div class="chain">${steps.map(([name, value, open], i) => html`${i > 0 && html`<span class="arrow" aria-hidden="true">→</span>`}<button type="button" class="btn" onClick=${open}><span class="muted small">${name}</span><br /><b>${value}</b></button>`)}</div>`;
}

SCREENS.models.view = () => {
  const models = ofKind("models").map(([id]) => id).reverse(), working = workingModel(), id = models.includes(S.model) ? S.model : models.includes(working) ? working : models[0], info = Link.program.records[id], { releases, checking } = Link.program;
  if (!info || !releases) return html`<${NoModel} id="models" />`;
  const works = id === working, previous = releases.previous, both = !works && comparison(working, id), inside = info.facts, data = Link.program.records[datasetOf(id)], run = runOf(id), settings = ((Link.program.records[run] || {}).settings) || {}, own = info.made_from.find((one) => one.startsWith("calibrations/")), cases = casesNow();
  const busy = checking || releases.sending, trials = ofKind("trials").filter(([, t]) => t.state !== "open" && trialModels(t).includes(id) && countOf(t, id)[1]);
  const compare = () => { S.plannedTrial = { conditions: ["usual"], per: 5, threshold: 80, first: working || id, second: working ? id : "" }; go("trials", "new"); }, untried = !works && !both && id !== previous && canRun(id);
  const main = works ? { label: L("Run this model", "Запустить эту модель"), onClick: () => { S.runModel = id; go("run", "now"); } } : { label: id === previous ? L(`Return ${recordName(id)}`, `Вернуть: ${recordName(id).toLowerCase()}`) : L("Make it the working one", "Сделать рабочей"), onClick: () => releaseModel(id), disabled: !canRun(id) || Boolean(checking) };
  return html`<${Screen} id="models" main=${untried ? { label: working ? L("Compare with the working one", "Сравнить с рабочей") : L("Test this model", "Испытать эту модель"), key: "compare", onClick: compare } : main} more=${untried ? html`<${Btn} disabled=${main.disabled} why=${L("Wait until the present work is over.", "Подожди, пока закончится начатое.")} onClick=${main.onClick}>${main.label}<//>` : works && previous && html`<${Btn} onClick=${() => releaseModel(previous)}>${L(`Return ${recordName(previous)}`, `Вернуть: ${recordName(previous).toLowerCase()}`)}<//>`}
    hint=${works ? L("This model works now.", "Сейчас работает эта модель.") : both ? L("Compared with the working model by one plan.", "Сравнена с рабочей моделью по одному плану.") : working ? L("Not compared with the working model yet.", "С рабочей моделью ещё не сравнивали.") : L("No working model is chosen yet.", "Рабочая модель ещё не выбрана.")}>
    <${ModelTable} models=${models} id=${id} working=${working} />
    ${checking && html`<${Card} accent title=${L(`${recordName(checking.model)} goes through the cases`, `${recordName(checking.model)} проходит случаи`)}><${Progress} value=${checking.done / checking.count} label=${L("Cases", "Случаи")} /><p>${outOf(checking.done, checking.count)}</p><//>`}
    ${releases.sending && html`<div class="note"><b>${L("The model is being sent…", "Модель отправляется…")}</b> ${releases.sending.page}</div>`}
    ${data && data.facts.virtual > 0 && html`<div class="note"><${VirtualTag} /> ${L(`Episodes of the virtual arm in its dataset: ${data.facts.virtual}.`, `Эпизодов виртуальной руки в её наборе: ${data.facts.virtual}.`)}</div>`}
    <${Card} title=${L(`Where ${recordName(id)} comes from`, `Откуда взялась ${recordName(id).toLowerCase()}`)} right=${html`<span class="muted small">${L("Press any step to open it.", "Нажми на любой шаг, чтобы открыть его.")}</span>`}><${Origin} id=${id} /><//>
    <div class="grid g2">
      <${Card} title=${L("Trials", "Испытания")}>
        ${both ? html`<table><thead><tr><th>${recordName(both[0])}</th><th class="r">${recordName(working)}</th><th class="r">${recordName(id)}</th></tr></thead><tbody>${both[1].conditions.map((c) => html`<tr><td>${conditionName(c)}</td><td class="r">${cellOf(countOf(both[1], working, c))}</td><td class="r"><b>${cellOf(countOf(both[1], id, c))}</b></td></tr>`)}<tr><td><b>${L("All", "Всего")}</b></td><td class="r"><b>${cellOf(countOf(both[1], working))}</b></td><td class="r"><b>${cellOf(countOf(both[1], id))}</b></td></tr></tbody></table>`
          : trials.length ? html`<table><tbody>${trials.map(([one, t]) => html`<tr class="pick" onClick=${() => { S.trial = one; S.attempt = 0; go("trials", "history"); }}><td class="nowrap"><button type="button" class="link">${recordName(one)}</button> ${t.virtual && html`<${VirtualTag} />`}</td><td class="muted">${[...new Set(attemptsOf(t).map((a) => a.condition))].map(conditionName).join(", ")}</td><td class="r nowrap"><b>${outOf(...countOf(t, id))}</b></td></tr>`)}</tbody></table>`
            : html`<p>${L("No trial yet. A small error in training is not a reason to release a model.", "Испытания ещё не было. Маленькая ошибка при обучении не повод выпускать модель.")}</p>`}
        ${!works && !both && !untried && html`<div style="margin-top:12px"><${Btn} onClick=${compare}>${L("Compare with the working one", "Сравнить с рабочей")}<//></div>`}<//>
      <${Card} title=${L("What is inside", "Что внутри")}>
        <div class="kv" style="font-size:16px;gap:3px 8px"><span>${L("Type, size", "Тип, размер")}</span><b>${inside.type}, ${size(info.bytes)}</b><span>${L("Steps, batch", "Шаги, batch")}</span><b>${fmt(inside.steps)}, ${inside.batch}</b>
          ${settings.rate && html`<span>Learning rate, seed</span><b>${rateText(settings.rate)}, ${settings.seed}</b>`}${data && html`<span>${L("Learned from", "В обучении")}</span><b>${episodesText(data.facts.training || data.facts.episodes)}</b>`}<span>${L("Calibration", "Калибровка")}${own ? ` ${L("of", "от")} ${day(own.slice(13, 23), false)}` : ""}</span><b>${fits(id) ? L("fits", "подходит") : html`<${Tag} tone="bad">${L("does not fit", "не подходит")}<//>`}</b></div>
        <div class="row wrap" style="margin-top:12px"><${Btn} onClick=${() => publishModel(id)} disabled=${Boolean(busy)} why=${L("Wait until the present work is over.", "Подожди, пока закончится начатое.")}>${L("Publish…", "Опубликовать…")}<//><span class="muted small">${L("First shows what would be sent.", "Сначала покажет, что уйдёт.")}</span></div><//>
    </div>
    ${cases.length > 0 && html`<${Fold} title=${L("Saved failures", "Сохранённые сбои")} note=${unseenBy(id).length ? L(`${cases.length}, not gone through: ${unseenBy(id).length}`, `${cases.length}, не пройдено: ${unseenBy(id).length}`) : L(`${cases.length}, all gone through`, `${cases.length}, все пройдены`)} open=${unseenBy(id).length > 0}>
      ${unseenBy(id).length > 0 && html`<div style="margin-bottom:8px"><${Btn} kind="small" disabled=${Boolean(busy)} why=${L("Wait until the present work is over.", "Подожди, пока закончится начатое.")} onClick=${() => checkCases(id)}>${L("Go through them", "Пройти их")}<//></div>`}
      <table><tbody>${cases.map(([one, c]) => html`<tr><td>${recordName(one)}</td><td>${conditionName(c.condition)} ${c.virtual && html`<${VirtualTag} />`}</td><td>${caseResult(c, id)}</td><td class="r nowrap">${onArm(c, id)[1] ? L(`on the arm ${outOf(...onArm(c, id))}`, `на руке ${outOf(...onArm(c, id))}`) : L("not tried on the arm", "на руке не пробовали")}</td></tr>`)}</tbody></table><//>`}
    <${Fold} title=${L("Decisions", "Решения")} note=${releases.decisions.length ? L(`${releases.decisions.length}, the last on ${day(releases.decisions[0].at)}`, `${releases.decisions.length}, последнее ${day(releases.decisions[0].at)}`) : L("none yet", "ещё не было")}>${releases.decisions.length ? html`<table><thead><tr><th>${L("When", "Когда")}</th><th>${L("What", "Что")}</th><th>${L("Why", "Почему")}</th></tr></thead><tbody>${releases.decisions.map((one) => html`<tr><td class="nowrap">${day(one.at)}</td><td>${one.returned ? L(`${recordName(one.record)} returned`, `Возвращена ${recordName(one.record).toLowerCase()}`) : L(`${recordName(one.record)} released`, `Выпущена ${recordName(one.record).toLowerCase()}`)}<div class="muted small">${L(`instead of ${recordName(one.old)}`, `вместо: ${recordName(one.old).toLowerCase()}`)}</div></td><td>${one.reason_text || html`<span class="muted">${L("not written down", "не записано")}</span>`}</td></tr>`)}</tbody></table>`
      : html`<p class="muted">${L("Your decisions will be written here.", "Здесь будут записаны твои решения.")}</p>`}<//><//>`;
};
