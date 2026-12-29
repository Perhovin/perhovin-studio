// Recording and repeating with the real arm in the window. The motors and the cameras are pretended (pretend.py).
// Run: node --test tests/takes.test.mjs
import assert from "node:assert/strict";
import { renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { openProgram } from "./program.mjs";

let program, page, press;
const hands = (what) => { const file = join(program.folder, "hands.json"); writeFileSync(`${file}.part`, JSON.stringify(what)); renameSync(`${file}.part`, file); };
const key = (code) => page.run(`document.body.dispatchEvent(new KeyboardEvent("keydown", { code: "${code}", key: "${code}", bubbles: true }))`);

before(async () => {
  program = await openProgram({ pretended: true });
  ({ page, press } = program);
  await page.until("Link.live.arm === 'real' && ['leader', 'follower'].every((r) => Link.live.arms[r].state === 'ok') && ['front', 'gripper'].every((r) => Link.live.cameras[r].rate > 25)", "everything is found", 30000);
});
after(() => program?.close());

test("a real episode is recorded, checked and counted in the plan", async () => {
  await page.run("go('record')");
  assert.equal(await page.run("return recordedCount('usual')"), 2, "the episodes of version 1 count");
  await press("Turn the motors on");
  await press("Ready, turn the motors on");
  hands({ leader: "wave" });
  await press("Follow the leader");
  await page.until("Link.live.leader?.seconds >= 1 && canStart()", "it repeats", 20000);
  await key("Space");
  await page.until("Link.live.recording?.second > 3", "recording", 10000);
  await key("Space");
  await page.until("S.review && document.querySelector('.lanes')", "the check", 15000);
  const { virtual, facts, made_from: from, label } = await page.run("return Link.program.records[S.review]");
  assert.deepEqual([virtual, facts.ended, from.includes("calibrations/2026-12-18"), label], [false, "you", true, "cap_right"]);
  assert.ok(facts.moves && Math.abs(facts.frames + facts.missed - 90) < 20, JSON.stringify(facts));
  await key("Enter");
  await page.until("!S.review && recordedCount('cap_right') === 1", "kept", 5000);
  hands({});
});

test("the real arm repeats an episode only after a yes, and at half speed", async () => {
  await press("Stop following");
  await page.until("canStart() && !Link.live.source", "ready", 10000);
  await page.run("window.take = { source: Object.keys(Link.program.records).find((id) => id.startsWith('takes/')) }; repeatEpisode(take, 1)");
  await page.until("document.querySelector('.dialog')?.innerText.includes('Repeat this episode on the real arm?')", "the question");
  assert.equal(await page.run("return Link.live.source"), null, "nothing moves before the answer");
  await press("Cancel");
  assert.equal(await page.run("return Link.live.source"), null);
  await page.run("repeatEpisode(take, 1)");
  await press("Repeat");
  await page.until("Link.live.source === 'episode' && Link.live.episode?.second > .3", "it repeats", 20000);
  const [a, t] = await page.run("return [Link.live.episode.second, performance.now()]");
  await new Promise((r) => setTimeout(r, 1500));
  const [b, u] = await page.run("return [Link.live.episode?.second ?? null, performance.now()]"), rate = (b - a) / (u - t) * 1000;
  assert.ok(rate > .35 && rate < .65, `it goes at ${rate} of the recorded speed`);
  await press("Stop");
});
