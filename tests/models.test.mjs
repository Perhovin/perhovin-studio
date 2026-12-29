// The search for a cause, cases, models, publishing, backup and trash in the real window. Nothing is sent anywhere.
// Run: node --test tests/models.test.mjs
import assert from "node:assert/strict";
import { existsSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { looksRight, openProgram, startVirtual } from "./program.mjs";

let program, page, press, clean, looks;
const text = (place = ".body") => page.run(`return document.querySelector(${JSON.stringify(place)}).innerText`);
const openAll = "document.querySelectorAll('details').forEach((d) => { d.open = true; });";

before(async () => {
  program = await openProgram({ model: true });
  ({ page, press, clean } = program);
  looks = looksRight(page, ["leader", "follower", "act", "p99", "seed", "learning", "rate", "batch", "readme", "md", "json", "safetensors", "train", "config", "enter", "journal", "sqlite", "data"]);
  await startVirtual(page);
});
after(() => program?.close());

test("home says what comes next and why", async () => {
  await page.run("go('home')");
  assert.match(await text(), /Next: Check the real arm/);
  assert.match(await text(), /11 of 12/);
  await looks("home");
  const said = await page.run(`const real = nextFacts, out = {}; const f = { missing: "tilted", other: "models/model-1", meet: ["models/model-1", "models/model-1"], untried: "models/model-1", data: "datasets/1.0", review: 2, failure: failuresNow()[0], training: "runs/run-1", choose: "runs/run-1", started: "trials/9" };
    Link.program.records["trials/9"] = { attempts: [{ model: "models/model-1", marks: [{ success: true }] }, { model: "models/model-1", marks: [] }], plan: [1, 2, 3] };
    Link.program.records["runs/run-1"] = { settings: { steps: 500 } };
    Link.training.runs["runs/run-1"] = { state: "finished", step: 500 };
    for (const name of Object.keys(STEPS)) out[name] = STEPS[name](f).slice(0, 2).join(" ");
    Link.training.runs["runs/run-1"].state = "stopped";
    out.stopped = STEPS.choose(f).slice(0, 2).join(" ");
    delete Link.program.records["runs/run-1"];
    delete Link.program.records["trials/9"];
    delete Link.training.runs["runs/run-1"];
    return out`);
  assert.equal(Object.values(said).filter((one) => one.length > 40 && !/undefined|\{/.test(one)).length, 15);
  assert.match(said.started, /^Go on with trial 9 1 of 3 attempts are done/);
});

test("home leads from two checkpoints of one training to the trial that decides", async () => {
  const said = await page.run(`const keep = Link.program, drive = Link.drive, out = [], [m1, m2, m3] = [1, 2, 3].map((n) => "models/model-" + n);
    const model = (made) => ({ ...keep.records[m1], made, made_from: ["runs/run-2", keep.calibration] }), two = { [m2]: model("2027-01-02"), [m3]: model("2027-01-03") };
    const met = { ...two, "trials/8": { made: "2027-01-04", models: [m2, m3], state: "finished", virtual: false, attempts: [[m2, true], [m3, false]].map(([model, success]) => ({ model, condition: "usual", marks: [{ success }] })) } };
    for (const [known, records] of [[[], two], [[m3], two], [[m2, m3], two], [[m2, m3], met], [[m1, m2, m3], met]]) {
      Link.drive = { ...drive, known };
      Link.program = { ...keep, records: { ...keep.records, ...records } };
      const f = nextFacts();
      out.push(f.trial ? STEPS.trial(f)[0] : Logic.nextStep(f));
    }
    Link.program = keep;
    Link.drive = drive;
    return out`);
  assert.deepEqual(said, ["Try Model 3 on the arm", "Try Model 2 on the arm", "Compare Model 3 with Model 2", "Try Model 1 on the arm", "Compare Model 2 with Model 1"]);
  clean();
});

test("from a failure to the cause, step by step", async () => {
  await page.run("go('journal')");
  await looks("events");
  await press("Find the cause of a failure");
  await press("Trial 2, attempt 10");
  await looks("a failure is chosen");
  await press("Start the search");
  assert.match(await text(), /1\. What changed\?\s+Only the position of the objects/);
  for (let i = 0; i < 5; i++) await press("Next question");
  assert.match(await text(), /The model never saw such a position/);
  await press("Show the conclusion");
  assert.match(await text(), /the data have a gap/);
  await looks("the cause");
  await press("Save this failure");
  await page.until("casesNow().length === 1", "the case is saved");
  await press("Record this position");
  assert.deepEqual(await page.run("return [S.page, S.cell]"), ["record", "cap_right"]);
  clean();
});

test("a run that went wrong: measured, asked again, kept as a case", async () => {
  await page.run("await tell('power', { on: true }); await tell('drive_open', { models: ['models/model-1'] })");
  await page.until("Link.drive.loaded['models/model-1'] && canStart()", "the model is loaded", 60000);
  await page.run("await tell('drive_set', { settings: { every: 10, speed: 100 } }); await tell('drive', { model: 'models/model-1' })");
  await page.until("Link.live.drive && Link.live.drive.second > 2", "the model leads", 15000);
  await page.run("await tell('stop')");
  await page.until("Link.drive.last", "the run is saved", 15000);
  await page.run("await tell('resume'); await tell('power', { on: false }); update({ launch: Link.drive.last }); go('run', 'saved')");
  await press("Find the cause");
  await press("Start the search");
  await page.until("S.found[Link.drive.last]", "it is measured", 30000);
  for (let i = 0; i < 5; i++) await press("Next question");
  await press("Show the conclusion");
  assert.match(await text(), /Pictures of the virtual arm are drawn/);
  await press("Repeat without the arm");
  await page.until("Object.keys(S.replays).length === 1", "the model has answered", 40000);
  assert.match(await text(), /One more compression of the video alone/);
  await looks("the cause of a run");
  await press("Save this failure");
  await page.until("casesNow().length === 2", "the case is saved");
  await page.run("go('journal', 'tests')");
  await press("Let Model 1 go through them");
  await page.until("!unseenBy('models/model-1').length && !Link.program.checking", "the cases are done", 40000);
  await looks("cases");
  clean();
});

test("the card of a model, a decision with its reason, and the way back", async () => {
  await page.run("go('models')");
  assert.match(await text(), /11 of 15/);
  await looks("one model");
  // The program sends its own state again after a change of the language, so the second model is put in before every look.
  const two = `const real = Link.program, r = real.records, two = "models/model-2", plan = [];
    for (const c of ["usual", "tilted"]) for (let k = 0; k < 5; k++) for (const [m, ok] of [["models/model-1", c === "usual"], [two, k > 0 || c === "usual"]]) plan.push({ condition: c, model: m, marks: [{ success: ok }] });
    Link.program = { ...real, settings: { ...real.settings, model: two }, records: { ...r, [two]: { ...r["models/model-1"], id: two, made: "2026-12-28T06:00:00" }, "trials/3": { id: "trials/3", made: "2026-12-28T07:00:00", made_from: ["models/model-1", two], state: "finished", conditions: ["usual", "tilted"], models: ["models/model-1", two], plan, attempts: plan, virtual: false, facts: {} } },
      releases: { previous: "models/model-1", sending: null, decisions: [{ at: "2026-12-28T08:00:00", record: two, old: "models/model-1", returned: false, reason_text: "9 : 5" }] } };
    update({ model: two, dialog: null });`;
  await page.run(two);
  await page.run(openAll);
  assert.match(await text(), /instead of Model 1/);
  await looks("two models", `${two} await new Promise((r) => setTimeout(r, 100)); ${openAll}`);
  await page.run(two);
  await press("Return Model 1");
  assert.match(await text(".dialog"), /Model 2: 9 of 10, Model 1: 5 of 10/);
  await looks("the way back", `${two} releaseModel("models/model-1");`);
  await page.run("await tell('language', { value: 'en' }); update({ dialog: null, model: null })");
  await page.until("!Link.program.records['trials/3']", "the real state is back");
  clean();
});

test("publishing shows everything first and sends nothing by itself", async () => {
  await press("Publish…");
  await page.until("document.querySelector('.dialog')", "the list");
  await page.run(openAll);
  assert.match(await text(".dialog"), /model\.safetensors[\s\S]*README\.md[\s\S]*library_name: lerobot/);
  await looks("what would be sent", `update({ dialog: null }); await publishModel("models/model-1"); await new Promise((r) => setTimeout(r, 100)); ${openAll}`);
  await press("Publish these files");
  await page.until("S.toast && /name\\/model/.test(S.toast.text || S.toast)", "a page without a name is refused");
  clean();
});

test("backup, return and trash", async () => {
  const outside = join(program.folder, "outside");
  mkdirSync(outside);
  await page.run("await tell('pose_save', { name: 'A1' })");
  await page.until("Object.keys(Link.program.library.poses).length > 1", "the pose is saved");
  await page.run("await tell('delete', { kind: 'pose', what: Object.keys(Link.program.library.poses).find((id) => id !== 'rest') }); go('settings')");
  await page.until("document.querySelector('.body').innerText.includes('Pose “A1”')", "it is in the trash");
  await looks("settings");
  await press("Return");
  await page.until("Object.values(Link.program.library.poses).some((pose) => pose.name === 'A1')", "the pose is back");
  await press("Make a backup");
  await page.until("document.querySelector('.dialog')", "the question");
  const disks = await page.run("return S.places.disks.flatMap((one) => (one.name || '').split(/[^A-Za-z0-9]+/))");      // the names of the disks of this computer stay as they are
  await looksRight(page, ["leader", "md", "json", "sqlite", "journal", "data", "enter", ...disks])("where to copy", "update({ dialog: null }); await makeBackup();");
  const type = (name, value) => page.run(`S[${JSON.stringify(name)}] = ${JSON.stringify(value)}; update()`);
  await type("backup", outside);
  await press("Copy");
  await page.until("Link.program.settings.backup && !Link.copies.running", "the backup", 30000);
  await press("Restore…");
  await page.until("document.querySelector('.dialog')", "the question");
  await type("backup", await page.run("return Link.program.settings.backup.folder"));
  await press("Restore");
  await page.until("S.dialog && S.dialog.title === 'The backup is restored'", "it is restored", 30000);
  const again = await page.run("return document.querySelector('.dialog .mono').textContent");
  assert.ok(existsSync(join(again, "models/model-1/info.json")));
  await press("Open the restored project");
  await page.until(`Link.program.folder === ${JSON.stringify(again)} && Link.program.arm_running && casesNow().length === 2`, "the program works with it", 40000);
  clean();
});
