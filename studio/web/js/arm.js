// The arm as the window sees it: live state, orders and the drawing. The window decides nothing, the process of the arm does.
function useLive() {
  const [, set] = useState(0);
  useEffect(() => { const f = () => set((n) => n + 1); Link.listeners.add(f); return () => Link.listeners.delete(f); }, []);
  return Link.live;
}
const position = () => Link.live && Link.live.arms.follower.position;
const canMove = () => { const a = Link.live; return Boolean(a && a.power && !a.stopped && position()); };
const holdsFromBefore = () => { const a = Link.live; return Boolean(a && !a.power && (a.arms.follower.torque || []).some(Boolean)); };      // the program was closed, the motors were not released

// The second click of a double click must not start what the first one has just made possible.
const changed = { power: ["", 0], source: ["", 0] };
Link.listeners.add(() => {
  const { arm, power, stopped, source } = Link.live;
  for (const [name, now] of [["power", `${arm} ${power} ${!stopped}`], ["source", `${source}`]]) if (changed[name][0] !== now) changed[name] = [now, Date.now()];
});
const calm = (name) => Date.now() - changed[name][1] > 700;
const canSlide = () => canMove() && calm("power"), canStart = () => canSlide() && calm("source");

const pressedAt = (e) => ({ at: Date.now() - (performance.now() - e.timeStamp) });
const press = (e) => {
  if (Link.live && Link.live.power) tell("stop", pressedAt(e));
  else say(holdsFromBefore() ? L("The arm stands already: its motors hold it, and nothing moves them.", "Рука и так стоит: моторы держат её, и ничто их не двигает.") : L("The motors are off, there is nothing to stop.", "Моторы выключены, останавливать нечего."));
};
const chooseArm = async (arm) => { if (await tell("use", { arm })) say(arm === "virtual" ? L("This is the virtual arm. The real one does not get commands.", "Это виртуальная рука. Настоящая команд не получает.") : L("The program looks for the real arm. It does not move until you turn the motors on.", "Программа ищет настоящую руку. Пока моторы не включены, рука не двигается.")); };

const restPose = () => Link.program.library.poses[Link.program.settings.rest];
const atRest = () => { const pose = restPose(), q = position(); return Boolean(q) && pose.calibration === Link.program.calibration && pose.angles.slice(0, 5).every((v, i) => Math.abs(v - q[i]) < 10); };

function releaseMotors() {
  const home = !atRest() && canMove() && restPose().calibration === Link.program.calibration;
  ask({
    title: L("Release the motors?", "Освободить моторы?"),
    body: html`<p>${atRest() ? L("The arm is in the pose of rest. Without power in the joints it only settles a little. Support it with your hand anyway, then release.", "Рука в позе покоя. Без питания в суставах она только немного осядет. Всё равно придержи её рукой, потом освобождай.")
      : L("The arm is not in the pose of rest. Without power in the joints it falls. Support it with your hand, then release. It is safer to bring it to the pose of rest first.", "Рука не в позе покоя. Без питания в суставах она упадёт. Сначала придержи её рукой, потом освобождай. Надёжнее сначала привести её в позу покоя.")}</p>`,
    actions: [[L("Cancel", "Отмена")], [L("I am holding it, release", "Держу, освободить"), () => { tell("power", { on: false }); update({ dialog: null }); }, !home],
      ...(home ? [[L("Go to the pose of rest", "Встать в позу покоя"), () => { tell("go", { pose: Link.program.settings.rest }); update({ dialog: null }); }, true]] : [])],
  });
}

const SOURCES = { sliders: () => L("Moved by sliders", "Двигают ползунки"), episode: () => L("Repeats an episode", "Повторяет эпизод"), leader: () => L("Repeats the leader", "Повторяет за leader"), model: () => L("The model leads", "Ведёт модель"), movement: () => L("Runs a movement", "Выполняет движение"), point: () => L("Goes to a point", "Идёт в точку") };

