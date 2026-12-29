// A training in the real window: forecast, probe, start, stop, continue, model, comparison. LeRobot trains a tiny model on the processor.
// Run: node --test tests/train.test.mjs
import assert from "node:assert/strict";
import { readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { looksRight, openProgram } from "./program.mjs";

let program, page, press, clean, looks;
const text = () => page.run("return document.querySelector('.screen').innerText");

before(async () => {
  program = await openProgram({ small: true });
  ({ page, press, clean } = program);
  looks = looksRight(page, ["loss", "Training", "Validation", "Batch", "batch", "Learning", "rate", "learning", "Seed", "seed", "Diffusion", "SmolVLA", "ACT", "LeRobot", "PyTorch", "lerobot", "train", "type", "act", "overfitting", "result", "zip", "run", "START", "txt", "START.txt", "training"]);
  await page.until("Link.training && Link.training.settings", "the settings of training", 20000);
});
after(() => program?.close());

test("before the start: epochs, disk, and what is missing", async () => {
  await page.run("go('train')");
  await page.until("document.querySelector('.stat')", "the forecast");
  assert.match(await text(), /no validation episodes/);
  await page.run("document.querySelectorAll('details').forEach((d) => { d.open = true; })");
  await looks("a new run");
  const field = "[...document.querySelectorAll('.setting')].find((x) => x.textContent.startsWith('Checkpoint every')).querySelector('input[type=number]')";
  assert.match(await text(), /4 checkpoints, one every 2,500 steps/);
  await page.run(`const i = ${field}; i.value = 1000; i.dispatchEvent(new Event('change', { bubbles: true }))`);
  await page.until("Link.training.forecast.every === 1000", "a checkpoint more often");
  assert.match(await text(), /10 checkpoints, one every 1,000 steps/);
  await page.run("tell('data')");
  await page.until("Link.data && Link.data.draft && Link.data.looked['datasets/1.0']", "looked", 40000);
  assert.deepEqual(await page.run("await Link.tell('draft', { episodes: [[1, { validation: true, end: 60 }]] }); return Link.tell('dataset_save')"), { id: "datasets/1.1" });
  await page.run("await tell('train_set', { settings: { dataset: 'datasets/1.1', steps: 8, batch: 2 } })");
  await page.until("Link.training.forecast.validation === 1", "the new version is chosen");
  assert.doesNotMatch(await text(), /no validation episodes/);
  assert.match(await text(), /0\.2/);
  clean();
});

test("a model for another computer offers a package", async () => {
  await page.run("await tell('train_set', { settings: { model: 'smolvla' } })");
  await page.until("document.querySelector('.btn.primary').textContent.startsWith('Prepare a package')", "the package");
  assert.match(await text(), /10–16/);
  await looks("a model that does not fit here");
  await page.run("await tell('train_set', { settings: { model: 'act', rate: 1e-5 } })");
  await press("Take the result");
  await looks("taking a result", "update({ dialog: null }); await new Promise((r) => setTimeout(r, 50)); askResult()");
  await page.run("ResultBack.file = 'C:/nothing/here.zip'");
  await press("Take it");
  await page.until("document.querySelector('.dialog [role=alert]')", "it says that there is no file");
  await press("Close");
  clean();
});

test("the probe gives the forecast", async () => {
  await press("Short probe");
  await page.until("document.body.innerText.includes('The probe is running')", "the probe runs");
  await looks("the probe");
  await page.until("Link.training.forecast.probe", "measured", 60000);
  await page.until("document.querySelector('.tag.forecast')", "a forecast has its mark");
  assert.match(await text(), /measured here/);
  await looks("a forecast of many hours", "Object.assign(Link.training.forecast, { seconds: 20040, saves: 9, every: 2500, bytes: 5.6e9 }); update()");
  const measured = "JSON.stringify(Link.training.forecast.probe)", first = await page.run(`return ${measured}`);
  await press("Measure again");
  await page.until("Link.trainer.running === 'probe'", "the card is measured as it is now", 20000);
  await page.until(`Link.trainer.running === null && Link.training.forecast.probe && ${measured} !== ${JSON.stringify(first)}`, "a new forecast", 60000);
  clean();
});

test("start, stop with a checkpoint, continue", async () => {
  await press("Start training");
  await page.until("Link.trainer.running === 'runs/run-1' && Link.training.runs['runs/run-1'].step >= 1", "the first step", 60000);
  assert.match(await page.run("return document.querySelector('nav').innerText"), /Train\s*\d+ ?%/);
  await looks("a run that is going");
  const advice = () => page.run("return Logic.nextStep(nextFacts())");
  assert.equal(await advice(), "training", "nothing else needs the card now");
  await press("Stop and keep a checkpoint");
  await page.until("Link.trainer.running === null && Link.training.runs['runs/run-1'].state === 'stopped'", "stopped", 40000);
  await looks("a stopped run");
  assert.equal(await advice(), "choose", "it can go on or become a model");
  await press("Continue from the checkpoint");
  await page.until("Link.training.runs['runs/run-1'].state === 'finished'", "finished", 80000);
  assert.equal(await page.run("return Link.training.runs['runs/run-1'].starts.length"), 2);
  const files = readdirSync(join(program.folder, "data/runs/run-1/training/checkpoints"), { recursive: true, withFileTypes: true }).filter((one) => one.isFile() && one.name !== "done.json");
  const real = files.reduce((a, one) => a + statSync(join(one.parentPath, one.name)).size, 0), shown = await page.run("return bytesOf('runs/run-1')");
  assert.ok(Math.abs(shown - real) < real / 100, `the screens say ${shown} bytes, on the disk are ${real}`);
  clean();
});

test("a checkpoint becomes a model", async () => {
  await page.until("document.querySelectorAll('input[name=checkpoint]').length >= 2 && !Link.trainer.running", "the checkpoints, and the training is over", 30000);
  await page.run("go('home')");
  assert.match(await page.run("return document.querySelector('main').innerText"), /Next: Choose a checkpoint of run 1/);
  await press("Go to the next step");
  await looks("a finished run");
  await page.run("document.querySelectorAll('input[name=checkpoint]')[0].click()");
  const step = await page.run("return Link.training.runs['runs/run-1'].checkpoints[0].step");
  await press(`Make a model of step ${step}`);
  await page.until("Link.program.records['models/model-2']", "the model", 15000);
  assert.equal(await page.run("return Link.program.records['models/model-2'].facts.steps"), step);
  assert.notEqual(await page.run("return Logic.nextStep(nextFacts())"), "choose");
  await page.run("document.querySelectorAll('details').forEach((d) => { d.open = true; }); document.querySelectorAll('input[name=checkpoint]')[0].click()");
  await page.until("document.querySelector('input[name=checkpoint]').closest('tr').innerText.includes('Model 2')", "the table names the model that was made of this checkpoint", 3000);
  assert.deepEqual(await page.run(`const b = [...document.querySelectorAll("button")].find((x) => x.textContent.startsWith("Make a model of step ${step}")); return [b.disabled, b.title]`), [true, "Model 2 is made of it already."]);
  await page.run("document.querySelectorAll('input[name=checkpoint]')[1].click()");
  await page.until("[...document.querySelectorAll('button')].some((x) => x.textContent.startsWith('Make a model of step') && !x.disabled)", "another checkpoint can become a model", 3000);
  await page.until("document.querySelector('[data-hint]')", "the hint");
  assert.equal(await page.run("return document.querySelector('[data-hint]').dataset.hint"), "early");
  clean();
});

test("two runs are compared, and several changes give a warning", async () => {
  // the second run is drawn from the first one: only the window is tested here
  const second = (settings) => `const a = Link.program.records['runs/run-1'], r = Link.training.runs; Link.program.records['runs/run-2'] = { ...a, id: 'runs/run-2', made: '2030-01-01T10:00:00', settings: { ...a.settings, ...${JSON.stringify(settings)} } }; r['runs/run-2'] = { ...r['runs/run-1'] }; S.tab.train = 'runs'; update({ shownRun: 'runs/run-2' });`;
  await page.run(second({ seed: 7 }));
  await page.until("document.querySelector('[data-changed=\"1\"]')", "one change");
  await page.run(second({ seed: 7, batch: 4 }));
  await page.until("document.querySelector('[data-changed=\"2\"].warn')", "a warning");
  // a longer run on the same episodes, only with augmentation: at the same step one thing differs
  await page.run(`const from = Link.program.records['runs/run-1'].settings.dataset; Link.program.records['datasets/9.9'] = { ...Link.program.records[from], id: 'datasets/9.9', recipe: { episodes: recipeOf(from), augmentation: { on: true } } }`);
  await page.run(second({ dataset: "datasets/9.9", steps: 99999 }));
  await page.until("document.querySelector('[data-changed=\"1\"]:not(.warn)')?.innerText.includes('only one thing was changed, augmentation')", "the length of the run does not count");
  assert.doesNotMatch(await page.run("return document.querySelector('[data-changed]').innerText"), /different episodes/);
  await page.run("Link.program.records['datasets/9.9'].recipe.episodes[0].use = false; update()");
  assert.match(await page.run("return document.querySelector('[data-changed]').innerText"), /only one thing was changed, dataset[\s\S]*different episodes/);
  await page.run("Link.program.records['datasets/9.9'].recipe.episodes[0].use = true; update()");
  await page.run("document.querySelectorAll('details').forEach((d) => { d.open = true; })");
  await looks("runs");
  await page.run("delete Link.program.records['runs/run-2']; delete Link.training.runs['runs/run-2']; delete Link.program.records['datasets/9.9']; update({ shownRun: null })");
  await press("Set up a new run");
  await page.until("document.querySelector('.btn.primary').textContent.startsWith('Start training')", "a new run");
  clean();
});
