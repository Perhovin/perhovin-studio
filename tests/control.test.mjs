// The window with the virtual arm: failures, sliders, STOP, the leader, poses, movements, a rehearsed calibration.
// Run: node --test tests/control.test.mjs
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { wait } from "./browser.mjs";
import { openProgram } from "./program.mjs";

let program, page, press, clean;

before(async () => {
  program = await openProgram();
  ({ page, press, clean } = program);
  await page.run("await tell('use', { arm: 'virtual' })");
  await page.until("Link.live.arm === 'virtual' && Link.live.cameras.front.rate > 25 && Link.live.cameras.gripper.rate > 25 && Link.live.episodes === 2 && !Link.live.problems.length", "the virtual arm is ready", 20000);
});
after(() => program?.close());
const move = (value, i = 0) => page.run(`const s = document.getElementById("j${i}"); s.value = ${value}; s.dispatchEvent(new Event("input", { bubbles: true }))`);

test("a failure is explained and goes away by itself", async () => {
  await page.run("go('arm', 'check')");
  for (const [fault, id] of [["follower_cable", "cable follower"], ["hub", "hub"], ["power", "power follower"], ["camera_cable", "cable front"]]) {
    await page.run(`document.querySelector("[data-fault=${fault}]").click()`);
    await page.until(`document.querySelector('[data-problem="${id}"]')`, `card of ${fault}`);
    const text = await page.run("return document.querySelector('.trouble').innerText");
    for (const part of ["Why.", "What to do."]) assert.ok(text.includes(part), text);
    await page.until("!document.querySelector('.toast')", "no old message next to a new problem", 1000);
    if (id.endsWith("follower") || id === "hub") assert.equal(await page.run("return document.querySelector('.dock .kv b').innerText"), "–", "no old voltage");
    await page.run(`document.querySelector("[data-fault=${fault}]").click()`);
    await page.until("!document.querySelector('.trouble')", `${fault} is over`);
    await page.until("document.querySelector('.toast')?.innerText.startsWith('Back again')", "the window says that it is back");
    await page.until("Link.live.cameras.front.state === 'ok' && Link.live.arms.follower.state === 'ok'", "everything works again");
  }
  clean();
});

test("sliders move the arm, STOP holds it, Continue does not start it", async () => {
  await page.run("go('arm', 'control')");
  assert.equal(await page.run("return document.getElementById('j0').disabled"), true);
  await press("Turn the motors on");
  await page.until("canMove()", "motors on");
  assert.equal(await page.run("return document.getElementById('j0').disabled"), true, "the second click of a double click must not move the arm");
  await page.until("!document.getElementById('j0').disabled", "sliders");
  await move(60);
  await page.until("Link.live.source === 'sliders' && position()[0] > 8", "the arm moves");
  assert.equal(await page.run("return document.querySelector('.dock .state').innerText"), "Moved by sliders");
  await page.run("document.querySelector('.stop').click()");
  await page.until("Link.live.stopped", "stopped", 1000);
  await wait(300);
  const place = await page.run("return position()[0]");
  assert.ok(place < 40, `stopped at ${place}`);
  assert.equal(await page.run("return document.getElementById('j0').disabled"), true);
  assert.match(await page.run("return document.querySelector('.dock .why').innerText"), /You pressed STOP/);
  await press("Continue");
  await page.until("canSlide()", "ready again");
  assert.ok(Math.abs(await page.run("return position()[0]") - place) < 0.3);
  clean();
});

test("the STOP key in the window is a second way", async () => {
  await move(-60);
  await page.until("Link.live.source === 'sliders'", "the arm moves");
  await page.key("Escape");
  await page.until("Link.live.stopped", "stopped", 1000);
  await press("Continue");
  await page.until("canStart()", "ready again");
});

test("a recorded episode is repeated together with its pictures", async () => {
  await page.run("const s = document.getElementById('episode'); s.value = '1'; s.dispatchEvent(new Event('change', { bubbles: true })); await new Promise((r) => setTimeout(r, 100))");
  await press("Repeat");
  await page.until("Link.live.source === 'episode' && Link.live.episode.second > 1", "the episode runs", 15000);
  await page.until("!Link.live.source", "the episode is over", 8000);
  assert.equal(await page.run("return Link.live.stopped"), null);
});

