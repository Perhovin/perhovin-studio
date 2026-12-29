// The virtual arm with weight, friction and things. MuJoCo calculates it in the process of the arm and draws the pictures.
SCREENS.simulation = {
  name: () => L("Simulation", "Симуляция"),
  lead: () => L("The same arm, table and cameras without hardware.", "Та же рука, стол и камеры, но без железа."),
  explain: () => ({
    what: L("A virtual copy of the arm, the table and your things. It takes the same commands as the real arm.", "Виртуальная копия руки, стола и твоих предметов. Она принимает те же команды, что и настоящая рука."),
    why: L("You can try a movement where nothing breaks. But light, friction and motors differ from the real ones (sim-to-real gap), so success here proves nothing about the real arm.", "Движение можно попробовать там, где ничего не сломается. Но свет, трение и моторы отличаются от настоящих (sim-to-real gap), поэтому успех здесь ничего не доказывает о настоящей руке."),
    example: L("Repeat an episode: the virtual arm gets the commands of your real one, and the recorded picture of the same moment is beside it. If a joint turned the other way, you would see it at once.", "Повтори эпизод: виртуальная рука получит команды твоей настоящей, а рядом пойдёт записанная картинка того же момента. Если бы сустав поворачивался в другую сторону, это было бы видно сразу."),
  }),
};

// The free view is drawn only while somebody looks at it, so the window keeps asking.
const Look = { turn: 140, lift: -28, away: 900 };
const askView = () => { if (Link.live && Link.live.simulation && Link.connected) Link.tell("view", Look); };
function FreeView() {
  useEffect(() => { askView(); const again = setInterval(askView, 1000); return () => clearInterval(again); }, []);
  const drag = (e) => {
    const start = { x: e.clientX, y: e.clientY, ...Look }, move = (m) => { Look.turn = start.turn - (m.clientX - start.x) * .4; Look.lift = Logic.clamp(start.lift - (m.clientY - start.y) * .3, -89, -5); askView(); };
    const end = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", end); };
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", end);
  };
  const zoom = (by) => { Look.away = Logic.clamp(Look.away * by, 300, 1500); askView(); };
  return html`<div class="free"><div onPointerDown=${drag}><${Picture} name="view" label=${L("The simulation", "Симуляция")} /></div><div class="zoom"><${Btn} kind="small" title=${L("Closer", "Ближе")} onClick=${() => zoom(0.85)}>+<//><${Btn} kind="small" title=${L("Further", "Дальше")} onClick=${() => zoom(1.18)}>−<//></div></div>`;
}

const LEADS = () => [["episode", L("Episode", "Эпизод")], ["movement", L("Movement", "Движение")], ["leader", L("Leader", "Leader")], ["sliders", L("Sliders", "Ползунки")], ["point", L("Coordinates", "Координаты")]];
async function startHere(command, params) {
  if (!Link.live.power && !await tell("power", { on: true })) return;
  tell(command, params);
}

const SHAPES = { box: () => L("Block", "Брусок"), cylinder: () => L("Cylinder", "Цилиндр"), ball: () => L("Ball", "Шар"), tube: () => L("Tube with a cap", "Пробирка с колпачком"), tray: () => L("Container", "Ёмкость"), spot: () => L("Mark on the table", "Метка на столе") };
const sizeText = ({ shape, size: [a, b, c] }) => (shape === "ball" ? `⌀ ${fmt(a)}` : shape === "cylinder" ? `⌀ ${fmt(a)} × ${fmt(c)}` : shape === "spot" ? `${fmt(a)} × ${fmt(b)}` : `${fmt(a)} × ${fmt(b)} × ${fmt(c)}`);

