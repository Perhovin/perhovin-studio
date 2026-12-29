// The gripper goes to a point on the table. The person counts from the zero on the table, the program from the frame of the arm.
const AXES = ["x", "y", "z"], placeNow = () => Link.program.settings.place;
const toArm = (p) => ({ ...p, ...Object.fromEntries(AXES.map((k, i) => [k, p[k] + placeNow().origin[i]])) });
const toPerson = (p) => ({ ...p, ...Object.fromEntries(AXES.map((k, i) => [k, Math.round((p[k] - placeNow().origin[i]) * 10) / 10])) });
const only = ({ x, y, z, tilt, turn }) => ({ x, y, z, tilt, turn });
const mm = () => L("mm", "мм");
const placeText = (p) => `X ${fmt(p.x)}, Y ${fmt(p.y)}, Z ${fmt(p.z)}`;

SCREENS.coordinates = {
  name: () => L("Coordinates", "Координаты"),
  lead: () => L("Send the gripper to a point on the table in millimetres.", "Отправить захват в точку на столе в миллиметрах."),
  explain: () => {
    const { above, thing } = Link.program.table, there = above && toPerson(above);
    return {
      what: L("You give a point, the program finds the joint angles that bring the gripper there. This is called inverse kinematics. The point belongs to the end of the jaw that does not move.", "Ты задаёшь точку, программа находит углы суставов, при которых захват окажется в ней. Это называется обратной кинематикой. Точка относится к концу неподвижной губки."),
      why: L("You can place the gripper by numbers instead of moving each joint. The arm has five joints, so not every tilt is possible at every point.", "Захват можно поставить по числам, а не двигать каждый сустав. У руки пять суставов, поэтому не всякий наклон возможен в каждой точке."),
      example: there && L(`${placeText(there)} mm is a place about 60 mm above this thing in the scene: ${two(thing)}. The jaws are on both sides of it.`, `${placeText(there)} мм: это место примерно в 60 мм над предметом сцены: ${two(thing)}. Губки по обе стороны от него.`),
    };
  },
};

// Every change of the point asks the arm process for a new way. Nothing moves until the main button is pressed.
const Way = { timer: 0, number: 0 };
function setPoint(patch, now = false) {
  update({ point: { ...S.point, ...patch }, plan: null });
  clearTimeout(Way.timer);
  Way.timer = setTimeout(() => lookForWay(now), now ? 0 : 200);
}
async function lookForWay(thenGo = false) {
  if (S.page !== "coordinates" || !S.point || !position() || Link.live.source) return;
  const number = ++Way.number, answer = await Link.tell("plan", { point: only(toArm(S.point)) });
  if (number !== Way.number) return;
  update({ plan: answer || null });
  if (thenGo && S.plan && S.plan.plan) goToPoint();
}
async function goToPoint() {
  if (!S.plan || !S.plan.plan) return;
  const answer = await Link.tell("point", { plan: S.plan.plan, point: only(toArm(S.point)) });
  refused(answer);
  if (answer && answer.refused === "plan_old") lookForWay();
}
const cameTo = () => { Way.number++; S.plan = null; setTimeout(lookForWay, 300); };       // called when a movement is over

function keepPoint() {
  const { plan, point } = S, points = savedPoints();
  askName(L("Save the point", "Сохранить точку"), L(`Point ${points.length + 1}`, `Точка ${points.length + 1}`), async (name) => {
    const saved = await send("point_save", { name, point: only(toArm(point)), angles: plan.end });
    if (saved) say(L(`Saved: ${saved.name}. It can also be a step of a movement in “Poses and movements”.`, `Сохранено: ${saved.name}. Точка может быть и шагом движения в «Позах и движениях».`));
  });
}
const savedPoints = () => Object.entries(Link.program.library.poses).filter(([, pose]) => pose.point);
const movementOfPoints = () => { update({ movement: { id: null, name: "", saved: false, steps: savedPoints().map(([pose]) => ({ pose, speed: 20, pause: 0.5 })) } }); go("arm", "poses"); };

