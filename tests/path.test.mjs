// The whole way to version 2 as one person walks it: only buttons, and the screen Home says what comes next.
// The motors, the cameras and the model are pretended or tiny, so this proves the way, not the skill of a model.
// Run: node --test tests/path.test.mjs
import assert from "node:assert/strict";
import { renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { openProgram } from "./program.mjs";

const NEW = ["near_wall", "new_place", "cap_right", "tilted"];
let program, page, press, clean;
const text = (place = ".body") => page.run(`return document.querySelector(${JSON.stringify(place)}).innerText`);
const hands = (what) => { const file = join(program.folder, "hands.json"); writeFileSync(`${file}.part`, JSON.stringify(what)); renameSync(`${file}.part`, file); };
const next = async (wanted) => {
  await page.run("go('home')");
  await page.until("document.querySelector('.card.accent')", "the advice");
  assert.match(await text(".card.accent"), wanted);
  await press("Go to the next step");
};

const toStart = async (button, model = "modelToRun()") => {
  if (await page.run(`return atStart(${model})`)) return;
  await press(button);
  await page.until(`atStart(${model}) && canStart()`, "the start pose", 20000);
};
// The first run of a model on the arm: slowly, and long enough to count
async function runOnce(model) {
  await page.until(`S.page === 'run' && modelToRun() === '${model}' && Link.drive.loaded['${model}']`, "the model is loaded", 60000);
  await toStart("Go to the start pose");
  await press("Start slowly");
  await page.until("Link.live.drive && Link.live.drive.second > 5.5", "it leads", 20000);
  await press("Finish");
  await page.until(`!Link.drive.running && Link.drive.known.includes('${model}')`, "it is known now", 20000);
}

before(async () => {
  program = await openProgram({ pretended: true, model: true });
  ({ page, press, clean } = program);
  await page.until("Link.live.arm === 'real' && ['leader', 'follower'].every((r) => Link.live.arms[r].state === 'ok') && ['front', 'gripper'].every((r) => Link.live.cameras[r].rate > 25)", "everything is found", 30000);
});
after(() => program?.close());

test("the arm is checked, then the missing conditions are recorded", async () => {
  await next(/Check the real arm/);
  await page.until("Link.program.checked && Link.program.checked.results && !Link.program.checking", "checked", 60000);
  await page.run("go('record'); changePlan({ target: 1 })");
  await press("Turn the motors on");
  await press("Ready, turn the motors on");
  hands({ leader: "wave" });
  await press("Follow the leader");
  await page.until("Link.live.leader?.seconds >= 1 && canStart()", "it repeats", 20000);
  for (const [i, condition] of NEW.entries()) {
    await next(/Record:/);
    assert.equal(await page.run("return S.cell"), condition);
    await press("Start recording");
    await page.until("Link.live.recording?.second > 2.5", "recording", 10000);
    await press("Finish");
    await page.until("S.review && document.querySelector('.lanes')", "the check", 15000);
    await press("Keep");
    await page.until(`!S.review && recordedCount('${condition}') === 1`, `${i + 1} kept`, 8000);
  }
  hands({});
  await press("Stop following");
  await page.until("canStart() && !Link.live.source", "the arm stands", 10000);
  clean();
});

test("the recordings become version 2.0", async () => {
  await next(/Prepare a new version of the dataset/);
  await page.until("document.querySelector('.eplist .on') && document.querySelector('.lanes')", "the episodes", 40000);
  await press("Add");
  await page.until("draftOf().episodes.length === 6", "the four new ones are added", 10000);
  if (await page.run("return document.querySelector('.bar .primary').innerText.startsWith('Cut the still parts')")) await press("Cut the still parts");      // how long the arm stood depends on how busy the computer was
  await press("Next: coverage");
  await press("Next: split");
  await page.until("document.querySelector('[aria-label=\"Episode 1\"]')", "the split");
  await page.run("document.querySelector('[aria-label=\"Episode 1\"]').click()");
  await page.until("draftOf().episodes[1].validation", "one episode for the check", 5000);
  await press("Next: normalization");
  await press("Next: augmentation");
  await press("Save as a new version");
  await page.until("S.dataStep === 6 && Link.program.records['datasets/2.0']", "the new version", 60000);
  await press("Use 2.0 for training");
  await page.until("Link.program.settings.dataset === 'datasets/2.0'", "chosen", 5000);
  const { facts, recipe } = await page.run("return Link.program.records['datasets/2.0']");
  assert.deepEqual([facts.episodes, facts.training, facts.validation, facts.virtual], [6, 5, 1, 0]);
  assert.deepEqual(recipe.episodes.map((one) => one.label), ["usual", "usual", ...NEW]);
  clean();
});

test("Model 2 is trained on it", async () => {
  await page.run("await tell('train_set', { settings: { steps: 8, batch: 2 } })");      // a short one for the test
  await next(/Train a model on Dataset 2\.0/);
  await page.until("Link.training && Link.training.forecast && Link.training.settings.dataset === 'datasets/2.0'", "the new version is chosen by itself", 20000);
  await press("Short probe");
  await page.until("Link.training.forecast.probe", "measured", 90000);
  await press("Start training");
  await page.until("Link.training.runs['runs/run-1']?.state === 'finished'", "trained", 120000);
  await press("Make a model of step 8");
  await page.until("Link.program.records['models/model-2']", "the model", 20000);
  assert.deepEqual(await page.run("return Link.program.records['models/model-2'].made_from"), ["runs/run-1", "datasets/2.0", "calibrations/2026-12-18"]);
  clean();
});

test("both versions go through one plan, and the person decides", async () => {
  await next(/Try Model 2 on the arm/);
  await runOnce("models/model-2");
  await next(/Try Model 1 on the arm/);                   // it has not led this arm yet either, and a trial needs that
  await runOnce("models/model-1");
  await next(/Compare Model 2 with Model 1/);
  await page.run("update({ plannedTrial: { ...S.plannedTrial, conditions: ['usual', 'tilted'], per: 1, settings: { speed: 100, seconds: 5 } } }); go('trials', 'new')");
  await press("Fix the plan and start");
  await page.until("openTrial() === 'trials/3'", "the trial is open");
  const { plan } = await page.run("return Link.program.records['trials/3']");
  assert.deepEqual(plan.map((one) => `${one.model} ${one.condition}`).sort(), ["models/model-1 tilted", "models/model-1 usual", "models/model-2 tilted", "models/model-2 usual"], "both models get the same conditions");
  for (const [i, { model, condition }] of plan.entries()) {
    await page.until("!Link.live.source && !Link.drive.running", "the arm stands", 15000);
    await toStart("To the start pose", JSON.stringify(model));
    await press("Objects are in place, start");
    await page.until("Link.live.drive", "the attempt runs", 10000);
    await page.until("!Link.live.drive && document.querySelector('.big')", "it waits for its mark", 20000);
    assert.doesNotMatch(await text(".body .card"), /Model [12]/, "the model is hidden until the mark");
    await page.click(`document.querySelector("${model === "models/model-2" || condition === "usual" ? ".big.yes" : "[data-reason=box]"}")`);
    await page.until(`!openTrial() || Link.program.records['trials/3'].attempts.filter(Logic.markOf).length === ${i + 1}`, "marked");
  }
  await page.until("S.tab.trials === 'history' && document.querySelector('.intervals')", "the result");
  assert.match(await text(), /Model 1: 1 of 2, 50%[\s\S]*Model 2: 2 of 2, 100%/);
  assert.match(await text(), /by chance/, "it says how much the difference proves");
  clean();
});

test("Model 2 becomes the working one, and Model 1 comes back with one button", async () => {
  await next(/Decide whether Model 2 becomes the working one/);
  await press("Make it the working one");
  assert.match(await text(".dialog"), /Model 1: 1 of 2, Model 2: 2 of 2/);
  await press("Make it working");
  await page.until("Link.program.settings.model === 'models/model-2'", "released", 8000);
  await press("Return Model 1");
  await press("Return");
  await page.until("Link.program.settings.model === 'models/model-1'", "returned", 8000);
  assert.deepEqual(await page.run("return Link.program.releases.decisions.map((one) => [one.record, one.returned])"), [["models/model-1", true], ["models/model-2", false]]);
  clean();
});