// The things on the table. A new one gets a free place, then the person corrects it.
function Things({ scene, set }) {
  const { limits: { thing: limit, things: most }, start } = Link.program.table, { things } = scene, chosen = things.find((one) => one.id === S.thing), [shape, setShape] = useState("box");
  const change = (patch) => set({ things: things.map((one) => (one.id === chosen.id ? { ...one, ...patch } : one)) });
  const add = async () => {
    let n = 1; while (things.some((one) => one.id === `thing-${n}`)) n++;
    const base = shape === "tray" ? start.things.tray : shape === "tube" ? start.things.tube : start.things.box, free = [[230, 60], [230, 0], [260, 120], [200, -80], [260, -140], [210, 200], [150, 150], [300, 40]].find(([x, y]) => things.every((one) => Math.hypot(one.x - x, one.y - y) > (one.size[0] + base.size[0]) / 2)) || [300, -150];
    const one = { ...base, id: `thing-${n}`, name: `${SHAPES[shape]()}${things.some((t) => two(t.name) === SHAPES[shape]()) ? ` ${n}` : ""}`, shape, x: free[0], y: free[1], fixed: ["tray", "spot"].includes(shape), ...(shape === "spot" && { size: [90, 90, 1], colour: "#f2c230" }) };
    if (await tell("scene", { scene: { ...scene, things: [...things, one] } })) update({ thing: one.id });
  };
  const number = (key, title, unitName, affects = "") => html`<${Setting} name=${title} value=${Math.round(chosen[key])} onChange=${(v) => change({ [key]: v })} min=${limit[key][0]} max=${limit[key][1]} start=${Math.round(chosen[key])} unitName=${unitName} affects=${affects} />`;
  const size = (i, title) => html`<${Setting} name=${title} value=${Math.round(chosen.size[i])} onChange=${(v) => change({ size: chosen.size.map((old, k) => (k === i || (i === 0 && ["ball", "cylinder"].includes(chosen.shape) && (k === 1 || chosen.shape === "ball")) ? v : old)) })} min=${limit.size[0]} max=${limit.size[1]} start=${Math.round(chosen.size[i])} unitName=${mm()} affects="" />`;
  const round = chosen && ["ball", "cylinder"].includes(chosen.shape);
  return html`<table class="tight things"><tbody>${things.map((one) => html`<tr key=${one.id} class=${one === chosen ? "on" : ""}><td style="width:34px"><i class="colour" style=${{ background: one.colour }}></i></td><td><b>${two(one.name)}</b> <span class="muted small">${SHAPES[one.shape]()}, ${sizeText(one)} ${mm()}${one.fixed ? "" : `, ${fmt(one.mass)} ${L("g", "г")}`}</span></td>
      <td class="r"><${Btn} kind="small" onClick=${() => update({ thing: one === chosen ? null : one.id })}>${one === chosen ? L("Done", "Готово") : L("Change", "Изменить")}<//> <button type="button" class="btn small" aria-label=${L(`Remove ${two(one.name)}`, `Убрать ${two(one.name)}`)} onClick=${() => set({ things: things.filter((t) => t !== one) })}>×</button></td></tr>`)}</tbody></table>
    ${chosen && html`<div class="note" style="margin:8px 0;background:var(--soft)"><div class="row wrap"><label class="row small">${L("Name", "Название")} <input type="text" maxlength="40" value=${two(chosen.name)} onChange=${(e) => e.target.value.trim() && change({ name: e.target.value })} /></label>
        <label class="row small">${L("Shape", "Форма")} <select value=${chosen.shape} onChange=${(e) => change({ shape: e.target.value, fixed: chosen.fixed || ["tray", "spot"].includes(e.target.value) })}>${Object.keys(SHAPES).map((id) => html`<option value=${id} selected=${id === chosen.shape}>${SHAPES[id]()}</option>`)}</select></label>
        <label class="row small">${L("Colour", "Цвет")} <input type="color" value=${chosen.colour} onChange=${(e) => change({ colour: e.target.value })} /></label>
        ${!["tray", "spot"].includes(chosen.shape) && html`<label class="row small"><input type="checkbox" checked=${!chosen.fixed} onChange=${(e) => change({ fixed: !e.target.checked })} /> ${L("the arm can move it", "рука может его двигать")}</label>`}</div>
      <div class="thing-form">${size(0, round ? L("Diameter", "Диаметр") : L("Length", "Длина"))}${!round && size(1, L("Width", "Ширина"))}${!["ball", "spot"].includes(chosen.shape) && size(2, L("Height", "Высота"))}
        ${number("x", L("Forward from the arm", "Вперёд от руки"), mm())}${number("y", L("To the left (minus: to the right)", "Влево (минус: вправо)"), mm())}${!round && number("turn", L("Turn", "Поворот"), "°")}${!chosen.fixed && number("mass", L("Mass", "Масса"), L("g", "г"), L("Weigh the real one, the start value is a guess.", "Взвесь настоящий, начальное значение приблизительное."))}</div></div>`}
    <div class="row wrap" style="margin-top:8px"><select aria-label=${L("What to add", "Что добавить")} value=${shape} onChange=${(e) => setShape(e.target.value)}>${Object.keys(SHAPES).map((id) => html`<option value=${id}>${SHAPES[id]()}</option>`)}</select><${Btn} kind="small" disabled=${things.length >= most} why=${L(`At most ${most} things.`, `Не больше ${most} предметов.`)} onClick=${add}>${L("Add to the table", "Поставить на стол")}<//>
      ${!things.length && html`<span class="muted small">${L("The table is empty. Add what the arm works with.", "Стол пуст. Добавь то, с чем работает рука.")}</span>`}</div>`;
}

SCREENS.simulation.view = () => {
  const live = useLive(), { settings: { scene }, table, library } = Link.program, sim = live && live.simulation, movements = Object.entries(library ? library.movements : {}), chosen = library && library.movements[S.run] ? S.run : (movements[0] || [])[0];
  if (!live || !sim) {
    const other = live && live.arm === "real";
    return html`<${Screen} id="simulation" main=${other ? { label: L("Use the virtual arm", "Взять виртуальную руку"), onClick: () => chooseArm("virtual"), disabled: Boolean(live.source || live.power) } : null} hint=${other && live.power ? L("The motors of the real arm have power. Bring it to the pose of rest and release them first.", "Моторы настоящей руки включены. Сначала приведи её в позу покоя и освободи моторы.") : ""}>
      ${other && html`<${Now} title=${L("The simulation works with the virtual arm", "Симуляция работает с виртуальной рукой")} note=${L("Here you can try a movement where nothing can break. Now the real arm is chosen.", "Здесь можно попробовать движение там, где ничего не сломается. Сейчас выбрана настоящая рука.")} />`}
      ${!other && html`<div class="note">${live ? L("The simulation did not start. Close Perhovin Studio and open it again. The virtual arm works without it too, with recorded pictures.", "Симуляция не запустилась. Закрой Perhovin Studio и открой снова. Виртуальная рука работает и без неё, с записанными картинками.") : L("Starting…", "Запускается…")}</div>`}<//>`;
  }
  const by = S.simulate || (live.episodes ? "episode" : "leader"), moving = live.source, own = sim.own_leader, set = (patch) => tell("scene", { scene: { ...scene, ...patch } }), limit = table.limits.scene, loose = scene.things.find((one) => !one.fixed);
  const start = { episode: { label: L("Repeat the episode", "Повторить эпизод"), onClick: () => startHere("play", { episode: S.episode }), disabled: !live.episodes }, movement: { label: L("Run the movement", "Выполнить движение"), onClick: () => startHere("run", { movement: chosen }), disabled: !chosen },
    leader: { label: L("Follow the leader", "Повторять за leader"), onClick: () => startHere("follow") }, sliders: { label: L("Open the sliders", "Открыть ползунки"), onClick: () => { S.leadBy = "sliders"; go("arm", "control"); } }, point: { label: L("Open coordinates", "Открыть координаты"), onClick: () => go("coordinates") } }[by];
  const main = moving ? { label: L("Stop here", "Остановиться здесь"), onClick: () => tell("finish"), stops: true } : { ...start, disabled: start.disabled || live.stopped };
  const hint = live.stopped ? stoppedHint() : !moving && start.disabled ? (by === "movement" ? L("There is no saved movement yet. Make one on the screen “Arm”, “Poses and movements”.", "Сохранённых движений ещё нет. Собери движение на экране «Рука», «Позы и движения».") : L("The recorded episodes are not here yet.", "Записанных эпизодов здесь ещё нет.")) : moving ? SOURCES[moving]() : html`<${Tag} tone="sim">${L("SIMULATION", "СИМУЛЯЦИЯ")}<//> ${L("Success here does not prove that the real arm can do it.", "Успех здесь не доказывает, что настоящая рука это сможет.")}`;
  const number = (name, title, unitName, affects, step = 1, digits = 0) => html`<${Setting} name=${title} value=${+scene[name].toFixed(digits)} onChange=${(v) => set({ [name]: v })} min=${limit[name][0]} max=${limit[name][1]} step=${step} digits=${digits} start=${table.start.scene[name]} unitName=${unitName} affects=${affects} />`;
  const second = live.episode ? `${fmt(live.episode.second, 1)} ${L("of", "из")} ${fmt(live.episode.seconds, 1)} ${L("s", "с")}` : "";
  return html`<${Screen} id="simulation" main=${main} hint=${hint} more=${html`<${Btn} disabled=${Boolean(moving)} why=${whyNot()} onClick=${() => tell("put_back")}>${L("Put the things back", "Вернуть предметы")}<//>`}>
    <div class="row wrap"><span>${L("Who moves the arm", "Кто двигает руку")}:</span><${Seg} label=${L("Who moves the arm", "Кто двигает руку")} value=${by} onChange=${(simulate) => { if (moving) tell("finish"); update({ simulate }); }} items=${LEADS()} />
      ${by === "episode" && html`<label class="row small">${L("Episode", "Эпизод")} <input type="number" min="0" max=${Math.max(0, live.episodes - 1)} style="width:76px" value=${S.episode} onChange=${(e) => update({ episode: Logic.clamp(Math.round(+e.target.value) || 0, 0, live.episodes - 1) })} /> <span class="muted">${L(`0 to ${live.episodes - 1}`, `от 0 до ${live.episodes - 1}`)}</span></label>`}
      ${by === "movement" && (movements.length ? html`<label class="row small">${L("Movement", "Движение")} <select value=${chosen} onChange=${(e) => update({ run: e.target.value })}>${movements.map(([id, m]) => html`<option value=${id}>${m.name}</option>`)}</select></label>` : html`<span class="muted small">${L("There are no movements yet. Make one in Arm → Poses and movements.", "Движений пока нет. Собери первое в разделе «Рука», «Позы и движения».")}</span>`)}
      ${by === "leader" && html`<label class="row small"><input type="checkbox" checked=${own} disabled=${Boolean(moving)} onChange=${(e) => tell("own_leader", { on: e.target.checked })} /> ${L("My real leader leads. Connect only its USB and its 5 V power; the follower is not touched.", "Ведёт моя настоящая рука-leader. Подключи только её USB и питание 5 В, follower не участвует.")}</label>${own && live.arms.leader.state !== "ok" && html`<span class="muted small">${L("The leader does not answer yet.", "Leader пока не отвечает.")}</span>`}`}
      ${by === "point" && html`<span class="muted small">${L("The arm goes to points on the screen “Coordinates”.", "В точки рука ходит с экрана «Координаты».")}</span>`}</div>
    ${!sim.draws && html`<div class="note bad">${L("The cameras show recorded pictures, because the graphics card could not draw. The arm moves as usual.", "Камеры показывают записанные картинки: видеокарта не смогла рисовать. Рука двигается как обычно.")}</div>`}
    <div class="stage">
      <${FreeView} />
      <div class="cam"><${Picture} name="front" label=${L("From above, simulation", "Сверху, симуляция")} /><span>${L("from above, simulation", "сверху, симуляция")}</span></div>
      <div class="cam"><${Picture} key=${live.episode ? "recorded" : "reference"} name=${live.episode ? "recorded" : "reference"} label=${L("From above, for comparison", "Сверху, для сравнения")} /><span>${live.episode ? `${L("recorded", "запись")}, ${second}` : projectNow().view ? L("remembered view", "запомненный вид") : L("no view is remembered yet", "вид ещё не запомнен")}</span></div>
    </div>
    <div class="row between muted small"><span>${L("Drag to look around.", "Потяни, чтобы осмотреться.")} ${L("A model leads it on the screen “Run”, episodes are recorded on “Record”.", "Модель ведёт её на экране «Работа», эпизоды пишутся на экране «Запись».")}</span><span>${sim.there === true ? L("The object is at the goal", "Предмет у цели") : loose && sim.places[loose.id] ? `${two(loose.name)}: ${placeText(toPerson(Object.fromEntries(["x", "y", "z"].map((key, i) => [key, sim.places[loose.id][i]]))))} ${mm()}` : ""}</span></div>
    <${Fold} title=${L("Scene", "Сцена")} note=${L("things on the table, light, saved scenes", "предметы на столе, свет, сохранённые сцены")} open=${!scene.things.length}><div class="row wrap" style="gap:6px;margin-bottom:8px"><${Btn} kind="small" onClick=${() => tell("scene_use", { what: "start" })}>${L("The scene of the beginning", "Начальная сцена")}<//>
        ${Object.entries(library.scenes).map(([id, s]) => html`<span class="row" style="gap:2px"><${Btn} kind="small" onClick=${() => tell("scene_use", { what: id })}>${s.name}<//><button type="button" class="btn small" aria-label=${L(`Delete ${s.name}`, `Удалить ${s.name}`)} onClick=${() => remove("scene", id, s.name)}>×</button></span>`)}
        <${Btn} kind="small" onClick=${() => askName(L("Save the scene", "Сохранить сцену"), L(`Scene ${Object.keys(library.scenes).length + 1}`, `Сцена ${Object.keys(library.scenes).length + 1}`), async (name) => { const saved = await send("scene_save", { name }); if (saved) say(L(`Saved: ${saved.name}.`, `Сохранено: ${saved.name}.`)); })}>${L("Save this scene…", "Сохранить эту сцену…")}<//></div>
      <${Things} scene=${scene} set=${set} />
      <${More}><div class="grid g2" style="gap:0 28px">
          ${number("light", L("Light", "Свет"), "×", L("How bright the pictures are.", "Насколько яркие картинки."), 0.1, 1)}
          ${number("camera", L("Height of the top camera", "Высота верхней камеры"), mm(), L("How much of the table the camera sees.", "Сколько стола видит камера."))}
          ${number("friction", L("Friction", "Трение"), "", L("How easily a thing slips out of the gripper. The start value is a guess.", "Насколько легко предмет выскальзывает из захвата. Начальное значение приблизительное."), 0.1, 1)}
          <div class="setting"><label class="row"><input type="checkbox" checked=${scene.mat.there} onChange=${(e) => set({ mat: { ...scene.mat, there: e.target.checked } })} /> ${L("A mat lies on the table", "На столе лежит коврик")}</label>${scene.mat.there && html`<label class="row small" style="margin-top:6px">${L("Its colour", "Его цвет")} <input type="color" value=${scene.mat.colour} onChange=${(e) => set({ mat: { ...scene.mat, colour: e.target.value } })} /></label>`}</div></div><//><//>
    <${SameAsReal} /><//>`;
};

