// The voice: a key is held, the phrase becomes a command of the list, a movement waits for "yes".
SCREENS.voice = {
  name: () => L("Voice", "Голос"),
  lead: () => L("Commands from your list, without the internet.", "Команды из твоего списка, без интернета."),
  explain: () => ({
    what: L("The program turns speech into text on this laptop and looks for exactly this phrase in your list.", "Программа превращает речь в текст на этом ноутбуке и ищет точно такую фразу в твоём списке."),
    why: L("Your hands are busy with the leader arm or the things. A movement still waits for your “yes”, because a wrongly heard phrase must not move the arm.", "Руки заняты рукой-leader или предметами. Движение всё равно ждёт твоего «да»: неверно услышанная фраза не должна двигать руку."),
    example: L("“Start the model” runs the working model. The model itself does not understand words: ACT takes only pictures and joint angles. So the voice only chooses a ready action.", "«Запусти модель» запускает рабочую модель. Сама модель слов не понимает: ACT получает только картинки и углы суставов. Поэтому голос лишь выбирает готовое действие."),
  }),
};

const EACH = 5, voiceNow = () => Link.program.settings.voice, speech = () => voiceNow().language || S.lang, STOP_WORDS = { en: "stop", ru: "стоп" };
const SPOKEN = {
  rest: () => L("Goes to the pose of rest", "Ведёт в позу покоя"), model: () => L("Runs the working model", "Запускает рабочую модель"), record: () => L("Starts an episode", "Начинает эпизод"), finish: () => L("Ends the episode", "Заканчивает эпизод"),
  keep: () => L("Saves the recorded episode", "Сохраняет записанный эпизод"), again: () => L("Throws the episode away to record it again", "Убирает эпизод, чтобы записать заново"),
  pose: (id) => { const pose = Link.program.library.poses[id]; return !pose ? null : pose.point ? L(`Goes to the point ${quote(pose.name)}`, `Ведёт в точку ${quote(pose.name)}`) : L(`Goes to the pose ${quote(pose.name)}`, `Ведёт в позу ${quote(pose.name)}`); },
  movement: (id) => { const movement = Link.program.library.movements[id]; return movement ? L(`Runs the movement ${quote(movement.name)}`, `Выполняет движение ${quote(movement.name)}`) : null; },
};
const doesNow = (one) => SPOKEN[one.action](one.what), movesArm = (one) => !["record", "finish", "keep", "again"].includes(one.action);
const commandBy = (id) => voiceNow().commands.find((one) => one.id === id);
// Said without the key, after the button on the screen Record. A phrase that comes too late does nothing.
Link.onSaid = (command) => {
  const busy = Link.live && Link.live.recording;
  if (command === "finish" ? busy : command === "record" ? Link.live && !busy && !S.dialog : !busy && undecided(S.review)) Voice.run(commandBy(command));
};

// The program says only what was done: recording started, finished, saved, deleted. It speaks English with a voice of Windows that needs no internet. While it speaks, it does not listen to phrases, only to "stop".
const Aloud = {
  waiting: 0,
  asks: () => undecided(S.review) && !(Link.live && Link.live.recording),
  tell: () => Link.tell("voice_speaks", { on: Aloud.waiting > 0, asks: Aloud.asks() }),
  voice: () => speechSynthesis.getVoices().filter((one) => one.localService && one.lang.startsWith("en")).sort((a, b) => /Zira/.test(b.name) - /Zira/.test(a.name))[0],
  on: () => Boolean(Link.program && Link.program.settings && voiceNow().on && voiceNow().aloud),
  say(text) {
    const voice = Aloud.on() && Aloud.voice();
    if (!voice) return Aloud.tell();
    const one = Object.assign(new SpeechSynthesisUtterance(text), { voice, lang: voice.lang });
    let over = false;
    const end = () => { if (over) return; over = true; clearTimeout(late); setTimeout(() => { Aloud.waiting -= 1; Aloud.tell(); }, 250); };      // the loudspeaker is a little behind
    const late = setTimeout(end, 15000);
    one.onend = one.onerror = end;
    Aloud.waiting += 1;
    Aloud.tell();
    speechSynthesis.speak(one);
    Aloud.last = text;
  },
};
speechSynthesis.getVoices();      // the list comes a moment after the first question