function Axis({ id, name, what, unitName, min, max }) {
  const value = S.point[id], step = id === "tilt" || id === "turn" ? 5 : S.step, set = (v, pressed) => setPoint({ [id]: Math.round(Logic.clamp(v, min, max) * 10) / 10 }, pressed && S.atOnce);
  return html`<div class="axis"><label for=${`axis-${id}`}><b>${name}</b><span class="muted small">${what}</span></label>
    <div class="row"><${Btn} kind="small" title=${`${name} −${step}`} onClick=${() => set(value - step, true)}>−${step}<//><input id=${`axis-${id}`} type="number" step="1" min=${min} max=${max} value=${value} onChange=${(e) => e.target.value !== "" && Number.isFinite(+e.target.value) && set(+e.target.value)} /><span class="unit">${unitName}</span><${Btn} kind="small" title=${`${name} +${step}`} onClick=${() => set(value + step, true)}>+${step}<//></div></div>`;
}

SCREENS.coordinates.view = () => {
  const live = useLive(), { settings, table } = Link.program, { point, plan } = S, now = live && live.gripper && toPerson(live.gripper), moving = live && live.source;
  useEffect(() => { if (!S.point && table) setPoint(table.above ? only(toPerson(table.above)) : { x: 150, y: 0, z: 60, tilt: -90, turn: 0 }); else lookForWay(); return () => { Way.number++; clearTimeout(Way.timer); }; }, []);
  useEffect(() => { if (live && live.gripper) lookForWay(); }, [Boolean(live && live.gripper), live && live.arm, live && live.power, Boolean(moving), JSON.stringify(settings.place), JSON.stringify(settings.scene.things)]);
  if (!point || !table) return html`<${Screen} id="coordinates" main=${null} hint=""><//>`;
  const ok = plan && plan.plan, bad = plan && (plan.no ? wayText(plan.no) : plan.refused && plan.refused !== "moving" ? refusedText(plan) : "");
  const main = !live || !live.power ? { label: L("Turn the motors on", "Включить моторы"), onClick: powerOn, disabled: !position() } : moving ? { label: L("Stop here", "Остановиться здесь"), onClick: () => tell("finish"), stops: true } : { label: L("Go to the point", "Перейти в точку"), onClick: goToPoint, disabled: !ok || !canStart() };
  const hint = !live ? "" : live.stopped ? stoppedHint() : !position() ? offHint() : moving ? SOURCES[moving]() : bad ? L("The arm will not go there.", "Туда рука не пойдёт.") : !ok ? L("Looking for a way…", "Ищу путь…") : !live.power ? offHint() : L("The orange line is the way of the gripper. The arm moves only after the button.", "Оранжевая линия показывает путь захвата. Рука двинется только после кнопки.");
  const drawing = { target: { p: AXES.map((k) => toArm(point)[k]), bad: Boolean(bad) }, line: ok && !moving ? plan.line : null, ghosts: ok && !moving ? plan.poses : null, ring: plan && plan.ring, zone: true };
  return html`<${Screen} id="coordinates" main=${main} hint=${hint} more=${ok && html`<${Btn} onClick=${keepPoint}>${L("Save the point…", "Сохранить точку…")}<//>`}>
    <div class="grid" style="grid-template-columns:minmax(0,1fr) 344px">
      <div class="stack" style="gap:14px">
        <div class="grid g2" style="gap:12px">
          <div><${ArmView} height=${300} ...${drawing} label=${L("The arm and its way", "Рука и её путь")} /><p class="muted small">${L("The shadow shows the way before the arm moves. Drag to look around", "Тень показывает путь до того, как рука двинется. Потяни, чтобы осмотреться")}</p></div>
          <div><${ArmView} view="top" height=${300} ...${drawing} onPick=${(x, y) => setPoint({ x: Math.round(x - placeNow().origin[0]), y: Math.round(y - placeNow().origin[1]) })} label=${L("View from above", "Вид сверху")} /><p class="muted small">${L("From above. Blue: where the arm reaches at this height and tilt. A click puts the point there", "Сверху. Синим: куда рука достаёт при этой высоте и наклоне. Щелчок ставит туда точку")}</p></div></div>
        ${bad && html`<div class="note bad" role="alert"><b>${L("The arm does not go there.", "Туда рука не пойдёт.")}</b> ${bad}</div>`}
        <div class="grid pair">
          <${Card} title=${L("Gripper now", "Захват сейчас")}><div class="stats">${[["X", "x", mm()], ["Y", "y", mm()], ["Z", "z", mm()], [L("Tilt", "Наклон"), "tilt", "°"]].map(([name, key, u]) => html`<div><span class="muted small">${name}, ${u}</span><b class="num">${now ? fmt(now[key]) : "–"}</b></div>`)}</div><//>
          <${Card} title=${L("Saved points", "Сохранённые точки")} right=${savedPoints().length > 1 && html`<${Btn} kind="small" onClick=${movementOfPoints}>${L("Make a movement", "Собрать движение")}<//>`}><div class="row wrap" style="gap:6px">
            ${table.above && html`<${Btn} kind="small" onClick=${() => setPoint(only(toPerson(table.above)))}>${L("Above the object", "Над предметом")}<//>`}
            ${savedPoints().map(([id, pose]) => html`<span class="row" style="gap:2px"><${Btn} kind="small" title=${placeText(toPerson(pose.point))} onClick=${() => setPoint(only(toPerson(pose.point)))}>${pose.name}<//><button type="button" class="btn small" aria-label=${L(`Delete ${pose.name}`, `Удалить ${pose.name}`)} onClick=${() => remove("pose", id, pose.name)}>×</button></span>`)}</div><//>
        </div>
      </div>
      <div class="stack" style="gap:14px">
        <${Card} title=${L("Point", "Точка")} right=${html`<span class="row small"><span>${L("Step of − and +", "Шаг − и +")}</span><${Seg} label=${L("Step", "Шаг")} value=${S.step} onChange=${(step) => update({ step })} items=${[[1, "1"], [10, "10"], [50, "50"]]} /></span>`}>
          <${Axis} id="x" name="X" what=${L("forward", "вперёд")} unitName=${mm()} min=${-600} max=${600} />
          <${Axis} id="y" name="Y" what=${L("left", "влево")} unitName=${mm()} min=${-600} max=${600} />
          <${Axis} id="z" name="Z" what=${L("up", "вверх")} unitName=${mm()} min=${-100} max=${600} />
          <${Axis} id="tilt" name=${L("Tilt", "Наклон")} what=${L("−90° is down", "−90° вниз")} unitName="°" min=${table.tilts[0]} max=${table.tilts[1]} />
          <${Axis} id="turn" name=${L("Turn", "Поворот")} what=${L("of the wrist", "кисти")} unitName="°" min=${-180} max=${180} />
          <label class="row small" style="margin-top:8px"><input type="checkbox" checked=${S.atOnce} onChange=${(e) => update({ atOnce: e.target.checked })} /> ${L("− and + move the arm at once, when the way is free", "− и + сразу двигают руку, если путь свободен")}</label>
          ${live && html`<${Setting} name=${L("Speed", "Скорость")} value=${live.speed} onChange=${(value) => tell("speed", { value })} min=${5} max=${90} step=${5} start=${30} unitName=${L("°/s", "°/с")} affects=${L("How fast the joints turn on the way. The real arm goes to a new point at half of it.", "Как быстро поворачиваются суставы по пути. В новую точку настоящая рука идёт вдвое медленнее.")} />`}
        <//>
      </div>
    </div>
    <${Fold} title=${L("Zero, table and work zone", "Начало координат, стол и рабочая зона")}><${TableSettings} live=${live} /><//>
    <${Ruler} live=${live} /><//>`;
};

