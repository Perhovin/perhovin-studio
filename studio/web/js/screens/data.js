SCREENS.data = {
  name: () => L("Data", "Данные"),
  lead: () => L("Five steps in order. Every change becomes a new version, the original stays.", "Пять шагов по порядку. Каждая правка станет новой версией, оригинал останется."),
  explain: () => ({
    what: L("Preparation in a fixed order: clean, check the coverage, split by episodes, take normalization from the training part, change pictures of the training part only.", "Подготовка в строгом порядке: чистка, покрытие, деление по эпизодам, нормализация по обучающей части, аугментация только обучающей части."),
    why: L("The model copies mistakes too. And if almost the same frames are in both training and validation, the score looks better than it is (data leakage).", "Модель копирует и ошибки. А если почти одинаковые кадры есть и в обучении, и в проверке, оценка выглядит лучше, чем есть (утечка данных)."),
    example: L("If the arm stands still for some seconds after the task, the model learns to stand too. Cut this part off, and it learns the movement.", "Если после задачи рука несколько секунд стоит, модель учится стоять. Обрежь этот кусок, и она будет учиться движению."),
  }),
};

const draftOf = () => Link.data && Link.data.draft;
const cutOf = (one) => ({ start: one.start, end: one.end });
const usedOnes = (episodes) => episodes.filter((one) => one.use);
const suggestion = (one) => { const { before, after } = Link.program.settings.plan; return Logic.trimFor(factsOf(one), before, after); };
const lengthsOf = (episodes) => Logic.usualLengths(episodes.map((one) => factsOf(one).frames));
const twinOf = (number) => { const other = (Link.data.repeats || {})[number]; return other === undefined ? undefined : entryName(draftOf().episodes[other]); };
const findingsOf = (one, number, usual) => Logic.findings(factsOf(one), cutOf(one), usual, twinOf(number));
// Frames and still frames that stay, or null while the recordings are being measured.
function totals(episodes) {
  const used = usedOnes(episodes);
  if (used.some((one) => !factsOf(one))) return null;
  const sum = (f) => used.reduce((a, one) => a + f(one, factsOf(one)), 0);
  return { episodes: used.length, frames: sum((one, f) => f.frames - one.start - one.end), still: sum((one, f) => Math.max(0, f.tail - one.end)), validation: used.filter((one) => one.validation).length };
}
// How a version was made. A condition belongs to the recording, so its later correction counts here too.
const recipeOf = (id) => { const { records } = Link.program; if (!records[id]) return []; const { recipe, facts } = records[id]; return recipe ? recipe.episodes.map((one) => ({ ...one, label: (records[one.source] || {}).label || one.label })) : Array.from({ length: facts.episodes }, (_, episode) => ({ source: id, episode, start: 0, end: 0, label: "usual", use: true, validation: false })); };

// The window shows a change at once, the program saves it and sends the draft back.
function changeDraft(list, undoText) {
  const draft = draftOf(), episodes = draft.episodes.slice(), before = list.map(([number, change]) => [number, Object.fromEntries(Object.keys(change).map((key) => [key, episodes[number][key]]))]);
  for (const [number, change] of list) episodes[number] = { ...episodes[number], ...change };
  Link.data = { ...Link.data, draft: { ...draft, episodes } };
  update();
  tell("draft", { episodes: list });
  if (undoText) say(undoText, () => changeDraft(before));
}
const changeOne = (change) => changeDraft([[S.number, change]]);
const Augment = { timer: 0, set(patch) {
  const draft = draftOf(), augmentation = { ...draft.augmentation, ...patch };
  Link.data = { ...Link.data, draft: { ...draft, augmentation } };
  update();
  clearTimeout(Augment.timer);
  Augment.timer = setTimeout(() => tell("draft", { augmentation }), 300);
} };

