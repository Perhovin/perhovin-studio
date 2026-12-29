// Recordings that follow each other after a break. The motors and the cameras are pretended.
// Run: node --test tests/series.test.mjs
import assert from "node:assert/strict";
import { renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { wait } from "./browser.mjs";
import { looksRight, openProgram } from "./program.mjs";

let program, page, press, clean, looks;
const text = () => page.run("return document.querySelector('.body').innerText");
const takes = () => page.run("return Object.values(Link.program.records).filter((one) => one.id && one.id.startsWith('takes/')).map((one) => [one.label, one.facts.ended, one.kept])");
const records = () => page.until("Link.live.recording?.second > 1.1", "it records", 12000);
const rests = () => page.until("!Link.live.recording && S.review && Link.program.records[S.review]", "the episode is over", 12000);

before(async () => {
  program = await openProgram({ pretended: true });
  ({ page, press, clean } = program);
  looks = looksRight(page, ["leader", "act", "start", "finish", "recording"]);
  await page.until("Link.live.arm === 'real' && ['leader', 'follower'].every((r) => Link.live.arms[r].state === 'ok') && ['front', 'gripper'].every((r) => Link.live.cameras[r].rate > 25)", "everything is found", 30000);
  await page.run("go('record'); await tell('plan_change', { plan: { pause: 5, longest: 5, target: 2, wanted: ['cap_right', 'tilted'] } })");
  await press("Turn the motors on");
  await press("Ready, turn the motors on");
  const hands = join(program.folder, "hands.json");
  writeFileSync(`${hands}.part`, JSON.stringify({ leader: "wave" }));
  renameSync(`${hands}.part`, hands);
  await press("Follow the leader");
  await page.until("Link.live.leader?.seconds >= 1 && canStart()", "it repeats", 20000);
});
after(() => program?.close());

test("nothing starts before the first one was started by the person", async () => {
  await looks("the setting of the break");
  await wait(1000);
  assert.deepEqual(await page.run("return [S.next, Link.live.recording]"), [null, null]);
});

test("a series runs through the plan by itself and ends with it", async () => {
  await press("Start recording");
  await records();
  await rests();
  const began = Date.now();
  assert.match(await text(), /The next recording starts by itself in\s+[45] s/);
  await page.run("S.next += 30000");
  await looks("the break");
  await page.run("S.next -= 30000");
  await press("Keep");
  await records();
  assert.ok(Date.now() - began > 4000, "not before the break is over");
  await rests();                                                     // the second one is not decided
  await records();
  assert.deepEqual((await takes()).map(([label]) => label), ["cap_right", "cap_right"]);
  assert.equal(await page.run("return S.cell"), "tilted", "the first condition has enough, also with the one that waits");
  await page.run("Rec.finish()");
  await rests();
  await page.until("!Link.live.recording && S.next", "the break", 5000);
  await press("Start now");
  await records();
  await rests();
  await page.until("S.toast && /plan is complete/.test(S.toast)", "the end", 9000);
  await wait(800);
  assert.deepEqual(await page.run("return [S.next, Link.live.recording]"), [null, null]);
  assert.deepEqual(await takes(), [["cap_right", "longest", true], ["cap_right", "longest", false], ["tilted", "you", false], ["tilted", "longest", false]]);
  clean();
});

test("the series waits as long as the person needs, then goes on", async () => {
  const key = (code) => page.run(`document.body.dispatchEvent(new KeyboardEvent("keydown", { code: "${code}", key: "${code}", bubbles: true }))`);
  await page.run("S.review = null; await tell('plan_change', { plan: { target: 20 } })");
  await page.run("Rec.start()");
  await records();
  await page.run("Rec.finish()");
  await page.until("S.next && S.review && Link.program.records[S.review]", "the break", 8000);
  await key("KeyP");
  await page.until("S.held && !S.next", "it waits", 2000);
  await looks("the series waits");
  await wait(6000);
  assert.equal(await page.run("return Link.live.recording"), null, "the break was 5 s");
  await key("Space");
  await wait(500);
  assert.equal(await page.run("return Link.live.recording"), null, "first the episode that is shown");
  await key("Enter");
  await page.until("!S.review", "kept", 5000);
  assert.match(await text(), /The space bar starts the next recording/);
  await key("Space");
  await records();
  assert.equal(await page.run("return S.held"), false);
  await page.run("Rec.finish()");
  await page.until("S.next", "the series goes on", 8000);
  await press("Wait");
  await page.until("S.held", "the button does the same", 2000);
  await page.run("await tell('finish')");
  await page.until("!S.held", "nobody leads the arm any more", 4000);
  await key("Enter");
  await page.until("!S.review", "the last episode is kept first", 5000);
  await press("Follow the leader");
  await page.until("Link.live.leader?.seconds >= 1 && canStart()", "it repeats", 20000);
  clean();
});

test("STOP ends the series, and there is none with the voice", async () => {
  await page.run("S.review = null");
  await page.run("await tell('voice_set', { language: 'en' }); await tell('voice_free', { on: true })");
  await page.until("Link.voice.free && Link.voice.watching", "by voice", 20000);
  await page.run("Rec.start()");
  await records();
  await page.run("Rec.finish()");
  await rests();
  await wait(6500);
  assert.deepEqual(await page.run("return [S.next, Link.live.recording]"), [null, null], "with the voice it waits for the phrase");
  await page.run("await tell('voice_set', { on: false })");
  await page.run("S.review = null; Rec.start()");
  await records();
  await page.run("Rec.finish()");
  await page.until("S.next", "the break", 8000);
  await page.run("document.querySelector('.stop').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))");
  await page.until("Link.live.stopped && !S.next", "STOP ends it too", 3000);
  await wait(5500);
  assert.equal(await page.run("return Link.live.recording"), null);
  clean();
});

test("one episode of a cell is deleted from the list, and the trash gives it back", async () => {
  await page.run("S.review = null; S.cell = 'cap_right'; go('home'); go('record')");
  const ids = () => page.run("return takesNow().filter(([, one]) => one.label === 'cap_right').map(([id]) => id).sort()");
  const before = await ids();
  assert.ok(before.length > 1);
  await page.until(`document.querySelectorAll('.body table.tight tr').length === ${before.length}`, "the list", 3000);
  await looks("the list of the episodes");
  await press("Delete");
  await page.until(`takesNow().filter(([, one]) => one.label === 'cap_right').length === ${before.length - 1}`, "deleted", 5000);
  assert.deepEqual(await ids(), before.slice(0, -1), "the newest is at the top, only that one is gone");
  await page.run("const [one] = (await Link.tell('trash')).filter((x) => x.file.includes(" + JSON.stringify(before.at(-1).split("/")[1]) + ")); await tell('trash_return', { file: one.file })");
  await page.until(`takesNow().filter(([, one]) => one.label === 'cap_right').length === ${before.length}`, "back again", 5000);
  await press("Look");
  await page.until(`S.review === ${JSON.stringify(before.at(-1))}`, "its check", 3000);
  clean();
});
