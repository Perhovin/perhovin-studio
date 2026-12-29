SCREENS.arm = {
  name: () => L("Arm", "Рука"),
  lead: () => L("Connect, check, calibrate and move the arm.", "Подключить, проверить, откалибровать и двигать руку."),
  explain: () => ({ calibration: calibrationInfo, control: controlInfo, poses: posesInfo }[S.tab.arm] || checkInfo)(),
};
const checkInfo = () => ({
    what: L("“Check everything” looks at voltage, temperature, calibration, sharpness, light and the place of the top camera.", "«Проверить всё» смотрит на напряжение, температуру, калибровку, резкость, свет и положение верхней камеры."),
    why: L("The model knows only what it saw in training. If the camera moved or the light changed, it makes mistakes although nothing is broken.", "Модель знает только то, что видела при обучении. Если камера сдвинулась или изменился свет, она ошибается, хотя ничего не сломано."),
    example: L("If somebody touched the stand of the camera, everything is at another place in the picture. The arm then misses the object, and the check shows by how much the view has moved.", "Если кто-то задел стойку камеры, всё на картинке окажется в другом месте. Рука тогда промахнётся мимо предмета, а проверка покажет, на сколько сдвинулся вид."),
});
const calibrationInfo = () => ({
  what: L("A motor counts its turn in steps: 4,096 per turn. Calibration says which step is 0° and where each joint ends.", "Мотор считает поворот в шагах: 4096 на оборот. Калибровка говорит, какой шаг считать 0° и где у сустава концы."),
  why: L("One angle must mean one pose in the recordings, in the model and on the arm. A new calibration changes the meaning of the angles.", "Один и тот же угол должен значить одну и ту же позу в записях, в модели и на руке. Новая калибровка меняет смысл углов."),
  example: L("If 0° of a joint moves by 5°, a model that was trained with the old calibration misses by 5° in this joint.", "Если 0° сустава сдвинется на 5°, модель, обученная со старой калибровкой, промахнётся в нём на 5°."),
});
const controlInfo = () => ({
  what: L("Sliders move the joints one by one. With the leader you move the black arm by hand and the white one repeats it.", "Ползунки двигают суставы по одному. Рукой-leader ты двигаешь чёрную руку, а белая повторяет."),
  why: L("Every order goes through one safety module. It keeps the angles inside the limits and the speed below the one you chose.", "Каждая команда идёт через один модуль безопасности. Он держит углы в пределах, а скорость не выше выбранной."),
  example: L("The follower is always a little behind the leader. That is normal.", "Follower всегда немного отстаёт от leader. Это нормально."),
});
const posesInfo = () => ({
  what: L("A pose is six saved angles. A movement goes from pose to pose with a speed and a pause for each.", "Поза это шесть сохранённых углов. Движение идёт от позы к позе, у каждой своя скорость и пауза."),
  why: L("A movement always goes the same way. The arm goes in straight lines of angles and does not see obstacles, so watch the first run.", "Движение всегда идёт одинаково. Рука не видит препятствий и идёт к позе кратчайшим путём по углам, поэтому первый раз смотри внимательно."),
  example: L("In the pose of rest the arm is folded, so it does not fall when the motors are released.", "В позе покоя рука сложена, поэтому не падает, когда моторы освобождают."),
});

const ArmTabs = () => html`<${Tabs} page="arm" items=${[["check", L("Check", "Проверка")], ["calibration", L("Calibration", "Калибровка")], ["control", L("Control", "Управление")], ["poses", L("Poses and movements", "Позы и движения")]]} />`;

const checkNames = () => [L("Motors of the leader", "Моторы leader"), L("Motors of the follower", "Моторы follower"), L("Temperature of the motors", "Температура моторов"), L("Calibration in the motors and in the file", "Калибровка в моторах и в файле"), L("Cameras are not mixed up", "Камеры не перепутаны"), L("Sharpness", "Резкость"), L("Light", "Свет"), L("Place of the top camera", "Положение верхней камеры"), L("Pictures per second", "Кадры в секунду")];
async function runChecks() {
  update({ checking: true });
  if (!await tell("check")) update({ checking: false });
}

// Position of each joint between the ends of its calibrated range.
function JointTable() {
  const live = useLive();
  if (!live) return null;
  const { leader, follower } = live.arms, bar = (arm, i) => { const [lo, hi] = live.calibration_limits[i]; return arm.position && html`<b class=${arm === leader ? "lead" : ""} style=${{ left: `${Logic.clamp((arm.position[i] - lo) / (hi - lo), 0, 1) * 100}%` }}></b>`; };
  const cell = (arm, i) => html`<td class="r">${arm.position ? `${fmt(arm.position[i])}${unit(i)}` : "–"}</td>`;
  return html`<table class="tight"><thead><tr><th>${L("Joint", "Сустав")}</th><th style="width:36%"></th><th class="r"><span class="mark lead"></span>leader</th><th class="r"><span class="mark"></span>follower</th></tr></thead><tbody>
    ${JOINTS.map((id, i) => html`<tr><td title=${id}>${joint(i)}</td><td><div class="jbar" style="margin-top:7px">${bar(leader, i)}${bar(follower, i)}</div></td>${cell(leader, i)}${cell(follower, i)}</tr>`)}</tbody></table>`;
}