// Where the person counts from, how high the table is and where the gripper may go.
function TableSettings({ live }) {
  const { settings: { place }, table } = Link.program, { limits, start } = table, still = live && !live.source && live.gripper;
  const moveZero = async (origin) => { const point = toArm(S.point); if (await set({ origin })) setPoint(Object.fromEntries(AXES.map((k, i) => [k, Math.round((point[k] - origin[i]) * 10) / 10]))); };      // the point stays where it is, only its numbers change
  const set = (patch) => tell("place", { place: { ...place, ...patch } }), zone = (key, side, v) => { const next = place.zone[key].slice(); next[side] = v + place.origin["xy".indexOf(key)]; set({ zone: { ...place.zone, [key]: next } }); };
  const Edge = ({ name, value, onChange }) => html`<label class="row between small"><span>${name}</span><span class="nowrap"><input type="number" style="width:84px" value=${Math.round(value)} onChange=${(e) => e.target.value !== "" && Number.isFinite(+e.target.value) && onChange(+e.target.value)} /> ${mm()}</span></label>`;
  return html`<div class="grid g2" style="gap:12px 28px;align-items:start;padding-top:8px"><div class="stack" style="gap:10px">
    <p class="small">${L("The zero is on the table, at the middle of the front edge of the base. So a ruler from the arm shows the same numbers. You can put it into a corner of the table or of a mat: bring the gripper there and press the button.", "Начало координат на столе, у середины переднего края основания. Поэтому линейка от руки показывает те же числа. Его можно перенести в угол стола или коврика: приведи туда захват и нажми кнопку.")}</p>
    <div class="row wrap"><${Btn} kind="small" disabled=${!still} why=${whyNot() || L("The place of the gripper is not known yet.", "Положение захвата ещё неизвестно.")} onClick=${() => moveZero([live.gripper.x, live.gripper.y, place.table])}>${L("Put the zero under the gripper", "Поставить ноль под захват")}<//><${Btn} kind="small" onClick=${() => moveZero([start.place.origin[0], start.place.origin[1], place.table])}>${L("Zero at the arm", "Ноль у руки")}<//></div>
    <p class="small">${L("Height of the table. The gripper never goes lower on its way to a point. To measure it, lower the closed gripper with the sliders until it just touches the table, then press the button.", "Высота стола. По пути в точку захват никогда не опускается ниже. Чтобы измерить её, опусти закрытый захват ползунками, пока он чуть не коснётся стола, и нажми кнопку.")}</p>
    <div class="row wrap"><${Edge} name=${L("Table, from the foot of the arm", "Стол, от подошвы руки")} value=${place.table - start.place.table} onChange=${(v) => set({ table: v + start.place.table, origin: [place.origin[0], place.origin[1], v + start.place.table] })} /><${Btn} kind="small" disabled=${!still} why=${whyNot() || L("The place of the gripper is not known yet.", "Положение захвата ещё неизвестно.")} onClick=${() => set({ table: live.gripper.z, origin: [place.origin[0], place.origin[1], live.gripper.z] })}>${L("The gripper touches the table now", "Сейчас захват касается стола")}<//></div>
    </div><div class="stack" style="gap:10px"><p class="small">${L("Work zone, the dashed line. The gripper does not leave it on its way to a point.", "Рабочая зона, пунктир на рисунке. По пути в точку захват из неё не выходит.")} ${L("Limits", "Границы")}: ±${fmt(limits.zone.y[1])} ${mm()}.</p>
    <${Edge} name=${L("Back, X from", "Назад, X от")} value=${place.zone.x[0] - place.origin[0]} onChange=${(v) => zone("x", 0, v)} /><${Edge} name=${L("Forward, X to", "Вперёд, X до")} value=${place.zone.x[1] - place.origin[0]} onChange=${(v) => zone("x", 1, v)} />
    <${Edge} name=${L("Right, Y from", "Вправо, Y от")} value=${place.zone.y[0] - place.origin[1]} onChange=${(v) => zone("y", 0, v)} /><${Edge} name=${L("Left, Y to", "Влево, Y до")} value=${place.zone.y[1] - place.origin[1]} onChange=${(v) => zone("y", 1, v)} />
    <${Edge} name=${L("Up, Z to", "Вверх, Z до")} value=${place.zone.top - place.origin[2]} onChange=${(v) => set({ zone: { ...place.zone, top: v + place.origin[2] } })} />
    <${Btn} kind="small" onClick=${() => set({ zone: start.place.zone })}>${L("Return the zone to the start values", "Вернуть начальную зону")}<//></div></div>`;
}

