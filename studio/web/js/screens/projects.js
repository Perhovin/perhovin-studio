// All projects of the arm. Without an open one this is the only screen.
SCREENS.projects = {
  name: () => L("Projects", "Проекты"),
  lead: () => L("Every task has its own project. The arm is the same for all.", "У каждой задачи свой проект. Рука у всех одна."),
  explain: () => ({
    what: L("A project is one task of the arm: its things on the table, recordings, datasets, models and trials.", "Проект это одна задача руки: предметы на столе, записи, наборы, модели и испытания."),
    why: L("A model learns only from the recordings of its own project, so tasks never mix. Calibration, limits and settings of the arm pass to a new project by themselves.", "Модель учится только на записях своего проекта, поэтому задачи не смешиваются. Калибровка, пределы и настройки руки переходят в новый проект сами."),
    example: L("Yesterday the arm put blocks into a box, today it has to press a button. Create a second project: the first one stays as it is, and you can return to it at any time.", "Вчера рука складывала кубики в коробку, а сегодня должна нажимать кнопку. Создай второй проект: первый останется как есть, и к нему можно вернуться в любой момент."),
  }),
};
const two = (text) => (Array.isArray(text) ? L(...text) : text || "");
const projectNow = () => (Link.program && Link.program.settings ? Link.program.settings.project : null);

const Projects = { asked: -1, async load() { const found = await Link.tell("projects"); if (found && found.projects) update({ projects: found }); } };
// The list is asked for again whenever the program says that it has changed.
const followProjects = () => { const { version } = Link.program.projects, now = `${version} ${Link.program.folder} ${Link.connected}`; if (Projects.asked !== now) { Projects.asked = now; Projects.load(); } };

const nextOf = (p) => (!p.takes && !p.brought ? L("record episodes", "записать эпизоды") : !p.datasets ? L("prepare a dataset", "подготовить набор") : !p.models ? L("train a model", "обучить модель") : !p.trials ? L("test the model", "испытать модель") : "");
const doneOf = (p) => [p.takes + p.brought && episodesText(p.takes + p.brought), p.datasets && plural(p.datasets, "dataset", "datasets", "набор", "набора", "наборов"), p.models && plural(p.models, "model", "models", "модель", "модели", "моделей"), p.trials && plural(p.trials, "trial", "trials", "испытание", "испытания", "испытаний")].filter(Boolean).join(" · ");

async function openProject(folder) {
  update({ opening: folder });
  const done = await tell("project_open", { folder });
  update({ opening: null });
  if (done) { freshStart(); update({ after: { folder, page: "home" } }); }
}
// Nothing that was chosen in one project means anything in another one.
function freshStart() {
  Signals.kept.clear();
  update({ cell: null, next: null, held: false, review: null, through: false, shownRun: null, against: null, fresh: false, checkpoint: null, runModel: null, verdict: null, launch: null, model: null, cause: null, found: {}, replays: {}, places: null, trash: null, trial: null, plannedTrial: null,
    point: null, plan: null, number: 0, dataStep: 1, episode: 0, simulated: null, events: [], movement: null, ruler: null, thing: null });
}

const form = (patch) => update({ form: { ...S.form, ...patch } });
const Field = ({ name, label, note, placeholder, big }) => html`<label class="stack" style="gap:4px"><span>${label}</span><input type="text" class=${big ? "large" : ""} maxlength=${name === "name" ? 60 : 200} placeholder=${placeholder} value=${S.form[name] || ""} onInput=${(e) => form({ [name]: e.target.value })} />${note && html`<span class="muted small">${note}</span>`}</label>`;

function newProject(like) {
  S.form = { name: "", task: like ? like.task : "", template: "container", like: like ? like.folder : null, from: like ? like.name : "" };
  go("projects", "new");
}
async function createProject() {
  const { name, task, template, like } = S.form, ready = Link.program.templates[template];
  update({ opening: "new" });
  const made = await Link.tell("project_new", { name, task: task || ready.task, language: S.lang, ...(like ? { like } : { template }) });
  update({ opening: null });
  if (refused(made)) return;
  freshStart(); S.tab.projects = "list"; update({ after: { folder: made.folder, page: "task" } });
  say(L(`The project ${quote(name)} is ready.`, `Проект ${quote(name)} готов.`));
}

