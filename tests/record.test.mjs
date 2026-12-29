// Recording in the real window, with the virtual arm.
// Run: node --test tests/record.test.mjs
import assert from "node:assert/strict";
import { existsSync, readdirSync, renameSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { wait } from "./browser.mjs";
import { looksRight, openProgram, startVirtual } from "./program.mjs";

let program, page, press, clean, looks;
const key = (code) => page.run(`document.body.dispatchEvent(new KeyboardEvent("keydown", { code: "${code}", key: "${code}", bubbles: true }))`);
const takes = () => page.run("return Object.keys(Link.program.records).filter((id) => id.startsWith('takes/'))");
const ready = () => page.until("!S.review && !Link.live.recording && [...document.querySelectorAll('.bar .primary')].at(-1).textContent.startsWith('Start recording') && ![...document.querySelectorAll('.bar .primary')].at(-1).disabled", "ready to record", 20000);
const record = async (seconds) => { await ready(); await key("Space"); await page.until(`Link.live.recording && Link.live.recording.second > ${seconds}`, "recording", 15000); };

before(async () => {
  program = await openProgram();
  ({ page, press, clean } = program);
  looks = looksRight(page, ["take", "takes"]);
  await startVirtual(page);
});
after(() => program?.close());

test("the plan: conditions, placement, settings", async () => {
  await page.run("go('record')");
  await looks("plan");
  assert.equal(await page.run("return S.cell"), "cap_right");
  await page.run("document.querySelector('[data-cell=near_wall]').click()");
  await page.until("S.cell === 'near_wall'", "another cell");
  await press("Take it out of the plan");
  await page.until("!Link.program.settings.plan.wanted.includes('near_wall')", "out of the plan");
  await press("Add it to the plan");
  await page.until("Link.program.settings.plan.wanted.includes('near_wall')", "in the plan");
  await page.run("document.querySelectorAll('details').forEach((d) => { d.open = true; })");
  await looks("plan, all settings");
  await page.run("update({ explain: true })");
  await looks("explanation of recording");
  await page.run("update({ explain: false })");
  clean();
});

test("nothing is recorded before the arm repeats the leader", async () => {
  await key("Space");
  assert.equal(await page.run("return Link.live.source"), null);
  await press("Turn the motors on");
  await page.until("canStart()", "power");
  await key("Space");
  assert.equal(await page.run("return Link.live.recording"), null);
  await press("Follow the leader");
  await ready();
});

test("an episode by keys: start, finish, check, keep", async () => {
  await record(1.5);
  await looks("recording");
  assert.ok(await page.run("return document.querySelector('.dock .rec') !== null"), "the panel of the arm must say that it records");
  await key("Space");
  await page.until("S.review && document.querySelector('.lanes')", "the check", 15000);
  await looks("the check of an episode");
  const id = await page.run("return S.review");
  assert.ok(existsSync(join(program.folder, "data", id, "front.mp4")), "the episode must be on the disk before the decision");
  const facts = await page.run("return Link.program.records[S.review].facts");
  assert.ok(facts.frames > 45 && facts.ended === "you", JSON.stringify(facts));
  await page.until("document.querySelector('.cam video').readyState > 1", "the video opens", 8000);
  await press("Play");
  await page.until("document.querySelector('.cam video').currentTime > .5", "the video plays", 8000);
  await key("Enter");
  await page.until(`!S.review && Link.program.records["${id}"].kept`, "kept", 5000);
  assert.equal(await page.run("return recordedCount('near_wall')"), 1);
  clean();
});

test("R throws the episode away, also in the middle", async () => {
  const before = await takes();
  await record(1);
  await key("KeyR");
  await page.until("!Link.live.recording && !S.discard && !S.review", "ended", 15000);
  await record(1);
  await key("Space");
  await page.until("S.review", "the check", 15000);
  await page.until("[...document.querySelectorAll('.screen video')].length && [...document.querySelectorAll('.screen video')].every((v) => v.readyState)", "its pictures", 8000);      // a file that goes to the trash while the window asks for it gives a 404 that nobody sees
  await key("KeyR");
  await page.until(`!S.review && Object.keys(Link.program.records).filter((id) => id.startsWith("takes/")).length === ${before.length}`, "thrown away", 8000);
  await ready();
  assert.deepEqual(await takes(), before);
  assert.equal(readdirSync(join(program.folder, "data/trash")).filter((name) => name.startsWith("takes-")).length, 2, "both lie in the trash folder");
  await press("Undo");
  await page.until(`Object.keys(Link.program.records).filter((id) => id.startsWith("takes/")).length === ${before.length + 1}`, "one press brings it back", 8000);
  const back = (await takes()).find((id) => !before.includes(id));
  await page.run(`await throwAway(${JSON.stringify(back)})`);
  await page.until(`Object.keys(Link.program.records).filter((id) => id.startsWith("takes/")).length === ${before.length}`, "thrown away again", 8000);
  clean();
});

test("the news that an episode is on the disk may come before the news that its recording is over", async () => {
  await ready();
  assert.equal(await page.run(`const live = Link.live, going = { ...live, recording: { second: 3, longest: 25, frames: 90, lost: 0 } }, come = (one) => { Link.live = one; Link.listeners.forEach((f) => f()); };
    come(going); Link.onTake(null); come(going); come(live); return S.closing`), false, "nothing is being saved any more");
  await ready();
  clean();
});

test("a double press neither ends an episode that has just begun nor starts the next one", async () => {
  await ready();
  await key("Space");
  await page.until("Link.live.recording", "recording", 15000);
  await key("Space");
  await page.until("Link.live.recording && Link.live.recording.second > 1.2", "it goes on", 5000);
  // the second press comes as soon as the recording is over, before the episode is on the disk
  await page.run(`const again = () => { if (Link.live.recording) return; Link.listeners.delete(again); document.body.dispatchEvent(new KeyboardEvent("keydown", { code: "Space", bubbles: true })); }; Link.listeners.add(again); Rec.finish();`);
  await page.until("S.review && Link.program.records[S.review]", "the check", 15000);
  await new Promise((r) => setTimeout(r, 700));
  assert.equal(await page.run("return Link.live.recording"), null, "the next episode was not started");
  await looks("the check after a double press");
});

test("an episode that is kept already is only looked at", async () => {
  await key("Enter");
  await page.until("!S.review", "kept", 5000);
  const cell = await page.run("return S.cell");
  await press("Look");
  await page.until("S.review && document.querySelector('.lanes')", "the check", 15000);
  assert.match(await page.run("return [...document.querySelectorAll('.bar .primary')].at(-1).textContent"), /^Back/);
  await looks("a kept episode");
  const before = await takes();
  await key("KeyR");
  await new Promise((r) => setTimeout(r, 400));
  assert.deepEqual(await takes(), before, "R is only for an episode that waits for a decision");
  await key("Enter");
  await page.until("!S.review", "back", 3000);
  assert.equal(await page.run("return S.cell"), cell);
  await page.resize(1280, 520);      // low enough to scroll
  const place = await page.run("const body = document.querySelector('.body'); [...body.querySelectorAll('button')].find((b) => b.textContent.trim().startsWith('Look')).scrollIntoView({ block: 'center' }); return body.scrollTop");
  assert.ok(place > 100, `${place} px to scroll`);
  await press("Look");
  await page.until("S.review && document.querySelector('.lanes') && document.querySelector('.body').scrollTop === 0", "the check begins at its top", 5000);
  await key("Enter");
  await page.until(`!S.review && document.querySelector('.body').scrollTop === ${place}`, "the list stands where it was", 3000);
  await page.resize(1440, 820);
  const video = join(program.folder, "data", (await page.run("return takesNow().filter(([, info]) => info.kept && info.label === S.cell).map(([id]) => id).sort().at(-1)")), "front.mp4");
  renameSync(video, `${video}.away`);
  await page.run("Signals.kept.clear(); document.querySelector('.body').scrollTop = 0");
  await press("Look");
  await page.until("document.querySelector('.note.bad')", "why it cannot be shown", 15000);
  renameSync(`${video}.away`, video);
  await press("Try again");
  await page.until("document.querySelector('.lanes')", "here it is", 15000);
  await key("Enter");
  await page.until("!S.review", "back", 3000);
  clean();
});

test("the second click of a double click does not reach what has taken the place of the button", async () => {
  await record(1);
  await key("Space");
  await page.until("S.review && Link.program.records[S.review]", "the check", 15000);
  await press("Keep");
  await page.until("[...document.querySelectorAll('.bar .primary')].at(-1).textContent.startsWith('Start recording')", "kept", 5000);
  await page.second();
  await wait(700);
  assert.equal(await page.run("return Link.live.recording"), null, "Keep does not start the next recording");
  const before = await takes();
  assert.ok(before.length > 1);
  await press("Delete");
  await wait(300);
  await page.second();
  await wait(1500);
  assert.equal((await takes()).length, before.length - 1, "the recording below stays");
  await press("Undo");
  await page.until(`Object.keys(Link.program.records).filter((id) => id.startsWith("takes/")).length === ${before.length}`, "it is back", 8000);
  clean();
});

test("a key pressed twice does not decide about the next episode too", async () => {
  for (let i = 0; i < 2; i++) {
    await record(1);
    await key("Space");
    await page.until("S.review && Link.program.records[S.review]", "the check", 15000);
    await page.run("update({ review: null })");
  }
  const waiting = await page.run("return waitingTakes()");
  assert.equal(waiting.length, 2);
  await press("Look");
  await page.until("S.review && S.through", "the first of them", 5000);
  await key("Enter");
  await page.until(`S.review === ${JSON.stringify(waiting[1])}`, "the next one opens by itself", 5000);
  await key("Enter");
  await key("KeyR");
  await wait(500);
  assert.deepEqual(await page.run("return waitingTakes()"), [waiting[1]], "nobody has seen it yet");
  await wait(400);
  await key("Enter");
  await page.until("!S.review && !waitingTakes().length", "kept", 5000);
  clean();
});

test("an episode in the draft of a version is deleted after a question, and one press returns both", async () => {
  await record(2);      // a second must stay after the cut
  await key("Space");
  await page.until("S.review && Link.program.records[S.review]", "the check", 15000);
  await key("Enter");
  await page.until("!S.review", "kept", 5000);
  const id = (await takes()).at(-1), count = "Link.data.draft.episodes.length";
  await page.run("await tell('data')");
  await page.until("Link.data && Link.data.looked['datasets/1.0'] && draftOf()", "the draft", 40000);
  const drafted = await page.run(`return ${count}`);
  await page.run(`await tell('draft_add', { records: [${JSON.stringify(id)}], sure: true })`);
  await page.until(`${count} === ${drafted + 1}`, "in the draft", 5000);
  await page.run(`await tell('draft', { episodes: [[${drafted}, { start: 4, end: 7 }]] })`);
  await page.until(`${count} === ${drafted + 1} && draftOf().episodes.at(-1).end === 7`, "cut", 5000);
  await page.run(`throwAway(${JSON.stringify(id)})`);
  await page.until("document.querySelector('.dialog')", "a question", 5000);
  await looks("an episode of the draft", `update({ dialog: null }); await throwAway(${JSON.stringify(id)})`);
  await press("Delete");
  await page.until(`!Link.program.records[${JSON.stringify(id)}] && ${count} === ${drafted}`, "gone from both", 8000);
  await press("Undo");
  await page.until(`Link.program.records[${JSON.stringify(id)}] && ${count} === ${drafted + 1} && draftOf().episodes.at(-1).end === 7`, "back in both, with its cut", 8000);
  clean();
});

test("keys belong to the text field while somebody types", async () => {
  await ready();
  await page.run("document.querySelectorAll('details').forEach((d) => { d.open = true; }); const input = document.querySelector('.body input[type=number]'); input.focus(); input.dispatchEvent(new KeyboardEvent('keydown', { code: 'Space', key: ' ', bubbles: true }))");
  await new Promise((r) => setTimeout(r, 400));
  assert.equal(await page.run("return Link.live.recording"), null);
  assert.equal(await page.run("const field = document.querySelector('.body input[type=number]'); field.focus(); field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); return document.activeElement === field"), false, "Enter ends the typing");
  await page.run("const slider = document.querySelector('.body input[type=range]'); slider.focus(); slider.dispatchEvent(new KeyboardEvent('keydown', { code: 'Space', key: ' ', bubbles: true }))");
  await page.until("Link.live.recording && Link.live.recording.second > .5", "a slider that was moved last does not take the space bar away", 5000);
  await key("KeyR");
  await ready();
});

test("STOP ends the episode, keeps it and says why", async () => {
  await record(1);
  await page.run("document.querySelector('.stop').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))");
  await page.until("S.review && Link.live.stopped", "stopped and saved", 15000);
  await looks("an episode that was stopped");
  assert.match(await page.run("return document.querySelector('.check').innerText"), /How it ended/);
  await press("Record again");
  await page.until("!S.review", "thrown away", 8000);
  await press("Continue");
  await page.until("!Link.live.stopped", "goes on");
  clean();
});