function CheckTab() {
  const live = useLive(), { checked, arm_running: running } = Link.program, results = !S.checking && checked && checked.results, n = results && countStates(results);
  const text = (r, part) => fill(Link.texts.checks[r.code][part], r.params), row = (r) => html`<${Check} state=${r.state} title=${text(r, "what")} value=${text(r, "value")} fix=${text(r, "fix")} />`, good = results ? results.filter((r) => r.state === "good") : [];
  return html`<${Screen} id="arm" main=${{ label: S.checking ? L("Checking…", "Проверяю…") : L("Check everything", "Проверить всё"), onClick: runChecks, disabled: S.checking || !running }}
    hint=${n ? L(`In order: ${n.good}. Need attention: ${n.attention}. Not checked: ${n.skipped}.`, `В порядке: ${n.good}. Требуют внимания: ${n.attention}. Не проверено: ${n.skipped}.`) : L("The check only reads. The arm does not move.", "Проверка только читает. Рука не двигается.")}>
    <${ArmTabs} />
    <div class="grid" style="grid-template-columns:minmax(0,1.15fr) minmax(0,1fr)">
      <${Card} title=${L("Result", "Результат")} right=${results && html`<span class="muted">${day(checked.at)}, ${checked.arm === "virtual" ? L("virtual arm", "виртуальная рука") : L("real arm", "настоящая рука")}</span>`}>
        ${checked && !results && !S.checking && html`<p>${L("The check broke off. Press “Check everything” again. If this repeats, close Perhovin Studio and open it again.", "Проверка оборвалась. Нажми «Проверить всё» ещё раз. Если повторится, закрой Perhovin Studio и открой снова.")}</p>`}
        ${results ? html`${good.length === results.length && html`<div class="note good" style="margin-bottom:6px"><b>${L("Everything is in order.", "Всё в порядке.")}</b> ${L("The arm is ready to work.", "Рука готова к работе.")}</div>`}${results.filter((r) => r.state !== "good").map(row)}<div class="lines">${good.map(row)}</div>`
          : html`${!checked && !S.checking && html`<p class="muted">${L("These things will be checked:", "Что будет проверено:")}</p>`}
            <div class="lines">${checkNames().map((name) => html`<${Check} state=${S.checking ? "wait" : "none"} title=${html`<span class="muted" style="font-weight:400">${name}</span>`} />`)}</div>`}
      <//>
      <div class="stack" style="gap:16px">
        <${Card} title=${L("Place of the top camera", "Положение верхней камеры")}>
          <div class="photo"><${Picture} name="reference" label=${L("The right view from above", "Правильный вид сверху")} /><${Picture} name="front" label=${L("The view from above now", "Вид сверху сейчас")} style=${{ position: "absolute", inset: 0, opacity: S.overlay / 100 }} /></div>
          <div class="row between small"><span>${L("Right", "Как нужно")}</span><input type="range" style="flex:1" min="0" max="100" value=${S.overlay} aria-label=${L("Blend of the two pictures", "Смешать две картинки")} onInput=${(e) => update({ overlay: +e.target.value })} /><span>${L("Now", "Сейчас")}</span></div>
          <div class="row between"><p class="muted small">${L("Turn the camera until the edges of the table and the fixed things match.", "Поворачивай камеру, пока края стола и неподвижных предметов не совпадут.")}</p><${Btn} kind="small" onClick=${() => tell("swap_cameras")}>${L("Swap the cameras", "Поменять камеры")}<//></div>
        <//>
      </div>
    </div>
    <${Fold} title=${L("Joints now", "Суставы сейчас")} note=${L("angles of both arms", "углы обеих рук")}><${JointTable} /><//>
    ${live && live.arm === "virtual" && html`<${Fold} title=${L("Practise failures", "Потренироваться на сбоях")} note=${L("virtual arm only", "только виртуальная рука")}><p class="muted small" style="margin-bottom:8px">${L("Press a fault to see how the arm reacts. Press again to repair it.", "Нажми на сбой, чтобы увидеть, как поведёт себя рука. Нажми ещё раз, чтобы исправить.")}</p><${Faults} live=${live} /><//>`}<//>`;
}

const FAULTS = {
  follower_cable: () => L("Follower cable", "Кабель follower"), leader_cable: () => L("Leader cable", "Кабель leader"), hub: () => L("USB hub", "USB-хаб"), camera_cable: () => L("Camera cable", "Кабель камеры"),
  power: () => L("Follower power", "Питание follower"), chain: () => L("Cable between motors", "Кабель между моторами"), port_busy: () => L("Port is busy", "Порт занят"), camera_frozen: () => L("Frozen camera", "Застывшая камера"),
  voltage: () => L("Low voltage", "Низкое напряжение"), hot: () => L("Hot motor", "Горячий мотор"), alarm: () => L("Overload", "Перегрузка"), late: () => L("Late commands", "Опоздание команд"),
};
const Faults = ({ live }) => html`<div class="row wrap" style="gap:6px">${Object.entries(FAULTS).map(([name, label]) => { const on = live.faults.includes(name); return html`<button type="button" class=${`btn small ${on ? "on" : ""}`} aria-pressed=${on} data-fault=${name} onClick=${() => tell("fault", { name, on: !on })}>${label()}</button>`; })}</div>`;

