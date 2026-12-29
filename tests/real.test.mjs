// What a person does with the real arm: the first start, STOP in every way of moving, power and cables, a closed window, a new calibration.
// The motors and the cameras are pretended (pretend.py). Everything above them is the real program.
// Run: node --test tests/real.test.mjs
import assert from "node:assert/strict";
import { readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { wait } from "./browser.mjs";
import { openProgram } from "./program.mjs";

let program, page, press;
const REST = [0, -90, 90, 60, 0, 20];
// What people do now with the arm and its cables, and what the motors remember.
const hands = (what) => { const file = join(program.folder, "hands.json"); writeFileSync(`${file}.part`, JSON.stringify(what)); renameSync(`${file}.part`, file); };
const motors = async (role = "follower") => { for (;;) { try { return JSON.parse(readFileSync(join(program.folder, "motors.json"), "utf8"))[role]; } catch { await wait(20); } } };
const torque = async (role) => Object.values((await motors(role)).values).map((m) => m.torque_enable).join("");
const registers = async () => Object.values((await motors()).values).map((m) => [m.homing_offset, m.min_position_limit, m.max_position_limit]);
const toast = (text) => page.until(`document.querySelector('.toast')?.innerText.includes(${JSON.stringify(text)})`, text);
const move = (value, i = 0) => page.run(`const s = document.getElementById("j${i}"); s.value = ${value}; s.dispatchEvent(new Event("input", { bubbles: true }))`);
const stop = async () => {
  await page.run("document.querySelector('.stop').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))");
  await page.until("Link.live.stopped", "stopped", 1000);
};
const stoppedTime = async (way) => {
  await page.until(`Link.program.settings.stops.${way}`, `time of the stop, ${way}`, 4000);
  const { ms, degrees } = await page.run(`return Link.program.settings.stops.${way}`);
  assert.ok(ms > 0 && ms < 700 && degrees < 15, `${way}: ${ms} ms, ${degrees}°`);
};

before(async () => {
  program = await openProgram({ pretended: true });
  ({ page, press } = program);
});
after(() => program?.close());

test("the arm and the cameras are found, nothing gets power", async () => {
  await page.until("Link.live.arm === 'real' && ['leader', 'follower'].every((r) => Link.live.arms[r].state === 'ok') && ['front', 'gripper'].every((r) => Link.live.cameras[r].state === 'ok')", "everything is found", 30000);
  assert.deepEqual(await page.run("return Link.live.problems.map((p) => p.code)"), []);
  assert.deepEqual(await page.run("return [Link.live.arms.leader.port, Link.live.arms.follower.port, Link.live.power]"), ["COM201", "COM202", false]);
  assert.equal(await torque(), "000000");
  await page.until("['front', 'gripper'].every((r) => Link.live.cameras[r].rate > 25)", "pictures");
  await page.run("go('arm', 'check'); await runChecks()");
  await page.until("Link.program.checked?.results", "checked");
  assert.deepEqual(await page.run("return Link.program.checked.results.filter((r) => r.state === 'bad' || r.state === 'none').map((r) => r.code)"), []);
});

test("the first power of the day comes after a reminder, and the arm does not jerk", async () => {
  await page.run("go('arm', 'control')");
  await press("Turn the motors on");
  await page.until("document.querySelector('.dialog')?.innerText.includes('Before the first movement today')", "reminder");
  assert.equal(await torque(), "000000");
  await press("Ready, turn the motors on");
  await page.until("canSlide()", "ready");
  const { notes, angles } = await motors();
  assert.ok(notes.jump < 0.1, `the goal was ${notes.jump}° away`);
  REST.forEach((angle, i) => assert.ok(Math.abs(angles[i] - angle) < 1, `${i}: ${angles[i]}`));
  assert.equal(await torque(), "111111");
  assert.ok(await page.run("return Link.program.settings.reminded.length === 10"));
});

test("sliders: the chosen speed, STOP and its time", async () => {
  await move(60);
  await page.until("position()[0] > 15", "the arm moves");
  await stop();
  await stoppedTime("sliders");
  await toast("The arm stood still after");
  const { notes, angles } = await motors();
  assert.ok(notes.fastest < 33, `${notes.fastest}°/s`);
  assert.ok(angles[0] < 25, `${angles[0]}°`);
  await press("Continue");
  await page.until("canSlide()", "ready again");
  await wait(300);
  assert.ok(Math.abs((await motors()).angles[0] - angles[0]) < 1, "Continue does not move it");
});

test("a held arm does not creep down when the sliders are used again and again", async () => {
  const before = (await motors()).angles[1];
  for (const angle of [10, 14, 10, 14]) {
    await move(angle);
    await page.until(`Math.abs(position()[0] - ${angle}) < 0.6 && !Link.live.source`, "there");
  }
  assert.ok(Math.abs((await motors()).angles[1] - before) < 0.3);
});

test("the leader leads, STOP by the key, no errors of exchange", async () => {
  hands({ leader: "wave" });
  await page.run("await tell('speed', { value: 60 })");
  await press("Leader arm");
  await press("Follow the leader");
  await page.until("Link.live.leader?.seconds >= 4", "it repeats", 15000);
  const live = await page.run("return Link.live");
  assert.equal(live.leader.errors, 0);
  live.arms.leader.position.forEach((angle, i) => assert.ok(Math.abs(angle - live.arms.follower.position[i]) < 25, `${i}`));
  await page.key("Escape");
  await page.until("Link.live.stopped", "stopped", 1000);
  await stoppedTime("leader");
  await press("Continue");
  await page.until("canStart()", "ready again");
  await press("Follow the leader");
  await page.until("Link.live.leader?.seconds >= 1", "it repeats again", 15000);
  await press("Stop following");
  await page.until("Link.live.source === null", "finished");
});

test("a new movement goes at half speed, then at its own", async () => {
  hands({});
  await page.until("canStart()", "ready");
  const go = async (goal) => { await page.run(`await Link.tell('slide', { goal: [${goal}] })`); await page.until(`!Link.live.source && Math.abs(position()[1] - ${goal[1]}) < 1`, "there", 15000); };
  await go([10, -72, 90, 60, 0, 20]);
  await page.run("window.near = (await Link.tell('pose_save', { name: 'Near' })).id");
  await go(REST);
  await page.run("await tell('movement_save', { name: 'There', steps: [{ pose: near, speed: 18, pause: 0 }, { pose: 'rest', speed: 18, pause: 0 }] }); go('arm', 'poses')");
  await page.until("canStart()", "ready");
  const seconds = async (label) => {
    await press(label);
    const from = Date.now();
    await page.until("Link.live.source === 'movement'", "it runs");
    await page.until("!Link.live.source", "it is over", 25000);
    return (Date.now() - from) / 1000;
  };
  const slow = await seconds("Run slowly");
  await page.until("canStart() && [...document.querySelectorAll('.btn')].some((b) => b.textContent === 'Run the movement')", "tried");
  const fast = await seconds("Run the movement");
  assert.ok(slow > fast * 1.4, `${slow} s, then ${fast} s`);
  await page.until("canStart()", "ready");
  await press("Run the movement");
  await page.until("Link.live.source === 'movement' && Math.abs(position()[1] + 90) > 4", "it moves");
  await stop();
  await stoppedTime("movement");
  await press("Continue");
});

test("the 12 V plug is pulled out while the arm moves", async () => {
  await page.until("canStart()", "ready");
  await page.run("await Link.tell('go', { pose: near })");
  await page.until("Link.live.source === 'movement'", "it moves");
  hands({ dead: ["follower"] });
  await page.until("Link.live.stopped?.code === 'arm_silent'", "stopped");
  await page.until("Link.live.problems.some((p) => p.code === 'power')", "the card");
  hands({});
  await page.until("!Link.live.power && Link.live.arms.follower.state === 'ok' && !Link.live.problems.length", "the arm is back without power", 10000);
  assert.equal(await torque(), "000000");
  const place = (await motors()).angles;
  await wait(400);
  await press("Turn the motors on");
  await page.until("canSlide()", "ready without a new reminder");
  const { angles, notes } = await motors();
  place.forEach((angle, i) => assert.ok(Math.abs(angles[i] - angle) < 1, `${i}: ${angle} → ${angles[i]}`));
  assert.ok(notes.jump < 0.1);
});

test("the USB cable comes out while the arm moves, the motors keep their power", async () => {
  await page.until("canStart()", "ready");
  await page.run("await Link.tell('go', { pose: 'rest' })");
  await page.until("Link.live.source === 'movement'", "it moves");
  const released = (await motors()).notes.released;
  hands({ out: ["follower"] });
  await page.until("Link.live.stopped", "stopped");
  await page.until("Link.live.problems.some((p) => p.code === 'cable')", "the card");
  hands({});
  await page.until("Link.live.arms.follower.state === 'ok' && !Link.live.problems.length", "the arm is back", 10000);
  assert.equal(await page.run("return Link.live.power"), true);
  const place = (await motors()).angles;
  await press("Continue");
  await wait(600);
  (await motors()).angles.forEach((angle, i) => assert.ok(Math.abs(angle - place[i]) < 1.2, `${i}`));
  assert.equal((await motors()).notes.released, released);
});

test("a closed window stops the arm, the next start takes it over without letting it go", async () => {
  await page.until("canStart()", "ready");
  await page.run("await Link.tell('go', { pose: near })");
  await page.until("Link.live.source === 'movement'", "it moves");
  program.clean();
  await wait(300);
  await page.close();
  const gone = new Promise((r) => program.server.once("exit", r));
  await gone;
  assert.match(program.printed, /the motors have power: True/);
  const { notes, angles } = await motors();
  assert.equal(await torque(), "111111");
  await program.start();
  page = program.page;
  await page.until("Link.live.arms.follower.state === 'ok' && document.querySelector('.dock .state')?.innerText === 'Holds the pose from last time'", "it still holds", 20000);
  assert.match(await page.run("press(new Event('click')); await new Promise((r) => setTimeout(r, 60)); return document.querySelector('.toast').innerText"), /stands already/);
  await page.run("go('arm', 'control')");
  await press("Turn the motors on");
  await page.until("canSlide()", "taken over");
  const now = await motors();
  assert.equal(now.notes.released, notes.released, "never without power");
  now.angles.forEach((angle, i) => assert.ok(Math.abs(angle - angles[i]) < 1.5, `${i}: ${angles[i]} → ${angle}`));
  assert.ok(now.notes.jump < 0.1);
  const events = await page.run("return (await Link.tell('journal', { kind: null, before: null })).events.map((e) => [e.code, e.params.reason])");
  assert.ok(events.some(([code, reason]) => code === "stopped" && reason === "window_closed"));
});

test("a new calibration is made, used and changed back", async () => {
  await page.until("canStart()", "ready");
  await page.run("await tell('speed', { value: 90 }); await Link.tell('go', { pose: Object.entries(Link.program.library.poses).find(([, p]) => p.name === 'Near')[0] })");
  await page.until("canStart() && position()[1] > -75", "far from the pose of rest", 15000);
  await press("Release the motors");
  await page.until("document.querySelector('.dialog').innerText.includes('is not in the pose of rest')", "the question warns");
  await press("Go to the pose of rest");
  await page.until("!document.querySelector('.dialog') && !Link.live.source && atRest()", "the pose of rest", 15000);
  assert.equal(await torque(), "111111");
  await press("Release the motors");
  await page.until("document.querySelector('.dialog').innerText.includes('is in the pose of rest')", "the question knows the pose");
  await press("I am holding it");
  await page.until("!Link.live.power", "released");
  const december = await registers();

  await page.run("go('arm', 'calibration')");
  await press("New calibration");
  await press("I am holding the arm");
  hands({ follower: [4, -3, 2, 5, -4, 52] });
  await page.until("Link.live.calibrating?.now && Math.abs(Link.live.calibrating.now[3] - 5) < 0.3 && Math.abs(Link.live.calibrating.now[1] + 3) < 0.3", "the scale repeats the hand", 5000);
  await press("Save the middle");
  await page.until("Link.live.calibrating.step === 'ranges'", "step 3");
  hands({ follower: "sweep" });
  await page.until("document.querySelectorAll('.jbar.done').length === 6 && Link.live.calibrating.old.every((path, i) => i === 4 || Link.live.calibrating.high[i] - Link.live.calibrating.low[i] > path - 1)", "every joint from end to end", 15000);
  await press("All joints reached both ends");
  await page.until("Link.live.calibrating.step === 'compare'", "step 4");
  const { new: found, old, moved } = await page.run("return Link.live.calibrating");
  found.forEach((path, i) => i === 4 || assert.ok(Math.abs(path - old[i]) < 1.5, `path ${i}: ${old[i]} → ${path}`));
  moved.forEach((degrees, i) => assert.ok(Math.abs(degrees - (i === 4 ? -4 : 0)) < 1.5, `0° of ${i}: ${degrees}`));
  await press("Save as a new version");
  await toast("New calibration saved");
  await page.until("Object.keys(Link.program.calibrations).length === 2 && !Link.live.calibrating", "two versions");
  assert.deepEqual(await registers(), december, "not used yet, the motors have the old one again");
  hands({ follower: REST });
  await wait(1200);
  hands({});

  const use = async (which) => {
    await press("Use it");
    await press("Use it");
    await page.until("!Link.live && document.querySelector('.dock').innerText.includes('Starting')", "the process of the arm starts anew");
    await page.until(`Link.program.calibration ${which} "calibrations/2026-12-18" && Link.live?.arms.follower.state === 'ok' && Link.live.arms.leader.state === 'ok'`, "it is used", 25000);
    await wait(500);
    assert.deepEqual(await page.run("return [Link.live.arms.follower.differs, Link.live.arms.leader.differs, Link.live.problems.map((p) => p.code)]"), [[], [], []]);
  };
  await use("!==");
  assert.notDeepEqual(await registers(), december);
  assert.deepEqual(await page.run("return await Link.tell('go', { pose: 'rest' })"), { refused: "other_calibration" });
  await page.run("go('arm', 'poses')");
  await page.until("document.querySelector('.body').innerText.includes('other calibration')", "poses of the old one are marked");
  await page.run("go('arm', 'calibration')");
  await use("===");
  assert.deepEqual(await registers(), december);
  program.clean();
});