const Voice = {
  // expects: the check, nothing is done then
  async down(expects) {
    if (S.speaking) return;
    if (!voiceNow().on) return say(L("The voice is off. Turn it on on the screen “Voice”.", "Голос выключен. Включи его на экране «Голос»."));
    Link.level = null;
    speechSynthesis.cancel();
    update({ speaking: { expects }, heard: null, toast: null, dialog: null });
    if (!await tell("voice_hold", { on: true })) update({ speaking: null });
  },
  async up() {
    if (!S.speaking || S.speaking.up) return;
    const { expects } = S.speaking;
    S.speaking.up = true;
    const heard = await Link.tell("voice_hold", { on: false, expects });
    update({ speaking: null });
    if (refused(heard)) return;
    if (heard.level === null) return say(L("Too short. Hold the key, and speak when “Speak now” appears.", "Слишком коротко. Держи клавишу и говори, когда появится «Говори»."));
    update({ heard: { ...heard, expects } });
    if (!expects) Voice.act(heard);
  },
  act({ text, command }) {
    const one = commandBy(command);
    if (!one) {
      if (command === "stop") return;
      return S.page !== "voice" && say(text ? L(`Heard ${quote(text)}. This is not in the list, nothing happens.`, `Услышано ${quote(text)}. Такого нет в списке, ничего не происходит.`) : L("No words were heard.", "Слов не слышно."));
    }
    if (!movesArm(one)) return Voice.run(one);
    ask({ voice: true, title: quote(text), body: html`<p><b>${doesNow(one)}.</b></p><p style="margin-top:8px">${L("The arm will move. Keep your hands away from it.", "Рука начнёт двигаться. Убери от неё руки.")}</p>`,
      actions: [[L("No", "Нет")], [L("Yes, do it", "Да, выполнить"), () => { update({ dialog: null }); Voice.run(one); }, true]] });
  },
  async run({ action, what }) {
    const moves = { rest: () => tell("go", { pose: Link.program.settings.rest }), pose: () => tell("go", { pose: what }), movement: () => tell("run", { movement: what }) }[action];
    if (moves) return moves();
    if (action === "model") {
      const id = modelToRun(), ready = Link.drive.loaded[id] && canStart() && !Link.drive.running;
      update({ runModel: id });
      go("run", "now");
      if (ready) return Drive.start();
      return canStart() ? say(L("The model is being loaded. Say it again when it is ready.", "Модель загружается. Повтори, когда она будет готова.")) : say(L("First turn the motors on.", "Сначала включи моторы."));
    }
    if (action === "finish") return recordingNow() ? Rec.finish() : say(L("Nothing is being recorded now.", "Сейчас ничего не записывается."));
    if (action === "keep" || action === "again") {
      if (!undecided(S.review) || recordingNow()) return say(L("No episode waits for a decision.", "Нет эпизода, который ждёт решения."));
      return action === "keep" ? Rec.keep() : Rec.drop(S.review);
    }
    go("record");
    if (!canStart() || !following() || Link.live.leader.seconds === null) return say(L("An episode starts when the arm already follows the leader.", "Эпизод начинается, когда рука уже повторяет за leader."));
    return Rec.start();
  },
  // The key V works on every screen, but not while somebody types.
  key(e) {
    if (e.code !== "KeyV" || e.ctrlKey || e.altKey || e.metaKey || !Link.program || !Link.program.settings) return;
    if (e.type === "keyup") return Voice.up();
    if (e.repeat || typing(e) || (S.dialog && !S.dialog.voice) || (!voiceNow().on && S.page !== "voice")) return;
    e.preventDefault();
    Voice.down(S.page === "voice" && S.tab.voice === "check" ? nextToSay() : undefined);
  },
};
["keydown", "keyup"].forEach((type) => window.addEventListener(type, Voice.key));
window.addEventListener("blur", () => Voice.up());