function NewProject() {
  const { templates } = Link.program, { template, like, from, name, task } = S.form, ready = templates[template];
  return html`<${Screen} id="projects" at="new" main=${{ label: S.opening ? L("Creating…", "Создаётся…") : L("Create the project", "Создать проект"), disabled: Boolean(S.opening) || !name.trim() || !(task.trim() || (!like && ready.task)), onClick: createProject }}
    hint=${L("Everything here can be changed later.", "Всё это потом можно изменить.")} more=${html`<${Btn} onClick=${() => go("projects", "list")}>${L("Back", "Назад")}<//>`}>
    <${Card} title=${like ? L(`A new project like ${quote(from)}`, `Новый проект по образцу ${quote(from)}`) : L("New project", "Новый проект")}><div class="grid g2">
      <${Field} name="name" big=${true} label=${L("Name", "Название")} placeholder=${L("for example: Blocks into the box", "например: Кубики в коробку")} />
      <${Field} name="task" big=${true} label=${L("Task of the arm in one sentence", "Задача руки одним предложением")} placeholder=${like ? "" : ready.task} note=${L("It is saved with every recording. English is best: some models read it.", "Сохраняется с каждой записью. Лучше на английском: некоторые модели её читают.")} /></div><//>
    ${like ? html`<div class="note">${L("The conditions, reasons of failures, things on the table and the plan are taken over. Recordings, datasets and models are not.", "Условия, причины неудач, предметы на столе и план перейдут в новый проект. Записи, наборы и модели нет.")}</div>`
      : html`<${Card} title=${L("What does the arm do?", "Что делает рука?")}><div class="templates">${Object.entries(templates).map(([id, one]) => html`<button type="button" class=${`choice ${id === template ? "on" : ""}`} aria-pressed=${id === template} onClick=${() => form({ template: id })}><b>${two(one.name)}</b><span>${two(one.about)}</span></button>`)}</div>
        <p class="muted small" style="margin-top:10px">${L("Conditions to begin with", "Условия для начала")}: ${ready.conditions.length > 5 ? `${ready.conditions.slice(0, 3).map(two).join(", ")}… (${ready.conditions.length})` : ready.conditions.map(two).join(", ")}</p><//>`}<//>`;
}

function askRename(p) {
  S.form = { name: p.name };
  ask({ title: L("Rename the project", "Переименовать проект"), body: () => html`<${Field} name="name" label=${L("Name", "Название")} />`,
    actions: [[L("Cancel", "Отмена")], [L("Save", "Сохранить"), async () => { if (S.form.name.trim() && await tell("project_rename", { folder: p.folder, name: S.form.name })) update({ dialog: null }); }, true]] });
}
const askDelete = (p) => ask({
  title: L(`Delete the project ${quote(p.name)}?`, `Удалить проект ${quote(p.name)}?`),
  body: html`<p>${doneOf(p) ? `${L("In it", "В нём")}: ${doneOf(p)}. ` : ""}${L("It goes to the deleted projects below the list, from there it can be returned.", "Он попадёт в удалённые проекты под списком, оттуда его можно вернуть.")}</p>`,
  actions: [[L("Cancel", "Отмена")], [L("Delete", "Удалить"), async () => { update({ dialog: null }); await tell("project_delete", { folder: p.folder }); }, true]],
});
const askForget = (p) => ask({
  title: L(`Delete ${quote(p.name)} for good?`, `Удалить ${quote(p.name)} навсегда?`),
  body: html`<p>${doneOf(p) ? `${L("In it", "В нём")}: ${doneOf(p)}. ` : ""}${L("Nobody can return it after this.", "После этого вернуть его будет нельзя.")}</p>`,
  actions: [[L("Cancel", "Отмена"), null, true], [L("Delete for good", "Удалить навсегда"), async () => { update({ dialog: null }); await tell("project_forget", { folder: p.folder, sure: true }); }]],
});
function askCopy(folder, name) {
  S.form = { name };
  ask({ title: L("Make a copy of the whole project", "Сделать копию всего проекта"), body: () => html`<div class="stack"><${Field} name="name" label=${L("Name of the copy", "Название копии")} /><p>${L("Recordings, datasets, models and trials are copied and compared. The original is only read and stays as it is.", "Записи, наборы, модели и испытания копируются и сверяются. Оригинал только читается и остаётся как есть.")}</p></div>`,
    actions: [[L("Cancel", "Отмена")], [L("Copy", "Скопировать"), async () => {
      if (!S.form.name.trim()) return;
      const answer = Link.tell("project_copy", { folder, name: S.form.name }), early = await Promise.race([answer, new Promise((done) => setTimeout(done, 700, "works"))]);
      if (early !== "works" && refused(early)) return;
      update({ dialog: null });
      if (!refused(await answer)) say(L("The copy is ready and compared.", "Копия готова и сверена."));
    }, true]] });
}
function askProjectsFolder() {
  S.typed = Link.program.projects.root;
  ask({ title: L("Folder of the projects", "Папка проектов"), body: () => html`<div class="stack"><label class="stack" style="gap:4px">${L("Full path", "Полный путь")}<input type="text" class="mono" value=${S.typed} onInput=${(e) => { S.typed = e.target.value; }} /></label>
      <p>${L("New projects go there, and the list shows what lies there. Nothing is moved: projects in the present folder stay in it.", "Новые проекты появятся там, и список покажет то, что лежит там. Ничего не переносится: проекты в нынешней папке останутся в ней.")}</p></div>`,
    actions: [[L("Cancel", "Отмена")], [L("Use this folder", "Взять эту папку"), async () => { if (await tell("projects_folder", { value: S.typed })) update({ dialog: null }); }, true]] });
}