function EpisodeList({ usual }) {
  const { episodes } = draftOf(), list = useRef();
  useEffect(() => { const on = list.current.querySelector(".on"); if (on) list.current.scrollTop = on.offsetTop - list.current.offsetTop - 130; }, []);
  useEffect(() => {
    const key = (e) => {
      const step = { ArrowUp: -1, ArrowDown: 1 }[e.key], to = S.number + step;
      if (!step || S.dialog || S.explain || e.target.matches("input, select, textarea")) return;
      e.preventDefault();
      if (e.repeat || !draftOf().episodes[to]) return;
      update({ number: to });
      const box = list.current, { offsetTop, offsetHeight } = box.children[to], top = offsetTop - box.offsetTop;
      box.scrollTop = Logic.clamp(box.scrollTop, top + offsetHeight - box.clientHeight, top);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  const picture = (one) => Link.media(one.source.startsWith("takes/") ? `${one.source}/first.jpg` : `cache/${one.source.replace("/", "-")}/${one.episode}.jpg`);
  return html`<div class="eplist" ref=${list} aria-label=${L("Episodes", "Эпизоды")}>${episodes.map((one, number) => {
    const found = one.use ? findingsOf(one, number, usual).length : 0, cut = one.start || one.end, length = seconds((factsOf(one).frames - one.start - one.end) / Logic.RATE);
    return html`<button type="button" class=${number === S.number ? "on" : ""} aria-pressed=${number === S.number} onClick=${() => update({ number })}><img src=${picture(one)} alt="" loading="lazy" /><b>${entryName(one)}</b>
      <span class="small muted">${one.use ? `${length}${found ? ` · ${plural(found, "finding", "findings", "замечание", "замечания", "замечаний")}` : cut ? ` · ${L("cut", "обрезан")}` : ""}` : L("excluded", "исключён")}${isVirtual(one) ? html` <${VirtualTag} />` : ""}</span></button>`;
  })}</div>`;
}

// Episodes that are kept on the screen "Record" and are not in the draft yet.
function NewTakes() {
  const inside = new Set(draftOf().episodes.map((one) => one.source)), fresh = Object.entries(Link.program.records).filter(([id, info]) => id.startsWith("takes/") && info.kept && !inside.has(id));
  const real = fresh.filter(([, info]) => !info.virtual).map(([id]) => id), virtual = fresh.filter(([, info]) => info.virtual).map(([id]) => id);
  const mix = () => ask({
    title: L("Add episodes of the virtual arm?", "Добавить эпизоды виртуальной руки?"),
    body: html`<p>${L("In them the pictures and the movement of the things are computed, not real. The version will be marked. For the first training of the real arm it is better without them.", "В них картинки и движение предметов посчитаны, а не настоящие. Версия будет помечена. Для обучения настоящей руки лучше начать без них.")}</p>`,
    actions: [[L("Cancel", "Отмена")], [L("Add them", "Добавить"), async () => { update({ dialog: null }); await tell("draft_add", { records: virtual, sure: true }); }]],
  });
  return html`${real.length > 0 && html`<div class="note row between"><span>${L("New recorded episodes:", "Новых записанных эпизодов:")} <b>${real.length}</b></span><${Btn} kind="small" onClick=${() => tell("draft_add", { records: real })}>${L("Add to the new version", "Добавить в новую версию")}<//></div>`}
    ${virtual.length > 0 && html`<div class="note row between"><span><${VirtualTag} /> ${L("Episodes of the virtual arm:", "Эпизодов виртуальной руки:")} <b>${virtual.length}</b></span><${Btn} kind="small" onClick=${mix}>${L("Add…", "Добавить…")}<//></div>`}`;
}

function CleanStep() {
  const live = useLive(), [slow, setSlow] = useState(true), { episodes } = draftOf(), number = S.number, one = episodes[number], usual = lengthsOf(episodes), facts = factsOf(one), found = [...(goalMissed(one) ? [["outside"]] : []), ...findingsOf(one, number, usual)], hint = suggestion(one), { plan } = Link.program.settings;
  const counts = {}, playing = live && live.source === "episode", extra = one.source !== draftOf().from && (one.source.startsWith("takes/") || !recipeOf(draftOf().from).some((e) => e.source === one.source));
  episodes.forEach((e, i) => e.use && findingsOf(e, i, usual).forEach(([code]) => { const name = code === "short" || code === "long" ? "unusual" : code; counts[name] = (counts[name] || 0) + 1; }));
  const evenTimes = episodes.some((e) => factsOf(e).gap === null), names = Object.keys(FINDING_NAMES), seen = names.filter((code) => counts[code] || (code === "missed" && evenTimes));
  return html`<${NewTakes} />
  <p>${seen.length ? html`${L(`Found in ${episodesText(usedOnes(episodes).length)}:`, `Найдено (${episodesText(usedOnes(episodes).length)}):`)} ${seen.map((code, i) => html`${i ? ", " : ""}${FINDING_NAMES[code]()} <b data-count=${code}>${counts[code] || L("not visible", "не видно")}</b>`)}. ` : html`<b>${L(`${episodesText(usedOnes(episodes).length)}, nothing to fix.`, `${episodesText(usedOnes(episodes).length)}, исправлять нечего.`)} </b>`}
    <span class="muted" title=${names.filter((code) => !seen.includes(code)).map((code) => FINDING_NAMES[code]()).join(", ")}>${L("The rest is in order.", "Остальное в порядке.")} ${L("The keys ↑ and ↓ go to the next episode.", "Клавиши ↑ и ↓ переходят к соседнему эпизоду.")}</span></p>
  <div class="grid clean">
    <${EpisodeList} usual=${usual} />
    <${Card} title=${entryName(one)} right=${html`<span class="muted">${plural(facts.frames, "frame", "frames", "кадр", "кадра", "кадров")}, ${seconds(facts.frames / Logic.RATE)}</span>`}>
      <${EpisodePlayer} key=${`${one.source}/${one.episode}`} source=${one.source} episode=${one.episode} cut=${cutOf(one)} onCut=${changeOne}>
        ${!one.use ? html`<div class="note warn">${L("This episode does not go into the new version.", "Этот эпизод не попадёт в новую версию.")}</div>` : found.length ? found.map(([code, value]) => { const [name, why] = FINDINGS[code](value); return html`<div class="note warn" data-finding=${code}><b>${name}.</b> ${why}</div>`; }) : html`<div class="note good">${L("Nothing to fix here.", "Исправлять нечего.")}</div>`}
        <div class="row wrap"><${Btn} kind="small" disabled=${!one.use || (one.start === hint.start && one.end === hint.end)} why=${one.use ? L("The episode is like this already.", "Эпизод уже такой.") : L("The episode is excluded.", "Эпизод исключён.")} onClick=${() => changeOne(hint)}>${L(`Cut ${seconds(hint.start / Logic.RATE)} and ${seconds(hint.end / Logic.RATE)}`, `Обрезать ${seconds(hint.start / Logic.RATE)} и ${seconds(hint.end / Logic.RATE)}`)}<//>
          <${Btn} kind="small" disabled=${!one.start && !one.end} why=${L("Nothing is cut from it.", "От него ничего не отрезано.")} onClick=${() => changeOne({ start: 0, end: 0 })}>${L("Return the whole length", "Вернуть всю длину")}<//>
          <${Btn} kind="small" onClick=${() => changeOne({ use: !one.use })}>${one.use ? L("Exclude the episode", "Исключить эпизод") : L("Take it back", "Вернуть эпизод")}<//>
          ${extra && html`<${Btn} kind="small" onClick=${async () => { const { source } = one; S.number = 0; if (!await tell("draft_drop", { records: [source] })) update({ number }); }}>${one.source.startsWith("takes/") ? L("Take it out of the draft", "Убрать из черновика") : L("Take its dataset out of the draft", "Убрать весь его набор из черновика")}<//>`}</div><//>
      <div class="stack" style="margin-top:12px">
        <div class="row wrap"><${Btn} kind="small" key=${playing} stops=${playing} disabled=${!live || !position() || Boolean(live.stopped)} why=${whyNot()} onClick=${() => (playing ? tell("finish") : repeatEpisode(one, slow ? .5 : 1))}>${playing ? L("Stop here", "Остановиться здесь") : L("Repeat on the arm", "Повторить на руке")}<//>
          <${Seg} label=${L("Speed", "Скорость")} value=${slow} onChange=${setSlow} items=${[[true, L("half speed", "вдвое медленнее")], [false, L("as recorded", "как записано")]]} />
          <span class="muted small">${L("On the real arm the first time is always at half speed.", "На настоящей руке первый раз всегда вдвое медленнее.")}</span></div>
        <${More} label=${L("How much to leave and other datasets", "Сколько оставлять и другие наборы")}><div class="grid pair">
          <${Setting} name=${L("Leave before the movement", "Оставить до движения")} value=${plan.before} onChange=${(before) => changePlan({ before })} min=${0} max=${3} step=${0.1} digits=${1} start=${0.5} unitName=${L("s", "с")} affects=${L("A short pause shows the model the starting pose.", "Короткая пауза показывает модели начальную позу.")} />
          <${Setting} name=${L("Leave after the movement", "Оставить после движения")} value=${plan.after} onChange=${(after) => changePlan({ after })} min=${0} max=${5} step=${0.1} digits=${1} start=${1} unitName=${L("s", "с")} affects=${L("A short still part teaches the model to stop at the end.", "Короткий простой учит модель останавливаться в конце.")} /></div>
          <div class="row wrap"><${Btn} kind="small" onClick=${askDataset}>${L("Add another dataset…", "Добавить другой набор…")}<//></div><//>
        ${evenTimes && html`<p class="muted small">${L("There is no exact time in these recordings, so missed frames cannot be found.", "В этих записях нет точного времени, поэтому пропущенные кадры не найти.")}</p>`}
      </div><//>
  </div>`;
}

// Another dataset: one of the program or a folder from outside. Its angles are compared before anything is copied.
const Outside = { folder: "", found: null, busy: false, no: null };
const askDataset = () => { Object.assign(Outside, { found: null, busy: false, no: null }); showDataset(); };
async function addDataset(id) {
  update({ dialog: null });
  if (await tell("draft_add", { records: [id] })) say(L(`${recordName(id)} is in the draft now.`, `${recordName(id)} теперь в черновике.`));
}
async function askOutside(command, params) {
  Object.assign(Outside, { no: null, busy: true });
  showDataset();
  const answer = await Link.tell(command, params);
  Outside.busy = false;
  if (!answer) return;
  if (answer.refused || answer.no) Object.assign(Outside, { found: null, no: { refused: answer.refused || answer.no, params: answer.params } });
  return answer.refused || answer.no ? null : answer;
}
async function checkFolder() {
  Outside.found = null;
  Outside.found = await askOutside("import_check", { folder: Outside.folder });
  showDataset();
}
async function copyFolder() {
  const answer = await askOutside("import", { folder: Outside.found.folder, sure: true });
  if (answer) addDataset(answer.id); else showDataset();
}
function DatasetDialog() {
  const { found, no, busy } = Outside, { bringing } = Link.data, inside = new Set(draftOf().episodes.map((one) => one.source));
  const others = Object.keys(Link.program.records).filter((id) => id.startsWith("datasets/") && !Link.program.records[id].recipe && !inside.has(id));
  return html`<div class="stack">
    <p>${L("The program compares the joints, the cameras, the pictures per second and the range of the angles. If the angles are in another scale, training still runs, but the arm goes to a wrong place.", "Программа сравнит суставы, камеры, частоту кадров и диапазон углов. Если углы в другой шкале, обучение всё равно пройдёт, но рука поедет не туда.")}</p>
    ${others.length > 0 && html`<div class="row wrap"><span>${L("Already in the program:", "Уже в программе:")}</span>${others.map((id) => html`<${Btn} kind="small" onClick=${() => addDataset(id)}>${recordName(id)}<//>`)}</div>`}
    <label class="stack" style="gap:4px">${L("Folder of a LeRobot dataset", "Папка набора LeRobot")}<input type="text" class="mono" value=${Outside.folder} disabled=${busy} onInput=${(e) => { Outside.folder = e.target.value; }} /></label>
    ${busy && html`<p role="status">${bringing ? `${L("Copying", "Копируется")}: ${pct(bringing.part)}` : L("The dataset is being read…", "Набор читается…")}</p>`}
    ${no && html`<div class="note bad" role="alert">${refusedText(no)}</div>`}
    ${found && html`<p>${episodesText(found.episodes)}, ${plural(found.frames, "frame", "frames", "кадр", "кадра", "кадров")}. ${L("Joints, cameras and 30 pictures per second fit.", "Суставы, камеры и 30 кадров в секунду подходят.")}</p>
      ${found.units !== "maybe" ? html`<div class="note bad" role="alert">${found.units === "radians" ? L("The angles look like radians, this program uses degrees. The arm would go to a wrong place, so this dataset cannot be added.", "Углы похожи на радианы, а программа считает в градусах. Рука поехала бы не туда, поэтому этот набор добавить нельзя.") : L("The angles do not fit the joints of your arm, so they are in another scale. This dataset cannot be added.", "Углы не подходят к суставам твоей руки, значит, шкала другая. Этот набор добавить нельзя.")}</div>` : html`
      <table class="tight"><thead><tr><th>${L("Joint", "Сустав")}</th><th class="r">${L("In that dataset", "В том наборе")}</th></tr></thead><tbody>${found.ranges.map(([lo, hi], j) => html`<tr><td>${joint(j)}</td><td class="r">${fmt(lo)} … ${fmt(hi)}${unit(j)}</td></tr>`)}</tbody></table>
      <p>${L("The numbers fit your arm, but a file does not say in which units they are. Add the dataset only if you know that it has degrees, the gripper from 0 to 100, and a calibration made in the same way.", "Числа подходят к твоей руке, но в файле не написано, в каких они единицах. Добавляй набор, только если точно знаешь: там градусы, захват от 0 до 100, а калибровка сделана так же.")}</p>`}`}</div>`;
}
function showDataset() {
  const { busy, found } = Outside, close = () => { if (busy) tell("job_cancel"); update({ dialog: null }); };
  ask({ title: L("Add another dataset", "Добавить другой набор"), body: () => html`<${DatasetDialog} />`, actions: [[L("Close", "Закрыть"), close],
    ...(busy ? [] : [found && found.units === "maybe" ? [L("The units are the same, copy", "Единицы те же, копировать"), copyFolder, true] : [L("Check the folder", "Проверить папку"), checkFolder, true]])] });
}

// The condition belongs to the recording, so the plan on the screen "Record" changes with the draft.
function relabel(list, undoText) {
  const { episodes } = draftOf(), before = list.map(([i]) => [i, episodes[i].label]);
  changeDraft(list.map(([i, label]) => [i, { label }]));
  for (const [i, label] of list) if (episodes[i].source.startsWith("takes/")) tell("take_label", { take: episodes[i].source, label });
  if (undoText) say(undoText, () => relabel(before));
}
const countIn = (episodes) => (id) => usedOnes(episodes).filter((one) => one.label === id).length;
// What the plan asks for and the draft does not have yet.
const shortOf = (count) => Link.program.settings.plan.wanted.filter((id) => count(id) < Link.program.settings.plan.target);

function CoverageStep() {
  const { episodes } = draftOf(), one = episodes[S.number], count = countIn(episodes), empty = Object.keys(conditions()).filter((id) => !count(id)), short = shortOf(count), { wanted, target } = Link.program.settings.plan;
  const caps = episodes.map((e, i) => [i, e.use && factsOf(e).cap]).filter(([, cap]) => cap), xs = caps.map(([, c]) => c[0]), ys = caps.map(([, c]) => c[1]), wide = (list) => Math.max(...list) - Math.min(...list);
  const wrong = episodes.map((e, i) => [i, e.use && !isVirtual(e) && elsewhere(e.label, (factsOf(e) || {}).cap)[0]]).filter(([, other]) => other);
  return html`${wrong.length > 0 && html`<div class="note warn row between"><span>${L("The object lies nearer to the place of another condition:", "Предмет лежит ближе к месту другого условия:")} <b>${episodesText(wrong.length)}</b></span><${Btn} kind="small" onClick=${() => relabel(wrong, L("The conditions are corrected.", "Условия исправлены."))}>${L("Correct the conditions", "Исправить условия")}<//></div>`}
    <div class="grid record">
    <${Card} title=${L("Episodes for each condition", "Эпизоды по условиям")}><${Coverage} count=${count} selected=${one.label} />
      <p style="margin:10px 0">${short.length ? `${L("Fewer than planned:", "Меньше, чем в плане:")} ${short.map((id) => `${conditionName(id).toLowerCase()} (${outOf(count(id), target)})`).join("; ")}. ${L("You can go on or record the missing ones.", "Можно идти дальше или дописать недостающие.")}` : wrong.length ? "" : html`<b>${L("Everything in your plan is recorded, nothing has to be done here.", "Всё, что в плане, записано, здесь ничего делать не нужно.")}</b>`}</p>
      <p style="margin:10px 0" class="muted">${L(`Conditions without any episode: ${empty.length} of ${Object.keys(conditions()).length}.`, `Условий без единого эпизода: ${empty.length} из ${Object.keys(conditions()).length}.`)}${empty.length && !empty.some((id) => wanted.includes(id)) ? ` ${L("They are not in the plan, the model has to guess there.", "В плане их нет, там модели придётся угадывать.")}` : ""}</p>
      <${Btn} onClick=${() => go("record")}>${L("Open the recording plan", "Открыть план записи")}<//><//>
    <${Card} title=${L("Where the object was at the start", "Где был предмет в начале")}>
      <div class="photo"><${Picture} name="reference" label=${L("Start positions of the object", "Начальные положения предмета")} /><svg viewBox="0 0 640 480">${caps.map(([i, [x, y]]) => html`<circle cx=${x} cy=${y} r=${i === S.number ? 9 : 6} fill=${i === S.number ? "#ffe14d" : BLUE} stroke="#fff" stroke-width="2"><title>${entryName(episodes[i])}</title></circle>`)}</svg></div>
      <p style="margin-top:8px">${caps.length > 1 ? L(`${caps.length} starts fit into ${fmt(wide(xs))} × ${fmt(wide(ys))} pixels of a 640 × 480 picture.`, `Начал: ${caps.length}, все помещаются в ${fmt(wide(xs))} × ${fmt(wide(ys))} пикселей картинки 640 × 480.`) : ""} <span class="muted small">${projectNow().look ? L("Found by the colour of the object.", "Найдено по цвету предмета.") : html`${L("The program does not know yet what to look for.", "Программа ещё не знает, что искать.")} <button type="button" class="link" onClick=${() => { S.aim = true; go("task"); }}>${L("Show it the object", "Показать предмет")}</button>`}</span></p>
      <div class="row wrap"><label class="row" style="flex:1 1 240px;min-width:0"><span class="nowrap">${L("Condition of", "Условие:")}</span> <select style="flex:1;min-width:0;max-width:260px" value=${S.number} onChange=${(e) => update({ number: +e.target.value })}>${episodes.map((e, i) => html`<option value=${i}>${entryName(e)}</option>`)}</select></label>
        <select style="flex:1 1 280px;min-width:0;max-width:100%" aria-label=${L("Condition", "Условие")} value=${one.label} onChange=${(e) => relabel([[S.number, e.target.value]])}>${Object.keys(conditions()).map((c) => html`<option value=${c}>${conditionName(c)}</option>`)}</select></div>
    <//></div>`;
}

function SplitStep() {
  const { episodes } = draftOf(), total = totals(episodes), used = usedOnes(episodes), rows = Object.keys(conditions()).filter(countIn(episodes)).map((id) => { const all = used.filter((one) => one.label === id), check = all.filter((one) => one.validation).length; return [id, all.length - check, check]; });
  const suggest = () => { const chosen = Logic.suggestSplit(episodes, S.share / 100); changeDraft(episodes.map((one, i) => [i, { validation: chosen.includes(i) }]), L(`Chosen for validation: ${episodesText(chosen.length)}.`, `Выбрано на проверку: ${episodesText(chosen.length)}.`)); };
  const small = rows.filter(([, a, b]) => !b && a < 5);
  return html`<div class="grid pair">
    <${Card} title=${L("Which episodes check the model", "Какие эпизоды проверяют модель")}>
      <p>${L("The model does not learn from these. Whole episodes move, never single frames.", "На них модель не учится. Переносятся целые эпизоды, а не отдельные кадры.")}</p>
      ${rows.map(([id]) => { const here = episodes.map((one, i) => [one, i]).filter(([one]) => one.use && one.label === id), made = ([one]) => (one.source.startsWith("takes/") ? Link.program.records[one.source].made : null), days = [...new Set(here.map(made).filter(Boolean).map((at) => day(at, false)))];
        return html`<div style="margin-top:8px"><b class="small">${conditionName(id)}</b>${days.length === 1 && html` <span class="muted small">${days[0]}</span>`}<div class="pickers">${here.map(([one, i]) => html`<button type="button" class=${`btn small ${one.validation ? "on" : ""}`} aria-pressed=${one.validation} aria-label=${entryName(one)} title=${entryName(one)} onClick=${() => changeDraft([[i, { validation: !one.validation }]])}>${made([one]) ? (days.length === 1 ? clockOf(made([one])) : day(made([one]))) : one.episode}</button>`)}</div></div>`; })}
      <${Setting} name=${L("Part for validation", "Доля на проверку")} value=${S.share} onChange=${(share) => update({ share })} min=${5} max=${30} step=${5} start=${10} unitName="%" affects=${L("More episodes check the model more reliably, but fewer are left to learn from.", "Чем больше эпизодов проверяет модель, тем надёжнее проверка, но тем меньше остаётся для обучения.")} />
      <${Btn} onClick=${suggest}>${L("Suggest by conditions", "Предложить по условиям")}<//><//>
    <${Card} title=${L("What comes out", "Что получается")}>
      <table><thead><tr><th>${L("Condition", "Условие")}</th><th class="r">${L("Training", "Обучение")}</th><th class="r">${L("Validation", "Проверка")}</th></tr></thead><tbody>${rows.map(([id, a, b]) => html`<tr><td>${conditionName(id)}</td><td class="r">${a}</td><td class="r">${b}</td></tr>`)}</tbody></table>
      ${!total.validation && html`<div class="note warn" style="margin-top:10px">${L("There is no validation part. You will not see when the model begins to memorise.", "Проверочной части нет. Не будет видно, когда модель начнёт заучивать.")}</div>`}
      ${total.validation > 0 && rows.length === 1 && html`<div class="note warn" style="margin-top:10px">${L("All episodes have the same condition and are almost the same, so validation on them will look too good. It says nothing about new positions.", "У всех эпизодов одно условие, и они почти одинаковые, поэтому проверка на них будет выглядеть слишком хорошо. О новых положениях она ничего не скажет.")}</div>`}
      ${small.length > 0 && rows.length > 1 && html`<p class="muted small" style="margin-top:10px">${L("Conditions with fewer than five episodes stay for training in the suggestion: there is too little of them to take anything away.", "Условия, где меньше пяти эпизодов, предложение оставляет для обучения: забирать оттуда почти нечего.")}</p>`}<//></div>`;
}

function NormalizationStep() {
  const [found, set] = useState(null), draft = draftOf(), base = Link.program.records[draft.from], key = JSON.stringify(draft.episodes);
  useEffect(() => { let here = true; Link.tell("numbers").then((answer) => { if (here && !refused(answer)) set(answer); }); return () => { here = false; }; }, [key]);
  const [before, now] = found || [], parts = base && base.facts.validation ? L("training part", "обучающая часть") : L("all episodes", "все эпизоды");
  if (!found) return html`<div class="note">${L("The numbers are being calculated…", "Числа считаются…")}</div>`;
  if (!now) return html`<div class="note warn">${L("There is no training part: all episodes are for validation.", "Обучающей части нет: все эпизоды отданы на проверку.")}</div>`;
  return html`<div class="grid record">
    <${Card} title=${L("Middle and spread of each joint", "Среднее и разброс каждого сустава")}>
      <table class="tight"><thead><tr><th>${L("Joint", "Сустав")}</th>${base && html`<th class="r">${recordName(draft.from)}:<br />${parts}</th>`}<th class="r">${L("New version", "Новая версия")}:<br />${L("training part", "обучающая часть")}</th></tr></thead><tbody>${JOINTS.map((_, j) => html`<tr><td>${joint(j)}</td>${base && html`<td class="r">${fmt(before.mean[j], 1)} ± ${fmt(before.std[j], 1)}${unit(j)}</td>`}<td class="r"><b>${fmt(now.mean[j], 1)} ± ${fmt(now.std[j], 1)}${unit(j)}</b></td></tr>`)}
        <tr><td>${L("Frames", "Кадры")}</td>${base && html`<td class="r">${fmt(before.frames)}</td>`}<td class="r"><b>${fmt(now.frames)}</b></td></tr></tbody></table>
      <p class="muted small" style="margin-top:8px">${L("Calculated from your recordings with the cuts and the split you chose. The validation part does not take part.", "Посчитано по твоим записям с выбранными обрезкой и делением. Проверочная часть сюда не входит.")}</p><//>
    <${Fold} title=${L("Why these numbers matter", "Зачем эти числа")}><p>${L("The model does not see degrees. It sees how far the angle is from the middle, measured in spreads. The same numbers are used in training, in validation and on the real arm.", "Модель не видит градусов. Она видит, насколько угол далёк от среднего, если мерить разбросами. Одни и те же числа используются при обучении, при проверке и на настоящей руке.")}</p>
      <div class="note" style="margin-top:12px">${L("Elbow at 40°", "Локоть на 40°")}: (40 − ${fmt(now.mean[2], 1)}) ÷ ${fmt(now.std[2], 1)} = <b>${fmt((40 - now.mean[2]) / now.std[2], 2)}</b></div>
      <p class="muted small" style="margin-top:10px">${L("If the validation part took part in these numbers, the check would already know something about it. That is a small data leakage.", "Если бы проверочная часть участвовала в этих числах, проверка уже кое-что знала бы заранее. Это маленькая утечка данных.")}</p><//></div>`;
}

function AugmentStep() {
  const draft = draftOf(), a = draft.augmentation, [shown, set] = useState(null), one = draft.episodes.find((e) => e.use && !e.validation) || draft.episodes[0], key = JSON.stringify([a.brightness, a.contrast, a.saturation, a.hue, a.shift]);
  useEffect(() => {
    let here = true;
    const timer = setTimeout(() => Link.tell("preview", { source: one.source, episode: one.episode, second: factsOf(one).head / Logic.RATE + 1, augmentation: { ...a, on: true } }).then((answer) => { if (here && !refused(answer)) set(answer); }), 400);
    return () => { here = false; clearTimeout(timer); };
  }, [key]);
  const rows = [
    ["brightness", L("Brightness", "Яркость"), 50, 20, L("Teaches the model not to depend on the lamp.", "Учит модель не зависеть от лампы.")], ["contrast", L("Contrast", "Контраст"), 50, 20, L("Difference between light and dark places.", "Разница между светлым и тёмным.")],
    ["saturation", L("Colour strength", "Насыщенность"), 80, 50, L("How bright the colours are.", "Насколько яркие цвета.")], ["hue", L("Colour shift", "Оттенок"), 10, 5, L("A big shift would give the object another colour.", "Большой сдвиг перекрасит предмет.")],
  ];
  return html`<div class="grid record">
    <${Card} title=${L("Before and after", "До и после")} right=${html`<span class="muted small">${entryName(one)}</span>`}>
      ${shown ? html`<div class="grid g3" style="gap:10px">${shown.map((src, k) => html`<div><div class="photo"><img src=${src} alt=${k ? `${L("Variant", "Вариант")} ${k}` : L("Original", "Оригинал")} /></div><span class="muted small">${k ? `${L("Variant", "Вариант")} ${k}` : L("Original", "Оригинал")}</span></div>`)}</div>`
        : html`<div class="note" role="status">${L("The examples are being made. The first time this takes about 15 s.", "Делаются примеры. В первый раз это занимает около 15 с.")}</div>`}
      <p style="margin-top:10px">${a.on ? L("In every training step the model gets a new random variant. On the disk the pictures stay as they are.", "На каждом шаге обучения модель получает новый случайный вариант. На диске картинки остаются как есть.") : L("Now it is off: the model will see only the originals.", "Сейчас выключена: модель увидит только оригиналы.")}</p>
      <p class="muted small" style="margin-top:6px">${L("Only pictures of the training part change. The recorded movement must stay right for the changed picture, so mirroring is not offered: the object would be on the other side, but the arm would go to the old one.", "Меняются только картинки обучающей части. Записанное движение должно подходить и к изменённой картинке, поэтому зеркального отражения здесь нет: предмет оказался бы с другой стороны, а рука пошла бы в прежнюю.")}</p><//>
    <${Card} title=${L("How strongly", "Насколько сильно")} right=${html`<label class="row" style="gap:6px"><input type="checkbox" checked=${a.on} onChange=${(e) => Augment.set({ on: e.target.checked })} />${L("on", "включена")}</label>`}>
      ${rows.map(([name, title, max, start, affects]) => html`<${Setting} name=${title} value=${a[name]} onChange=${(v) => Augment.set({ [name]: v })} min=${0} max=${max} start=${start} unitName="± %" affects=${affects} />`)}
      <${More}><${Setting} name=${L("Shift of the picture", "Сдвиг картинки")} value=${a.shift} onChange=${(v) => Augment.set({ shift: v })} min=${0} max=${5} start=${0} unitName="± %" affects=${L("The object moves in the picture, but the recorded movement does not. Keep it at zero or very small.", "Предмет на картинке сдвигается, а записанное движение нет. Оставь ноль или совсем немного.")} /><//><//></div>`;
}

const versionsNow = () => Object.keys(Link.program.records).filter((id) => id.startsWith("datasets/"));
const newestFirst = (ids) => ids.slice().sort((a, b) => (Link.program.records[a].made < Link.program.records[b].made ? 1 : -1));
// What a version changes in comparison with the one it was made from.
function difference(id) {
  const info = Link.program.records[id], from = info.recipe && info.made_from.find((other) => other.startsWith("datasets/") && Link.program.records[other]);
  if (!from) return info.source ? [L("brought from outside", "принесён извне")] : [L("the original recordings", "исходные записи")];
  const key = (one) => `${one.source}/${one.episode}`, old = new Map(recipeOf(from).filter((one) => one.use).map((one) => [key(one), one])), now = new Map(recipeOf(id).filter((one) => one.use).map((one) => [key(one), one]));
  const same = [...now].filter(([k]) => old.has(k)).map(([k, one]) => [old.get(k), one]), count = (f) => same.filter(([a, b]) => f(a, b)).length;
  const cut = count((a, b) => a.start !== b.start || a.end !== b.end), moved = count((a, b) => a.validation !== b.validation), labels = count((a, b) => a.label !== b.label), added = [...now.keys()].filter((k) => !old.has(k)).length, gone = [...old.keys()].filter((k) => !now.has(k)).length;
  const lines = [[cut, L("cut", "обрезано")], [added, L("added", "добавлено")], [gone, L("excluded", "исключено")], [moved, L("moved between training and validation", "перенесено между обучением и проверкой")], [labels, L("another condition", "другое условие")]].filter(([n]) => n).map(([n, word]) => `${word}: ${n}`);
  return [L(`from ${from.split("/")[1]}`, `из ${from.split("/")[1]}`), ...lines];
}
function VersionsStep() {
  const { records, settings } = Link.program, ids = newestFirst(versionsNow()), draft = draftOf(), models = (id) => Object.keys(records).filter((name) => name.startsWith("models/") && (records[name].made_from || []).includes(id));
  const still = (id) => { const t = totals(recipeOf(id)); return t ? pct(t.still / t.frames) : "–"; };
  const rows = [
    [L("Made", "Сделана"), (id) => day(records[id].made)], [L("Changes", "Отличия"), (id) => difference(id).map((line, i) => html`${i ? html`<br />` : ""}${line}`)],
    [L("Episodes", "Эпизоды"), (id) => html`${fmt(records[id].facts.episodes)}${records[id].facts.virtual ? html` <${Tag} tone="sim">${L("virtual", "виртуальных")}: ${records[id].facts.virtual}<//>` : ""}`], [L("Frames", "Кадры"), (id) => fmt(records[id].facts.frames)], [L("Still at the end", "Простой в конце"), still],
    [L("Episodes for validation", "Эпизоды на проверку"), (id) => fmt(records[id].facts.validation || 0)], [L("Normalization", "Нормализация"), (id) => (records[id].facts.validation ? L("training part", "обучающая часть") : L("all episodes", "все эпизоды"))],
    [L("Augmentation", "Аугментация"), (id) => (records[id].recipe && records[id].recipe.augmentation.on ? L("on", "включена") : L("off", "выключена"))], [L("Size", "Размер"), (id) => size(records[id].bytes)], [L("Models trained on it", "Обученные на ней модели"), (id) => models(id).map(recordName).join(", ") || "–"],
  ];
  const users = (id) => Object.keys(records).filter((one) => (records[one].made_from || []).includes(id));
  const drop = (id) => ask({ title: L(`Move ${recordName(id)} to the trash?`, `Убрать ${recordName(id)} в корзину?`), body: html`<p>${L("The recordings it was made from stay. The version goes to the trash folder and stays there until you empty it.", "Записи, из которых она сделана, останутся. Версия уйдёт в корзину и пролежит там, пока ты её не очистишь.")}</p>`, actions: [[L("Cancel", "Отмена")], [L("Move to the trash", "Убрать в корзину"), () => { update({ dialog: null }); throwAway(id); }]] });
  const restart = async (id) => { if (await tell("draft_from", { record: id })) update({ dataStep: 1, number: 0 }); };
  const askRestart = (id) => (draft.from === id ? restart(id) : ask({ title: L(`Start again from ${recordName(id)}?`, `Начать заново от ${recordName(id)}?`), body: html`<p>${L("The draft becomes the same as this version. Changes that are not saved as a version are lost.", "Черновик станет таким же, как эта версия. Правки, которые не сохранены версией, пропадут.")}</p>`, actions: [[L("Cancel", "Отмена")], [L("Start from it", "Начать от неё"), () => { update({ dialog: null }); restart(id); }, true]] }));
  return html`<${Card} title=${L("Versions side by side", "Версии рядом")}><div style="overflow-x:auto">
    <table class="tight versions"><thead><tr><th></th>${ids.map((id) => html`<th class="r">${recordName(id)}</th>`)}</tr></thead><tbody>
      <tr><td>${L("Use for training", "Взять для обучения")}</td>${ids.map((id) => html`<td class="r">${settings.dataset === id ? html`<${Tag} tone="good">${L("chosen", "выбрана")}<//>` : html`<${Btn} kind="small" onClick=${() => tell("dataset_use", { record: id })}>${L("Choose", "Выбрать")}<//>`}</td>`)}</tr>
      ${rows.map(([name, f]) => html`<tr><td>${name}</td>${ids.map((id) => html`<td class="r">${f(id)}</td>`)}</tr>`)}
      <tr><td>${L("Next version", "Следующая версия")}</td>${ids.map((id) => html`<td class="r"><div class="stack" style="align-items:flex-end;gap:6px"><${Btn} kind="small" onClick=${() => askRestart(id)}>${L("Start from it", "Начать от неё")}<//><${Btn} kind="small" disabled=${users(id).length > 0} title=${users(id).length ? `${L("It is needed for:", "Нужна для:")} ${users(id).map(recordName).join(", ")}` : ""} onClick=${() => drop(id)}>${L("To the trash", "В корзину")}<//></div></td>`)}</tr></tbody></table></div><//>`;
}

const DATA_STEPS = [[1, () => L("Clean", "Чистка")], [2, () => L("Coverage", "Покрытие")], [3, () => L("Split", "Деление")], [4, () => L("Normalization", "Нормализация")], [5, () => L("Augmentation", "Аугментация")]];
function stepNote(n) {
  const { episodes, augmentation } = draftOf();
  if (n === 1) { const cut = usedOnes(episodes).reduce((a, one) => a + one.start + one.end, 0); return cut ? L(`${fmt(cut)} frames cut`, `убрано кадров: ${fmt(cut)}`) : L("nothing cut", "ничего не обрезано"); }
  if (n === 2) { const count = countIn(episodes), { wanted, target } = Link.program.settings.plan, have = wanted.reduce((a, id) => a + Math.min(count(id), target), 0); return have < wanted.length * target ? L(`${outOf(have, wanted.length * target)} planned`, `по плану: ${outOf(have, wanted.length * target)}`) : L("the plan is covered", "план покрыт"); }
  if (n === 3) return L(`${totals(episodes).validation} for validation`, `на проверку: ${totals(episodes).validation}`);
  if (n === 4) return L("by the training part", "по обучающей части");
  return augmentation.on ? L("on", "включена") : L("off", "выключена");
}

const Building = ({ building }) => html`<${Card} accent title=${L(`Version ${building.name} is being made`, `Собирается версия ${building.name}`)} right=${pct(building.part)}><div class="stack">
  <${Progress} value=${building.part} label=${L("Done", "Готово")} />
  <div class="row between"><p class="muted">${L("The new version is written and compared with the recordings.", "Новая версия записывается и сверяется с записями.")}${building.left === null ? "" : L(` About ${minutes(building.left)} left.`, ` Осталось около ${minutes(building.left)}.`)}</p>
    <${Btn} kind="small" onClick=${() => tell("job_cancel")}>${L("Cancel", "Отменить")}<//></div></div><//>`;

async function saveVersion() {
  const answer = await Link.tell("dataset_save");
  if (refused(answer) || !answer) return;
  update({ dataStep: 6 });
  say(L(`${recordName(answer.id)} is saved. The recordings did not change.`, `${recordName(answer.id)} сохранён. Записи не изменились.`));
}

SCREENS.data.view = () => {
  useEffect(() => { tell("data"); }, []);
  const data = Link.data, draft = draftOf(), total = draft && totals(draft.episodes), building = data && data.building;
  if (!total) {
    const failed = Link.program.problems.some((p) => p.code === "look_failed");
    return html`<${Screen} id="data" main=${failed ? { label: L("Try again", "Попробовать снова"), onClick: () => tell("data") } : null}>${!failed && html`<${Card} title=${L("The recordings are being looked through", "Записи просматриваются")}><div class="stack"><${Progress} value=${data ? data.part : 0} label=${L("Done", "Готово")} />
      <p class="muted">${L("Movement, stillness, jerks and repeated pictures are measured. This is needed once for every dataset.", "Измеряются движение, простой, рывки и повторы картинок. Для каждого набора это нужно один раз.")}</p></div><//>`}<//>`;
  }
  if (!draft.episodes.length) return html`<${Screen} id="data" main=${{ label: L("Record the first episode", "Записать первый эпизод"), onClick: () => go("record") }}><${Card} title=${L("There are no recordings yet", "Записей пока нет")}><p>${L("Every kept episode comes here. Then you clean them, set some aside for validation and save a dataset for training.", "Сюда попадает каждый оставленный эпизод. Здесь ты чистишь записи, откладываешь часть на проверку и сохраняешь набор для обучения.")}</p><//><//>`;
  if (S.number >= draft.episodes.length) S.number = 0;
  const step = (dataStep) => () => update({ dataStep }), next = (label) => ({ label, key: "next", onClick: (e) => e.detail < 2 && step(n + 1)() }), was = Link.program.records[draft.from] && totals(recipeOf(draft.from)), newest = newestFirst(versionsNow())[0], n = newest ? S.dataStep : Math.min(5, S.dataStep);
  const uncut = draft.episodes.map((one, i) => [i, suggestion(one)]).filter(([i, cut]) => { const one = draft.episodes[i]; return one.use && !one.start && !one.end && (cut.start || cut.end); });
  const mains = {
    1: uncut.length ? { label: L(`Cut the still parts in ${episodesText(uncut.length)}`, `Обрезать простой (${episodesText(uncut.length)})`), onClick: () => changeDraft(uncut, L("Cut. Only the draft has changed, the recordings are the same.", "Обрезано. Изменился только черновик, записи прежние.")) } : next(L("Next: coverage", "Дальше: покрытие")),
    2: next(L("Next: split", "Дальше: деление")), 3: next(L("Next: normalization", "Дальше: нормализация")), 4: next(L("Next: augmentation", "Дальше: аугментация")),
    5: { label: newest ? L("Save as a new version", "Сохранить новой версией") : L("Save the dataset", "Сохранить набор"), onClick: saveVersion, disabled: Boolean(building) },
    6: !newest || Link.program.settings.dataset === newest ? { label: L("Record more episodes", "Записать ещё эпизоды"), onClick: () => go("record") } : { label: L(`Use ${newest.split("/")[1]} for training`, `Взять ${newest.split("/")[1]} для обучения`), onClick: () => tell("dataset_use", { record: newest }) },
  };
  const gone = [...new Set(recipeOf(draft.from).map((one) => one.source))].filter((id) => !Link.program.records[id]);
  const counts = (t) => `${episodesText(t.episodes)}, ${plural(t.frames, "frame", "frames", "кадр", "кадра", "кадров")}, ${L("still at the end", "простой в конце")} ${pct(t.still / t.frames)}`;
  return html`<${Screen} id="data" at=${n} main=${mains[n]} more=${n < 6 ? newest && html`<${Btn} onClick=${step(6)}>${L("Versions", "Версии")}<//>` : html`<${Btn} onClick=${step(1)}>${L("Back to the draft", "Назад к черновику")}<//>`}
    hint=${n === 6 ? L("No version changes after it was saved. Any one can be chosen again.", "Сохранённая версия больше не меняется. Любую можно выбрать снова.") : html`<b>${L("Draft", "Черновик")}:</b> ${counts(total)}.${was ? html`<br /><span class="small">${recordName(draft.from)}: ${counts(was)}.</span>` : ""}`}>
    ${building && html`<${Building} building=${building} />`}
    ${gone.length > 0 && html`<div class="note warn">${L(`Some recordings of ${recordName(draft.from).toLowerCase()} are not in the program now. The draft is without them:`, `Части записей, из которых сделан ${recordName(draft.from).toLowerCase()}, сейчас нет в программе. В черновик они не вошли:`)} <b>${gone.map(recordName).join(", ")}</b>.</div>`}
    <div class="steps">${DATA_STEPS.map(([k, name]) => html`<button type="button" class=${n === k ? "on" : ""} aria-current=${n === k ? "step" : undefined} onClick=${step(k)}>${k}. ${name()}<small>${stepNote(k)}</small></button>`)}</div>
    ${n === 1 ? html`<${CleanStep} />` : n === 2 ? html`<${CoverageStep} />` : n === 3 ? html`<${SplitStep} />` : n === 4 ? html`<${NormalizationStep} />` : n === 5 ? html`<${AugmentStep} />` : html`<${VersionsStep} />`}<//>`;
};