const whyNot = () => {
  const a = Link.live;
  return !a || !position() ? L("The arm is not connected.", "Рука не подключена.") : a.stopped ? stoppedHint() : !a.power ? L("First turn the motors on.", "Сначала включи моторы.") : a.source ? L("First stop what the arm is doing now.", "Сначала останови то, что рука делает сейчас.") : "";
};

async function powerOn() {
  const answer = await Link.tell("power", { on: true });
  if (answer && answer.refused === "remind") getReady(); else refused(answer);
}
// Once a day, before the real arm gets power for the first time.
function getReady() {
  ask({
    title: L("Before the first movement today", "Перед первым движением за сегодня"),
    body: html`<div class="stack"><ul><li>${L("Take your hands and everything extra away from the arm.", "Убери от руки свои руки и всё лишнее.")}</li><li>${L("Keep the 12 V plug of the follower within reach. It is the last protection if the program fails: without power the arm stops, but it falls.", "Держи рядом вилку 12 В от follower. Это последняя защита, если программа не сработает: без питания рука остановится, но упадёт.")}</li><li>${L(`STOP is the red button and the ${Link.program.settings.stop_key} key.`, `СТОП: красная кнопка и клавиша ${Link.program.settings.stop_key}.`)}</li></ul></div>`,
    actions: [[L("Cancel", "Отмена")], [L("Ready, turn the motors on", "Готово, включить моторы"), () => { update({ dialog: null }); tell("power", { on: true, ready: true }); }, true]],
  });
}

// The slider that is being moved knows its goal before the arm answers. Orders go out once per picture of the screen.
const Slide = { goal: null, queued: false };
function slide(i, value) {
  if (!canSlide()) return;
  if (!Slide.goal) Slide.goal = Link.live.goal.slice();      // not the measured angles: a held arm sags a little and would creep down with every use
  Slide.goal[i] = value;
  if (Slide.queued) return;
  Slide.queued = true;
  requestAnimationFrame(() => { Slide.queued = false; if (Slide.goal) tell("slide", { goal: Slide.goal }); });
}
Link.listeners.add(() => { if (Link.live.source !== "sliders" && !Slide.queued) Slide.goal = null; });

// Newest picture of a camera, or the remembered view ("reference").
function Picture({ name, style, label }) {
  const ref = useRef();
  useEffect(() => {
    const paint = (changed) => {
      if (changed !== name || !ref.current) return;
      const p = Link.pictures[name], ctx = ref.current.getContext("2d");
      if (p) ctx.drawImage(p, 0, 0, 640, 480); else ctx.clearRect(0, 0, 640, 480);
    };
    paint(name);
    Link.painters.add(paint);
    return () => Link.painters.delete(paint);
  }, []);
  return html`<canvas ref=${ref} width="640" height="480" style=${style} role="img" aria-label=${label}></canvas>`;
}

// Drawing in millimetres of the frame of the arm. The places of the things come from the scene, see table.py.
const VIEWS = { free: { az: -58, el: 28, dist: 900, look: [165, 70, 95], fov: 36 }, top: { flat: true, look: [170, 60, 0], size: 640 } };
const V = {
  sub: (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], dot: (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2],
  cross: (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]],
  unit: (a) => { const n = Math.hypot(...a) || 1; return a.map((v) => v / n); },
};

function projection(view, w, h) {
  if (view.flat) { const k = Math.min(w / view.size, h / view.size); return (p) => ({ x: w / 2 + (p[0] - view.look[0]) * k, y: h / 2 - (p[1] - view.look[1]) * k, z: -p[2], k }); }
  const a = view.az * Math.PI / 180, e = view.el * Math.PI / 180, look = view.look;
  const eye = [look[0] + view.dist * Math.cos(e) * Math.cos(a), look[1] + view.dist * Math.cos(e) * Math.sin(a), look[2] + view.dist * Math.sin(e)];
  const f = V.unit(V.sub(look, eye)), r = V.unit(V.cross(f, [0, 0, 1])), u = V.cross(r, f), focal = h / (2 * Math.tan(view.fov * Math.PI / 360));
  return (p) => { const d = V.sub(p, eye), z = V.dot(d, f), k = focal / z; return { x: w / 2 + V.dot(d, r) * k, y: h / 2 - V.dot(d, u) * k, z, k }; };
}

