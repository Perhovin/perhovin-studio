// What the project is about: the task, the right camera view, the conditions, the object to look for and the goal.
SCREENS.task = {
  name: () => L("Task", "Задача"),
  lead: () => L("Describe the table and the positions once, then record.", "Один раз опиши стол и положения, потом записывай."),
  explain: () => ({
    what: L("Conditions are the positions and situations the arm has to manage: the usual place, turned, somewhere else. For each one you record episodes and count successes.", "Условия это положения и ситуации, с которыми рука должна справиться: обычное место, повёрнут, в другом месте. Для каждого отдельно пишутся эпизоды и считаются успехи."),
    why: L("The program then shows what is still missing in the recordings and where the model fails. A photo of a condition helps to put the things back exactly.", "Так программа видит, чего не хватает в записях и где модель ошибается. Снимок условия помогает поставить предметы точно так же."),
    example: L("The arm takes a cup. Conditions: handle to the left, handle to the right, cup at the edge of the table.", "Рука берёт чашку. Условия: ручка слева, ручка справа, чашка у края стола."),
  }),
};

function askCondition(one) {
  S.form = { name: one ? two(one.name) : "", about: one ? two(one.about) : "" };
  ask({ title: one ? L("Change the condition", "Изменить условие") : L("New condition", "Новое условие"),
    body: () => html`<div class="stack"><${Field} name="name" label=${L("Short name", "Короткое название")} placeholder=${L("for example: At the edge", "например: У края")} /><${Field} name="about" label=${L("How to put the things (optional)", "Как поставить предметы (необязательно)")} placeholder=${L("for example: The cup stands at the right edge, handle to the left.", "например: Чашка у правого края, ручка слева.")} /></div>`,
    actions: [[L("Cancel", "Отмена")], [L("Save", "Сохранить"), async () => { if (S.form.name.trim() && await tell("condition_save", { name: S.form.name, about: S.form.about, ...(one && { condition: one.id }) })) update({ dialog: null }); }, true]] });
}
function askReason(one) {
  S.form = { name: one ? one.name : "" };
  ask({ title: one ? L("Change the reason", "Изменить причину") : L("New reason of a failure", "Новая причина неудачи"), body: () => html`<${Field} name="name" label=${L("Reason", "Причина")} placeholder=${L("for example: Spilled the water", "например: Пролила воду")} />`,
    actions: [[L("Cancel", "Отмена")], [L("Save", "Сохранить"), async () => { if (S.form.name.trim() && await tell("reason_save", { name: S.form.name, ...(one && { reason: one.id }) })) update({ dialog: null }); }, true]] });
}
const cameraNow = () => Boolean(Link.live && Link.live.cameras.front.state === "ok");
const shootCondition = async (id) => { if (await tell("condition_picture", { condition: id, on: true })) say(L("The picture is saved. It will show where to put the things.", "Снимок сохранён. Он подскажет, куда ставить предметы.")); };

function Conditions() {
  const { project, plan } = Link.program.settings, last = project.conditions.length - 1, camera = cameraNow();
  return html`<${Card} title=${L("Conditions", "Условия")} right=${html`<${Btn} kind="small" onClick=${() => askCondition()}>${L("Add a condition", "Добавить условие")}<//>`}>
    <div class="conditions">${project.conditions.map((one, i) => { const n = recordedCount(one.id), planned = plan.wanted.includes(one.id); return html`<div class="condition" key=${one.id} data-condition=${one.id}>
      ${one.picture ? html`<img src=${Link.media(one.picture)} alt=${two(one.name)} />` : html`<div class="empty small">${L("no picture", "нет снимка")}</div>`}
      <div class="grow"><b>${two(one.name)}</b> <span class="muted small">${episodesText(n)}</span><div class="muted small">${two(one.about)}</div>
        <label class="row small" style="gap:7px;margin-top:2px"><input type="checkbox" checked=${planned} onChange=${(e) => changePlan({ wanted: e.target.checked ? [...plan.wanted, one.id] : plan.wanted.filter((id) => id !== one.id) })} /> ${L("record it", "записывать")}</label></div>
      <div class="row wrap tools"><${Btn} kind="small" disabled=${!camera} why=${L("There is no camera picture now.", "Сейчас нет картинки с камеры.")} onClick=${() => shootCondition(one.id)}>${one.picture ? L("New picture", "Новый снимок") : L("Take a picture", "Сделать снимок")}<//>
        <${Btn} kind="small" onClick=${() => askCondition(one)}>${L("Change", "Изменить")}<//>
        <button type="button" class="btn small" aria-label=${L("Up", "Выше")} title=${L("Up", "Выше")} disabled=${!i} onClick=${() => tell("condition_move", { condition: one.id, down: false })}>↑</button><button type="button" class="btn small" aria-label=${L("Down", "Ниже")} title=${L("Down", "Ниже")} disabled=${i === last} onClick=${() => tell("condition_move", { condition: one.id, down: true })}>↓</button>
        ${one.id !== "usual" && html`<button type="button" class="btn small" aria-label=${L(`Delete ${two(one.name)}`, `Удалить ${two(one.name)}`)} onClick=${() => tell("condition_delete", { condition: one.id })}>×</button>`}</div></div>`; })}</div><//>`;
}

