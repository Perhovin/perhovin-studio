// A task that the program has never seen, from the empty list of projects to the result of a trial, with the virtual arm.
// The trained model is tiny, so this proves the way, not the skill of a model.
// Run: node --test tests/projects.test.mjs
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { looksRight, openProgram } from "./program.mjs";

const PYTHON = process.env.STUDIO_PYTHON || "python";
let program, page, press, clean, looks, first;
const text = (place = ".body") => page.run(`return document.querySelector(${JSON.stringify(place)}).innerText`);
const fill = (n, value) => page.run(`const e = (document.querySelector('.dialog') || document.querySelector('.body')).querySelectorAll('input[type=text]')[${n}]; e.value = ${JSON.stringify(value)}; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true }))`);

before(async () => {
  first = mkdtempSync(join(tmpdir(), "studio-first-"));
  execFileSync(PYTHON, ["-c", "import sys; sys.path[:0] = ['tests', '.']; from pathlib import Path; from test_projects import make_first; from studio.storage import read_json, write_json; f = make_first(Path(sys.argv[1]) / 'data'); s = read_json(f / 'settings.json'); write_json(f / 'settings.json', s | {'limits': None, 'language': 'en'})", first], { cwd: new URL("..", import.meta.url) });
  process.env.STUDIO_FIRST = join(first, "data");
  program = await openProgram({ empty: true, small: true });
  ({ page, press, clean } = program);
  looks = looksRight(page, ["Pick", "up", "the", "object", "and", "place", "it", "mark", "put", "first"]);
});
after(async () => { await program?.close(); rmSync(first, { recursive: true, force: true }); });

test("the list is empty, a project needs only a name and a task", async () => {
  await looks("no project yet");
  await press("New project");
  await looks("a new project");
  assert.ok(await page.run("return [...document.querySelectorAll('.bar .primary')].at(-1).disabled"), "without a name nothing is made");
  await page.run("[...document.querySelectorAll('.templates button')].find((b) => b.textContent.startsWith('Move to a place')).click()");
  await fill(0, "Block on the mark");
  await page.run("setLanguage('en')");
  await press("Create the project");
  await page.until("S.page === 'task' && Link.live && Link.program.arm_running", "the project is open", 30000);
  assert.equal(await page.run("return Link.program.settings.plan.task"), "Pick up the object and place it on the mark");
  await page.run("await tell('use', { arm: 'virtual' })");
  await page.until("Link.live.arm === 'virtual' && Link.live.simulation && Link.live.cameras.front.rate > 25 && Link.live.cameras.gripper.rate > 25", "the virtual arm", 30000);
  clean();
});

test("the task is described: view, conditions, the object and the goal by the mouse, an own reason", async () => {
  await press("Remember");
  await page.until("projectNow().view", "the view");
  await press("Take a picture");
  await page.until("projectNow().conditions[0].picture", "a picture of the usual place");
  await press("Add a condition");
  await fill(0, "At the edge");
  await press("Save");
  await page.until("projectNow().conditions.length === 4 && !S.dialog", "one more condition");
  await page.run("[...document.querySelectorAll('.conditions button')].filter((b) => b.textContent === '×').forEach((b, i) => i < 2 && b.click())");
  await page.until("projectNow().conditions.length === 2", "two conditions are left");
  await page.run("document.querySelectorAll('details').forEach((d) => { d.open = true; }); document.querySelector('.aim').scrollIntoView({ block: 'center' })");
  const mouse = (type, x, y) => `{ const p = document.querySelector('.aim'), b = p.getBoundingClientRect(); (${JSON.stringify(type)} === 'pointerdown' ? p : window).dispatchEvent(new PointerEvent(${JSON.stringify(type)}, { bubbles: true, clientX: b.x + b.width * ${x} / 640, clientY: b.y + b.height * ${y} / 480 })); }`;
  await page.run(mouse("pointerdown", 325, 405) + mouse("pointerup", 325, 405));
  await page.until("projectNow().look", "the object is found by its colour", 8000);
  await page.run("[...document.querySelectorAll('.seg button')].find((b) => b.textContent === 'Goal').click()");
  await page.run(`${mouse("pointerdown", 225, 180)} await new Promise((r) => setTimeout(r, 60)); ${mouse("pointermove", 370, 325)} await new Promise((r) => setTimeout(r, 60)); ${mouse("pointerup", 370, 325)}`);
  await page.until("projectNow().goal", "the goal is drawn", 5000);
  const goal = await page.run("return projectNow().goal");
  for (const [i, value] of [225, 180, 370, 325].entries()) assert.ok(Math.abs(goal[i] - value) <= 2, `${goal}`);
  await page.run("askReason()");
  await fill(0, "Slipped out");
  await press("Save");
  await page.until("projectNow().reasons.length === 1", "an own reason");
  await page.run("document.querySelectorAll('details').forEach((d) => { d.open = true; })");
  await looks("a described task");
  clean();
});

