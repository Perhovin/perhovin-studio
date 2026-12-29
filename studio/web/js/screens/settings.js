SCREENS.settings = {
  name: () => L("Settings", "Настройки"),
  lead: () => L("Limits, keys, language, backup and trash.", "Пределы, клавиши, язык, резервная копия и корзина."),
  explain: () => ({
    what: L("Rules for the whole program. Limits of the arm hold for everything that can move it.", "Правила для всей программы. Пределы руки действуют для всего, что может ею двигать."),
    why: L("One place for limits means that no screen can go around them.", "Когда пределы заданы в одном месте, ни один экран не может их обойти."),
    example: L("If you narrow the angles of a joint, neither the sliders nor a model can move it further.", "Если сузить углы сустава, ни ползунки, ни модель не смогут повернуть его дальше."),
  }),
};

// Backup and return. The work itself is done by another process, here are only the questions.
const DISK_NOTES = { same: () => L("same physical disk as the data", "тот же физический диск, что и у данных"), other: () => L("another disk", "другой диск"), unknown: () => L("Windows does not say which disk this is", "Windows не говорит, какой это диск") };
async function askPlaces() { const places = await Link.tell("backup_places"); if (refused(places)) return null; S.places = places; return places; }
const PathField = ({ label, name }) => html`<label class="stack" style="gap:4px">${label}<input type="text" class="mono" value=${S[name]} onInput=${(e) => { S[name] = e.target.value; }} onChange=${() => update()} /></label>`;

async function makeBackup() {
  const places = await askPlaces();
  if (!places) return;
  const best = places.disks.filter((d) => d.same === false && d.free > places.bytes).sort((a, b) => b.free - a.free)[0], outside = Boolean(best), chosen = () => places.disks.find((d) => S.backup.toUpperCase().startsWith(d.disk));
  S.backup = best ? best.disk : "";
  const body = () => html`<div class="stack"><p>${L(`Recordings, datasets, models, calibrations, trials, the journal and settings go into one folder: ${size(places.bytes)}. The trash and unfinished work are not copied. Every file is read again and compared.`, `Записи, наборы, модели, калибровки, испытания, журнал и настройки попадут в одну папку: ${size(places.bytes)}. Корзина и незаконченная работа не копируются. Каждый файл читается ещё раз и сверяется.`)}</p>
    <div class="stack" style="gap:6px">${places.disks.map((d) => html`<button type="button" class=${`btn ${chosen() === d ? "on" : ""}`} style="text-align:left" onClick=${() => update({ backup: d.disk })}><b>${d.disk}</b> ${d.name} <span class="muted">${L("free", "свободно")} ${size(d.free)}, ${DISK_NOTES[d.same === null ? "unknown" : d.same ? "same" : "other"]()}</span></button>`)}</div>
    ${!outside && html`<div class="note warn"><b>${L("No other disk is connected now.", "Другого диска сейчас нет.")}</b> ${L("If this disk breaks, a copy on it is lost too. Connect an external drive and open this window again.", "Если этот диск сломается, копия на нём пропадёт вместе с данными. Подключи внешний диск и открой это окно снова.")}</div>`}
    <${PathField} name="backup" label=${L("Folder for the copy", "Папка для копии")} /></div>`;
  ask({ title: L("Make a backup", "Сделать резервную копию"), body, actions: [[L("Cancel", "Отмена")], [L("Copy", "Скопировать"), async () => {
    const answer = Link.tell("backup", { folder: S.backup });
    const early = await Promise.race([answer, new Promise((done) => setTimeout(done, 700, "works"))]);      // a refusal comes at once and leaves the window open
    if (early !== "works" && refused(early)) return;
    update({ dialog: null });
    const made = await answer;
    if (!refused(made)) say(L(`The backup is ready and compared: ${made.folder}`, `Копия готова и сверена: ${made.folder}`));
  }, true]] });
}

