// The screen Voice in the real window. A test speaks through sound files, the real microphone is never opened.
// Run: node --test tests/voice.test.mjs
import assert from "node:assert/strict";
import { copyFileSync, existsSync, readdirSync, renameSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { wait } from "./browser.mjs";
import { looksRight, openProgram, startVirtual } from "./program.mjs";

if (!existsSync(new URL("speech", import.meta.url))) { console.log("skipped: needs the spoken commands, see README.md"); process.exit(0); }
let program, page, press, clean, looks;
const text = (place = ".body") => page.run(`return document.querySelector(${JSON.stringify(place)}).innerText`);
const key = (type) => page.run(`document.body.dispatchEvent(new KeyboardEvent("${type}", { code: "KeyV", bubbles: true }))`);
const play = (name, lang) => {
  const file = join(program.folder, "sounds", `${Date.now()}.part`);
  copyFileSync(fileURLToPath(new URL(`speech/${lang}/${name}-1.wav`, import.meta.url)), file);
  renameSync(file, file.replace(".part", ".wav"));
};
const spoken = async () => { while (readdirSync(join(program.folder, "sounds")).length) await wait(50); };
async function speak(name, lang = "en") {
  await page.until("Link.voice && Link.voice.ready && !S.speaking", "it can listen", 15000);
  await key("keydown");
  await page.until("Link.level && Link.level.on", "the microphone is open", 5000);
  play(name, lang);
  await spoken();
  await wait(name === "talk" ? 4500 : 1500);
  await key("keyup");
  await page.until("!S.speaking", "it is worked out", 8000);
}

before(async () => {
  program = await openProgram({ model: true });
  ({ page, press, clean } = program);
  looks = looksRight(page, ["save", "record", "again", "leader", "act", "pretended", "stop", "go", "to", "rest", "start", "the", "model", "recording", "finish", "look", "at", "box", "unk"]);
  await startVirtual(page);
});
after(() => program?.close());

test("the voice is off until it is turned on", async () => {
  await page.run("go('home')");
  await key("keydown");
  await key("keyup");
  assert.equal(await page.run("return S.speaking"), null);
  await page.run("go('voice')");
  await page.until("Link.voice && Link.voice.ready", "the models are read", 20000);
  await looks("voice, off");
  await press("Turn the voice on");
  await page.until("Link.program.settings.voice.on", "it is on");
  await looks("voice, on");
  await page.run("update({ explain: true })");
  await looks("explanation");
  await page.run("update({ explain: false })");
  clean();
});

test("a movement waits for yes, other speech does nothing", async () => {
  await page.run("await tell('voice_set', { language: 'en' }); await tell('power', { on: true })");
  await page.until("canStart()", "power");
  await speak("talk");
  assert.match(await text(), /Not a command from the list/);
  assert.equal(await page.run("return S.dialog"), null);
  await speak("rest");
  assert.match(await text(".dialog"), /go to rest[\s\S]*pose of rest/);
  assert.equal(await page.run("return Link.live.source"), null);
  await looks("the question", "Voice.act({ text: 'go to rest', command: 'rest' });");
  await press("No");
  await wait(500);
  assert.equal(await page.run("return Link.live.source"), null);
  await page.run("await tell('slide', { goal: [40, -60, 60, 60, 0, 50] })");
  await page.until("Link.live.source === null && Link.live.arms.follower.position[0] > 30", "the arm stands elsewhere", 20000);
  await speak("rest");
  await press("Yes, do it");
  await page.until("Link.live.source === 'movement' && Link.voice.watching", "it moves, and stop is listened to", 5000);
  play("stop", "en");
  await page.until("Link.live.stopped", "stopped by voice", 6000);
  assert.equal(await page.run("return Link.live.stopped.code"), "you_voice");
  assert.match(await text(".dock"), /You said “stop”/);
  await looks("stopped by voice");
  await press("Continue");
  await page.until("!Link.live.stopped", "goes on");
  clean();
});

test("the key works on other screens and says what is missing", async () => {
  await page.run("go('home')");
  await speak("talk");
  assert.match(await page.run("return S.toast"), /not in the list/);
  await speak("record");
  await page.until("S.page === 'record'", "the screen Record");
  assert.match(await page.run("return S.toast"), /already follows the leader/);
  await speak("finish");
  assert.match(await page.run("return S.toast"), /Nothing is being recorded/);
  await speak("model");
  await press("Yes, do it");
  await page.until("S.page === 'run'", "the screen Run");
  await page.until("Link.drive.loaded['models/model-1']", "the model", 60000);
  await speak("model");
  await press("Yes, do it");
  await page.until("Link.live.source === 'model'", "the model leads", 10000);
  await page.run("await tell('finish')");
  await page.until("!Link.live.source && !Link.drive.running", "the end", 15000);
  clean();
});

test("a slider that was moved last does not take the key away", async () => {
  await page.run("go('arm', 'control')");
  await page.until("document.querySelector('.body input[type=range]') && Link.voice.ready && !S.speaking", "the sliders", 8000);
  await page.run(`const slider = document.querySelector(".body input[type=range]"); slider.focus(); slider.dispatchEvent(new KeyboardEvent("keydown", { code: "KeyV", bubbles: true }))`);
  await page.until("S.speaking", "it listens", 3000);
  await key("keyup");
  await page.until("!S.speaking", "it is over", 8000);
});

test("an own list of commands", async () => {
  await page.run("go('voice', 'speak'); const saved = await Link.tell('pose_save', { name: 'A1' }); window.pose = saved.id");
  await page.until("Link.program.library.poses[window.pose]", "the pose");
  await press("Add a command");
  await page.run("update({ adding: { key: `pose/${window.pose}`, en: 'look at the box', ru: 'встань над пробиркой' } })");
  await looks("a new command");
  await press("Add");
  await page.until("S.toast && S.toast.includes('пробиркой')", "a word that is not in the dictionary is refused");
  await page.run("update({ adding: { ...S.adding, ru: 'посмотри на коробку' } })");
  await press("Add");
  await page.until("Link.program.settings.voice.commands.length === 7", "it is saved");
  await speak("pose");
  assert.match(await text(".dialog"), /look at the box[\s\S]*A1/);
  await press("No");
  await press("Return the first list");
  await press("Return");
  await page.until("Link.program.settings.voice.commands.length === 6", "the first list is back");
  clean();
});

test("the check counts in both languages", async () => {
  await page.run("await tell('voice_set', { language: 'en' }); go('voice', 'check')");
  await looks("the check, empty");
  await page.until("Link.voice.ready", "ready");
  await speak("stop");
  assert.match(await text(), /Understood: “stop”/);
  assert.equal(await page.run("return Link.live.stopped"), null);
  await speak("talk");
  assert.match(await text(), /You were asked for “go to rest”/);
  await page.run("await tell('voice_set', { language: 'ru' })");
  await speak("stop", "ru");
  await speak("rest", "ru");
  assert.deepEqual(await page.run("const { checked } = Link.program.settings.voice; return [checked.en.counts, checked.ru.counts]"), [{ stop: [1, 1], rest: [0, 1] }, { stop: [1, 1], rest: [1, 1] }]);
  await looks("the check, counted", "await tell('voice_set', { language: S.lang });");
  await page.until("Link.voice.ready", "ready again", 15000);
  await page.run("await tell('voice_talk', { on: true })");
  await page.until("Link.voice.talk && Link.voice.watching", "it listens");
  await looks("other speech");
  await press("Cancel");
  await page.run("Link.voice = { ...Link.voice, problem: { code: 'mic_missing', params: {}, details: 'A1' } }; update()");
  await looks("no microphone", "Link.voice = { ...Link.voice, problem: { code: 'mic_missing', params: {}, details: 'A1' } }; update();");
  clean();
});