test("both conditions are recorded, the program sees the object at the goal", async () => {
  await page.run("await changePlan({ target: 1 }); go('record')");
  await looks("the plan of an own task");
  await press("Turn the motors on");
  await page.until("canStart()", "power");
  await press("Follow the leader");
  for (const i of [0, 1]) {
    await page.until("Link.live.leader?.seconds != null && canStart() && !S.review", "it repeats", 20000);
    await page.until("Link.live.arms.leader.position.slice(0, 5).every((v, i) => Math.abs(v - Link.program.settings.facts.rest[i]) < 2)", "the hand begins anew", 30000);
    await press("Start recording");
    await page.until("Link.live.recording?.second > 13", "the hand has done it", 30000);
    await press("Finish");
    await page.until("S.review && document.querySelector('.lanes')", "the check", 15000);
    const { facts, label } = await page.run("return Link.program.records[S.review]");
    assert.ok(facts.cap, "the object is found at the start");
    assert.equal(await page.run("return goalMissed({ source: S.review, episode: 0 })"), false);
    if (!i) await looks("the check of an own task");
    await press("Keep");
    await page.until(`!S.review && recordedCount(${JSON.stringify(label)}) === 1`, "kept", 8000);
  }
  await press("Stop following");
  await page.run("await tell('power', { on: false })");
  clean();
});

test("the recordings become the first dataset, a tiny model learns from it", async () => {
  await page.run("go('data')");
  await page.until("draftOf() && draftOf().episodes.length === 2 && document.querySelector('.lanes')", "both are in the draft", 40000);
  await looks("the first dataset");
  await page.run("update({ dataStep: 5 })");
  await press("Save the dataset");
  await page.until("Object.keys(Link.program.records).some((id) => id.startsWith('datasets/')) && !Link.data.building", "the dataset", 60000);
  const id = await page.run("return Object.keys(Link.program.records).find((id) => id.startsWith('datasets/'))");
  assert.equal(await page.run("return Link.program.settings.dataset"), id, "the first one is used at once");
  await page.run(`await tell("train_set", { settings: { steps: 4, batch: 1 } }); go("train")`);
  await page.until("Link.training.forecast", "the forecast", 8000);
  await looks("training");
  await press("Start without");
  await page.until("Link.training.runs['runs/run-1']?.state === 'finished'", "trained", 120000);
  await press("Make a model of step 4");
  await page.until("Link.program.records['models/model-1']", "the model", 30000);
  clean();
});

test("the model leads, a trial counts it with the own reason", async () => {
  await page.run("await tell('drive_open', { models: ['models/model-1'] }); await tell('power', { on: true })");
  await page.until("Link.drive.loaded['models/model-1'] && canStart()", "the model is loaded", 60000);
  await page.run("await tell('trial_new', { conditions: projectNow().conditions.map((c) => c.id), per: 1, threshold: 80, models: ['models/model-1'], settings: { speed: 50, seconds: 5, every: 15 } }); go('trials', 'new')");
  for (const i of [0, 1]) {
    await page.until("openTrial() && !Link.live.source && !Link.drive.running", "the arm stands", 15000);
    if (!await page.run("return atStart('models/model-1')")) { await press("To the start pose"); await page.until("atStart('models/model-1') && canStart()", "the start pose", 20000); }
    if (!i) await looks("a trial of an own task");
    await press("Objects are in place, start");
    await page.until("Link.live.drive", "the attempt runs", 10000);
    await page.until("!Link.live.drive && document.querySelector('.big')", "it waits for its mark", 25000);
    if (i) await looks("the marks of an own task");
    await page.click(i ? "document.querySelector('[data-reason=reason-1]')" : "document.querySelector('.big.yes')");
    await page.until(i ? "!openTrial()" : "openTrial() && !document.querySelector('.big')", "marked");
  }
  await page.until("S.tab.trials === 'history' && document.querySelector('.intervals')", "the result", 8000);
  assert.match(await text(), /Model 1: 1 of 2, 50%/);
  assert.match(await page.run("update({ trial: 'trials/1', attempt: 1 }); await new Promise((r) => setTimeout(r, 200)); return document.querySelector('.body').innerText"), /Slipped out/);
  await looks("the result of an own task");
  assert.ok(existsSync(join(program.folder, "block-on-the-mark/trials/1/info.json")));
  await page.run("await tell('power', { on: false })");
  clean();
});

test("a second project beside it has nothing of the first one, and the way back keeps everything", async () => {
  await page.run("go('projects', 'list')");
  await page.until("document.querySelector('.project')", "the list", 8000);
  await looks("the list of projects");
  await press("New project");
  await fill(0, "Tower");
  await page.run("[...document.querySelectorAll('.templates button')].find((b) => b.textContent.startsWith('Stack')).click()");
  await press("Create the project");
  await page.until("S.page === 'task' && Link.live && Link.program.arm_running && projectNow().name === 'Tower'", "the second project", 40000);
  assert.deepEqual(await page.run("return Object.keys(Link.program.records).map((id) => id.split('/')[0])"), ["calibrations"]);
  assert.deepEqual(await page.run("return Object.keys(Link.pictures)"), [], "no picture of the first project is left");
  await page.until("Link.drive && Link.training && Link.voice && Link.copies", "every screen has what it needs", 5000);
  for (const screen of ["home", "record", "data", "train", "trials", "models", "run", "journal", "simulation"]) {
    await page.run(`go(${JSON.stringify(screen)})`);
    await looks(`${screen} of a new project`);
  }
  await page.run("go('projects', 'list')");
  const open = "[...document.querySelectorAll('.project button')].find((b) => b.textContent === 'Open')";
  await page.until(`document.querySelectorAll(".project").length === 2 && ${open}`, "both projects in the list", 8000);
  await page.click(open);
  await page.until("Link.live && Link.program.arm_running && projectNow().name === 'Block on the mark'", "back", 40000);
  assert.deepEqual(await page.run("return ['takes', 'datasets', 'models', 'trials'].map((kind) => Object.keys(Link.program.records).filter((id) => id.startsWith(kind)).length)"), [2, 1, 1, 1]);
  clean();
});