test("limits can be narrowed and returned, the speed changes", async () => {
  await page.run("document.querySelector('details').open = true; const i = document.querySelector('[aria-label=\"Base, to\"]'); i.value = 15; i.dispatchEvent(new Event('change', { bubbles: true }))");
  await page.until("Link.live.limits[0][1] === 15", "narrower");
  await move(15);
  await press("Return the limits");
  await page.until("Link.live.limits[0][1] > 100", "returned");
  await page.run("const i = document.querySelector('.setting input[type=number]'); i.value = 500; i.dispatchEvent(new Event('change', { bubbles: true }))");
  await page.until("Link.live.speed === 90", "not more than 90");
  await page.run("tell('speed', { value: 30 })");
});

test("motors are released only after a question", async () => {
  await press("Release the motors");
  await page.until("document.querySelector('.dialog')", "question");
  assert.equal(await page.run("return Link.live.power"), true);
  await press("I am holding it");
  await page.until("!Link.live.power && !document.querySelector('.dialog')", "released");
  assert.match(await page.run("press(new Event('click')); await new Promise((r) => setTimeout(r, 50)); return document.querySelector('.toast').innerText"), /motors are off/);
});

test("the leader leads, and a double click does not start it", async () => {
  await press("Leader arm");
  await press("Turn the motors on");
  await page.until("Link.live.power", "motors on");
  await page.run("document.querySelector('.bar .primary').click()");
  await wait(300);
  assert.equal(await page.run("return Link.live.source"), null);
  await page.until("canStart()", "a real click counts");
  await page.run("await tell('speed', { value: 90 })");
  await press("Follow the leader");
  await page.until("Link.live.leader?.seconds >= 2", "it repeats", 15000);
  assert.match(await page.run("return document.querySelector('.note .num').innerText"), /Repeats for \d+ s/);
  await page.run("window.finished = null; const show = Link.onEvent; Link.onEvent = (event) => { if (event.code === 'leader_finished') window.finished = event; show(event); }");
  await press("Stop following");
  await page.run("await new Promise((r) => setTimeout(r, 120)); document.querySelector('.bar .primary').click()");
  await page.until("window.finished", "it is over");
  assert.equal(await page.run("return Link.live.source"), null, "stays finished");
  assert.equal(await page.run("return window.finished.params.errors"), 0);
  assert.equal(await page.run("return document.querySelector('.toast')?.innerText.includes('repeated the leader for') || false"), false, "nothing to tell when all went well");
  await page.run("Link.onEvent({ ...window.finished, params: { ...window.finished.params, errors: 3 } })");
  await page.until("document.querySelector('.toast')?.innerText.includes('Errors of exchange: 3')", "errors are told");
  await press("Follow the leader");
  await page.until("[...document.querySelectorAll('.bar .primary')].at(-1).textContent === 'Stop following'", "it follows", 5000);
  await page.second();
  await page.until("!Link.live.source", "a button that stops the arm works at once, also in a row of clicks", 2000);
  await press("Sliders");
  clean();
});

