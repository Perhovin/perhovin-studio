const { attemptsOf, markOf, countOf } = Logic;
const percentRange = (s, n) => { const [lo, hi] = Logic.wilson(s, n); return `${fmt(lo * 100)}–${pct(hi)}`; };
const marked = (model, real = true) => ofKind("trials").filter(([, info]) => Boolean(info.virtual) !== real).reduce(([a, b], [, info]) => { const [s, n] = trialModels(info).includes(model) ? countOf(info, model) : [0, 0]; return [a + s, b + n]; }, [0, 0]);
const trialModels = (info) => info.models || info.made_from.filter((id) => id.startsWith("models/"));
const openTrial = () => (ofKind("trials").find(([, info]) => info.state === "open") || [])[0];

SCREENS.trials = {
  name: () => L("Trials", "Испытания"),
  lead: () => L("How many attempts succeed in each condition.", "Сколько попыток удаётся в каждом условии."),
  explain: () => {
    const works = mainModel(), [s, n] = marked(works);
    return {
      what: L("A trial is a plan of attempts fixed before the start: conditions, how many attempts and the threshold. Two models go through one plan in mixed order.", "Испытание это план попыток, закреплённый до начала: условия, число попыток и порог. Две модели проходят один план вперемешку."),
      why: L("A few lucky attempts prove little. If you move the threshold afterwards, you fit the answer to the wish. Mixed order spreads changes of light and heat between both models.", "Несколько удачных попыток мало что доказывают. Если двигать порог потом, ответ подгоняется под желание. Порядок вперемешку делит изменения света и нагрев моторов между обеими моделями."),
      example: n > 0 && L(`${recordName(works)} did ${s} of ${n}, that is ${pct(s / n)}. With so many attempts its true success rate may be anywhere within ${percentRange(s, n)}.`, `${recordName(works)} справилась ${s} из ${n}, это ${pct(s / n)}. При таком числе попыток настоящая доля успеха может быть любой в пределах ${percentRange(s, n)}.`),
    };
  },
};

const OWN_REASONS = () => Object.fromEntries(projectNow().reasons.map((one) => [one.id, () => one.name]));
const REASONS = () => ({
  reach: () => L("Did not reach the object", "Не дошла до предмета"), closed: () => L("Closed the gripper past the object", "Закрыла захват мимо предмета"),
  dropped: () => L("Dropped it on the way", "Уронила по пути"), box: () => L("Missed the goal", "Не попала в цель"), stood: () => L("Stood still", "Остановилась"),
  danger: () => L("Dangerous movement", "Опасное движение"), ...OWN_REASONS(), other: () => L("Other", "Другое"),
});
const reasonName = (id) => (REASONS()[id] || (() => id))();
const ReasonChoice = ({ value, onChange }) => html`<label class="stack" style="gap:4px">${L("Reason, if it failed", "Причина, если не вышло")}<select value=${value} onChange=${(e) => onChange(e.target.value)}>${Object.keys(REASONS()).map((r) => html`<option value=${r} selected=${r === value}>${reasonName(r)}</option>`)}</select></label>`;
const Result = ({ success }) => html`<span class="row" style="display:inline-flex;gap:6px"><${Icon} name=${success ? "good" : "bad"} />${success ? L("success", "успех") : L("failure", "неудача")}</span>`;
const MarkHistory = ({ marks }) => marks && marks.length > 1 && html`<div class="muted small">${L("History of the mark", "История отметки")}: ${marks.map((m) => (m.success ? L("success", "успех") : L("failure", "неудача"))).join(" → ")}</div>`;

function changeMark(trial, number) {
  const { success } = markOf(attemptsOf(Link.program.records[trial])[number]), choice = { reason: "closed" };
  const save = async (value) => { update({ dialog: null }); if (await tell("mark_change", { trial, number, success: value, reason: value ? null : choice.reason })) say(L("Changed. The old mark is kept in the history.", "Исправлено. Прежняя отметка осталась в истории.")); };
  const body = () => html`<p>${recordName(trial)}, ${L("attempt", "попытка")} ${number + 1}. ${L("Now it says", "Сейчас стоит")} <b>${success ? L("success", "успех") : L("failure", "неудача")}</b>. ${L("The old mark stays in the history of the attempt.", "Прежняя отметка останется в истории попытки.")}</p><${ReasonChoice} value=${choice.reason} onChange=${(r) => { choice.reason = r; update(); }} />`;
  ask({ title: L("Change the mark?", "Изменить отметку?"), body, actions: [[L("Cancel", "Отмена")], [success ? L("Change to failure", "Исправить на неудачу") : L("Only write down the reason", "Только записать причину"), () => save(false), success], ...(success ? [] : [[L("Change to success", "Исправить на успех"), () => save(true), true]])] });
}

