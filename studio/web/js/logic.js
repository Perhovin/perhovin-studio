// Pure calculations without the window, so they can be tested on their own.
(function (root) {
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  // 95 % Wilson interval for a success rate.
  function wilson(success, total) {
    if (!total) return [0, 1];
    const z = 1.959964, p = success / total, d = 1 + z * z / total;
    const middle = (p + z * z / (2 * total)) / d;
    const half = (z / d) * Math.sqrt(p * (1 - p) / total + z * z / (4 * total * total));
    return [Math.max(0, middle - half), Math.min(1, middle + half)];
  }

  // What is worth a look in a recorded episode. The numbers are measured by examine.py, the limits are here.
  const RATE = 30, STILL = 1.6, JERK = 3, SAME = 5, GAP = 50;      // s, degrees per frame², pictures, ms

  // Frames to cut so that a short still part stays at both ends. An episode never gets shorter than a second.
  function trimFor(facts, before, after) {
    const start = Math.max(0, facts.head - Math.round(before * RATE)), end = Math.max(0, facts.tail - Math.round(after * RATE));
    return facts.moves && facts.frames - start - end >= RATE ? { start, end } : { start: 0, end: 0 };
  }

  // Lengths outside these borders are unusual: 1.5 times the middle half away from it. With a few episodes nobody can tell.
  function usualLengths(lengths) {
    if (lengths.length < 8) return [0, Infinity];
    const sorted = lengths.slice().sort((a, b) => a - b), at = (part) => sorted[Math.round(part * (sorted.length - 1))], wide = 1.5 * (at(.75) - at(.25));
    return [at(.25) - wide, at(.75) + wide];
  }

  // [code, value]. cut: frames that are already cut at both ends.
  function findings(facts, cut = { start: 0, end: 0 }, [shortest, longest] = [0, Infinity], twin) {
    const found = [], add = (code, value) => found.push([code, value]), tail = Math.max(0, facts.tail - cut.end) / RATE, head = Math.max(0, facts.head - cut.start) / RATE;
    if (!facts.moves) add("motionless");
    if (tail > STILL) add("still_end", tail);
    if (head > STILL) add("still_start", head);
    if (facts.jerk > JERK) add("jerk", facts.jerk);
    if (facts.gap > GAP || facts.missed) add("missed", facts.gap);
    if (Math.max(...Object.values(facts.same)) > SAME) add("frozen", Math.max(...Object.values(facts.same)));
    if (facts.frames < shortest) add("short", facts.frames / RATE);
    if (facts.frames > longest) add("long", facts.frames / RATE);
    if (facts.ended === "longest" && facts.tail < RATE / 2) add("cut_off");       // the time was over, and the arm still moved
    if (twin !== undefined) add("repeat", twin);
    return found;
  }

  // Validation by conditions: the same share of each one, spread evenly over its episodes. Conditions with less than five episodes stay for training.
  function suggestSplit(episodes, share) {
    const groups = {}, chosen = [];
    episodes.forEach((one, number) => { if (one.use) (groups[one.label] ||= []).push(number); });
    for (const numbers of Object.values(groups)) {
      const count = numbers.length < 5 ? 0 : Math.max(1, Math.round(numbers.length * share));
      for (let i = 0; i < count; i++) chosen.push(numbers[Math.floor((i + .5) * numbers.length / count)]);
    }
    return chosen;
  }

  // What two error curves say. The ends of the last fifth are compared, each as a mean, because single points jump. planned: there are episodes for validation.
  const TOLD = { fall: .08, checkFall: .04, rise: .08 };
  function readCurves(train, check, planned) {
    const mean = (points) => points.reduce((sum, p) => sum + p[1], 0) / points.length;
    const change = (points) => { const last = points.slice(-Math.max(3, Math.round(points.length / 5))), end = Math.max(1, Math.floor(last.length / 4)), from = mean(last.slice(0, end)); return (mean(last.slice(-end)) - from) / from; };
    if (train.length < 6 || (planned && check.length < 4)) return { state: "early" };
    const trainChange = change(train);
    if (!planned) return { state: "noValidation", trainChange };
    const best = check.reduce((a, p) => (p[1] < a[1] ? p : a)), rise = (check[check.length - 1][1] - best[1]) / best[1], checkChange = change(check), found = { best, rise, trainChange, checkChange };
    if (rise > TOLD.rise && trainChange < 0) return { state: "overfit", ...found };
    if (checkChange < -TOLD.checkFall) return { state: "learning", ...found };
    return { state: trainChange < -TOLD.fall ? "gap" : "flat", ...found };
  }

  // The table of a chart: [x, a value or nothing for every series]. A number stands only where it was measured. The first series is dense, its points are means up to their x, and only some of them get a row.
  function chartTable([dense, ...others], most = 25) {
    const every = Math.ceil(dense.length / most), rows = new Set([...dense.filter((_, i) => i % every === 0 || i === dense.length - 1), ...others.flat()].map((p) => p[0]));
    return [...rows].sort((a, b) => a - b).map((x) => [x, (dense.find((p) => p[0] >= x) || [])[1], ...others.map((points) => (points.find((p) => p[0] === x) || [])[1])]);
  }

  // Which settings of two runs differ.
  const SETTINGS = ["dataset", "model", "steps", "batch", "rate", "seed"];
  const changes = (a, b) => SETTINGS.filter((name) => a[name] !== b[name]);

  const logFactorial = (n) => { let s = 0; for (let i = 2; i <= n; i++) s += Math.log(i); return s; };

  // Two-sided Fisher exact test: how often chance alone gives a difference at least this large.
  function fisher(s1, n1, s2, n2) {
    const s = s1 + s2, n = n1 + n2;
    const chance = (a) => Math.exp(logFactorial(n1) + logFactorial(n2) + logFactorial(s) + logFactorial(n - s) - logFactorial(n)
      - logFactorial(a) - logFactorial(n1 - a) - logFactorial(s - a) - logFactorial(n2 - s + a));
    const seen = chance(s1);
    let p = 0;
    for (let a = Math.max(0, s - n2); a <= Math.min(n1, s); a++) { const c = chance(a); if (c <= seen * (1 + 1e-9)) p += c; }
    return Math.min(1, p);
  }

  // Attempts per model to see the difference between two success rates (5 % false alarms, 80 % power).
  function attemptsNeeded(p1, p2) {
    if (p1 === p2) return Infinity;
    const zA = 1.959964, zB = 0.841621, m = (p1 + p2) / 2;
    const top = zA * Math.sqrt(2 * m * (1 - m)) + zB * Math.sqrt(p1 * (1 - p1) + p2 * (1 - p2));
    return Math.ceil((top * top) / ((p1 - p2) ** 2));
  }

  // Attempts of a trial. Those from outside have no history of marks.
  const attemptsOf = (info) => info.attempts || info.facts.attempts;
  const markOf = (attempt) => (attempt.marks && attempt.marks.length ? attempt.marks[attempt.marks.length - 1] : "success" in attempt ? { success: attempt.success, reason: null } : null);
  // [successes, attempts] of what is marked.
  function countOf(info, model, condition) {
    const marks = attemptsOf(info).filter((a) => (!model || !a.model || a.model === model) && (!condition || a.condition === condition)).map(markOf).filter(Boolean);
    return [marks.filter((m) => m.success).length, marks.length];
  }

  // Why an attempt failed, from cheap questions to expensive ones. Every step gets a state and a code, the texts are on the screen "Journal".
  // f: changed (names of what differs from the last success, null without one), here and others ([successes, attempts] in this condition and in the others), known (episodes with this condition),
  //    run (facts of the recorded launch or null), found (what evidence.py measured or null), later (successes right after it in the same trial).
  const SLOW = 2, APART = 5, FAULTS = ["arm_silent", "voltage", "hot", "alarm", "blocked"];
  function causeOf(f) {
    const { run, found } = f, steps = [], add = (code, state, more = {}) => steps.push({ code, state, ...more });
    const besides = (f.changed || []).filter((name) => name !== "condition");
    add("changed", !f.changed ? "none" : besides.length ? "warn" : "good", { names: f.changed, besides });
    const [s, n] = f.here, [os, on] = f.others, often = on > 0 && os / on >= .5;
    add("conditions", n === 0 ? "none" : "good", { answer: n + on === 0 ? "none" : s > 0 ? "sometimes" : often ? "one" : on ? "all" : "only", few: n < 5 });
    const wrong = found && found.pictures ? found.pictures.filter((r) => r.state === "bad" || r.state === "warn") : [], poses = found && found.usual ? found.looks.filter((l) => l.pose > found.usual[0]).length : 0, frozen = run ? run.ended === "camera_silent" || Math.max(...Object.values(run.same)) > SAME : false;
    add("input", wrong.length || frozen || f.known === 0 ? "bad" : poses ? "warn" : found && found.pictures ? "good" : f.known ? "good" : "none", { wrong, frozen, known: f.known, poses });
    const strange = found && found.usual ? found.looks.filter((l) => l.answer > found.usual[1]).length : 0, beyond = run ? Object.keys(run.beyond || {}) : [];
    add("answer", !found || !found.looks.length || !found.usual ? "none" : strange ? "warn" : "good", { strange, looks: found ? found.looks.length : 0, beyond });
    const late = run ? run.late > 0 || run.ended === "model_late" : false;
    add("time", !run || !run.answers ? "none" : late ? "bad" : "good", { late: run ? run.late : 0 });
    const lag = found && found.lag.now ? found.lag.now.map((v, j) => [v, found.lag.episodes[j], j]).filter(([now, was]) => now > was * SLOW && now > was + APART) : [], halted = run && FAULTS.includes(run.ended) ? run.ended : null;
    add("arm", halted || lag.length ? "bad" : run && found ? "good" : f.later ? "good" : "none", { lag, halted, later: f.later });
    const end = late ? "late" : halted || lag.length ? "arm" : wrong.length || frozen ? "view" : besides.length ? "settings" : f.known === 0 ? "gap" : strange || poses ? "unlike" : "unknown";
    return { steps, end };
  }

  // Conditions near which the object was seen, when it lies far from the place of its own one. Empty: nothing is wrong, or the places are not known. seen: [x, y] in pixels.
  const FAR = 60, ALIKE = 15;
  function nearer(conditions, label, seen) {
    const away = (one) => Math.hypot(one.at[0] - seen[0], one.at[1] - seen[1]), known = conditions.filter((one) => one.at), own = known.find((one) => one.id === label);
    if (!seen || !own || away(own) <= FAR) return [];
    const least = Math.min(...known.map(away));
    return least < away(own) / 2 ? known.filter((one) => away(one) < least + ALIKE).map((one) => one.id) : [];
  }

  // Which model is to be tried next, and against which one: [the new one, its rival] or null. models: {id, run} from the newest to the oldest.
  // trials: the real ones that are over, from the newest to the oldest: {models, whole: the plan was finished, counts: {id: [successes, attempts]}}.
  function nextTrial(models, working, trials) {
    const tried = (id) => trials.some((t) => t.models.includes(id)), [newest, ...older] = models;
    if (newest && newest.id !== working && !tried(newest.id)) {
      const twin = older.find((m) => m.id !== working && m.run && m.run === newest.run && !tried(m.id));      // another checkpoint of the same training
      return [newest.id, twin ? twin.id : working];
    }
    // Two new ones have met. The better one still has to meet the working one.
    const last = trials.find((t) => t.whole && t.models.length === 2), at = (id) => models.findIndex((m) => m.id === id);
    if (!last || last.models.includes(working)) return null;
    const share = (id) => { const [s, n] = last.counts[id]; return n ? s / n : 0; }, [a, b] = last.models, best = share(b) > share(a) ? b : a;
    return at(best) < 0 || at(best) > at(working) || trials.some((t) => t.models.includes(best) && t.models.includes(working)) ? null : [best, working];
  }

  // What to do next. The first thing that is true wins.
  const nextStep = (f) => ["review", "decide", "training", "started", "trial", "choose", "train", "setup", "check", "record", "prepare", "cause"].find((name) => f[name]) || "done";

  root.Logic = { nearer, causeOf, nextTrial, nextStep, clamp, wilson, fisher, attemptsNeeded, attemptsOf, markOf, countOf, trimFor, usualLengths, findings, suggestSplit, readCurves, chartTable, changes, SETTINGS, RATE };
})(typeof window === "undefined" ? globalThis : window);