function ProjectRow({ p, open }) {
  const next = nextOf(p), busy = Boolean(S.opening) || Boolean(Link.program.projects.copying);
  return html`<section class=${`card project ${open ? "accent" : ""}`} data-project=${p.folder}>
    ${p.picture ? html`<img src=${p.picture} alt="" />` : html`<div class="empty"><${Line} name="arm" /></div>`}
    <div class="grow"><h2><span translate="no">${p.name}</span> ${open && html`<${Tag} tone="good">${L("open", "открыт")}<//>`}</h2><p translate="no">${p.task}</p><p class="muted small">${doneOf(p) || L("nothing recorded yet", "записей ещё нет")}${next && ` · ${L("next", "дальше")}: ${next}`}</p></div>
    <div class="stack" style="gap:6px;align-items:stretch">${open ? html`<${Btn} onClick=${() => go("home")}>${L("Go on", "Продолжить")}<//>` : html`<${Btn} disabled=${busy} onClick=${() => openProject(p.folder)}>${S.opening === p.folder ? L("Opening…", "Открывается…") : L("Open", "Открыть")}<//>`}
      <details class="menu"><summary>${L("More", "Ещё")}</summary><div class="stack" style="gap:4px"><button type="button" class="link" onClick=${() => newProject(p)}>${L("New one like this", "Новый по образцу")}</button><button type="button" class="link" onClick=${() => askRename(p)}>${L("Rename", "Переименовать")}</button>
        <button type="button" class="link" onClick=${() => askCopy(p.folder, `${p.name} 2`)}>${L("Copy everything", "Скопировать целиком")}</button><button type="button" class="link" onClick=${() => askDelete(p)}>${L("Delete", "Удалить")}</button></div></details></div></section>`;
}

SCREENS.projects.view = () => {
  followProjects();
  if (S.tab.projects === "new" && S.form && S.form.template) return html`<${NewProject} />`;
  const { projects: { root, copying, first }, folder } = Link.program, found = S.projects, list = found ? found.projects : [], offer = found && first && !copying && !list.some((p) => p.brought && p.template === "tube");
  const bring = () => askCopy(null, L("Tube into the box", "Пробирка в коробку"));
  return html`<${Screen} id="projects" main=${{ label: L("New project", "Новый проект"), onClick: () => newProject(), disabled: Boolean(copying || S.opening) }}
    hint=${folder ? "" : L("Open a project or create a new one. Then the arm starts.", "Открой проект или создай новый. После этого запустится рука.")}>
    ${copying && html`<${Card} accent title=${`${L("The copy is being made", "Создаётся копия")}: ${copying.name}`} right=${pct(copying.part)}><${Progress} value=${copying.part} label=${L("Copied", "Скопировано")} />
      <div class="row between" style="margin-top:8px"><span class="muted">${copying.left === null ? "" : L(`about ${minutes(copying.left)} left`, `осталось около ${minutes(copying.left)}`)}</span><${Btn} kind="small" onClick=${() => tell("project_copy_stop")}>${L("Cancel", "Отмена")}<//></div><//>`}
    ${found && !list.length && !copying && html`<${Now} title=${L("Create your first project", "Создай первый проект")} note=${L("A project is one task of the arm. A name and one sentence are enough to begin.", "Проект это одна задача руки. Для начала хватит названия и одного предложения.")} />`}
    ${list.map((p) => html`<${ProjectRow} key=${p.folder} p=${p} open=${p.folder === folder} />`)}
    ${offer && html`<div class="note row between"><span>${L("Found on this computer: the data of the program Perhovin.", "На этом компьютере есть данные программы Perhovin.")} <span class="mono">${first}</span></span><${Btn} kind="small" onClick=${bring}>${L("Copy them as a project…", "Скопировать как проект…")}<//></div>`}
    ${found && found.gone.length > 0 && html`<${Fold} title=${L("Deleted projects", "Удалённые проекты")} note=${fmt(found.gone.length)}><table class="tight"><tbody>${found.gone.map((p) => html`<tr key=${p.folder}><td><b translate="no">${p.name}</b><div class="muted small">${doneOf(p) || L("nothing recorded yet", "записей ещё нет")}</div></td><td class="r"><${Btn} kind="small" onClick=${() => tell("project_return", { folder: p.folder })}>${L("Return", "Вернуть")}<//> <${Btn} kind="small" onClick=${() => askForget(p)}>${L("Delete for good…", "Удалить навсегда…")}<//></td></tr>`)}</tbody></table><//>`}
    <div class="row between muted small"><span>${L("Folder", "Папка")}: <span class="mono">${root}</span></span><span class="row nowrap"><button type="button" class="link" onClick=${() => tell("open_projects_folder")}>${L("Open", "Открыть")}</button><button type="button" class="link" onClick=${askProjectsFolder}>${L("Another folder…", "Другая папка…")}</button></span></div><//>`;
};