function Interval({ success, total, threshold }) {
  const [lo, hi] = Logic.wilson(success, total);
  return html`<div class="range" role="img" aria-label=${`${outOf(success, total)}, ${percentRange(success, total)}`}><i style=${{ left: `${lo * 100}%`, width: `${(hi - lo) * 100}%` }}></i>${threshold && html`<u style=${{ left: `${threshold}%` }}></u>`}${total > 0 && html`<b style=${{ left: `${success / total * 100}%` }}></b>`}</div>`;
}
// The trial goes to the trash with the recordings of its attempts, one press brings all of it back.
const deleteTrial = (id) => {
  const info = Link.program.records[id];
  ask({
    title: L(`Delete ${recordName(id).toLowerCase()}?`, `Удалить ${recordName(id).toLowerCase()}?`),
    body: html`<div class="stack"><p>${L("The trial and the recordings of its attempts go to the trash. You can bring them back until you empty it.", "Испытание и записи его попыток уйдут в корзину. Пока ты её не очистишь, их можно вернуть.")}</p>
      ${!info.virtual && info.attempts.some(markOf) && html`<p>${L("Do not delete a trial only because the model failed: then the model looks better than it is.", "Не удаляй испытание только потому, что модель не справилась: иначе она покажется лучше, чем есть.")}</p>`}</div>`,
    actions: [[L("Cancel", "Отмена")], [L("Delete", "Удалить"), () => removeTrial(id), true]],
  });
};
// An attempt that has just been stopped is saved first, that takes a moment.
const attemptSaved = async () => { for (let i = 0; i < 200 && (Link.drive.running || (Link.live && Link.live.drive)); i++) await new Promise((done) => setTimeout(done, 100)); };
const removeTrial = async (id) => {
  update({ dialog: null });
  await attemptSaved();
  const answer = await Link.tell("trial_delete", { trial: id });
  if (refused(answer)) return;
  update({ trial: null, attempt: 0, verdict: null });
  go("trials", "history");
  say(L(`${recordName(id)} is in the trash.`, `${recordName(id)} в корзине.`), async () => { for (const file of [...answer.also, answer.trash]) if (!await tell("trash_return", { file })) return; });
};
// First the arm stands still, then the question comes.
const stopTrial = async (id) => {
  if (Link.live && Link.live.source) await Drive.finish();
  await attemptSaved();
  const info = Link.program.records[id];
  if (!info || info.state !== "open") return;
  const marked = info.attempts.filter(markOf).length, end = async () => {
    update({ dialog: null });
    if (info.attempts.length > marked && !await tell("trial_void", { trial: id })) return;
    if (await tell("trial_end", { trial: id })) go("trials", "history");
  };
  ask({
    title: L("Stop the trial?", "Остановить испытание?"),
    body: html`<div class="stack"><p>${L(`Marked attempts: ${marked} of ${info.plan.length}.`, `Отмечено попыток: ${marked} из ${info.plan.length}.`)}</p>
      <p><b>${L("Delete:", "Удалить:")}</b> ${L("the trial and the recordings of its attempts go to the trash, you can bring them back.", "испытание и записи его попыток уйдут в корзину, их можно вернуть.")}</p>
      ${marked > 0 && html`<p><b>${L("End and keep:", "Закончить и сохранить:")}</b> ${L("the marked attempts stay in the results with the note “ended early”.", "отмеченные попытки останутся в результатах с пометкой «закончено раньше».")}</p>`}</div>`,
    actions: [[L("Go on with the trial", "Продолжить испытание")], ...(marked ? [[L("End and keep", "Закончить и сохранить"), end]] : []), [L("Delete the trial", "Удалить испытание"), () => removeTrial(id), true]],
  });
};
const cellOf = ([s, n]) => (n ? outOf(s, n) : html`<span class="muted">—</span>`);
const TrialTabs = () => html`<${Tabs} page="trials" items=${[["history", L("Results", "Результаты")], ["new", openTrial() ? L("Trial now", "Идёт испытание") : L("New trial", "Новое испытание")]]} />`;

// All real attempts of one model by conditions, from every trial together.
function ByConditions({ model }) {
  const trials = ofKind("trials").filter(([, info]) => !info.virtual && trialModels(info).includes(model) && countOf(info, model)[1]).reverse(), shown = trials.slice(-3);
  const sum = (c) => trials.reduce(([a, b], [, info]) => { const [s, n] = countOf(info, model, c); return [a + s, b + n]; }, [0, 0]), used = Object.keys(conditions()).filter((c) => sum(c)[1]);
  if (!trials.length) return html`<${Card} title=${recordName(model)}><p class="muted">${L("No attempts with the real arm yet.", "Попыток с настоящей рукой ещё нет.")}</p><//>`;
  return html`<${Card} title=${L(`${recordName(model)} by conditions`, `${recordName(model)} по условиям`)}>
    <table class="tight"><thead><tr><th>${L("Condition", "Условие")}</th>${shown.map(([id]) => html`<th class="r">${recordName(id)}</th>`)}<th class="r">${L("Together", "Вместе")}</th><th class="r">${L("True rate may be", "Настоящая доля может быть")}</th></tr></thead><tbody>
      ${[...used, null].map((c) => html`<tr><td>${c ? conditionName(c) : html`<b>${L("All", "Всего")}</b>`}</td>${shown.map(([, info]) => html`<td class="r">${cellOf(countOf(info, model, c || undefined))}</td>`)}<td class="r"><b>${cellOf(sum(c || undefined))}</b></td><td class="r muted">${percentRange(...sum(c || undefined))}</td></tr>`)}</tbody></table>
    ${used.some((c) => sum(c)[1] === 1) && html`<p class="muted small" style="margin-top:8px">${L("One attempt per condition says very little: 0 of 1 does not prove that the model never manages it.", "Одна попытка на условие почти ничего не говорит: 0 из 1 не доказывает, что модель никогда не справится.")}</p>`}<//>`;
}