// Five places measured with a ruler: how far the real gripper is from where it was sent.
function Ruler({ live }) {
  const { library: { rulers, zeros }, table, calibration } = Link.program, virtual = Boolean(live && live.arm === "virtual"), places = table.ruler.map(toPerson);
  const same = ([, r]) => r.virtual === virtual && r.calibration === calibration && r.zero.every((v, i) => Math.abs(v - table.zero[i]) < 0.02), [id, ruler] = Object.entries(rulers).filter(same).sort(([a], [b]) => (a < b ? 1 : -1))[0] || [null, null];
  const points = ruler ? ruler.points : places.map(() => null), done = points.filter(Boolean), at = S.measuring, zero = zeros.follower, middle = done.length ? done.reduce((a, p) => a + p.mm, 0) / done.length : 0;
  const near = (p) => live && live.gripper && !live.source && AXES.every((k) => Math.abs(toPerson(live.gripper)[k] - p[k]) < 12), measured = S.ruler || {};
  const keep = async () => { const m = toArm({ x: +measured.x, y: +measured.y, z: +measured.z }); if (await send("ruler", { number: at, ruler: id, asked: only(table.ruler[at]), measured: AXES.map((k) => m[k]) })) update({ measuring: null, ruler: null }); };
  return html`<${Fold} title=${L("Accuracy with a ruler", "Точность по линейке")} note=${`${outOf(done.length, 5)} ${virtual ? L("rehearsed, virtual arm", "отрепетировано, виртуальная рука") : L("measured", "измерено")}${done.length ? L(`, on average ${fmt(middle, 1)} mm`, `, в среднем ${fmt(middle, 1)} мм`) : ""}`}>
    <p class="muted small">${L("First measure the height of the table in the card above, otherwise the gripper may press on it. Take everything away and lay a sheet of paper under the arm. Close the gripper, send it to each place and put a dot under the end of the jaw that does not move. Then measure: X from the front edge of the base, Y from its middle, Z from the table.", "Сначала измерь высоту стола в карточке выше, иначе захват может надавить на стол. Убери со стола всё, положи под руку лист бумаги. Закрой захват, отправь его в каждое место и поставь точку под концом неподвижной губки. Потом измерь: X от переднего края основания, Y от его середины, Z от стола.")}</p>
    <table class="tight"><tbody>${places.map((p, i) => html`<tr><td>${i + 1}</td><td>${placeText(p)} ${mm()}</td><td class="r">${points[i] ? html`<b>${fmt(points[i].mm, 1)} ${mm()}</b> <span class="muted small">${L("away", "мимо")}</span>` : html`<span class="muted">${L("not measured", "не измерено")}</span>`}</td>
      <td class="r"><div class="row" style="justify-content:flex-end;gap:6px"><${Btn} kind="small" onClick=${() => { setPoint(only(p)); update({ measuring: null }); }}>${L("Choose", "Выбрать")}<//><${Btn} kind="small" disabled=${!near(p)} why=${L("First send the gripper to this point.", "Сначала отправь захват в эту точку.")} onClick=${() => update({ measuring: i, ruler: {} })}>${L("Write down…", "Записать…")}<//></div></td></tr>
      ${at === i && html`<tr><td colspan="4"><div class="row wrap">${AXES.map((k) => html`<label class="row small">${k.toUpperCase()} <input type="number" step="0.5" style="width:84px" aria-label=${`${L("Measured", "Измерено")} ${k.toUpperCase()}`} value=${measured[k] ?? ""} onInput=${(e) => update({ ruler: { ...S.ruler, [k]: e.target.value } })} /> ${mm()}</label>`)}<${Btn} kind="small" disabled=${AXES.some((k) => !measured[k] || !Number.isFinite(+measured[k]))} why=${L("Fill in all three numbers.", "Заполни все три числа.")} onClick=${keep}>${L("Save", "Сохранить")}<//></div></td></tr>`}`)}</tbody></table>
    ${done.length > 0 && html`<p class="small"><b>${L("On average", "В среднем")} ${fmt(middle, 1)} ${mm()}, ${L("at most", "самое большее")} ${fmt(Math.max(...done.map((p) => p.mm)), 1)} ${mm()}.</b> ${virtual ? L("These numbers were typed for the virtual arm and say nothing about the real one.", "Эти числа введены для виртуальной руки и ничего не говорят о настоящей.") : ""}</p>`}
    ${done.length >= 3 && !virtual && html`<div class="row wrap"><${Btn} kind="small" onClick=${() => tell("zero_correct", { ruler: id })}>${L("Correct the zero by these points", "Поправить нули по этим точкам")}<//><span class="muted small">${L("The program looks for a better zero of the joints. Then measure again.", "Программа подберёт более точные нули суставов. Потом измерь ещё раз.")}</span></div>`}
    <div class="row small muted">${zero.source === "ruler" ? L("The zero of the joints comes from your ruler.", "Нули суставов взяты по твоей линейке.") : L("The zeros of the joints are approximate for now. Measure the points above, and the program makes them more accurate.", "Нули суставов пока приблизительные. Измерь точки выше, и программа их уточнит.")} <${Versions} kind="zero" id="follower" thing=${zero} /></div><//>`;
}