async function restoreBackup() {
  const places = await askPlaces();
  if (!places) return;
  S.backup = places.backups.length ? places.backups[0].folder : "";
  const body = () => html`<div class="stack"><p>${L("The copy becomes one more project, every file is compared with its checksum. The present project stays as it is.", "Из копии получится ещё один проект, каждый файл сверится с контрольной суммой. Нынешний проект останется как есть.")}</p>
    ${places.backups.length ? html`<div class="stack" style="gap:6px">${places.backups.map((b) => html`<button type="button" class=${`btn ${S.backup === b.folder ? "on" : ""}`} style="text-align:left" onClick=${() => update({ backup: b.folder })}><b>${b.name}, ${day(b.made)}</b> <span class="muted">${size(b.bytes)}, ${b.folder}</span></button>`)}</div>` : html`<p class="muted">${L("No backup was found on the disks. If you have one elsewhere, write its folder.", "На дисках копий не нашлось. Если копия лежит в другом месте, напиши её папку.")}</p>`}
    <${PathField} name="backup" label=${L("Folder of the backup", "Папка копии")} /></div>`;
  ask({ title: L("Restore from a backup", "Восстановить из копии"), body, actions: [[L("Cancel", "Отмена")], [L("Restore", "Восстановить"), async () => {
    const answer = Link.tell("restore", { source: S.backup }), early = await Promise.race([answer, new Promise((done) => setTimeout(done, 700, "works"))]);
    if (early !== "works" && refused(early)) return;
    update({ dialog: null });
    const made = await answer;
    if (refused(made)) return;
    ask({ title: L("The backup is restored", "Копия восстановлена"), body: html`<p>${L(`${fmt(made.files)} files are compared and lie in`, `Файлов сверено: ${fmt(made.files)}. Они лежат в`)} <span class="mono">${made.folder}</span>. ${L("Open it now? The present project stays where it is.", "Открыть его сейчас? Нынешний проект останется на месте.")}</p>`,
      actions: [[L("Stay here", "Остаться здесь")], [L("Open the restored project", "Открыть восстановленный"), () => { update({ dialog: null }); openProject(made.folder); }, true]] });
  }, true]] });
}