const following = () => Boolean(Link.live && Link.live.source === "leader");
const length = (s) => (s < 60 ? `${fmt(s)} ${L("s", "с")}` : `${fmt(Math.floor(s / 60))} ${L("min", "мин")} ${fmt(s % 60)} ${L("s", "с")}`);
const stoppedHint = () => L("The arm is stopped. Press Continue on the right.", "Рука остановлена. Нажми «Продолжить» справа.");
const offHint = () => (!position() ? L("The follower is not connected, so the motors cannot be turned on.", "Follower не на связи, поэтому моторы не включить.") : holdsFromBefore() ? L("The motors still hold the arm from last time. Turn them on here, and the program leads the arm again.", "Моторы держат руку с прошлого раза. Включи их здесь, и программа снова сможет её вести.")
  : L("The motors are off. Nothing moves until you turn them on.", "Моторы выключены. Пока ты их не включишь, ничего не двигается."));

function ControlTab() {
  const live = useLive(), q = position(), virtual = live && live.arm === "virtual", sliding = live && live.source === "sliders", leader = S.leadBy === "leader", busy = live && ["episode", "movement", "point"].includes(live.source);
  const main = !live || !live.power ? { label: L("Turn the motors on", "Включить моторы"), onClick: powerOn, disabled: !q }
    : leader ? (following() ? { label: L("Stop following", "Перестать повторять"), onClick: () => tell("finish"), stops: true } : { label: L("Follow the leader", "Повторять за leader"), onClick: () => tell("follow"), disabled: !canStart() || busy })
    : { label: L("Save this pose…", "Сохранить эту позу…"), onClick: savePose, disabled: !q };
  const hint = !live ? "" : live.stopped ? stoppedHint() : !live.power ? offHint() : live.source === "episode" ? L("The virtual arm repeats the recorded movement.", "Виртуальная рука повторяет записанное движение.")
    : leader ? (virtual ? L("The virtual leader moves by itself.", "Виртуальный leader двигается сам.") : L("First the follower slowly takes the pose of the leader, then repeats it at once.", "Сначала follower медленно встаёт в позу leader, потом повторяет сразу.")) : L("The arm goes to the slider at a limited speed.", "Рука идёт к ползунку с ограниченной скоростью.");
  return html`<${Screen} id="arm" main=${main} hint=${hint}>
    <${ArmTabs} />
    <div class="row"><${Seg} label=${L("Who leads the arm", "Кто ведёт руку")} value=${S.leadBy} onChange=${(leadBy) => { if (live && live.source) tell("finish"); update({ leadBy }); }} items=${[["sliders", L("Sliders", "Ползунки")], ["leader", L("Leader arm", "Рука-leader")]]} /></div>
    <div class="grid g2">
      ${leader || !live ? html`<${Card} title=${L("Leader and follower", "Leader и follower")}><${JointTable} />${live && live.leader && html`<${Session} s=${live.leader} />`}<//>`
        : html`<${Card} title=${L("Joints", "Суставы")}>
        ${JOINTS.map((_, i) => { const [lo, hi] = inner(live.limits[i]), goal = Slide.goal || live.goal, value = Math.round(sliding || Slide.goal ? goal[i] : q ? q[i] : 0); return html`<div class="slide"><div class="row between"><label for=${`j${i}`}>${joint(i)}</label><span class="num">${q ? `${fmt(q[i])}${unit(i)}` : "–"}${q && goal && Math.abs(goal[i] - q[i]) > 1 ? html` <span class="muted">→ ${fmt(goal[i])}${unit(i)}</span>` : ""}</span></div>
          <div class="row"><span class="end">${fmt(lo)}${unit(i)}</span><input id=${`j${i}`} type="range" min=${lo} max=${hi} step="1" value=${value} disabled=${!canSlide() || busy} onInput=${(e) => slide(i, +e.target.value)} /><span class="end">${fmt(hi)}${unit(i)}</span></div></div>`; })}<//>`}
      <div class="stack" style="gap:16px">
        <${ArmView} height=${220} />
        ${live && html`<${Card}>
          <${Setting} name=${L("Greatest speed", "Наибольшая скорость")} value=${live.speed} onChange=${(value) => tell("speed", { value })} min=${5} max=${90} step=${5} start=${30} unitName=${L("°/s", "°/с")} affects=${leader ? L("How fast the follower goes to the pose of the leader at the start. After that it keeps up with the leader.", "Как быстро follower встаёт в позу leader в начале. Потом он успевает за leader.") : L("How fast any joint may turn when you use the sliders or send the arm to a pose. Lower gives you more time to press STOP.", "Как быстро может поворачиваться любой сустав, когда ты двигаешь ползунки или отправляешь руку в позу. Чем меньше, тем больше времени нажать СТОП.")} />
          ${virtual && !leader && html`<${Repeat} live=${live} />`}
          <${More}><p class="small">${L("Joint limits come from the calibration. Here you can only make them narrower.", "Пределы суставов взяты из калибровки. Здесь их можно только сузить.")}</p><${JointLimits} live=${live} /><//><//>`}
        ${live && !virtual && html`<${StopTimes} />`}
      </div>
    </div><//>`;
}

const Session = ({ s }) => html`<div class="note" style="margin-top:12px">${s.seconds === null ? L("The follower takes the pose of the leader. Hold the leader still until it is there.", "Follower встаёт в позу leader. Подержи leader неподвижно, пока он не встанет.") : html`<b class="num">${L("Repeats for", "Повторяет")} ${length(s.seconds)}</b><br />${L("Errors of exchange", "Ошибок обмена")}: ${s.errors}. ${L("Late cycles", "Опозданий")}: ${s.late}.`}</div>`;