const Loudness = ({ level }) => html`<div class="progress" role="img" aria-label=${L("Loudness", "Громкость")}><i style=${{ width: `${Logic.clamp((level + 60) / 60, 0, 1) * 100}%` }}></i></div>`;
function Speaking() {
  const open = Link.level && !S.speaking.up;
  return html`<div class="speaking" role="status"><b>${S.speaking.up ? L("Working out what was said…", "Разбираю, что сказано…") : open ? L("Speak now", "Говори") : L("The microphone is opening…", "Микрофон открывается…")}</b>
    <${Loudness} level=${open && Link.level.level !== undefined ? Link.level.level : -99} />${S.speaking.expects && html`<span>${quote(phraseOf(S.speaking.expects))}</span>`}</div>`;
}

const VoiceTabs = () => html`<${Tabs} page="voice" items=${[["speak", L("Speak", "Говорить")], ["check", L("Check", "Проверка")]]} />`;
function VoiceProblem() {
  const problem = Link.voice && Link.voice.problem;
  return problem && html`<div class="note bad" role="alert" style="margin-bottom:16px"><b>${problemText(problem, "what")}.</b> ${problemText(problem, "why")} ${problemText(problem, "fix")}
    <details><summary>${L("Details", "Подробности")}</summary><p class="mono">${problem.details}</p></details></div>`;
}
const voiceMain = (expects) => {
  const { on } = voiceNow(), ready = Link.voice && Link.voice.ready;
  if (!on) return { label: L("Turn the voice on", "Включить голос"), onClick: () => tell("voice_set", { on: true }) };
  if (!ready) return { label: L("Getting ready…", "Готовится…"), disabled: true };
  return { key: "hold", label: S.speaking ? L("Listening…", "Слушаю…") : L("Hold and speak", "Держи и говори"), down: (e) => { e.target.setPointerCapture(e.pointerId); Voice.down(expects); }, up: () => Voice.up() };
};
const voiceHint = () => (voiceNow().on ? L("Hold the button or the V key. The V key works on every screen.", "Держи кнопку или клавишу V. Клавиша V работает на любом экране.") : L("Until you turn it on, the program does not open the microphone.", "Пока голос не включён, программа не открывает микрофон."));