// An attempt from a copied project may be a clip of a phone, the program itself records both cameras.
function AttemptCard({ trial, number }) {
  const info = Link.program.records[trial], a = attemptsOf(info)[number], video = useRef(), mark = markOf(a);
  useEffect(() => { if (video.current) video.current.currentTime = a.from + .01; }, [trial, number]);
  return html`<${Card} title=${`${recordName(trial)}, ${L("attempt", "попытка")} ${number + 1}`} right=${mark && html`<${Result} success=${mark.success} />`}>
    ${a.launch ? (Link.program.records[a.launch] ? html`<${EpisodePlayer} source=${a.launch} />` : html`<div class="note">${L("The recording of this attempt is not here any more.", "Записи этой попытки здесь больше нет.")}</div>`)
      : html`<div class="photo"><video ref=${video} key=${trial} src=${Link.media(`${trial}/video.mp4`)} controls muted playsinline preload="metadata" onLoadedMetadata=${(e) => { e.target.currentTime = a.from + .01; }} onTimeUpdate=${(e) => { if (e.target.currentTime > a.to) e.target.pause(); }}></video></div>`}
    <div class="kv" style="margin:10px 0;font-size:16px"><span>${L("Condition", "Условие")}</span><b>${conditionName(a.condition)}</b>${a.to && html`<span>${L("Length of the clip", "Длина отрывка")}</span><b>${seconds(a.to - a.from)}</b>`}${a.launch && Link.program.records[a.launch] && html`<span>${L("How it ended", "Чем закончилась")}</span><b>${endedText(Link.program.records[a.launch].facts)}</b>`}
      ${a.grasps > 0 && html`<span>${L("Grasped", "Схватила")}</span><b>${a.grasps === 1 ? L("at the first try", "с первого раза") : L("at the second try", "со второго раза")}</b>`}${mark && !mark.success && html`<span>${L("Reason", "Причина")}</span><b>${mark.reason ? reasonName(mark.reason) : L("not written down", "не записана")}</b>`}</div>
    <${MarkHistory} marks=${a.marks} />
    ${mark && html`<div class="row wrap" style="margin-top:10px"><${Btn} kind="small" onClick=${() => changeMark(trial, number)}>${L("Change the mark", "Исправить отметку")}<//></div>`}
    <//>`;
}

function Results() {
  const trials = ofKind("trials"), id = Link.program.records[S.trial] ? S.trial : trials.length ? trials[0][0] : null, info = Link.program.records[id];
  const main = { label: openTrial() ? L("Go on with the trial", "Продолжить испытание") : L("Plan a new trial", "Составить новое испытание"), onClick: () => go("trials", "new") };
  if (!info) return html`<${Screen} id="trials" main=${main}><${TrialTabs} /><div class="note">${L("There are no trials yet.", "Испытаний ещё нет.")}</div><//>`;
  const list = attemptsOf(info), number = Logic.clamp(S.attempt, 0, Math.max(0, list.length - 1));
  return html`<${Screen} id="trials" main=${main} hint=${""}>
    <${TrialTabs} />
    ${mainModel() && html`<${ByConditions} model=${mainModel()} />`}
    <${Card} title=${L("Trials", "Испытания")}><table class="tight"><thead><tr><th>${L("Trial", "Испытание")}</th><th>${L("When", "Когда")}</th><th>${L("Result", "Итог")}</th><th></th></tr></thead><tbody>
      ${trials.map(([one, t]) => html`<tr key=${one} class=${`pick ${one === id ? "on" : ""}`} onClick=${() => update({ trial: one, attempt: 0 })}><td class="nowrap"><button type="button" class="link">${recordName(one)}</button></td><td class="nowrap muted">${day(t.made)}</td><td>${t.state === "open" ? L("not over yet", "ещё идёт") : trialModels(t).map((m) => `${recordName(m)}: ${outOf(...countOf(t, m))}`).join(", ")}</td><td>${t.virtual && html`<${VirtualTag} />`}${t.state === "ended" && html` <${Tag} tone="warn">${L("ended early", "закончено раньше")}<//>`}</td></tr>`)}</tbody></table><//>
    ${info.plan && info.state !== "open" && html`<${TrialResult} key=${id} id=${id} />`}
    ${list.length > 0 && info.state !== "open" && html`<div class="grid record">
      <${Card} title=${L("Attempts", "Попытки")}><div class="attempts"><table class="tight"><thead><tr><th>№</th><th>${L("Condition", "Условие")}</th>${info.plan && html`<th>${L("Model", "Модель")}</th>`}<th>${L("Result", "Итог")}</th></tr></thead><tbody>
        ${list.map((a, i) => html`<tr class=${`pick ${i === number ? "on" : ""}`} onClick=${() => update({ attempt: i })}><td><button type="button" class="link">${i + 1}</button></td><td>${conditionName(a.condition)}</td>${info.plan && html`<td class="nowrap">${recordName(a.model)}</td>`}<td>${markOf(a) && html`<${Result} success=${markOf(a).success} />`}</td></tr>`)}</tbody></table></div>
        ${info.void && info.void.length > 0 && html`<p class="muted small" style="margin-top:8px">${L(`Repeated because of something else: ${info.void.length}.`, `Повторено из-за посторонней помехи: ${info.void.length}.`)}</p>`}<//>
      <${AttemptCard} key=${`${id}/${number}`} trial=${id} number=${number} /></div>`}<//>`;
}