// The same movement on both arms, and the last repeated episode.
function SameAsReal() {
  const runs = Object.values(Link.program.library.movements).filter((m) => m.compared && (m.compared.virtual || m.compared.real)), last = S.simulated;
  return html`<${Fold} title=${L("Same as the real arm?", "Как у настоящей?")} open=${Boolean(last)} note=${last ? "" : L("repeat an episode to compare", "повтори эпизод, чтобы сравнить")}>
    ${last ? html`<${Check} state="good" title=${L(`Episode ${last.params.episode} against its recording`, `Эпизод ${last.params.episode} против своей записи`)} value=${eventText(last, "more")} />` : html`<p class="muted small">${L("Repeat an episode: the program compares the angles of the virtual arm with the ones your real arm had at the same moments.", "Повтори эпизод: программа сравнит углы виртуальной руки с теми, что были у твоей настоящей в те же моменты.")}</p>`}
    ${runs.map((m) => { const { virtual, real, most, joint: name, same_way: way } = m.compared, both = most !== undefined; return html`<${Check} state=${!both ? "none" : way && most < 3 ? "good" : "warn"} title=${m.name} value=${both ? `${way ? L("All joints turned the same way.", "Все суставы повернулись в одну сторону.") : L("Some joint turned the other way!", "Какой-то сустав повернулся в другую сторону!")} ${L("Largest difference at the end of a step", "Самая большая разница в конце шага")}: ${fmt(most, 1)}° (${word("joint", name)})` : virtual ? L("Done only by the virtual arm. Run it on the real one to compare.", "Выполнено только виртуальной рукой. Выполни на настоящей, чтобы сравнить.") : real ? L("Done only by the real arm. Run it here to compare.", "Выполнено только настоящей рукой. Выполни здесь, чтобы сравнить.") : ""} />`; })}
    ${!runs.length && html`<p class="muted small">${L("A movement that both arms have done is compared here step by step.", "Движение, которое выполнили обе руки, сравнивается здесь по шагам.")}</p>`}<//>`;
}