function Commands() {
  const { commands } = voiceNow(), language = speech(), { poses, movements } = Link.program.library, heard = S.heard && S.heard.command, draft = S.adding;
  const save = async (list) => { const done = await tell("voice_save", { commands: list }); update(done ? { adding: null } : {}); return done; };
  const change = async (one, input) => { if (input.value.trim() !== one[language] && !await save(commands.map((x) => (x.id === one.id ? { ...x, [language]: input.value } : x)))) input.value = one[language]; };
  const free = [...Object.keys(poses).filter((id) => id !== Link.program.settings.rest).map((id) => ["pose", id]), ...Object.keys(movements).map((id) => ["movement", id]), ...(Link.voice ? Link.voice.start : []).map((one) => [one.action, null])]
    .filter(([action, what]) => !commands.some((one) => one.action === action && one.what === what));
  const start = () => ask({ title: L("Return the first list?", "Вернуть первый список?"), body: html`<p>${L("Your own phrases will be replaced by the commands of the start.", "Твои фразы заменятся начальными командами.")}</p>`, actions: [[L("Cancel", "Отмена")], [L("Return", "Вернуть"), () => { update({ dialog: null }); save(Link.voice.start); }, true]] });
  return html`<${Card} title=${L("Commands", "Команды")} right=${html`<${Seg} label=${L("Language of speech", "Язык речи")} value=${language} onChange=${(x) => { update({ heard: null }); tell("voice_set", { language: x }); }} items=${[["en", "English"], ["ru", "Русский"]]} />`}>
    <table class="tight said"><thead><tr><th>${L("You say", "Ты говоришь")}</th><th>${L("What happens", "Что происходит")}</th><th></th></tr></thead><tbody>
      <tr class=${heard === "stop" ? "on" : ""}><td style="width:42%"><b>${STOP_WORDS[language]}</b></td><td>${L("Stops the arm at once", "Сразу останавливает руку")} <span class="muted small">${L("this word cannot be changed", "это слово не меняется")}</span></td><td></td></tr>
      ${commands.map((one) => html`<tr key=${one.id + language} class=${heard === one.id ? "on" : ""}><td><input type="text" style="width:100%" aria-label=${doesNow(one) || one.id} defaultValue=${one[language]} onChange=${(e) => change(one, e.target)} /></td>
        <td>${doesNow(one) || L("Its pose or movement is gone", "Её позы или движения больше нет")}${movesArm(one) && html` <span class="muted small">${L("asks before moving", "спросит перед движением")}</span>`}</td>
        <td class="r"><button type="button" class="link" onClick=${() => save(commands.filter((x) => x.id !== one.id))}>${L("Remove", "Убрать")}</button></td></tr>`)}</tbody></table>
    ${draft ? html`<div class="note" style="margin-top:12px"><div class="stack">
        <label class="stack" style="gap:4px"><span>${L("What it does", "Что она делает")}</span><select value=${draft.key} onChange=${(e) => update({ adding: { ...draft, key: e.target.value } })}>${free.map(([action, what]) => html`<option value=${`${action}/${what || ""}`} selected=${draft.key === `${action}/${what || ""}`}>${SPOKEN[action](what)}</option>`)}</select></label>
        ${[["en", L("The phrase in English", "Фраза на английском")], ["ru", L("The phrase in Russian", "Фраза на русском")]].map(([key, label]) => html`<label class="stack" style="gap:4px"><span>${label}</span><input type="text" value=${draft[key]} onInput=${(e) => { draft[key] = e.target.value; }} /></label>`)}
        <div class="row"><${Btn} kind="small" onClick=${() => { const [action, what] = draft.key.split("/"); save([...commands, { action, what: what || null, en: draft.en, ru: draft.ru }]); }}>${L("Add", "Добавить")}<//><${Btn} kind="small" onClick=${() => update({ adding: null })}>${L("Cancel", "Отмена")}<//></div></div></div>`
      : html`<div class="row between" style="margin-top:12px"><${Btn} kind="small" disabled=${!free.length} title=${free.length ? "" : L("Save a pose, a point or a movement first.", "Сначала сохрани позу, точку или движение.")} onClick=${() => update({ adding: { key: `${free[0][0]}/${free[0][1] || ""}`, en: "", ru: "" } })}>${L("Add a command…", "Добавить команду…")}<//>
        <button type="button" class="link" onClick=${start}>${L("Return the first list", "Вернуть первый список")}</button></div>`}
    <p class="muted small" style="margin-top:10px">${L("Phrases of two or more words. The program checks that it knows every word.", "Фразы от двух слов. Программа проверяет, что знает каждое слово.")}</p><//>`;
}

function Heard() {
  const { heard } = S, one = heard && commandBy(heard.command);
  return html`<${Card} title=${L("What was heard", "Что услышано")}>
    ${!heard ? html`<p class="muted">${L("Nothing yet.", "Пока ничего.")}</p>` : html`<p class="heard">${heard.text ? quote(heard.text) : L("No words", "Слов нет")}</p>
      ${heard.command === "stop" ? html`<div class="note bad"><b>${L("Understood: stop.", "Понято: стоп.")}</b> ${L("The arm holds its pose.", "Рука держит позу.")}</div>`
        : one ? html`<div class="note good"><b>${L("Understood", "Понято")}:</b> ${doesNow(one)}</div>`
          : html`<div class="note warn"><b>${L("Not a command from the list.", "Такой команды нет в списке.")}</b> ${L("Nothing happens.", "Ничего не происходит.")}</div>`}
      <p class="muted small" style="margin-top:8px">${heard.level <= -99 ? L("The microphone gave complete silence. Is it muted?", "Микрофон дал полную тишину. Не выключен ли на нём звук?") : L(`Loudest moment: ${fmt(heard.level)} dB. 0 is the loudest possible.`, `Самый громкий момент: ${fmt(heard.level)} дБ. 0 это самый громкий возможный звук.`)}</p>`}
    <p class="muted small" style="margin-top:10px">${L("The sound is not saved.", "Звук не сохраняется.")}</p><//>`;
}