function TrialResult({ id }) {
  const info = Link.program.records[id], models = info.models, both = models.length > 1, all = models.map((m) => countOf(info, m)), [a, b] = all, rate = ([s, n]) => (n ? s / n : 0);
  const best = both && rate(b) > rate(a) ? 1 : 0, chance = both && a[1] && b[1] ? Logic.fisher(...a, ...b) : null, sure = chance !== null && chance < .05, need = both ? Logic.attemptsNeeded(rate(a), rate(b)) : Infinity;
  return html`<${Card} title=${`${recordName(id)}: ${models.map(recordName).join(L(" and ", " и "))}`} right=${html`<${Btn} kind="small" onClick=${() => deleteTrial(id)}>${L("Delete…", "Удалить…")}<//>`}>
      ${info.state === "ended" && html`<div class="note warn" style="margin-bottom:10px">${L(`The plan was not finished: ${info.attempts.length} of ${info.plan.length} attempts.`, `План не выполнен до конца: ${info.attempts.length} попыток из ${info.plan.length}.`)}</div>`}
      <table><thead><tr><th>${L("Condition", "Условие")}</th>${models.map((m) => html`<th class="r">${recordName(m)}</th>`)}</tr></thead><tbody>
        ${info.conditions.map((c) => html`<tr><td>${conditionName(c)}</td>${models.map((m) => html`<td class="r">${cellOf(countOf(info, m, c))}</td>`)}</tr>`)}
        <tr><td><b>${L("All", "Всего")}</b></td>${all.map((n) => html`<td class="r"><b>${cellOf(n)}</b></td>`)}</tr></tbody></table>
      <div class="intervals">${models.map((m, i) => html`<span>${recordName(m)}</span><${Interval} success=${all[i][0]} total=${all[i][1]} threshold=${info.threshold} /><span class="num small">${percentRange(...all[i])}</span>`)}<span></span><div class="row between small muted"><span>0</span><span>50</span><span>${pct(1)}</span></div><span></span></div>
      <p class="muted small">${L("Dot: what was measured. Bar: where the true rate may be. Dashed line: your threshold.", "Точка: что измерено. Полоса: где может быть настоящая доля. Пунктир: твой порог.")}</p>
      ${models.map((m, i) => { const passed = all[i][1] > 0 && rate(all[i]) * 100 >= info.threshold; return html`<p class="row" style="align-items:flex-start"><${Icon} name=${passed ? "good" : "bad"} /><span>${recordName(m)}: ${outOf(...all[i])}, ${pct(rate(all[i]))}. ${passed ? L(`This reaches the ${info.threshold}% set before the start.`, `Это не ниже порога ${info.threshold} %, заданного до начала.`) : L(`This is below the ${info.threshold}% set before the start.`, `Это ниже порога ${info.threshold} %, заданного до начала.`)}</span></p>`; })}
      ${chance !== null && html`<p class="row" style="align-items:flex-start;margin-top:6px"><${Icon} name=${sure ? "good" : "warn"} /><span>${L(`If the models were equal, a difference this large would come by chance in about ${chance < .01 ? "1 of 100 trials or less" : `${fmt(chance * 100)} of 100 trials`}.`, `Если бы модели были равны, такая разница получалась бы случайно ${chance < .01 ? "не чаще 1 раза" : `примерно ${fmt(chance * 100)} раз`} на 100 испытаний.`)} <b>${sure ? L(`${recordName(models[best])} is better in this plan.`, `В этом плане лучше ${recordName(models[best]).toLowerCase()}.`) : L("The difference may be chance.", "Разница может быть случайной.")}</b>${!sure && Number.isFinite(need) ? ` ${L(`To see it, about ${fmt(need)} attempts with each model are needed.`, `Чтобы её увидеть, нужно около ${fmt(need)} попыток с каждой моделью.`)}` : ""}</span></p>`}
      ${info.virtual && html`<div class="note" style="margin-top:10px"><${VirtualTag} /> ${L("A trial with the virtual arm proves nothing about the real one.", "Испытание с виртуальной рукой ничего не доказывает про настоящую.")}</div>`}<//>`;
}

