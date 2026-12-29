// A model leads the virtual arm, and trials, in the real window. The model is a tiny one, it only holds the arm near its pose of rest.
// Run: node --test tests/run.test.mjs
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { looksRight, openProgram, startVirtual } from "./program.mjs";

let program, page, press, clean, looks;
const text = () => page.run("return document.querySelector('.body').innerText");
const openAll = "document.querySelectorAll('details').forEach((d) => { d.open = true; });";

before(async () => {
  program = await openProgram({ model: true });
  ({ page, press, clean } = program);
  looks = looksRight(page, ["leader", "follower", "act", "p99"]);
  await startVirtual(page);
});
after(() => program?.close());

test("before the first run: checks, settings, the past of the model", async () => {
  await page.run("go('trials')");
  assert.match(await text(), /Model 1 by conditions/);
  await looks("results");
  await page.run("update({ trial: 'trials/2', attempt: 7 })");
  assert.match(await text(), /not written down/);
  await press("Change the mark");
  await looks("change of a mark", "changeMark('trials/2', 7)");
  await page.run("[...document.querySelectorAll('.dialog select')][0].value = 'reach'; document.querySelector('.dialog select').dispatchEvent(new Event('change', { bubbles: true }))");
  await press("Only write down the reason");
  await page.until("Logic.markOf(Link.program.records['trials/2'].facts.attempts[7]).reason === 'reach'", "the reason is saved");
  await page.run("go('run')");
  await page.until("Link.drive.loaded['models/model-1']", "the model is loaded", 60000);
  await page.run(openAll);
  await looks("before the start");
  assert.match(await text(), /At 50% the arm stops by itself after 60 s/, "a slow arm gets the time for the same movement");
  await page.run("update({ explain: true })");
  await looks("explanation");
  await page.run("update({ explain: false })");
  clean();
});

test("a new model says from when on its first run counts", async () => {
  const [counts, hint, plan] = await page.run(`const live = Link.live, drive = Link.drive, soon = () => new Promise((done) => setTimeout(done, 150)), hint = () => document.querySelector(".bar .hint").innerText;
    Object.defineProperty(Link, "live", { get: () => ({ ...live, arm: "real", power: true }), set() {}, configurable: true });
    Link.drive = { ...drive, known: [] };
    update();
    await soon();
    const said = [drive.counts, hint()];
    go("trials", "new");
    await soon();
    said.push(hint());
    Object.defineProperty(Link, "live", { value: live, writable: true, configurable: true, enumerable: true });
    Link.drive = drive;
    go("run", "now");
    return said`);
  assert.equal(counts, 5);
  assert.match(hint, /first run on the real arm is slow. It counts if it lasts at least 5 s without a STOP/);
  assert.match(plan, /cannot start yet/, "a trial does not take a new model, and the words beside the button say so");
});

test("a model that left the memory comes back by itself", async () => {
  await page.run("Link.drive = { ...Link.drive, loaded: {} }; update()");      // the program does it after ten minutes without a run
  await page.until("Link.drive.loaded['models/model-1']", "the screen has asked for it", 5000);
  clean();
});

test("the model leads, the person takes over and gives back", async () => {
  await press("Turn the motors on");
  await page.until("canStart()", "power");
  await press("Go to the start pose");
  await page.until("atStart() && canStart()", "the start pose", 20000);
  await press("Start");
  await page.until("Link.live.drive && Link.live.drive.second > 1.5", "the model leads", 20000);
  assert.ok(await page.run("return Live.state[0].length > 5 && document.querySelectorAll('.lane').length > 5"));
  await page.run(openAll);
  assert.deepEqual(await page.run("return [...document.querySelectorAll('.body select, .body input')].filter((x) => !x.disabled).length"), 0, "a run keeps the settings it began with");
  await looks("the model leads");
  await page.run("await tell('drive_set', { settings: { speed: 30 } })");
  await page.until("Link.drive.settings.speed === 30", "the setting of the next run");
  const speed = await page.run("return Link.drive.now.speed");
  assert.notEqual(speed, 30);
  assert.match(await text(), new RegExp(`Speed\\s+${speed}\\s?%`), "the screen shows what the arm does now");
  await press("Take over with the leader");
  await page.until("Link.live.drive.who === 'you'", "taken over", 15000);
  await page.run("window.since = Link.live.drive.second");
  await page.until("Link.live.drive.second > since + 1.5", "leading", 8000);
  await press("Give back to the model");
  await page.until("Link.live.drive.who === 'model'", "given back");
  await press("Finish");
  await page.until("Link.drive.last && document.querySelector('.stats5')", "the run is saved", 15000);
  assert.match(await text(), /The last run\s+\d+\.\d s\. [\s\S]*corrections 1/, "the run that ended is one line");
  await page.run(openAll);
  assert.match(await text(), /Your corrections became new episodes for the next version: 1/);
  assert.equal(await page.run("return document.querySelector('.body select').disabled"), false);
  await page.until("canStart()", "a moment after the run every button works again", 3000);
  await looks("the saved run");
  await page.run("go('run', 'saved')");
  await looks("saved runs");
  clean();
});