const THROWN = { poses: () => L("Pose", "Поза"), movements: () => L("Movement", "Движение"), scenes: () => L("Scene", "Сцена"), rulers: () => L("Measurement", "Измерение"), zeros: () => L("Zero", "Ноль"), take: () => L("Broken recording", "Испорченная запись"), work: () => L("Broken recording", "Испорченная запись") };
const loadTrash = async () => { const trash = await Link.tell("trash"); if (Array.isArray(trash)) update({ trash }); };
function Trash() {
  useEffect(() => { loadTrash(); }, [Link.program.folder]);
  const list = S.trash || [], bytes = list.reduce((a, one) => a + one.bytes, 0), name = (one) => (THROWN[one.kind] ? `${THROWN[one.kind]()}${one.name ? ` ${quote(one.name)}` : ""}` : recordName(one.id));
  const back = async (one) => { if (await tell("trash_return", { file: one.file })) { say(L("It is back in its place.", "Вернулось на своё место.")); loadTrash(); } };
  const empty = () => ask({ title: L("Empty the trash?", "Очистить корзину?"), body: html`<p>${L(`${list.length} things, ${size(bytes)}, will be deleted for good. Nobody can return them, only a backup made before they were thrown away has them.`, `Навсегда удалится: ${list.length}, ${size(bytes)}. Вернуть их будет нельзя, они останутся только в копиях, сделанных до удаления.`)}</p>`, actions: [[L("Cancel", "Отмена"), null, true], [L("Delete for good", "Удалить навсегда"), async () => { update({ dialog: null }); if (await tell("trash_empty")) loadTrash(); }]] });
  return html`<${Card} title=${L("Trash", "Корзина")} right=${list.length ? size(bytes) : ""}>
    ${list.length ? html`<div class="attempts"><table class="tight"><tbody>${list.map((one) => html`<tr key=${one.file}><td>${name(one)}<div class="muted small">${day(one.at)}, ${size(one.bytes)}</div></td><td class="r">${one.returns && html`<${Btn} kind="small" onClick=${() => back(one)}>${L("Return", "Вернуть")}<//>`}</td></tr>`)}</tbody></table></div>` : html`<p class="muted">${L("The trash is empty.", "Корзина пуста.")}</p>`}
    ${list.length > 0 && html`<div class="row" style="margin-top:10px;justify-content:flex-end"><${Btn} kind="small" onClick=${empty}>${L("Empty…", "Очистить…")}<//></div>`}<//>`;
}

SCREENS.settings.view = () => {
  const { folder, free, settings, keys, records, rules } = Link.program, live = Link.live, copying = Link.copies && Link.copies.running, used = Object.keys(records).reduce((a, id) => a + bytesOf(id), 0), facts = settings && settings.facts;
  const of = (kind) => Object.keys(records).filter((id) => id.startsWith(`${kind}/`)), inside = [["takes", L("Recorded episodes", "Записанные эпизоды")], ["datasets", L("Datasets", "Наборы")], ["runs", L("Trainings", "Обучения")], ["models", L("Models", "Модели")], ["calibrations", L("Calibrations", "Калибровки")], ["trials", L("Trials", "Испытания")]];
  const seconds = (s) => `${fmt(s, 1)} ${L("s", "с")}`, hottest = live && live.arms.follower.heat_limit;
  return html`<${Screen} id="settings" main=${{ label: L("Make a backup", "Сделать резервную копию"), disabled: !settings || Boolean(copying), onClick: makeBackup }} more=${html`<${Btn} disabled=${!settings || Boolean(copying)} why=${settings ? L("Another copying is going on.", "Сейчас идёт другое копирование.") : L("The project folder is not available now.", "Папка проекта сейчас недоступна.")} onClick=${restoreBackup}>${L("Restore…", "Восстановить…")}<//>`}
    hint=${settings && settings.backup ? L(`Last backup: ${day(settings.backup.at)}, ${settings.backup.folder}`, `Последняя копия: ${day(settings.backup.at)}, ${settings.backup.folder}`) : L("There is no backup yet.", "Резервной копии ещё нет.")}>
    ${copying && html`<${Card} accent title=${copying.what === "backup" ? L("The backup is being made", "Создаётся резервная копия") : L("The backup is being restored", "Копия восстанавливается")} right=${pct(copying.part)}><${Progress} value=${copying.part} label=${L("Copied", "Скопировано")} />
      <div class="row between" style="margin-top:8px"><span class="muted" style="word-break:break-all">${copying.folder}${copying.left === null ? "" : L(`, about ${minutes(copying.left)} left`, `, осталось около ${minutes(copying.left)}`)}</span><${Btn} kind="small" onClick=${() => tell("copy_cancel")}>${L("Cancel", "Отмена")}<//></div><//>`}
    <div class="grid g2">
      <div class="stack" style="gap:16px">
      <${Card} title=${L("Program", "Программа")}>
        <div class="row between"><span>Язык · Language</span><${Seg} label=${L("Language", "Язык")} value=${S.lang} onChange=${setLanguage} items=${[["en", "English"], ["ru", "Русский"]]} /></div>
        <p class="muted small" style="margin-top:12px">${L("Your data stays on this computer. Only a model that you publish yourself goes to the internet.", "Твои данные остаются на этом компьютере. В интернет попадёт только модель, которую ты опубликуешь.")}</p>
        <p class="muted small">Perhovin Studio ${Link.program.version}</p><//>
      <${Card} title=${L("Data of this project", "Данные этого проекта")}>
        <p class="mono" style="word-break:break-all">${folder}</p>
        <table class="tight" style="margin-top:8px"><tbody><tr><td>${L("In use", "Занято")}</td><td class="r">${size(used)}</td></tr><tr><td>${L("Free on this disk", "Свободно на этом диске")}</td><td class="r">${free === null ? "–" : size(free)}</td></tr></tbody></table>
        <${More} label=${L("What takes the space", "Что занимает место")}><table class="tight"><tbody>${inside.map(([kind, name]) => html`<tr><td>${name}</td><td class="r"><b>${of(kind).length}</b></td><td class="r muted">${of(kind).length ? size(of(kind).reduce((a, id) => a + bytesOf(id), 0)) : ""}</td></tr>`)}</tbody></table><//>
        <div class="row" style="margin-top:10px;justify-content:flex-end"><span class="row nowrap"><${Btn} kind="small" disabled=${!settings} why=${L("The project folder is not available now.", "Папка проекта сейчас недоступна.")} onClick=${() => tell("open_folder")}>${L("Open", "Открыть")}<//><${Btn} kind="small" onClick=${() => go("projects", "list")}>${L("Projects", "Проекты")}<//></span></div><//>
      ${settings && html`<${Trash} />`}
      ${facts && live && html`<${Fold} title=${L("Limits for the arm", "Пределы для руки")} note=${L("angles and speeds of six joints", "углы и скорости шести суставов")}>
        <table class="tight"><thead><tr><th>${L("Joint", "Сустав")}</th><th class="r">${L("Angle", "Угол")}</th><th class="r">${L("Greatest speed", "Наибольшая скорость")}</th></tr></thead><tbody>${JOINTS.map((_, i) => html`<tr><td>${joint(i)}</td><td class="r">${inner(live.limits[i]).map((v) => fmt(v)).join("…")}${unit(i)}</td><td class="r">${fmt(facts.speed_max[i])}${i === 5 ? L("%/s", " %/с") : L("°/s", "°/с")}</td></tr>`)}</tbody></table>
        <p class="muted small" style="margin-top:8px">${L("Angles come from the calibration and can be narrowed on the Arm screen. Speeds are the fastest movements this arm has shown while a person led it.", "Углы взяты из калибровки, сузить их можно на экране «Рука». Скорости взяты из самых быстрых движений этой руки, когда её вёл человек.")}</p><//>`}
      </div>
      <div class="stack" style="gap:16px">
      ${settings && html`<${Card} title=${L("Keys", "Клавиши")}>
        <div class="setting"><div class="top"><label for="stopkey">${L("Key that stops the arm", "Клавиша, которая останавливает руку")}</label><select id="stopkey" value=${settings.stop_key} onChange=${async (e) => { if (!await tell("stop_key", { value: e.target.value })) e.target.value = settings.stop_key; }}>${keys.map((k) => html`<option value=${k}>${k}</option>`)}</select></div>
          <div class="affects">${L("Works from any window, but only while the arm moves. The rest of the time the key belongs to other programs. If Windows does not give it, the arm does not start.", "Работает из любого окна, но только пока рука движется. В остальное время клавиша принадлежит другим программам. Если Windows её не отдаст, рука не поедет.")}</div></div>
        <table class="tight" style="margin-top:8px"><tbody>${[[L("Space", "Пробел"), L("start and finish an episode", "начать и закончить эпизод")], ["R", L("record it again", "переписать эпизод")], ["Enter", L("keep it", "оставить эпизод")], ["P", L("wait: the next one does not start by itself", "подождать: следующий сам не начнётся")], ["V", L("hold it and say a command", "держать и говорить команду")], ["↑ ↓", L("the episode above or below in the list", "эпизод выше или ниже в списке")]].map(([key, what]) => html`<tr><td style="width:90px"><kbd>${key}</kbd></td><td class="muted">${what}</td></tr>`)}</tbody></table>
        <p class="muted small" style="margin-top:6px">${L("V works on every screen, the arrows on “Data”, the others on “Record”.", "V работает на любом экране, стрелки в «Данных», остальные на экране «Запись».")}</p><//>`}
      <${Fold} title=${L("When the arm stops by itself", "Когда рука останавливается сама")} note=${L("seven rules", "семь правил")}>
        <table class="tight"><tbody>${[
          [L("The window is closed or hangs", "Окно закрыто или зависло"), seconds(rules.window)], [L("The program is silent", "Программа молчит"), seconds(rules.program)], [L("The arm does not answer", "Рука не отвечает"), seconds(rules.arm)],
          [L("A camera gives no new picture", "Нет новой картинки с камеры"), seconds(rules.camera)], [L("The next command is late", "Опоздала следующая команда"), seconds(rules.goal)],
          [L("Voltage of the follower", "Напряжение follower"), `< ${fmt(rules.volts[0], 1)} ${L("or", "или")} > ${fmt(rules.volts[1], 1)} ${L("V", "В")}`],
          [L("Temperature of a motor", "Температура мотора"), hottest ? `≥ ${fmt(hottest - rules.heat_margin)} °C` : "–"]].map(([name, value]) => html`<tr><td>${name}</td><td class="r">${value}</td></tr>`)}</tbody></table>
        <p class="muted small" style="margin-top:8px">${L("Voltage and temperature stop the arm after three such readings in a row, about 0.1 s.", "По напряжению и температуре рука останавливается после трёх таких показаний подряд, это около 0,1 с.")} ${L(`Temperature: ${rules.heat_margin} °C before the motors of the follower switch themselves off. That point is read from the motors.`, `Температура: за ${rules.heat_margin} °C до того, как моторы follower отключатся сами. Эта граница читается из моторов.`)}</p><//>
      </div>
    </div><//>`;
};