function PlanTrial() {
  const live = useLive(), { limits } = Link.drive, models = ofKind("models").filter(([id]) => canRun(id)).map(([id]) => id), working = mainModel(), t = S.plannedTrial || { conditions: ["usual"], per: 5, threshold: 80, first: working, second: "" };
  const set = (patch) => update({ plannedTrial: { ...t, ...patch } }), chosen = [t.first, t.second].filter((id, i, all) => models.includes(id) && all.indexOf(id) === i), each = t.per * t.conditions.length;
  const fresh = chosen.filter(isNew), wrong = chosen.filter((id) => !fits(id)), settings = { ...Link.drive.settings, ...t.settings }, setRun = (patch) => set({ settings: { ...t.settings, ...patch } });
  const usual = [...new Set(["usual", ...Link.program.settings.plan.wanted])], others = Object.keys(conditions()).filter((c) => !usual.includes(c)), [s, n] = marked(chosen[0]), p = n ? s / n : null, need = p !== null && p < .9 ? Logic.attemptsNeeded(p, .9) : null;
  const box = (c) => html`<label class="row" key=${c}><input type="checkbox" checked=${t.conditions.includes(c)} onChange=${(e) => set({ conditions: Object.keys(conditions()).filter((x) => (x === c ? e.target.checked : t.conditions.includes(x))) })} /><span>${conditionName(c)}</span></label>`;
  const start = async () => { const answer = await Link.tell("trial_new", { conditions: t.conditions, per: t.per, threshold: t.threshold, models: chosen, settings }); if (!refused(answer)) update({ trial: answer.id, attempt: 0 }); };
  if (!models.length) return html`<${NoModel} id="trials"><${TrialTabs} /><//>`;
  return html`<${Screen} id="trials" main=${{ label: L("Fix the plan and start", "Закрепить план и начать"), onClick: start, disabled: !live || !t.conditions.length || !chosen.length || fresh.length > 0 || wrong.length > 0 }} hint=${fresh.length || wrong.length ? L("The trial cannot start yet. The reason is written at the top.", "Начать испытание пока нельзя. Причина написана наверху.") : !t.conditions.length ? L("Choose at least one condition.", "Выбери хотя бы одно условие.") : L("After the start the conditions, the number and the threshold cannot be changed.", "После начала условия, число попыток и порог уже не изменить.")}>
    <${TrialTabs} />
    ${live && live.arm === "virtual" && html`<div class="note warn row between"><span><b>${L("The virtual arm is chosen.", "Сейчас выбрана виртуальная рука.")}</b> ${L("Here you can only practise: a result with the virtual arm says nothing about the real one.", "На ней можно только потренироваться: результат виртуальной руки ничего не говорит о настоящей.")}</span><${Btn} kind="small" disabled=${Boolean(live.source)} why=${whyNot()} onClick=${() => chooseArm("real")}>${L("To the real arm", "Перейти на настоящую")}<//></div>`}
    <${Fold} title=${L("How a trial goes", "Как проходит испытание")} open=${!ofKind("trials").some(([, info]) => info.plan && !info.virtual)}><ol class="howto">
      <li>${L("Choose the model and the conditions, then fix the plan. If you compare two models, the program mixes their attempts and does not say which one leads.", "Выбери модель и условия и закрепи план. Если сравниваешь две модели, программа перемешает их попытки и не скажет, какая ведёт руку.")}</li>
      <li>${L("For every attempt put the things as the picture shows and start. The model leads the arm by itself, do not help it.", "Перед каждой попыткой поставь предметы как на снимке и нажми «Предметы стоят, начать». Модель ведёт руку сама, не помогай ей.")}</li>
      <li>${L("Mark the attempt: “Success” if the task is done, otherwise what went wrong. If you had to press STOP because of the model, that is a failure too. If the mistake was yours, press “Repeat the attempt”: it is not counted.", "Отметь попытку: «Успех», если задача выполнена, иначе что пошло не так. Если пришлось нажать СТОП из-за модели, это тоже неудача. Если ошибка была твоя, нажми «Повторить попытку»: она не считается.")}</li>
      <li>${L("After the last attempt you see how often each model succeeded and whether the difference can be chance.", "После последней попытки увидишь, сколько раз справилась каждая модель и может ли разница быть случайной.")}</li></ol><//>
    ${wrong.length > 0 && html`<div class="note bad">${wrong.map(recordName).join(", ")}: ${L("trained with another calibration, so it cannot lead the arm now.", "обучена с другой калибровкой, поэтому сейчас вести руку не может.")}</div>`}
    ${fresh.length > 0 && html`<div class="note warn row between"><span>${fresh.map(recordName).join(", ")}: ${L(`let it run once slowly before the trial, at least ${Link.drive.counts} s without a STOP.`, `перед испытанием запусти её один раз медленно, хотя бы на ${Link.drive.counts} с без СТОП.`)}</span><${Btn} kind="small" onClick=${() => { S.runModel = fresh[0]; go("run", "now"); }}>${L("Open “Run”", "Открыть «Работу»")}<//></div>`}
    <div class="grid pair">
      <div class="stack" style="gap:14px"><${Card} title=${L("What is tested", "Что испытывается")}>
        <${Choice} name=${L("Model", "Модель")} value=${t.first} items=${models.map((id) => [id, recordName(id)])} onChange=${(first) => set({ first })} />
        <${Choice} name=${L("Compare with", "Сравнить с")} value=${t.second} items=${[["", L("nothing", "ни с чем")], ...models.filter((id) => id !== t.first).map((id) => [id, recordName(id)])]} onChange=${(second) => set({ second })} affects=${L("Both go through the same plan in mixed order.", "Обе проходят один план вперемешку.")} />
        <div class="stack" style="margin-top:12px;gap:7px"><b>${L("Conditions", "Условия")}</b>${usual.map(box)}<${More} label=${L("Other conditions", "Другие условия")}><div class="stack">${others.map(box)}</div><//></div><//>
        ${chosen.length > 1 && html`<div class="note"><b>${L("Why mixed.", "Почему вперемешку.")}</b> ${L("Attempts of both models alternate at random, so evening light and warm motors touch both equally. Which model leads is hidden until you mark the attempt: expectations do not affect the mark.", "Попытки обеих моделей идут в случайном порядке, поэтому вечерний свет и тёплые моторы одинаково касаются обеих. Какая модель ведёт руку, скрыто до твоей отметки: ожидания на неё не влияют.")}</div>`}
      </div>
      <div class="stack" style="gap:14px"><${Card} title=${L("How many attempts", "Сколько попыток")}>
        <${Setting} name=${L("Attempts for each condition", "Попыток на каждое условие")} value=${t.per} onChange=${(per) => set({ per })} min=${1} max=${20} start=${5} unitName="" affects=${L("More attempts give a narrower interval, but take longer.", "Чем больше попыток, тем уже интервал, но дольше испытание.")} />
        <${Setting} name=${L("Threshold of success", "Порог приёмки")} value=${t.threshold} onChange=${(threshold) => set({ threshold })} min=${50} max=${100} step=${5} start=${80} unitName="%" affects=${L("The share of successful attempts from which you accept the model.", "Доля удачных попыток, начиная с которой ты принимаешь модель.")} />
        <${More}>${[["speed", L("Speed", "Скорость"), 10, 50, "%", L("The same for every attempt. 100% is the speed of your recordings.", "Одна для всех попыток. 100 % это скорость твоих записей.")], ["every", L("Actions before looking again", "Действий до нового взгляда"), 5, 100, "", L("The same for every attempt.", "Одинаково для всех попыток.")], ["seconds", L("Longest attempt", "Наибольшая длительность попытки"), 5, 30, L("s", "с"), endsText(settings)]].map(([key, name, step, start, unitName, affects]) =>
          html`<${Setting} name=${name} value=${settings[key]} onChange=${(v) => setRun({ [key]: v })} min=${limits[key][0]} max=${limits[key][1]} step=${step} start=${start} unitName=${unitName} affects=${affects} />`)}<//>
        <//>
        <${Card} title=${L("What comes out", "Что получится")}>
          <div class="grid g2"><${Stat} label=${L("Attempts in all", "Всего попыток")}>${fmt(each * chosen.length)}<//><${Stat} label=${L("For each model", "На каждую модель")}>${fmt(each)}<//></div>
          ${each > 0 && html`<p class="muted" style="margin-top:10px">${L(`Speed ${settings.speed}%: an attempt lasts ${fmt(endsAfter(settings))} s at most, all of them ${minutes(endsAfter(settings) * each * chosen.length)} at most. The time for placing the objects comes on top.`, `Скорость ${settings.speed} %: попытка длится не дольше ${fmt(endsAfter(settings))} с, все вместе не дольше ${minutes(endsAfter(settings) * each * chosen.length)}. Время на расстановку предметов сверх этого.`)}</p>`}
          ${each > 0 && html`<div class="note" style="margin-top:12px"><b>${L("How exact will it be?", "Насколько точно получится?")}</b> ${L(`If ${Math.round(each * .8)} of ${each} succeed, the true rate may still be ${percentRange(Math.round(each * .8), each)}.`, `Если удадутся ${Math.round(each * .8)} из ${each}, настоящая доля всё ещё может быть ${percentRange(Math.round(each * .8), each)}.`)}</div>`}
          ${chosen.length > 1 && need && html`<div class=${`note ${each >= need ? "good" : "warn"}`} style="margin-top:12px"><b>${L("Is it enough?", "Хватит ли попыток?")}</b> ${L(`To notice a growth from ${pct(p)} to 90%, about ${need} attempts with each model are needed.`, `Чтобы заметить рост с ${pct(p)} до 90 %, нужно около ${need} попыток с каждой моделью.`)} <${Tag} tone="forecast">${L("forecast", "прогноз")}<//>${each < need ? html`<div>${L("With this plan only a large difference will be visible.", "Такой план покажет только большую разницу.")}</div>` : ""}</div>`}<//>
      </div>
    </div><//>`;
}

