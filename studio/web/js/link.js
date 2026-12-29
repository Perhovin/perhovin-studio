// Connection with the program: its state comes in, commands go out.
const Link = {
  program: null, live: null, data: null, training: null, trainer: null, drive: null, copies: null, voice: null, level: null, connected: false, lostAt: 0, texts: null, pictures: {},
  listeners: new Set(),       // called for every new state of the arm, ten times a second
  painters: new Set(),        // called for every new picture with its name
  onProgram() {}, onEvent() {}, onSolved() {}, onData() {}, onTake() {}, onTraining() {},

  // Address of a video or a picture in the data folder.
  media: (path) => `/media/${path}?key=${key}`,

  // Resolves with null, or with { refused: code } when the program said no.
  tell(cmd, params) {
    if (!Link.connected) return Promise.resolve({ refused: "arm_not_running" });
    return new Promise((resolve) => { waiting.set(++number, resolve); socket.send(JSON.stringify({ cmd, id: number, ...params })); });
  },
};
const waiting = new Map(), NAMES = ["front", "gripper", "reference", "view", "recorded"];
let socket, number = 0;

// The key comes after # and is known only to this window. It is taken out of the address at once.
const key = location.hash.slice(1) || sessionStorage.getItem("key") || "";
sessionStorage.setItem("key", key);
history.replaceState(null, "", "/");

function connect() {
  socket = new WebSocket(`ws://${location.host}/live?key=${key}`);
  socket.binaryType = "arraybuffer";
  socket.onopen = () => { Link.connected = true; Link.onProgram(); };
  socket.onclose = () => {
    if (Link.connected || !Link.lostAt) Link.lostAt = Date.now();
    Link.connected = false;
    waiting.forEach((resolve) => resolve({ refused: "arm_not_running" }));
    waiting.clear();
    Link.onProgram();
    setTimeout(connect, 500);
  };
  socket.onmessage = ({ data }) => {
    if (typeof data !== "string") return showPicture(data);
    const message = JSON.parse(data);
    if (message.type === "answer") { waiting.get(message.id)?.(message.answer); waiting.delete(message.id); }
    else if (message.type === "live") {
      const other = Link.live && Link.live.arm !== message.content.arm;
      Link.live = message.content;
      if (other) ["front", "gripper", "view", "recorded"].forEach(noPicture);
      Link.listeners.forEach((f) => f());
    }
    else if (message.type === "program") {
      Link.program = message.content;
      if (!Link.program.arm_running) Link.live = null;      // the process of the arm starts anew, its old numbers must not look like measured ones
      Link.onProgram();
    }
    else if (message.type === "data") { Link.data = message.content; Link.onData(); }
    else if (["training", "trainer", "drive", "copies", "voice"].includes(message.type)) { Link[message.type] = message.content; Link.onTraining(); }
    else if (message.type === "voice_level") { Link.level = message.content; Link.onTraining(); }
    else if (message.type === "voice_said") Link.onSaid(message.content.command);
    else if (message.type === "take") Link.onTake(message.content.id);
    else if (message.type === "event") Link.onEvent(message.content);
    else if (message.type === "solved") Link.onSolved(message.content);
  };
}

const removed = {};
function noPicture(name) {
  removed[name] = (removed[name] || 0) + 1;
  delete Link.pictures[name];
  Link.painters.forEach((paint) => paint(name));
}

// An empty one takes the old picture away: another project has been opened.
async function showPicture(data) {
  const name = NAMES[new Uint8Array(data, 0, 1)[0]], arm = Link.live && Link.live.arm;
  if (data.byteLength < 2) return noPicture(name);
  const before = removed[name], picture = await createImageBitmap(new Blob([new Uint8Array(data, 1)])).catch(() => null);
  if (!picture || before !== removed[name] || (name !== "reference" && arm !== (Link.live && Link.live.arm))) return;
  Link.pictures[name]?.close();
  Link.pictures[name] = picture;
  Link.painters.forEach((paint) => paint(name));
}

// Sign of life. When the window hangs, it stops and the arm stops too.
setInterval(() => { if (Link.connected) socket.send('{"cmd":"beat"}'); }, 250);
// All scripts must be there first: the state that comes at once would find nobody who shows it, and the window would stay empty.
const ready = new Promise((done) => (document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", done) : done()));
fetch("messages.json").then((answer) => answer.json()).then(async (texts) => { Link.texts = texts; await ready; connect(); });