test("poses become a movement, it runs, stops and can be changed and returned", async () => {
  const pose = async (name, angle) => {
    await page.until("canSlide() && !Link.live.source", "ready");
    await move(angle);
    await page.until(`Math.abs(position()[0] - ${angle}) < 1.5 && !Link.live.source`, "the arm is there");
    await press("Save this pose");
    await page.run(`const i = document.querySelector(".dialog input"); i.value = "${name}"; i.dispatchEvent(new Event("input", { bubbles: true }))`);
    await press("Save");
    await page.until(`Object.values(Link.program.library.poses).some((p) => p.name === "${name}")`, "saved");
  };
  await page.run("go('arm', 'control')");
  await pose("Left", 30);
  await pose("Right", -10);
  await page.run("go('arm', 'poses')");
  for (const name of ["Left", "Right"]) { await press(name); await press("Add the chosen pose"); }
  await press("Save…");
  await press("Save");
  await page.until("Object.keys(Link.program.library.movements).length === 1 && canStart()", "the movement is saved");
  await press("Run the movement");
  await page.until("position()[0] > 28", "the first pose");
  await page.until("!Link.live.source && Math.abs(position()[0] + 10) < 1.5", "the second pose");
  await page.until("canStart()", "ready");
  await press("Run the movement");
  await page.until("position()[0] > 0", "it moves");
  await page.run("document.querySelector('.stop').click()");
  await page.until("Link.live.stopped", "stopped", 1000);
  await press("Continue");
  await page.run("const i = document.querySelector('.moves input'); i.value = 80; i.dispatchEvent(new Event('change', { bubbles: true }))");
  await press("Save as a new version");
  await page.until("Object.values(Link.program.library.movements)[0].version === 2", "version 2");
  await page.run("const s = [...document.querySelectorAll('.moves ~ * select, .row select')].find((x) => x.innerText.includes('version…')); s.value = '1'; s.dispatchEvent(new Event('change', { bubbles: true }))");
  await page.until("Object.values(Link.program.library.movements)[0].version === 3 && Object.values(Link.program.library.movements)[0].steps[0].speed === 30", "the first version is back");
  const chosen = (value) => page.run(`const s = document.querySelector('[aria-label="Movement"]'); s.value = ${JSON.stringify(value)}; s.dispatchEvent(new Event("change", { bubbles: true }))`);
  const movement = await page.run("return Object.keys(Link.program.library.movements)[0]"), speed = "document.querySelector('.moves input')?.value";
  await page.run("const i = document.querySelector('.moves input'); i.value = 70; i.dispatchEvent(new Event('change', { bubbles: true }))");
  await chosen("");
  await press("Stay");
  assert.equal(await page.run(`return ${speed}`), "70", "a change that is not saved stays");
  await chosen("");
  await press("Leave without saving");
  await page.until("!document.querySelector('.moves input')", "a new movement");
  await chosen(movement);
  await page.until(`${speed} === "30"`, "the saved one");
  await press("Left");
  await press("Make it the pose of rest");
  await page.until("document.querySelector('.dialog')?.innerText.includes('must stand there without power')", "the question");
  await press("It stands without power");
  await page.until("Link.program.settings.rest !== 'rest'", "another pose of rest");
  await press("Rest");
  await press("Make it the pose of rest");
  await press("It stands without power");
  await page.until("Link.program.settings.rest === 'rest'", "the old one again");
  await press("Update this pose");
  await page.until("document.querySelector('.dialog')", "the pose of rest is not replaced by accident");
  await press("Cancel");
  assert.equal(await page.run("return Link.program.library.poses.rest.version"), 1);
  await press("Left");
  await press("Delete…");
  await press("Move");
  await page.until("document.querySelector('.toast')?.innerText.includes('This pose is needed')", "a used pose stays");
  await page.until("canStart()", "ready");
  await press("Rest");
  await press("Go to the chosen pose");
  await page.until("Link.live.source === 'movement'", "it goes");
  await press("Finish here");
  await page.until("!Link.live.source", "finished");
  clean();
});

test("a calibration can be rehearsed", async () => {
  await page.run("go('arm', 'calibration')");
  await press("New calibration");
  await press("I am holding the arm");
  await page.until("document.querySelector('.toast')?.innerText.includes('Release the motors first')", "not with power");
  await page.run("await tell('power', { on: false })");
  await press("I am holding the arm");
  await page.until("Link.live.calibrating?.now", "step 2");
  assert.equal(await page.run("return document.querySelectorAll('.jbar b').length"), 6, "live scales");
  await press("Save the middle");
  await page.until("Link.live.calibrating.step === 'ranges'", "step 3");
  assert.equal(await page.run("return document.querySelector('.bar .primary').disabled"), true);
  await page.until("!document.querySelector('.bar .primary').disabled", "all joints reached both ends", 12000);
  await page.until("document.querySelectorAll('.jbar.done').length === 6", "the bars are full", 12000);
  await press("All joints reached both ends");
  await page.until("Link.live.calibrating.step === 'compare'", "step 4");
  await press("Save as a new version");
  await page.until("document.querySelector('.toast')?.innerText.includes('nothing is saved')", "only a rehearsal");
  assert.equal(await page.run("return Object.keys(Link.program.calibrations).length"), 1);
  clean();
});
