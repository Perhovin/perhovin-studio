// The real window: every screen and every text in both languages, a wrong folder, a reload, a dead program.
// Run: node --test tests/window.test.mjs
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { audit } from "./audit.mjs";
import { wait } from "./browser.mjs";
import { openProgram } from "./program.mjs";

const AUDIT = `return (${audit})(["journal", "sqlite", "logs", "arm", "log", "settings", "damaged", "trash", "Pause", "F8", "F9", "A1", "B2", "perhovin", "speech", "git", "tools", "get", "py", "info"])`;
// Something for every place in the texts.
const SAMPLE = `const params = { device: "gripper", devices: ["leader", "front", "gripper"], port: "COM15", supply: 12, motors: [4, 5, 6], before: 3, after: 4, program: "SenseCraft Robotics", best: 11.8, volts: 9.4, low: 10.8, high: 13.2, joint: "elbow_flex",
  joints: ["elbow_flex", "gripper"], heat: 61, limit: 70, alarms: ["overload", "heat"], log: "E:/PerhovinProjects/tube/logs/arm.log", folder: "E:/PerhovinProjects/tube", need: 3.4, free: 1.1, files: "train.log", file: "settings-damaged.json", front: 0.76, gripper: -0.12, value: 98,
  pixels: 15, degrees: 0.2, rate: 19, version: "0.1", good: 7, attention: 2, skipped: 0, episode: 12, old: "Esc", new: "F9", gigabytes: 2.4, seconds: 2.5, moving: "sliders",
  x: 158, y: 29, z: 60, mm: 3.4, middle: 0.5, most: 7.2, joint: "elbow_flex", tube: "goal_reached", thing: "tube", missing: 1, number: 2, side: "ahead", name: "A1", way: "leader", ms: 210, validation: 3, episodes: 30, frames: 17380, speed: 41.5, errors: 0, late: 3, record: "calibrations/2026-12-18-2", records: ["models/model-1", "takes/2026-12-28-140003"],
  corrections: 2, count: 10, every: 100, percent: 50, batch: 8, cause: "card_memory", check: 0.193, dataset: "datasets/1.1", error: 0.121, memory: 3.7, minutes: 58, model: "models/model-1", run: "runs/run-1", step: 5000, steps: 10000,
  condition: "tilted", reason_text: "0.9", page: "A1", text: "A1", details: "log", camera: "gripper" };`;
let program, page, press, clean;

before(async () => {
  program = await openProgram();
  ({ page, press, clean } = program);
  await page.run("await tell('use', { arm: 'virtual' })");
  await page.until("Link.live.arm === 'virtual' && Link.live.cameras.front.rate > 25 && Link.live.cameras.gripper.rate > 25 && Link.live.episodes === 2 && !Link.live.problems.length", "the virtual arm is ready", 20000);
});
after(() => program?.close());

test("a wrong key does not open the program", async () => {
  const other = await program.browser.page(program.url.replace("#test-key", "#wrong"), { first: ".lost" });
  assert.equal(await other.run("return Link.program || Link.live"), null);
  await other.close();
});

const VIEWS = [
  ["home", "go('home')"], ["check", "go('arm', 'check'); await runChecks(); while (S.checking) await sleep(50)"],
  ["sliders", "go('arm', 'control')"], ["explanation", "update({ explain: true })"], ["name", "update({ explain: false }); savePose()"], ["ready", "getReady()"], ["release", "releaseMotors()"],
  ["leader", "update({ dialog: null, leadBy: 'leader' })"], ["following", "await tell('power', { on: true }); while (!canStart()) await sleep(50); await tell('follow'); while (!Link.live.leader || Link.live.leader.seconds === null) await sleep(50)"],
  ["poses", "await tell('finish'); await tell('pose_save', { name: 'A1' }); await tell('power', { on: false }); const pose = Object.keys(Link.program.library.poses)[1]; await tell('movement_save', { name: 'B2', steps: ['rest', pose, 'rest'].map((pose) => ({ pose, speed: 45, pause: 0.5 })) }); update({ leadBy: 'sliders', pose }); go('arm', 'poses')"],
  ["trash", "remove('pose', S.pose, 'A1')"], ["calibrations", "update({ dialog: null }); go('arm', 'calibration')"], ["which calibration", "useCalibration(Link.program.calibration)"],
  ["calibration 1", "update({ dialog: null, calibrate: 'follower' })"], ["calibration 2", "await tell('calibrate', { role: 'follower', step: 'begin' })"], ["calibration 3", "await tell('calibrate', { role: 'follower', step: 'middle' })"],
  ["calibration 4", "while (!Link.live.calibrating.short || Link.live.calibrating.short.length) await sleep(100); await sleep(600); await tell('calibrate', { role: 'follower', step: 'compare' })"],
  ["journal", "await tell('calibrate', { role: 'follower', step: 'cancel' }); update({ calibrate: null }); go('journal')"], ["settings", "go('settings')"], ["projects", "go('projects')"], ["projects folder", "askProjectsFolder()"], ["new project", "update({ dialog: null }); newProject()"], ["task", "go('projects', 'list'); go('task')"], ["new condition", "askCondition()"],
];
test("every screen in both languages and four window sizes, the smallest is large text", async (t) => {
  t.after(async () => { await page.run("update({ dialog: null, explain: false }); setLanguage('en')"); await page.resize(1440, 820); });
  for (const [name, open] of VIEWS) {
    for (const lang of ["en", "ru"]) {
      await page.run(`S.lang = "${lang}"; const sleep = (ms) => new Promise((r) => setTimeout(r, ms)); if (${lang === "en"} || S.dialog) { ${open} } update({ toast: null })`);      // a dialog is written in the language in which it was opened
      for (const [width, height] of [[1440, 820], [1280, 700], [1920, 1000], [1152, 656]]) {
        await page.resize(width, height);
        await wait(110);
        assert.deepEqual(await page.run(AUDIT), [], `${name}, ${lang}, ${width}x${height}`);
      }
    }
  }
  clean();
});