function drawScene(ctx, w, h, { q, goal, view, target, line, ring, zone }) {
  const P = projection(view, w, h), items = [], add = (layer, z, draw) => items.push({ layer, z, draw });
  const poly = (points, fill, stroke, layer = 5, lift = 0) => {
    const s = points.map(P);
    add(layer, s.reduce((a, p) => a + p.z, 0) / s.length + lift, () => { ctx.beginPath(); s.forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y))); ctx.closePath(); ctx.fillStyle = fill; ctx.fill(); if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = 1; ctx.stroke(); } });
  };
  const limb = (a, b, wa, wb, fill, stroke) => {
    const s = P(a), t = P(b), ra = wa * s.k / 2, rb = wb * t.k / 2, g = Math.atan2(t.y - s.y, t.x - s.x);
    add(5, (s.z + t.z) / 2, () => {
      ctx.beginPath(); ctx.arc(s.x, s.y, ra, g + Math.PI / 2, g - Math.PI / 2); ctx.arc(t.x, t.y, rb, g - Math.PI / 2, g + Math.PI / 2); ctx.closePath();
      ctx.fillStyle = fill; ctx.fill(); ctx.strokeStyle = stroke; ctx.lineWidth = 1.2; ctx.stroke();
    });
  };
  const { settings: { scene, place }, table } = Link.program, z0 = place.table, [ox, oy, oz] = place.origin;
  const around = ({ x, y, turn }) => { const a = turn * Math.PI / 180; return (ahead, side, up) => [x + ahead * Math.cos(a) - side * Math.sin(a), y + ahead * Math.sin(a) + side * Math.cos(a), z0 + up]; };
  const stroke = (points, colour, width, dash = []) => { ctx.beginPath(); points.map(P).forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y))); ctx.strokeStyle = colour; ctx.lineWidth = width; ctx.setLineDash(dash); ctx.stroke(); ctx.setLineDash([]); };
  poly([[-160, -340, z0], [440, -340, z0], [440, 380, z0], [-160, 380, z0]], "#d9b98c", "#b9935e", 0);
  if (scene.mat.there) {
    const mat = around(scene.mat), [a, b] = scene.mat.size.map((v) => v / 2);
    poly([mat(-a, -b, 1), mat(a, -b, 1), mat(a, b, 1), mat(-a, b, 1)], scene.mat.colour, null, 1);
  }
  if (ring) add(2, 0, () => {
    const edge = (r) => Array.from({ length: 61 }, (_, i) => { const a = (ring.from + (ring.to - ring.from) * i / 60) * Math.PI / 180; return P([38.8 + r * Math.cos(a), r * Math.sin(a), z0]); });
    ctx.beginPath(); [...edge(ring.far), ...edge(ring.near).reverse()].forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y))); ctx.closePath();
    ctx.fillStyle = "rgba(37,125,224,.20)"; ctx.fill(); ctx.strokeStyle = "#257de0"; ctx.lineWidth = 1.5; ctx.stroke();
  });
  if (zone) add(2, 0, () => { const { x: [x0, x1], y: [y0, y1] } = place.zone; stroke([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0], [x0, y0, z0]], "#14272c", 1.5, [7, 5]); });
  if (zone) add(3, 0, () => {
    [["X", [90, 0, 0], "#a32020"], ["Y", [0, 90, 0], "#19703f"], ["Z", [0, 0, 90], "#14407c"]].forEach(([name, [x, y, z], colour]) => {
      if (view.flat && z) return;
      stroke([[ox, oy, oz], [ox + x, oy + y, oz + z]], colour, 3);
      const s = P([ox + x * 1.18, oy + y * 1.18, oz + z * 1.18]); ctx.fillStyle = colour; ctx.font = "bold 15px system-ui"; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(name, s.x, s.y);
    });
  });
  const now = (Link.live && Link.live.simulation && Link.live.simulation.places) || {}, shade = (colour, by) => `#${[1, 3, 5].map((i) => Math.round(Logic.clamp(parseInt(colour.slice(i, i + 2), 16) * by, 0, 255)).toString(16).padStart(2, "0")).join("")}`;
  for (const thing of scene.things) {
    const { shape, colour, size: [length, width, high] } = thing, at = around(thing), [a, b] = [length / 2, width / 2], corners = [[-a, -b], [a, -b], [a, b], [-a, b]], dark = shade(colour, .62), p = now[thing.id];
    const walls = (inside) => { poly(corners.map(([x, y]) => at(x, y, inside ? 2 : high)), shade(colour, inside ? .85 : 1.12), dark, 5, inside ? 40 : 0); corners.forEach((c, i) => { const d = corners[(i + 1) % 4]; poly([at(...c, 0), at(...d, 0), at(...d, high), at(...c, high)], shade(colour, [1, .9, 1.06, .95][i]), dark); }); };
    if (p && Math.hypot(p[0] - thing.x, p[1] - thing.y, Math.max(0, p[2] - z0 - high / 2)) > 15) limb(p, [p[0], p[1], p[2] + 1], Math.min(length, width) + 4, Math.min(length, width) + 4, colour, dark);      // the arm has moved it, only its place is known here
    else if (shape === "spot") poly(corners.map(([x, y]) => at(x, y, 1.5)), colour, dark, 1, -1);
    else if (shape === "tray") walls(true);
    else if (shape === "box") walls(false);
    else if (shape === "tube") {
      limb(at(-a * .74, 0, width / 2), at(a * .7, 0, width / 2), width, width, "rgba(226,238,240,.92)", "#7d969b"); limb(at(a * .7, 0, width / 2), at(a * .96, 0, width / 2), width * .9, 6, "rgba(226,238,240,.92)", "#7d969b");
      limb(at(-a * .98, 0, high / 2), at(-a * .8, 0, high / 2), high, high, colour, dark);
    } else limb(at(0, 0, high / 2 - (shape === "ball" ? 0 : high / 2 - length / 2)), at(0, 0, high / 2 + (shape === "ball" ? 1 : high / 2 - length / 2)), length, length, colour, dark);
  }
  const body = (joints, ghost) => {
    const f = Kin.forward(joints), [base, pan, lift, elbow, wrist, roll] = f.points, white = ghost ? "rgba(11,100,112,.20)" : "#f7f8f5", line = ghost ? "rgba(11,100,112,.55)" : "#3c5157";
    if (!ghost) limb([base[0] - 25, 0, 14], [base[0] + 45, 0, 14], 62, 62, white, line);
    limb([pan[0], pan[1], 30], [lift[0] * .4 + pan[0] * .6, lift[1], lift[2]], 56, 50, white, line);
    limb(lift, elbow, 44, 38, white, line); limb(elbow, wrist, 38, 34, white, line); limb(wrist, roll, 36, 36, white, line);
    limb(f.hand, f.tip, 34, 9, white, line); limb(f.jaw, f.jawTip, 24, 8, white, line);
    if (!ghost) [lift, elbow, wrist].forEach((p) => { const s = P(p); add(5, s.z - 22, () => { ctx.beginPath(); ctx.arc(s.x, s.y, 12 * s.k, 0, 7); ctx.fillStyle = "#22363b"; ctx.fill(); }); });
  };
  body(q, false);
  if (goal && goal.some((v, i) => Math.abs(v - q[i]) > 1.5)) body(goal, true);
  if (line) add(8, 0, () => stroke(line, "#d9660b", 3));
  if (target) add(9, 0, () => {
    const s = P(target.p); stroke([target.p, [target.p[0], target.p[1], z0]], "#14272c", 1.2, [4, 4]);
    ctx.beginPath(); ctx.arc(s.x, s.y, 8, 0, 7); ctx.fillStyle = target.bad ? "#c81e1e" : "#0b6470"; ctx.fill(); ctx.lineWidth = 2.5; ctx.strokeStyle = "#fff"; ctx.stroke();
  });
  ctx.clearRect(0, 0, w, h);
  items.sort((a, c) => a.layer - c.layer || c.z - a.z).forEach((i) => i.draw());
}