test("a trial: plan, attempts, marks, result", async () => {
  await page.run("await tell('drive_set', { settings: { speed: 50 } }); go('trials', 'new')");
  await looks("plan");
  await page.run(`${openAll} document.querySelectorAll('details').forEach((d) => { d.open = true; })`);
  await looks("plan, all settings");
  assert.match(await text(), /Speed 50%: an attempt lasts 60 s at most, all of them 5 min at most/);
  await page.run("S.plannedTrial = { conditions: ['usual'], per: 2, threshold: 80, first: 'models/model-1', second: '', settings: { speed: 100, seconds: 5 } }; update()");
  await press("Fix the plan and start");
  await page.until("openTrial() === 'trials/3'", "the trial is open");
  for (const i of [0, 1]) {
    await page.until("!Link.live.source", "the arm stands");
    if (!await page.run("return atStart()")) { await press("To the start pose"); await page.until("atStart() && canStart()", "the start pose", 20000); }
    if (!i) await looks("place the objects");
    await press("Objects are in place, start");
    await page.until("Link.live.drive", "the attempt runs", 10000);
    if (i) {      // one press while the model leads ends the attempt and marks it
      await page.until("Link.live.drive.second > 1", "it leads");
      await looks("the model leads");
      await page.click("document.querySelector('[data-reason=dropped]')");
    } else {
      await page.until("!Link.live.drive && document.querySelector('.big')", "the attempt waits for its mark", 20000);
      await looks("mark");
      await page.run("window.dispatchEvent(new KeyboardEvent('keydown', { code: 'Digit1' }))");
    }
    await page.until(`!openTrial() || Link.program.records['trials/3'].attempts.filter(Logic.markOf).length === ${i + 1}`, "marked", 15000);
  }
  assert.deepEqual(await page.run("return Link.program.records['trials/3'].attempts.map(Logic.markOf).map(({ success, reason }) => [success, reason || null])"), [[true, null], [false, "dropped"]]);
  await page.until("S.tab.trials === 'history' && document.querySelector('.intervals')", "the result");
  assert.match(await text(), /Model 1: 1 of 2, 50%/);
  await looks("result");
  assert.match(await text(), /Trial 3/);
  clean();
});

test("a trial is deleted with its recordings, and one press brings all of it back", async () => {
  const kept = () => page.run("return Object.keys(Link.program.records).filter((id) => id === 'trials/3' || Link.program.records[id].trial?.id === 'trials/3').length"), before = await kept();
  assert.equal(before, 3);
  await page.run("document.querySelectorAll('video').forEach((v) => v.pause())");
  await press("Delete…");
  await looks("the question", "deleteTrial('trials/3');");
  await press("Delete");
  await page.until("!Object.keys(Link.program.records).some((id) => id === 'trials/3')", "it is gone", 10000);
  await page.until("document.querySelector('.toast button')", "undo", 5000);
  assert.equal(await kept(), 0);
  assert.doesNotMatch(await text(), /Trial 3/);
  await press("Undo");
  await page.until(`Object.keys(Link.program.records).filter((id) => id === 'trials/3' || Link.program.records[id].trial?.id === 'trials/3').length === ${before}`, "all is back", 10000);
  page.errors.splice(0);      // a video that left while the window was reading it
  await page.run("S.plannedTrial = { conditions: ['usual'], per: 1, threshold: 80, first: 'models/model-1', second: '' }; go('trials', 'new')");
  await press("Fix the plan and start");
  await page.until("openTrial() === 'trials/4'", "another one is open");
  await press("Stop the trial…");
  assert.doesNotMatch(await page.run("return document.querySelector('[role=dialog]').innerText"), /End and keep/, "nothing is marked yet");
  await press("Delete the trial");
  await page.until("!openTrial() && !Link.program.records['trials/4']", "an open one can be deleted too", 10000);
  clean();
});

test("an attempt can be repeated at any moment, and a trial stopped while the model leads", async () => {
  const begin = async () => {
    await page.until("!Link.live.source && !Link.drive.running", "the arm stands", 10000);
    if (!await page.run("return atStart()")) { await press("To the start pose"); await page.until("atStart() && canStart()", "the start pose", 20000); }
    await press("Objects are in place, start");
    await page.until("Link.live.drive && Link.live.drive.second > .7", "the model leads", 10000);
  }, counts = () => page.run("const { attempts, void: repeated } = Link.program.records['trials/5']; return [attempts.length, repeated.length]");
  await page.run("S.plannedTrial = { conditions: ['usual'], per: 3, threshold: 80, first: 'models/model-1', second: '' }; go('trials', 'new')");
  await press("Fix the plan and start");
  await page.until("openTrial() === 'trials/5'", "the trial is open");
  await begin();
  await press("Repeat the attempt");
  await page.until("Link.program.records['trials/5'].void.length === 1 && !S.verdict", "repeated while the model led", 15000);
  assert.deepEqual(await counts(), [0, 1]);
  await begin();
  await press("The attempt is over");
  await page.until("Link.program.records['trials/5'].attempts.length === 1 && !Link.drive.running", "it waits for the mark", 15000);
  await looks("the mark, with a repeat");
  await press("Repeat the attempt");
  await page.until("Link.program.records['trials/5'].void.length === 2", "repeated before the mark", 5000);
  await begin();
  await page.click("document.querySelector('[data-reason=dropped]')");
  await page.until("Logic.markOf(Link.program.records['trials/5'].attempts[0] || {})", "marked", 15000);
  await press("Repeat it…");
  await press("Repeat");
  await page.until("Link.program.records['trials/5'].void.length === 3", "repeated after the mark", 5000);
  assert.deepEqual(await counts(), [0, 3]);
  await begin();
  await page.click("document.querySelector('[data-reason=dropped]')");
  await page.until("Logic.markOf(Link.program.records['trials/5'].attempts[0] || {})", "marked", 15000);
  await begin();
  await press("Stop the trial…");
  await page.until("!Link.live.source && S.dialog", "the arm stands before the question comes", 10000);
  await looks("stop the trial", "stopTrial('trials/5');");
  await press("End and keep");
  await page.until("Link.program.records['trials/5'].state === 'ended'", "ended");
  assert.deepEqual(await counts(), [1, 4], "the attempt without a mark is not counted");
  clean();
});