test("every text of problems, checks and events is complete in both languages", async (t) => {
  t.after(() => page.run("if (window.real) Link.program = real; go('home'); setLanguage('en')"));
  for (const lang of ["en", "ru"]) {
    await page.run(`setLanguage("${lang}"); await new Promise((r) => setTimeout(r, 250)); ${SAMPLE}
      window.real = Link.program; Link.program = { ...real, problems: Object.keys(Link.texts.problems).map((code) => ({ id: code, code, params, details: "OSError" })), checked: { ...real.checked, results: Object.keys(Link.texts.checks).map((code) => ({ code, params, state: "warn" })) } };
      go("arm", "check")`);
    await wait(100);
    const cards = await page.run("return document.querySelectorAll('.trouble').length + document.querySelectorAll('.check').length");
    assert.ok(cards > 45, `${cards} cards`);
    assert.deepEqual(await page.run(AUDIT), [], `problems and checks, ${lang}`);
    assert.equal(await page.run("return document.querySelector('.body').innerText.match(/[{}]/)"), null);
    await page.run(`Link.program = real; go("journal"); await new Promise((r) => setTimeout(r, 200)); ${SAMPLE}
      const events = Object.keys(Link.texts.events).flatMap((code) => (["problem", "solved"].includes(code) ? Object.keys(Link.texts.problems).map((c) => [code, { ...params, code: c }]) : code === "stopped" ? Object.keys(Link.texts.reasons).map((reason) => [code, { ...params, reason }]) : [[code, params]]));
      update({ events: events.map(([code, p], i) => ({ id: 1000 + i, at: "2026-12-27T22:00:00", code, params: p, kind: Link.texts.events[code].kind, versions: { model: "models/model-1", calibration: "calibrations/2026-12-18" }, virtual: true })) })`);
    await wait(100);
    assert.deepEqual(await page.run(AUDIT), [], `events, ${lang}`);
    assert.equal(await page.run("return document.querySelector('.body').innerText.match(/[{}]/)"), null);
    await page.run("go('home')");
    const refusals = await page.run(`${SAMPLE} return Object.keys(Link.texts.refusals).map((refused) => refusedText({ refused, params: { ...params, record: ["models/model-1", "datasets/1.0"] } }))`);
    assert.ok(refusals.length > 60, `${refusals.length} refusals`);
    assert.deepEqual(refusals.filter((text) => /[{}]|undefined|null|NaN/.test(text) || /[А-я]/.test(text) !== (lang === "ru")), []);
  }
  clean();
});

test("a wrong folder is refused and the dialog stays", async () => {
  await page.run("go('projects'); askProjectsFolder(); await new Promise((r) => setTimeout(r, 100)); const i = document.querySelector('.dialog input'); i.value = 'somewhere'; i.dispatchEvent(new Event('input', { bubbles: true }))");
  await press("Use this folder");
  await page.until("document.querySelector('.toast')?.innerText.includes('cannot be used')", "refusal");
  assert.ok(await page.run("return !!document.querySelector('.dialog')"));
  await press("Cancel");
});

test("the keyboard does not leave an open question, only STOP stays in reach", async () => {
  await page.run("go('settings'); setLanguage('en')");
  await press("Make a backup");
  await page.until("document.querySelector('.dialog')", "the question");
  const seen = new Set();
  for (let i = 0; i < 14; i++) { await page.key("Tab", "Tab"); seen.add(await page.run("const e = document.activeElement; return e.closest('.nav, .screen') ? 'behind' : e.closest('.dialog') ? 'question' : e.closest('.dock') ? 'arm' : 'window'")); }
  assert.deepEqual([seen.has("behind"), seen.has("question"), seen.has("arm")], [false, true, true]);
  await press("Cancel");
  await press("Restore");
  await press("Cancel");
  clean();
});