// Was it a success? One press marks the attempt, a failure at once with its reason. While the model leads, the same press ends the attempt.
const verdicts = () => [null, ...Object.keys(REASONS())];      // keys 1 to 8, the others are pressed with the mouse
const Verdict = ({ onMark, disabled, stops }) => html`<div class="stack">
  <button type="button" class="btn big yes" data-stops=${stops || undefined} disabled=${disabled} title=${disabled ? L("The mark is being saved.", "Отметка сохраняется.") : ""} onClick=${() => onMark(null)}>${L("Success", "Успех")} <kbd>1</kbd></button>
  <b>${L("Failure, because it:", "Неудача, потому что:")}</b>
  <div class="grid g2 reasons">${verdicts().slice(1).map((reason, i) => html`<button type="button" class="btn" data-reason=${reason} data-stops=${stops || undefined} disabled=${disabled} title=${disabled ? L("The mark is being saved.", "Отметка сохраняется.") : ""} onClick=${() => onMark(reason)}>${reasonName(reason)} ${i < 7 && html`<kbd>${i + 2}</kbd>`}</button>`)}</div></div>`;

const AGAIN = "again";      // the attempt is not counted and is made once more
function RunTrial({ id }) {
  const live = useLive(), info = Link.program.records[id], loaded = useModels(info.models), [sent, setSent] = useState(false), done = info.attempts, last = done[done.length - 1], waits = last && !markOf(last), drive = live && live.drive, saving = !drive && Link.drive.running;
  const at = waits ? done.length - 1 : done.length, step = info.plan[at], before = waits ? done[at - 1] : last, n = done.slice(0, at).filter((a) => a.condition === step.condition && a.model === step.model).length, other = live && info.virtual !== (live.arm === "virtual");
  const send = async (cmd, params) => { if (sent) return; setSent(true); await tell(cmd, { trial: id, ...params }); setSent(false); };
  const mark = (reason) => send("trial_mark", { success: reason === null, reason }), pending = S.verdict && S.verdict.trial === id;
  // While the model leads, the answer waits until the attempt is over and saved.
  const decide = async (reason) => {
    if (pending) return;
    if (waits) return reason === AGAIN ? send("trial_void") : mark(reason);
    if (!drive) return;
    const verdict = { trial: id, number: at, reason };
    update({ verdict });
    setTimeout(() => { if (S.verdict === verdict) update({ verdict: null }); }, 30000);      // the attempt was not saved
    if (!await Drive.finish()) update({ verdict: null });
  };
  useEffect(() => { if (pending && waits && S.verdict.number === at) { const { reason } = S.verdict; update({ verdict: null }); if (reason === AGAIN) send("trial_void"); else mark(reason); } }, [pending, waits]);
  const decided = useRef();
  decided.current = decide;
  useEffect(() => {      // these keys only end and mark an attempt, none of them starts the arm
    const key = (e) => { const which = /^(Digit|Numpad)([1-8])$/.exec(e.code); if (which && !e.repeat && !typing(e) && !S.dialog && !S.explain) decided.current(verdicts()[which[2] - 1]); };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  const main = waits || saving || pending ? null : drive ? { label: L("The attempt is over", "Попытка закончена"), onClick: Drive.finish, stops: true } : !live || !live.power ? { label: L("Turn the motors on", "Включить моторы"), onClick: powerOn, disabled: !position() || other }
    : live.source ? { label: L("Stop here", "Остановиться здесь"), onClick: Drive.finish, stops: true } : !atStart(step.model) ? { label: L("To the start pose", "В начальную позу"), onClick: () => toTheStart(step.model), disabled: !canStart() } : { label: L("Objects are in place, start", "Предметы стоят, начать"), onClick: () => send("trial_start"), disabled: !canStart() || !loaded || other };
  const again = () => ask({ title: L("Repeat the previous attempt?", "Повторить предыдущую попытку?"), body: html`<p>${L("Its mark will not be counted, and the attempt is made once more. Do so only if the mistake was yours, not the model's.", "Её отметка не будет считаться, а попытка пройдёт заново. Делай так, только если ошибка была твоя, а не модели.")}</p>`, actions: [[L("Cancel", "Отмена")], [L("Repeat", "Повторить"), () => { update({ dialog: null }); send("trial_void", { number: at - 1 }); }, true]] });
  const hint = pending || saving ? "" : waits ? L("Mark the attempt. If the mistake was yours, repeat it: it is not counted.", "Отметь попытку. Если ошибка была твоя, повтори её: она не считается.") : drive ? L("Do not help the arm. If the movement is dangerous, press STOP.", "Не помогай руке. Если движение опасное, нажми СТОП.") : live && live.stopped ? stoppedHint() : !loaded ? whyNoModel() : !live || !live.power ? offHint() : !atStart() ? L("Take the objects away from under the arm. It goes to the pose where the episodes begin.", "Убери предметы из-под руки. Она встанет в позу, с которой начинаются эпизоды.") : L("Place the objects as in the picture, then start.", "Поставь предметы, как на картинке, потом начинай.");
  return html`<${Screen} id="trials" main=${main} hint=${hint} more=${html`<${Btn} stops=${Boolean(live && live.source)} onClick=${() => stopTrial(id)}>${L("Stop the trial…", "Остановить испытание…")}<//>${(drive || waits) && !pending && html`<${Btn} stops=${Boolean(drive)} disabled=${sent} onClick=${() => decide(AGAIN)}>${L("Repeat the attempt", "Повторить попытку")}<//>`}`}>
    <${TrialTabs} />
    ${other && html`<div class="note bad">${fill(Link.texts.refusals.trial_other_arm)}</div>`}
    <${TrialNow} live=${live} info=${info} at=${at} drive=${drive} waits=${waits && !pending} saving=${saving || pending} loaded=${loaded} last=${last} />
    <${ModelProblem} ids=${info.models} />
    <div class="grid record">
      <${Card}><${Placement} cell=${step.condition} live=${live} />${!drive && !waits && !saving && !pending && html`<${HowTo} cell=${step.condition} />`}<//>
      <${Card} title=${waits || drive || pending ? L("Is the task done?", "Задача выполнена?") : L("The trial", "Испытание")} right=${html`<span class="muted small">${info.virtual && html`<${VirtualTag} /> `}${L(`marked ${done.filter(markOf).length} of ${info.plan.length}`, `отмечено ${done.filter(markOf).length} из ${info.plan.length}`)}</span>`}>
        <div class="stack">
          ${!waits && !drive && !pending && html`<${Progress} value=${done.filter(markOf).length / info.plan.length} label=${L("Progress of the trial", "Ход испытания")} />`}
          ${waits || drive || pending ? html`<${Verdict} onMark=${decide} disabled=${sent || pending} stops=${Boolean(drive)} />
              ${waits && !pending && html`<p class="muted small">${L("How it ended", "Чем закончилась")}: ${Link.program.records[last.launch] ? endedText(Link.program.records[last.launch].facts) : "—"}.</p>`}`
            : html`<div class="kv" style="font-size:17px;gap:6px 12px"><span>${L("Condition", "Условие")}</span><b>${conditionName(step.condition)}</b><span>${L("Model", "Модель")}</span><b>${info.models.length > 1 ? L("hidden until the mark", "скрыта до отметки") : recordName(info.models[0])}</b><span>${L("Threshold of success", "Порог приёмки")}</span><b>${pct(info.threshold / 100)}</b></div>
              ${before && html`<div class="note">${L("Previous attempt", "Предыдущая попытка")}: <b>${recordName(before.model)}</b>, <${Result} success=${markOf(before).success} />${!live?.source && html` <button type="button" class="link" disabled=${sent} onClick=${again}>${L("Repeat it…", "Повторить её…")}</button>`}</div>`}`}
        </div><//>
    </div><//>`;
}

// The line on top: what happens now with this attempt.
function TrialNow({ live, info, at, drive, waits, saving, loaded, last }) {
  const step = info.plan[at], which = `${L(`Attempt ${at + 1} of ${info.plan.length}`, `Попытка ${at + 1} из ${info.plan.length}`)} · ${conditionName(step.condition)}`;
  if (drive) return html`<${Now} tone="busy" value=${Math.floor(drive.second)} part=${Math.min(1, drive.second / drive.longest)} title=${html`<i class="live"></i>${L("The model leads", "Ведёт модель")}`} note=${html`${which}<br />${L(`Stops by itself after ${fmt(drive.longest)} s`, `Остановится сама через ${fmt(drive.longest)} с`)}`} />`;
  if (saving) return html`<${Now} title=${L("Saving the recording…", "Запись сохраняется…")} note=${which} />`;
  if (waits) return html`<${Now} tone="warn" title=${L("Is the task done?", "Задача выполнена?")} note=${`${which} · ${Link.program.records[last.launch] ? endedText(Link.program.records[last.launch].facts) : ""}`} />`;
  if (!live || missing() || !position()) return html`<${Now} title=${missingText()} note=${missing() ? problemText(missing(), "fix") : offHint()} />`;
  if (live.stopped) return html`<${Now} tone="bad" title=${L("The arm has stopped", "Рука остановлена")} note=${reasonText(live.stopped)} />`;
  if (Link.trainer && Link.trainer.running) return html`<${Now} tone="warn" title=${L("A training uses the graphics card", "Видеокарту занимает обучение")} note=${L("A model can lead the arm when it is over or stopped.", "Модель сможет вести руку, когда оно закончится или остановится.")} />`;
  if (!loaded) return html`<${Now} tone=${Link.drive.problem ? "bad" : "idle"} title=${Link.drive.problem ? L("The model did not load", "Модель не загрузилась") : L("The model is being loaded…", "Модель загружается…")} note=${which} />`;
  if (!live.power) return html`<${Now} title=${L("The motors are off", "Моторы выключены")} note=${which} />`;
  if (live.source) return html`<${Now} tone="warn" title=${SOURCES[live.source]()} note=${which} />`;
  if (!atStart(step.model)) return html`<${Now} tone="warn" title=${L("First to the start pose", "Сначала в начальную позу")} note=${which} />`;
  return html`<${Now} tone="good" title=${L("Place the objects and start", "Поставь предметы и начинай")} note=${which} />`;
}

SCREENS.trials.view = () => {
  const open = openTrial();
  useEffect(() => { if (S.follows && !open && S.tab.trials === "new") { S.trial = S.follows; go("trials", "history"); } S.follows = open; }, [open]);
  if (!Link.drive) return html`<${NotReady} id="trials" />`;
  if ((S.tab.trials || "history") === "history") return html`<${Results} key="history" />`;
  return open ? html`<${RunTrial} key="run" id=${open} />` : html`<${PlanTrial} key="plan" />`;
};
