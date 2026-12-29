// The window is closed while the motors hold the arm: the program asks whether to release them. The motors and the answer are pretended.
// Run: node --test tests/closing.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { wait } from "./browser.mjs";
import { openProgram } from "./program.mjs";

let program;
const torque = async () => { for (;;) { try { return Object.values(JSON.parse(readFileSync(join(program.folder, "motors.json"), "utf8")).follower.values).map((m) => m.torque_enable).join(""); } catch { await wait(20); } } };
const hold = async (goal) => {
  const { page } = program;
  await page.until("Link.live.arm === 'real' && Link.live.arms.follower.state === 'ok' && ['front', 'gripper'].every((r) => Link.live.cameras[r].rate > 25)", "everything is found", 30000);
  assert.equal(await page.run("return await Link.tell('power', { on: true, ready: true })"), null);
  await page.run("await tell('speed', { value: 60 })");
  await page.until("canStart()", "ready");
  assert.equal(await page.run(`return await Link.tell('slide', { goal: ${JSON.stringify(goal)} })`), null);
  await page.until("Link.live.source", "it moves");
  await page.until("!Link.live.source", "it is there", 10000);
};
const closed = async () => {
  const gone = new Promise((r) => program.server.once("exit", r));
  await program.page.close();
  await gone;
  return program.printed.trim().split(/\r?\n/).slice(1);
};

before(async () => { process.env.RELEASE = "yes"; program = await openProgram({ pretended: true }); });
after(() => program?.close());

test("the arm is folded, only its base is turned: yes releases the motors", async () => {
  await hold([30, -90, 90, 60, 0, 20]);
  await program.page.run("setTimeout(() => location.reload(), 50)");
  await wait(3500);
  await program.page.until("typeof Link !== 'undefined' && Link.live?.power", "after a reload", 10000);
  assert.ok(!program.printed.includes("asked"), "a reload is no end");
  assert.deepEqual(await closed(), ["asked: raised False, en, held True", "still held True", "the motors have power: False"]);
  assert.equal(await torque(), "000000");
});

test("the arm is raised: the question says so, and no leaves the power on", async () => {
  process.env.RELEASE = "no";
  await program.start();
  await hold([0, -60, 90, 60, 0, 20]);
  assert.deepEqual(await closed(), ["asked: raised True, en, held True", "still held True", "the motors have power: True"]);
  assert.equal(await torque(), "111111");
});

test("released motors are no question", async () => {
  await program.start();
  await program.page.until("Link.live.arms.follower.state === 'ok'", "it is found", 20000);
  await program.page.run("await Link.tell('power', { on: false })");
  await program.page.until("!Link.live.arms.follower.torque.some(Boolean)", "released");
  assert.deepEqual(await closed(), ["the motors have power: False"]);
});