test("a double click answers only one question", async () => {
  await page.run(`const second = { title: "B2", body: "log", actions: [["log", () => { window.answered = "both"; }]] };
    ask({ title: "A1", body: "log", actions: [["log", () => { window.answered = "one"; ask(second); }]] })`);
  await press("log");
  await page.until("document.querySelector('.dialog h2').textContent === 'B2'", "the second question", 3000);
  await page.second();
  await wait(200);
  assert.equal(await page.run("return window.answered"), "one");
  await page.run("update({ dialog: null })");
  clean();
});

test("a real arm that is not connected", async () => {
  await press("Use the real arm");
  await page.until("Link.live.arm === 'real'", "real arm chosen");
  assert.match(await page.run("return document.querySelector('.which').innerText"), /Real arm/);
  await wait(300);
  assert.deepEqual(await page.run("return [...document.querySelectorAll('.dock canvas')].map((c) => c.getContext('2d').getImageData(0, 0, 640, 480).data.some(Boolean))"), [false, false], "pictures of the virtual arm are gone");
  assert.deepEqual(await page.run("return await Link.tell('power', { on: true, ready: true })"), { refused: "no_position", params: { device: "follower" } });
  assert.deepEqual(await page.run("return await Link.tell('fault', { name: 'hub', on: true })"), { refused: "bad_command" });
  for (const tab of ["control", "poses", "calibration"]) {
    await page.run(`go('arm', '${tab}')`);
    await wait(100);
    assert.deepEqual(await page.run(AUDIT), [], tab);
  }
  await page.run("go('arm', 'control')");
  await page.until("document.querySelector('.drawing').innerText.includes('does not answer')", "the empty drawing is explained");
  assert.deepEqual(await page.run("return [...document.querySelectorAll('.body input[type=range]')].filter((x) => x.id).map((x) => x.disabled)"), Array(6).fill(true));
  const hint = () => page.run("return document.querySelector('.bar .hint').innerText"), card = () => page.run("return document.querySelectorAll('[data-problem]').length");
  assert.match(await hint(), /not connected/, "the reason stands beside the button that is off");
  await page.run("go('coordinates')");
  await wait(300);
  assert.match(await hint(), /not connected/, "no way is looked for without an arm");
  assert.ok(await card() > 0);
  for (const screen of ["simulation", "data", "settings", "trials"]) {
    await page.run(`go('${screen}')`);
    await wait(100);
    assert.equal(await card(), 0, `${screen} needs no arm, the panel of the arm says enough`);
  }
  const made = await page.run("const real = Link.program, one = { made_from: [real.calibration] }; Link.program = { ...real, records: { ...real.records, ...Object.fromEntries(Array.from({ length: 40 }, (_, i) => [`takes/2026-12-28-1400${10 + i}`, one])) } }; const found = dependents(real.calibration); Link.program = real; return found");
  assert.ok(made.includes("recorded episodes: 40") && made.length < 8, `forty episodes are one number: ${made}`);
  await press("Use the virtual arm");
  await page.until("Link.live.arm === 'virtual'", "virtual arm chosen");
  clean();
});

test("a reload keeps the program and the language", async () => {
  await page.run("setLanguage('ru'); await new Promise((r) => setTimeout(r, 200)); location.reload()").catch(() => {});
  await wait(500);
  await page.until("typeof Link === 'object' && Link.live && S.lang === 'ru' && document.querySelector('.stop')", "the window is back in Russian", 10000);
  assert.equal(await page.run("return location.href.includes('test-key')"), false);
  clean();
});

test("a busy computer: the window connects when all its scripts are there, otherwise nobody shows the first state", async () => {
  await page.late("js/app.js", 1500);
  await page.run("window.old = true; setTimeout(() => location.reload(), 50)");
  await page.until("!window.old && document.readyState === 'complete'", "loaded", 10000);
  await page.until("document.querySelector('.stop')", "the screen", 3000);
  assert.notEqual(await page.run("return window.connectedAt"), "loading");
  clean();
});

test("when the program is gone, the window says so", async () => {
  await page.run("update({ checking: true, closing: true })");
  program.server.kill();
  await page.until("document.querySelector('.lost')", "message", 6000);
  assert.match(await page.run("return document.querySelector('.lost').innerText"), /остановилась сама/);
  assert.deepEqual(await page.run("return [S.checking, S.closing]"), [false, false], "nothing waits for an answer that cannot come");
});