function Speak() {
  const voice = voiceNow(), names = Link.voice ? Link.voice.microphones : [];
  return html`<div class="grid" style="grid-template-columns:minmax(0,1fr) minmax(0,1.75fr)"><div class="stack" style="gap:16px"><${Heard} />
      <${Card} title=${L("Microphone", "Микрофон")}>
        <select style="width:100%" aria-label=${L("Microphone", "Микрофон")} onChange=${(e) => tell("voice_set", { microphone: e.target.value })}>
          <option value="" selected=${!voice.microphone}>${names.length ? L(`As in Windows: ${names[0]}`, `Как в Windows: ${names[0]}`) : L("As in Windows", "Как в Windows")}</option>
          ${[...new Set([...names, ...(voice.microphone ? [voice.microphone] : [])])].map((name) => html`<option key=${name} value=${name} selected=${name === voice.microphone}>${name}</option>`)}</select>
        <p class="muted small" style="margin:8px 0 10px">${L("It is open only while you hold the key, the arm moves or an episode waits for your answer.", "Он открыт, только пока ты держишь клавишу, движется рука или эпизод ждёт твоего ответа.")}</p>
        <label class="row" style="margin-bottom:10px"><input type="checkbox" checked=${voice.aloud} onChange=${(e) => tell("voice_set", { aloud: e.target.checked })} /><span>${L("The program answers aloud, in English", "Программа отвечает вслух, по-английски")}</span></label>
        ${voice.on && html`<div class="row"><${Btn} kind="small" onClick=${() => tell("voice_set", { on: false })}>${L("Turn the voice off", "Выключить голос")}<//></div>`}<//>
      <${Fold} title=${L("Stop by voice", "Стоп голосом")} note=${Link.voice && Link.voice.watching ? html`<${Tag} tone="good">${L("listens now", "сейчас слушает")}<//>` : L("an addition to the key", "дополнение к клавише")}><p>${L(`While the arm moves, the word ${quote(STOP_WORDS[speech()])} is listened to all the time, without the key.`, `Пока рука движется, слово ${quote(STOP_WORDS[speech()])} слушается всё время, без клавиши.`)}</p>
        <p style="margin-top:8px"><b>${L("Keep the key at hand.", "Держи клавишу под рукой.")}</b> ${L("It may miss the word in noise, so the STOP button and key stay the main ones.", "В шуме слово можно не расслышать, поэтому главными остаются кнопка и клавиша СТОП.")}</p><//>
    </div><${Commands} /></div>`;
}

// The check: every phrase five times, and a minute of other speech
const phraseOf = (id) => (id === "stop" ? STOP_WORDS[speech()] : (commandBy(id) || {})[speech()] || "");
const triesOf = (id) => { const known = voiceNow().checked[speech()]; return (known && known.counts[id]) || [0, 0]; };
const toSay = () => ["stop", ...voiceNow().commands.filter(doesNow).map((one) => one.id)];
const nextToSay = () => { const left = toSay().filter((id) => triesOf(id)[1] < EACH).sort((a, b) => triesOf(a)[1] - triesOf(b)[1]); return left[0]; };

function VoiceCheck() {
  const next = nextToSay(), language = speech(), known = voiceNow().checked[language], talked = voiceNow().talked[language], talk = Link.voice && Link.voice.talk, all = toSay().map(triesOf), { heard } = S;
  const good = all.reduce((a, [ok]) => a + ok, 0), tries = all.reduce((a, [, n]) => a + n, 0);
  return html`<div class="grid g2"><div class="stack" style="gap:16px"><${Card} title=${L("Say it", "Скажи")} accent>
      ${next ? html`<p class="heard">${quote(phraseOf(next))}</p><p class="muted">${L("Hold the key, say it, let the key go. The arm does not react here.", "Зажми клавишу, скажи и отпусти. Рука здесь не реагирует.")}</p>` : html`<p class="heard">${L("All phrases are checked", "Все фразы проверены")}</p>`}
      ${heard && heard.expects && html`<div class=${`note ${heard.command === heard.expects ? "good" : "warn"}`} style="margin-top:12px">${heard.command === heard.expects ? L(`Understood: ${quote(phraseOf(heard.expects))}`, `Понято: ${quote(phraseOf(heard.expects))}`) : L(`You were asked for ${quote(phraseOf(heard.expects))}, heard: ${heard.text ? quote(heard.text) : "nothing"}`, `Нужно было ${quote(phraseOf(heard.expects))}, услышано: ${heard.text ? quote(heard.text) : "ничего"}`)}</div>`}<//>
    <${Card} title=${L("Other speech", "Посторонняя речь")}>
      <p>${L("Talk about anything for a minute, or let a film play. The program counts how often it takes this for “stop”.", "Минуту говори о чём угодно или включи фильм. Программа посчитает, сколько раз примет это за «стоп».")}</p>
      ${talk ? html`<div style="margin-top:10px"><${Progress} value=${1 - talk.left / 60} label=${L("Listening", "Слушаю")} /><p style="margin-top:6px">${L(`${talk.left} s left, “stop” so far: ${talk.stops}`, `осталось ${talk.left} с, «стоп» пока: ${talk.stops}`)}</p></div>`
        : talked && html`<p style="margin-top:8px"><b>${L(`“Stop” was heard ${talked.stops} times in ${talked.seconds} s`, `«Стоп» послышалось раз: ${talked.stops}, за ${talked.seconds} с`)}</b> <span class="muted">${day(talked.at)}</span></p>`}
      <div class="row" style="margin-top:10px"><${Btn} kind="small" disabled=${!voiceNow().on || !(Link.voice && Link.voice.ready)} why=${voiceNow().on ? L("The voice is getting ready.", "Голос готовится.") : L("First turn the voice on.", "Сначала включи голос.")} onClick=${() => tell("voice_talk", { on: !talk })}>${talk ? L("Cancel", "Отмена") : L("Listen for a minute", "Слушать минуту")}<//></div><//></div>
    <${Card} title=${L("How often it was understood", "Сколько раз понято")} right=${html`<${Seg} label=${L("Language of speech", "Язык речи")} value=${language} onChange=${(x) => { update({ heard: null }); tell("voice_set", { language: x }); }} items=${[["en", "English"], ["ru", "Русский"]]} />`}>
      <table class="tight"><tbody>${toSay().map((id) => html`<tr key=${id} class=${id === next ? "on" : ""}><td>${phraseOf(id)}</td><td class="r nowrap"><b>${triesOf(id)[1] ? outOf(...triesOf(id)) : "–"}</b></td></tr>`)}<tr><td><b>${L("All", "Всего")}</b></td><td class="r nowrap"><b>${tries ? outOf(good, tries) : "–"}</b></td></tr></tbody></table>
      ${known && html`<p class="muted small" style="margin-top:8px">${day(known.at)}${known.microphone ? `, ${known.microphone}` : ""}</p><div class="row" style="margin-top:8px"><${Btn} kind="small" onClick=${() => { update({ heard: null }); tell("voice_again"); }}>${L("Count anew", "Считать заново")}<//></div>`}<//></div>`;
}

SCREENS.voice.view = () => {
  const check = S.tab.voice === "check", next = check ? nextToSay() : undefined;
  useEffect(() => { Link.tell("voice_open"); }, [Link.program.folder]);
  return html`<${Screen} id="voice" main=${check && !next && voiceNow().on ? null : voiceMain(next)} hint=${voiceHint()}><${VoiceTabs} /><${VoiceProblem} />${check ? html`<${VoiceCheck} />` : html`<${Speak} />`}<//>`;
};