// A click chooses the object by its colour, a drawn rectangle is the goal.
function Aim() {
  const { project: { look, goal } } = Link.program.settings, [mode, setMode] = useState("look"), [drawn, draw] = useState(null), camera = cameraNow(), area = drawn || goal;
  const at = (e, box) => [Math.round(Logic.clamp((e.clientX - box.left) / box.width, 0, 1) * 640), Math.round(Logic.clamp((e.clientY - box.top) / box.height, 0, 1) * 480)];
  const down = (e) => {
    const box = e.currentTarget.getBoundingClientRect(), from = at(e, box);
    if (mode === "look") return tell("look_pick", { x: from[0], y: from[1] }).then((done) => done && say(L("Found. The ring shows the object.", "Нашла. Кольцо показывает предмет.")));
    const move = (m) => draw([...from, ...at(m, box)]), end = async (u) => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", end); await tell("goal", { area: [...from, ...at(u, box)] }); draw(null); };
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", end);
  };
  const [x0, y0, x1, y1] = area ? [Math.min(area[0], area[2]), Math.min(area[1], area[3]), Math.max(area[0], area[2]), Math.max(area[1], area[3])] : [];
  return html`<${Fold} title=${L("Help of the camera", "Помощь камеры")} note=${look || goal ? [look && L("object", "предмет"), goal && L("goal", "цель")].filter(Boolean).join(" · ") : L("optional: the program finds the object and notices a miss", "необязательно: программа находит предмет и замечает промах")} open=${S.aim}>
    <div class="grid g2"><div class="photo aim" onPointerDown=${down}><${Picture} key=${camera} name=${camera ? "front" : "reference"} label=${L("Picture from above", "Картинка сверху")} />
      <svg viewBox="0 0 640 480" aria-hidden="true">${area && html`<rect x=${x0} y=${y0} width=${x1 - x0} height=${y1 - y0} fill="#ffe14d" fill-opacity=".14" stroke="#ffe14d" stroke-width="4" />`}${look && look.seen && html`<circle cx=${look.seen[0]} cy=${look.seen[1]} r="26" fill="none" stroke="#fff" stroke-width="7" /><circle cx=${look.seen[0]} cy=${look.seen[1]} r="26" fill="none" stroke=${look.colour} stroke-width="4" />`}</svg></div>
      <div class="stack"><${Seg} label=${L("What to show", "Что показать")} value=${mode} onChange=${setMode} items=${[["look", L("Object", "Предмет")], ["goal", L("Goal", "Цель")]]} />
        ${mode === "look" ? html`<p><b>${L("Click on the object in the picture.", "Нажми на предмет на картинке.")}</b> ${L("The program remembers its colour and then finds the start position in every recording. A bright colour that nothing else has works best.", "Программа запомнит цвет и будет находить начальное положение в каждой записи. Лучше всего яркий цвет, которого больше ни у чего нет.")}</p>
            ${look && html`<div class="row between"><span class="row"><i class="colour" style=${{ background: look.colour }}></i>${L("looked for by this colour", "ищется по этому цвету")}</span><${Btn} kind="small" onClick=${() => tell("look_forget")}>${L("Do not look for it", "Не искать")}<//></div>`}`
          : html`<p><b>${L("Draw a rectangle around the goal.", "Обведи цель прямоугольником.")}</b> ${L("If the object is outside of it at the end of a recording, the program warns you.", "Если в конце записи предмет окажется вне его, программа предупредит.")}</p>
            ${goal && html`<div class="row between"><span>${L("The goal is set.", "Цель задана.")}</span><${Btn} kind="small" onClick=${() => tell("goal", { area: null })}>${L("Remove the goal", "Убрать цель")}<//></div>`}${goal && !look && html`<div class="note">${L("Choose the object too, otherwise there is nothing to compare.", "Выбери и предмет, иначе сравнивать нечего.")}</div>`}`}</div></div><//>`;
}