// Shows where the follower is now and, as a shadow, where it goes. ghosts: poses the shadow goes through again and again. onPick: a click on the table from above.
function ArmView({ height = 340, pose = null, label, view = "free", ghosts = null, onPick, ...rest }) {
  const ref = useRef(), turn = useRef({ az: 0, el: 0 }), latest = useRef(), flat = VIEWS[view].flat;
  latest.current = { pose, ghosts, rest, begun: latest.current && latest.current.ghosts === ghosts ? latest.current.begun : Date.now() };
  const shadow = () => {
    const { ghosts, pose, begun } = latest.current;
    if (!ghosts || (Link.live && Link.live.source)) return pose || !Link.live ? null : Link.live.goal;
    const at = (Date.now() - begun) / 45 % (ghosts.length + 25);      // it stands a little at the end, then the way begins again
    return ghosts[Math.min(ghosts.length - 1, Math.floor(at))];
  };
  const paint = () => {
    const canvas = ref.current, now = latest.current, q = now.pose || position();
    if (!canvas || !canvas.clientWidth || !Link.program || !Link.program.settings) return;
    const ratio = window.devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight, ctx = canvas.getContext("2d");
    if (canvas.width !== Math.round(w * ratio)) { canvas.width = Math.round(w * ratio); canvas.height = Math.round(h * ratio); }
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    if (!q) return ctx.clearRect(0, 0, w, h);
    const place = VIEWS[view];
    drawScene(ctx, w, h, { q, goal: shadow(), view: flat ? place : { ...place, az: place.az + turn.current.az, el: Logic.clamp(place.el + turn.current.el, 3, 88) }, ...now.rest });
  };
  useEffect(paint);
  useEffect(() => {
    Link.listeners.add(paint);
    window.addEventListener("resize", paint);
    const moving = setInterval(() => { if (latest.current.ghosts) paint(); }, 45);
    return () => { Link.listeners.delete(paint); window.removeEventListener("resize", paint); clearInterval(moving); };
  }, []);
  const drag = (e) => {
    if (flat) {
      if (!onPick) return;
      const box = ref.current.getBoundingClientRect(), { look, size } = VIEWS[view], k = Math.min(box.width / size, box.height / size);
      return onPick(look[0] + (e.clientX - box.left - box.width / 2) / k, look[1] - (e.clientY - box.top - box.height / 2) / k);
    }
    const start = { x: e.clientX, y: e.clientY, ...turn.current }, move = (m) => { turn.current = { az: start.az - (m.clientX - start.x) * .5, el: start.el + (m.clientY - start.y) * .4 }; paint(); };
    const end = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", end); };
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", end);
  };
  return html`<div class="drawing"><canvas ref=${ref} class="view3d" role="img" aria-label=${label || L("Drawing of the arm", "Рисунок руки")} style=${{ height: `${height}px`, cursor: flat ? (onPick ? "crosshair" : "default") : "grab" }} onPointerDown=${drag}></canvas>
    ${!pose && !position() && html`<p>${L("The drawing repeats the angles of the follower. It does not answer now.", "Рисунок повторяет углы follower. Сейчас он не отвечает.")}</p>`}</div>`;
}