// Measured on the real arm at every STOP.
function StopTimes() {
  const { stops } = Link.program.settings, ways = [["sliders", L("Sliders", "Ползунки")], ["leader", L("Leader arm", "Рука-leader")], ["movement", L("Poses and movements", "Позы и движения")], ["point", L("Coordinates", "Координаты")]];
  return html`<${Fold} title=${L("Time of the last STOP", "Время последнего СТОП")}>
    <table class="tight"><thead><tr><th>${L("Led by", "Что вело")}</th><th class="r">${L("Stood still after", "Замерла через")}</th><th class="r">${L("Turned more", "Ещё повернулась")}</th></tr></thead><tbody>
    ${ways.map(([id, name]) => html`<tr><td>${name}</td>${stops[id] ? html`<td class="r">${fmt(stops[id].ms)} ${L("ms", "мс")}</td><td class="r">${fmt(stops[id].degrees, 1)}°</td>` : html`<td class="r muted" colspan="2">${L("not measured", "не измерено")}</td>`}</tr>`)}</tbody></table>
    <p class="muted small">${L("Measured on the real arm from your press until all joints stand still. When the arm stops by itself, the time counts from that decision.", "Измерено на настоящей руке: от твоего нажатия до момента, когда все суставы замерли. Если рука остановилась сама, время идёт от этого решения.")}</p><//>`;
}

function Repeat({ live }) {
  const [episode, choose] = useState(12), playing = live.source === "episode";
  return html`<div class="setting"><div class="top"><label for="episode">${L("Repeat a recorded episode", "Повторить записанный эпизод")}</label>
      <span class="row"><select id="episode" value=${episode} disabled=${playing} onChange=${(e) => choose(+e.target.value)}>${Array.from({ length: live.episodes }, (_, i) => html`<option value=${i}>${i}</option>`)}</select>
        <${Btn} kind="small" key=${playing} stops=${playing} disabled=${!live.episodes || !(playing || canStart())} why=${whyNot()} onClick=${() => tell(playing ? "finish" : "play", { episode })}>${playing ? L("Finish", "Закончить") : L("Repeat", "Повторить")}<//></span></div>
    <div class="affects">${playing && live.episode ? `${fmt(live.episode.second, 1)} ${L("of", "из")} ${fmt(live.episode.seconds, 1)} ${L("s", "с")}` : L("The virtual arm first goes slowly to the first pose, then repeats the movement together with its pictures.", "Сначала виртуальная рука медленно встаёт в первую позу, потом повторяет движение вместе с его картинками.")}</div></div>`;
}

function JointLimits({ live }) {
  const { limits, calibration_limits: widest } = live, changed = limits.some((l, i) => l.some((v, k) => v !== widest[i][k]));
  const set = (i, side, v) => { const next = limits.map((l) => l.slice()); next[i][side] = side ? Logic.clamp(v, next[i][0] + 5, widest[i][1]) : Logic.clamp(v, widest[i][0], next[i][1] - 5); tell("limits", { value: next }); };
  return html`<table class="tight"><thead><tr><th>${L("Joint", "Сустав")}</th><th class="r">${L("From", "От")}</th><th class="r">${L("To", "До")}</th></tr></thead><tbody>${limits.map((l, i) => html`<tr><td>${joint(i)}, ${unit(i)}</td>${[0, 1].map((side) => html`<td class="r"><input type="number" aria-label=${`${joint(i)}, ${side ? L("to", "до") : L("from", "от")}`} value=${inner(l)[side]} onChange=${(e) => set(i, side, +e.target.value || 0)} /></td>`)}</tr>`)}</tbody></table>
    ${changed && html`<${Btn} kind="small" onClick=${() => tell("limits", { value: widest })}>${L("Return the limits of the calibration", "Вернуть пределы из калибровки")}<//>`}`;
}

// Calibration