SCREENS.task.view = () => {
  const live = useLive(), { project, plan } = Link.program.settings, { view } = project, camera = cameraNow(), [name, setName] = useState(project.name), [task, setTask] = useState(plan.task);
  const remember = async () => { if (await tell("view_remember")) say(L("The view is remembered. The check compares the cameras with it.", "Вид запомнен. Проверка будет сравнивать камеры с ним.")); };
  return html`<${Screen} id="task" main=${{ label: L("Record episodes", "Записывать эпизоды"), onClick: () => go("record") }} hint=${L("Changes are saved at once.", "Изменения сохраняются сразу.")}>
    <div class="grid record">
      <${Card}><div class="stack"><label class="stack" style="gap:4px"><span>${L("Name of the project", "Название проекта")}</span><input type="text" maxlength="60" value=${name} onInput=${(e) => setName(e.target.value)} onChange=${(e) => (e.target.value.trim() ? tell("task_set", { name: e.target.value }) : setName(project.name))} /></label>
        <label class="stack" style="gap:4px"><span>${L("Task of the arm in one sentence", "Задача руки одним предложением")}</span><input type="text" maxlength="200" value=${task} onInput=${(e) => setTask(e.target.value)} onChange=${(e) => (e.target.value.trim() ? changePlan({ task: e.target.value }) : setTask(plan.task))} /></label>
        <p class="muted small">${L("The sentence is saved with every recording. Keep it the same for one task.", "Предложение сохраняется с каждой записью. Для одной задачи не меняй его.")}</p></div><//>
      <${Card} title=${L("The right camera view", "Правильный вид камер")}><div class="viewed"><div class="photo"><${Picture} key=${`${view && view.at}${camera}`} name=${view || !camera ? "reference" : "front"} label=${L("The view from above", "Вид сверху")} /></div>
        <div class="stack"><p>${view ? html`<${Icon} name="good" /> ${L("Remembered on", "Запомнен")} ${day(view.at)}${view.virtual ? html` <${VirtualTag} />` : ""}` : L("Set up the table and both cameras, then remember the view. If a camera is moved later, the check notices it.", "Расставь стол и обе камеры и запомни вид. Если потом камеру сдвинут, проверка это заметит.")}</p>
          <div><${Btn} kind="small" disabled=${!camera} why=${L("There is no camera picture now.", "Сейчас нет картинки с камеры.")} onClick=${remember}>${view ? L("Remember the present view", "Запомнить нынешний вид") : L("Remember this view", "Запомнить этот вид")}<//></div></div></div><//>
    </div>
    <${Conditions} />
    <${Aim} />
    <${Fold} title=${L("Reasons of failures", "Причины неудач")} note=${L(`usual ones and ${project.reasons.length} of your own`, `обычные и своих: ${project.reasons.length}`)}><p class="muted small">${L("In a trial you mark why an attempt failed. The usual reasons are always there, here you add what belongs to your task.", "В испытании ты отмечаешь, почему попытка не удалась. Обычные причины есть всегда, а здесь можно добавить свои.")}</p>
      <div class="row wrap" style="margin-top:8px">${project.reasons.map((one) => html`<span class="row" style="gap:2px"><${Btn} kind="small" onClick=${() => askReason(one)}>${one.name}<//><button type="button" class="btn small" aria-label=${L(`Delete ${one.name}`, `Удалить ${one.name}`)} onClick=${() => tell("reason_delete", { reason: one.id })}>×</button></span>`)}<${Btn} kind="small" onClick=${() => askReason()}>${L("Add a reason", "Добавить причину")}<//></div><//><//>`;
};