// Episodes and launches are many, they are only counted.
function dependents(id) {
  const made = Object.entries(Link.program.records).filter(([name, info]) => !name.startsWith("calibrations/") && info.made_from.includes(id)).map(([name]) => name), count = (kind) => made.filter((name) => name.startsWith(kind)).length;
  return [...made.filter((name) => !/^(takes|launches)\//.test(name)).map(recordName), count("takes/") && `${L("recorded episodes", "записанных эпизодов")}: ${count("takes/")}`, count("launches/") && `${L("launches of a model", "запусков модели")}: ${count("launches/")}`].filter(Boolean);
}
const ROLES = [["follower", "Follower"], ["leader", "Leader"]];

function CalibrationTab() {
  const live = useLive(), { calibration: used, calibrations } = Link.program, now = live && live.calibrating, step = now ? { middle: 2, ranges: 3, compare: 4 }[now.step] : S.calibrate ? 1 : 0, role = now ? now.role : S.calibrate || "follower";
  const order = (name, then) => async () => { if (await tell("calibrate", { role, step: name })) { if (then) then(); } };
  const over = () => update({ calibrate: null }), [shown, show] = useState(used), chosen = calibrations[shown] ? shown : used;
  const main = [
    { label: L("New calibration…", "Новая калибровка…"), onClick: () => update({ calibrate: "follower" }), disabled: !live },
    { label: L("I am holding the arm", "Держу руку"), onClick: order("begin") },
    { label: L("Save the middle", "Запомнить середину"), onClick: order("middle") },
    { label: L("All joints reached both ends", "Все суставы дошли до концов"), onClick: order("compare"), disabled: !now || !now.short || now.short.length > 0 },
    { label: L("Save as a new version", "Сохранить новой версией"), onClick: order("save", over) },
  ][step];
  const cancel = step === 1 ? over : order("cancel", over), other = (i) => JOINTS[i] !== "wrist_roll" && Math.abs(now.new[i] - now.old[i]) > 10;
  const titles = [null, L("Support the arm", "Придержи руку"), L("Put every joint in the middle", "Поставь все суставы в середину"), L("Move every joint from end to end", "Проведи каждый сустав от конца до конца"), L("Compare with the old one", "Сравни с прежней")];
  return html`<${Screen} id="arm" main=${main} more=${step > 0 && html`<${Btn} onClick=${cancel}>${L("Cancel", "Отмена")}<//>`}
    hint=${step ? L(`Step ${step} of 4. The old calibration is kept.`, `Шаг ${step} из 4. Прежняя калибровка сохраняется.`) : L("4 steps by hand, the motors are off. A new version is not used until you choose it.", "4 шага руками, моторы выключены. Новая версия не действует, пока ты её не выберешь.")}>
    <${ArmTabs} />
    ${step ? html`<${Card} title=${`${step}. ${titles[step]}`} right=${step > 1 && html`<${Tag}>${role}<//>`}>
      ${step === 1 && html`<div class="grid g2"><div class="stack"><p>${L("Which arm do you calibrate?", "Какую руку калибруешь?")}</p><div class="row"><${Seg} label=${L("Which arm", "Какая рука")} value=${role} onChange=${(calibrate) => update({ calibrate })} items=${ROLES} /></div>
        <p>${L("You will move the joints by hand, so the motors must be released. The arm stands in the pose of rest, as in the picture.", "Суставы ты будешь двигать руками, поэтому моторы должны быть освобождены. Рука стоит в позе покоя, как на рисунке.")}</p>${live && live.arm === "virtual" && html`<div class="note">${L("This is a rehearsal with the virtual arm: an invisible hand moves the joints, nothing is saved.", "Это репетиция с виртуальной рукой: суставы двигает невидимая рука, ничего не сохраняется.")}</div>`}</div><${ArmView} pose=${restPose().angles} height=${270} /></div>`}
      ${step === 2 && html`<div class="grid g2"><div class="stack"><p>${L("Put the arm as in the picture: every joint stands in the middle of its path. Hold it there and press the button.", "Поставь руку, как на рисунке: каждый сустав в середине своего хода. Держи её так и нажми кнопку.")}</p><${Scales} now=${now} />
        <p class="muted">${L("The numbers show how far a joint is from its old middle. A few degrees of error are fine: the next step finds the exact ends. Only the turn of the wrist has no ends, so its 0° is exactly how it stands now.", "Числа показывают, насколько сустав отошёл от прежней середины. Ошибка в несколько градусов не страшна: точные концы найдёт следующий шаг. Только у поворота кисти концов нет, поэтому его 0° будет ровно там, где он стоит сейчас.")}</p></div><${ArmView} pose=${[0, 0, 0, 0, 0, 50]} height=${300} /></div>`}
      ${step === 3 && html`<div class="stack"><p>${L("Slowly move each joint to one end, then to the other. The bar shows the path that is already seen, the number on the right is the path in the old calibration.", "Медленно доведи каждый сустав до одного конца, потом до другого. Полоса показывает уже пройденный путь, число справа: путь в прежней калибровке.")}</p>
        <${Scales} now=${now} />${now.jumped.length > 0 && html`<div class="note bad">${fill(Link.texts.refusals.calibration_jumped, { joints: now.jumped })}</div>`}</div>`}
      ${step === 4 && html`<div class="stack"><table><thead><tr><th>${L("Joint", "Сустав")}</th><th class="r">${L("Old path", "Прежний путь")}</th><th class="r">${L("New path", "Новый путь")}</th><th class="r">${L("0° moved by", "0° сдвинулся на")}</th></tr></thead><tbody>
        ${JOINTS.map((_, i) => html`<tr><td>${joint(i)}</td><td class="r">${fmt(now.old[i])}°</td><td class="r">${other(i) ? html`<${Tag} tone="warn">${fmt(now.new[i])}°<//>` : `${fmt(now.new[i])}°`}</td><td class="r">${fmt(now.moved[i], 1)}°</td></tr>`)}</tbody></table>
        ${JOINTS.some((_, i) => other(i)) && html`<div class="note bad">${L("A path that differs by more than 10° is marked. Probably this joint did not reach its end this time or the last time. If you are not sure, cancel and begin again.", "Отмечен путь, который отличается больше чем на 10°. Скорее всего, этот сустав сейчас или в прошлый раз не дошёл до конца. Если не уверен, отмени и начни заново.")}</div>`}
        ${dependents(used).length > 0 && html`<div class="note"><b>${L("Made with the calibration in use:", "Сделано с действующей калибровкой:")}</b> ${dependents(used).join(", ")}. ${L("With the new calibration the model would miss in every joint by the number in the last column.", "С новой калибровкой модель ошибётся в каждом суставе на число из последнего столбца.")}</div>`}</div>`}<//>`
    : html`<div class="grid g2">
      <${Card} title=${L("Versions", "Версии")}><div class="stack">${Object.keys(calibrations).sort().reverse().map((id) => { const made = dependents(id); return html`<div class=${`note ${id === chosen ? "on" : ""}`}><div class="row between"><button type="button" class="link" onClick=${() => show(id)}>${recordName(id)}</button>${id === used ? html`<${Tag} tone="good">${L("in use", "действует")}<//>` : html`<${Btn} kind="small" onClick=${() => useCalibration(id)}>${L("Use it", "Использовать")}<//>`}</div>
        <p class="muted small">${made.length ? `${L("Made with it", "С ней сделано")}: ${made.join(", ")}` : L("No datasets or models yet", "Наборов и моделей с ней пока нет")}</p></div>`; })}</div><//>
      <${Card} title=${recordName(chosen)}><table class="tight"><thead><tr><th>${L("Joint", "Сустав")}</th>${ROLES.map(([, name]) => html`<th class="r">${name}</th>`)}${chosen !== used && html`<th class="r">${L("0° moved, follower", "0° сдвинут, follower")}</th>`}</tr></thead><tbody>
        ${calibrations[chosen] && JOINTS.map((_, i) => html`<tr><td>${joint(i)}</td>${ROLES.map(([id]) => html`<td class="r">${fmt(calibrations[chosen][id][i].path)}°</td>`)}${chosen !== used && html`<td class="r">${fmt(calibrations[chosen].follower[i].moved, 1)}°</td>`}</tr>`)}</tbody></table><p class="muted small">${L("Path of each joint from end to end.", "Путь каждого сустава от конца до конца.")}</p><//>
    </div>`}<//>`;
}

// Live scale of every joint while it is moved by hand. The whole bar is the path of the old calibration.
function Scales({ now }) {
  const ends = now.step === "ranges", at = (v, i) => Logic.clamp(50 + v / now.old[i] * 100, 0, 100);
  return JOINTS.map((id, i) => {
    const full = ends && id === "wrist_roll", seen = ends && now.low && !full, path = seen ? now.high[i] - now.low[i] : 0, done = full || (seen && !now.short.includes(id) && path > now.old[i] * .9);
    const number = full ? L("turns all the way, not needed", "крутится полностью, не нужно") : ends ? html`${fmt(path)}° <span class="muted">${L("of", "из")} ${fmt(now.old[i])}°</span>` : now.now ? `${fmt(now.now[i])}°` : "–";
    return html`<div><div class="row between"><span>${joint(i)}</span><span class="num">${number}</span></div><div class=${`jbar ${done ? "done" : ""}`}>${(full || seen) && html`<i style=${{ left: `${full ? 0 : at(now.low[i], i)}%`, right: `${full ? 0 : 100 - at(now.high[i], i)}%` }}></i>`}${now.now && !full && html`<b style=${{ left: `${at(now.now[i], i)}%` }}></b>`}</div></div>`;
  });
}

function useCalibration(id) {
  const made = dependents(Link.program.calibration);
  ask({
    title: L("Use this calibration?", "Использовать эту калибровку?"),
    body: html`<div class="stack"><p>${recordName(id)}. ${L("It is written into the motors, the arm does not move. Narrowed joint limits return to the full ones.", "Она запишется в моторы, рука при этом не двигается. Суженные пределы суставов вернутся к полным.")}</p>${made.length > 0 && html`<p>${L("Made with the present one", "С нынешней сделано")}: ${made.join(", ")}.</p>`}
      ${Link.live && Link.live.arm === "virtual" && html`<div class="note">${L("The virtual arm is chosen now. When you take the real one, a red card will offer to write this calibration into its motors.", "Сейчас выбрана виртуальная рука. Когда возьмёшь настоящую, красная карточка предложит записать эту калибровку в её моторы.")}</div>`}</div>`,
    actions: [[L("Cancel", "Отмена")], [L("Use it", "Использовать"), async () => { update({ dialog: null }); await tell("calibration_use", { calibration: id }); }, true]],
  });
}

// Poses and movements

const poseName = (p, id) => (id === "rest" && p.name === "Rest" ? L("Rest", "Покой") : p.name);
function askName(title, value, done) {
  let name = value;
  ask({ title, body: html`<input type="text" style="width:100%" maxlength="60" aria-label=${L("Name", "Название")} value=${value} onInput=${(e) => { name = e.target.value; }} />`, actions: [[L("Cancel", "Отмена")], [L("Save", "Сохранить"), () => { if (name.trim()) { update({ dialog: null }); done(name.trim()); } }, true]] });
}
const send = async (command, params) => { const answer = await Link.tell(command, params); return refused(answer) ? null : answer || {}; };
const savePose = () => askName(L("Save this pose", "Сохранить эту позу"), L(`Pose ${Object.keys(Link.program.library.poses).length}`, `Поза ${Object.keys(Link.program.library.poses).length}`), async (name) => {
  const saved = await send("pose_save", { name });
  if (saved) { update({ pose: saved.id }); say(L(`Saved: ${saved.name}. It is in “Poses and movements”.`, `Сохранено: ${saved.name}. Искать в «Позах и движениях».`)); }
});
const updatePose = async (pose) => { if (await send("pose_save", { pose })) say(L("Saved as a new version. The old one is kept.", "Сохранено новой версией. Прежняя осталась.")); };
// In the pose of rest the motors are released, so a wrong one makes the arm fall.
const askRest = (done) => ask({
  title: L("Change the pose of rest?", "Изменить позу покоя?"),
  body: html`<p>${L("In the pose of rest the arm is connected and its motors are released. It must stand there without power: folded, not pressing on anything. In another pose it falls.", "В позе покоя руку подключают и освобождают её моторы. Она должна стоять там без питания: сложена и ни на что не давит. В другой позе она упадёт.")}</p>`,
  actions: [[L("Cancel", "Отмена")], [L("It stands without power, change", "Она стоит без питания, изменить"), () => { update({ dialog: null }); done(); }, true]],
});
const Versions = ({ kind, id, thing }) => thing.versions.length > 1 && html`<label class="row small">${L(`Version ${thing.version}. Return`, `Версия ${thing.version}. Вернуть`)} <select value="" onChange=${async (e) => { if (e.target.value && await tell("version", { kind, what: id, version: +e.target.value })) update({ movement: null }); }}><option value="">${L("version…", "версию…")}</option>${thing.versions.slice(0, -1).map((v) => html`<option value=${v.version}>${v.version}, ${day(v.made)}</option>`)}</select></label>`;
const remove = (kind, id, name) => ask({ title: L("Move to the trash folder?", "Переместить в корзину?"), body: html`<p>${name}. ${L("The file stays in the folder “trash” of the data folder.", "Файл останется в папке trash внутри папки данных.")}</p>`, actions: [[L("Cancel", "Отмена")], [L("Move", "Переместить"), async () => { update({ dialog: null }); if (await tell("delete", { kind, what: id })) update(kind === "pose" ? { pose: "rest" } : { movement: null }); }, true]] });

function PosesTab() {
  const live = useLive(), { poses, movements } = Link.program.library, { calibration, settings } = Link.program, poseId = poses[S.pose] ? S.pose : "rest", pose = poses[poseId], ids = Object.keys(movements);
  const moving = Boolean(live && live.source), ready = canStart() && !moving;
  const draft = S.movement || (ids.length ? { id: ids[0], name: movements[ids[0]].name, steps: movements[ids[0]].steps, saved: true } : { id: null, name: "", steps: [], saved: false }), steps = draft.steps, old = draft.id && movements[draft.id];
  const open = (id) => update({ movement: id ? { id, name: movements[id].name, steps: movements[id].steps, saved: true } : { id: null, name: "", steps: [], saved: false } });
  const choose = (id) => (draft.saved || !steps.length ? open(id) : ask({ title: L("Leave this movement without saving?", "Уйти от этого движения без сохранения?"), body: html`<p>${L("It has changes that are not saved. They would be lost.", "В нём есть несохранённые правки. Они пропадут.")}</p>`,
    actions: [[L("Stay", "Остаться")], [L("Leave without saving", "Уйти без сохранения"), () => { update({ dialog: null }); open(id); }, true]] }));
  const change = (next) => update({ movement: { ...draft, steps: next, saved: false } }), edit = (k, patch) => change(steps.map((s, i) => (i === k ? { ...s, ...patch } : s)));
  const shift = (k, d) => { const m = steps.slice(); [m[k], m[k + d]] = [m[k + d], m[k]]; change(m); };
  const keep = async (name) => { const saved = await send("movement_save", { ...(draft.id && { movement: draft.id }), name, steps }); if (saved) update({ movement: { id: saved.id, name: saved.name, steps, saved: true } }); };
  const slow = live && live.arm === "real" && old && !old.tried;
  const main = !live || !live.power ? { label: L("Turn the motors on", "Включить моторы"), onClick: powerOn, disabled: !position() }
    : moving ? { label: L("Finish here", "Закончить здесь"), onClick: () => tell("finish"), stops: true } : { label: slow ? L("Run slowly", "Выполнить медленно") : L("Run the movement", "Выполнить движение"), onClick: () => tell("run", { movement: draft.id }), disabled: !ready || !draft.saved };
  return html`<${Screen} id="arm" main=${main} more=${live && live.power && html`<${Btn} disabled=${!ready} why=${whyNot()} onClick=${() => tell("go", { pose: poseId })}>${L("Go to the chosen pose", "Встать в выбранную позу")}<//>`}
    hint=${!live ? "" : live.stopped ? stoppedHint() : !live.power ? offHint() : live.movement ? `${live.movement.name}: ${outOf(live.movement.step, live.movement.steps)}` : !draft.saved && !moving ? (steps.length ? L("Save the movement first, then the arm can run it.", "Сначала сохрани движение, тогда рука сможет его выполнить.") : L("Add poses to the movement first.", "Сначала добавь в движение позы.")) : slow ? L("The real arm runs a new or changed movement at half speed first.", "Новое или изменённое движение настоящая рука сначала делает на половине скорости.") : L("The arm does not see obstacles. Watch it.", "Рука не видит препятствий. Следи за ней.")}>
    <${ArmTabs} />
    <div class="grid poses">
      <${Card} title=${L("Poses", "Позы")}><div class="stack">${Object.entries(poses).map(([id, p]) => html`<button type="button" class=${`btn ${id === poseId ? "on" : ""}`} style="text-align:left" onClick=${() => update({ pose: id })}>${poseName(p, id)} ${id === settings.rest && html`<${Tag} tone="good">${L("pose of rest", "поза покоя")}<//>`}${p.virtual && html`<${Tag} tone="sim">${L("virtual arm", "виртуальная рука")}<//>`}${p.calibration !== calibration && html`<div class="small muted">${L("other calibration", "другая калибровка")}</div>`}</button>`)}</div>
        <div class="stack" style="margin-top:14px;align-items:flex-start"><${Btn} kind="small" disabled=${!position()} why=${whyNot()} onClick=${savePose}>${L("Save the arm's pose…", "Сохранить позу руки…")}<//>
          <${Btn} kind="small" disabled=${!position()} why=${whyNot()} onClick=${() => (poseId === settings.rest ? askRest(() => updatePose(poseId)) : updatePose(poseId))}>${L("Update this pose", "Обновить эту позу")}<//>
          <${Btn} kind="small" disabled=${poseId === settings.rest} why=${L("It is the pose of rest already.", "Это уже поза покоя.")} onClick=${() => askRest(() => tell("rest", { pose: poseId }))}>${L("Make it the pose of rest", "Сделать позой покоя")}<//>
          ${poseId !== "rest" && html`<${Btn} kind="small" onClick=${() => remove("pose", poseId, poseName(pose, poseId))}>${L("Delete…", "Удалить…")}<//>`}
          <${Versions} kind="pose" id=${poseId} thing=${pose} />
          <p class="muted small">${L("Connect, disconnect and release the arm only in the pose of rest.", "Подключай, отключай и освобождай руку только в позе покоя.")}</p></div><//>
      <div class="stack" style="gap:16px">
        <div class="grid g2"><div><${ArmView} pose=${pose.angles} height=${220} label=${poseName(pose, poseId)} /><span class="muted small">${L("Chosen pose", "Выбранная поза")}: ${poseName(pose, poseId)}</span></div><div><${ArmView} height=${220} label=${L("Arm now", "Рука сейчас")} /><span class="muted small">${L("Arm now", "Рука сейчас")}</span></div></div>
        <${Card} title=${L("Movement", "Движение")} right=${html`<span class="row">${ids.length > 0 && html`<select aria-label=${L("Movement", "Движение")} value=${draft.id || ""} onChange=${(e) => choose(e.target.value)}>${ids.map((id) => html`<option value=${id}>${movements[id].name}</option>`)}<option value="">${L("New…", "Новое…")}</option></select>`}</span>`}>
          ${steps.length ? html`<table class="tight moves"><thead><tr><th>${L("Pose", "Поза")}</th><th class="r">${L("Speed", "Скорость")}, <span class="nowrap">${L("°/s", "°/с")}</span></th><th class="r">${L("Pause, s", "Пауза, с")}</th><th></th></tr></thead><tbody>
          ${steps.map((s, k) => html`<tr><td><select aria-label=${L("Pose", "Поза")} value=${s.pose} onChange=${(e) => edit(k, { pose: e.target.value })}>${Object.entries(poses).map(([id, p]) => html`<option value=${id}>${poseName(p, id)}</option>`)}</select></td>
            <td class="r"><input type="number" aria-label=${L("Speed", "Скорость")} min="5" max="90" step="5" value=${s.speed} onChange=${(e) => edit(k, { speed: Logic.clamp(+e.target.value || 5, 5, 90) })} /></td>
            <td class="r"><input type="number" aria-label=${L("Pause", "Пауза")} min="0" max="30" step="0.5" value=${s.pause} onChange=${(e) => edit(k, { pause: Logic.clamp(+e.target.value || 0, 0, 30) })} /></td>
            <td class="r nowrap"><${Btn} kind="small" disabled=${!k} title=${L("Move up", "Выше")} onClick=${() => shift(k, -1)}>↑<//> <${Btn} kind="small" disabled=${k === steps.length - 1} title=${L("Move down", "Ниже")} onClick=${() => shift(k, 1)}>↓<//> <${Btn} kind="small" title=${L("Remove", "Убрать")} onClick=${() => change(steps.filter((_, i) => i !== k))}>×<//></td></tr>`)}</tbody></table>`
            : html`<p class="muted">${L("Choose a pose on the left and add it. A movement is a row of poses.", "Выбери позу слева и добавь её. Движение это ряд поз.")}</p>`}
          <div class="row wrap" style="margin-top:10px"><${Btn} kind="small" onClick=${() => change([...steps, { pose: poseId, speed: 30, pause: 0 }])}>${L("Add the chosen pose", "Добавить выбранную позу")}<//>
            <${Btn} kind="small" disabled=${draft.saved || !steps.length} why=${steps.length ? L("There is nothing new to save.", "Новых правок нет.") : L("First add a pose.", "Сначала добавь позу.")} onClick=${() => (draft.id ? keep(draft.name) : askName(L("Save the movement", "Сохранить движение"), L(`Movement ${ids.length + 1}`, `Движение ${ids.length + 1}`), keep))}>${draft.id ? L("Save as a new version", "Сохранить новой версией") : L("Save…", "Сохранить…")}<//>
            ${old && html`<${Btn} kind="small" onClick=${() => remove("movement", draft.id, old.name)}>${L("Delete…", "Удалить…")}<//><${Versions} kind="movement" id=${draft.id} thing=${old} />`}</div><//>
      </div>
    </div><//>`;
}

SCREENS.arm.view = () => { const tab = S.tab.arm || "check"; return html`<${{ check: CheckTab, calibration: CalibrationTab, control: ControlTab, poses: PosesTab }[tab]} key=${tab} />`; };
