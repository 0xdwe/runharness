"use strict";
// All text goes in with textContent, so a run name or a model's answer can never become markup.
const $ = s => document.querySelector(s), view = $("#view"), NS = "http://www.w3.org/2000/svg";
const SVG = ["svg", "rect", "line", "path", "circle", "text", "g", "defs", "linearGradient", "stop"];
function h(tag, props, ...kids) {
  const e = SVG.includes(tag) ? document.createElementNS(NS, tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "value") e.value = v;
    else if (k === "checked") e.checked = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...kids.flat(9).filter(x => x != null && x !== false && x !== "").map(x => typeof x === "string" ? x.replace(/(\d) (?=(h|km|mi|min|ms|bpm)\b)|(\d h) (?=\d)/g, "$1$3\u00a0") : x));  // "61 min" never splits across lines
  return e;
}

// ---------- Small helpers
const nice = d => new Date(d + "T12:00").toLocaleDateString("en-GB", {day: "numeric", month: "short", year: Math.abs(Date.parse(d) - Date.now()) > 2e10 ? "numeric" : undefined});
const minus = x => String(x).replace(/(^|\s)-(?=\d)/g, "$1−");
const p = (cls, ...t) => h("p", {class: cls}, ...t);
const hm = m => m < 60 ? `${Math.round(m)} min` : `${Math.floor(m / 60)} h ${String(Math.round(m % 60)).padStart(2, "0")}`;
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const iso = (d = new Date()) => d.toLocaleDateString("sv"), shift = (d, n) => iso(new Date(Date.parse(d + "T12:00") + n * 864e5));
const longDay = d => new Date(d + "T12:00").toLocaleDateString("en-GB", {weekday: "long", day: "numeric", month: "long"});
let unit = "";  // "km" or "mi": the server converts every distance, the page only names the unit
let toastT;
const toast = t => {
  const d = document.querySelector("dialog[open]");  // behind an open sheet nobody would see or hear it
  if (d) { let n = d.querySelector(".told"); if (!n) { n = h("p", {class: "hint told", role: "status"}); (d.box || d).append(n); } n.textContent = t; n.scrollIntoView({block: "nearest"}); return; }
  $("#toast").textContent = t; $("#toast").classList.add("on"); clearTimeout(toastT); toastT = setTimeout(() => $("#toast").classList.remove("on"), 4200); };
async function api(path, body, method) {
  const read = body === undefined && !method && /^(today|chat\?|plan|log|trends|settings|start|run\/|week\/)/.test(path);
  let r;
  try { r = await fetch("/api/" + path, read ? {} : {method: method || "POST", headers: {"content-type": "application/json", "x-runharness": "1"}, body: JSON.stringify(body || {})}); }
  catch { throw new Error("RunHarness isn't answering. Is it still running on your computer?"); }
  if (r.status === 401) return location.reload();
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(d.error || d.why || "That didn't work."), {data: d});
  unit = d.units || (d.profile && d.profile.units) || unit;
  return d;
}
const act = fn => async e => {
  const b = e && e.currentTarget;
  if (b && b.tagName === "BUTTON") b.disabled = true;
  try { await fn(e); } catch (x) { toast(x.message); } finally { if (b && b.isConnected) b.disabled = false; }
};
const show = (...kids) => view.replaceChildren(...kids.flat(9).filter(Boolean));
const go = hash => { if (location.hash === "#" + hash) route(); else location.hash = hash; };
const doing = (name, body) => act(async () => { await api("do/" + name, body || {}); go("chat"); });
const sky = s => document.body.dataset.sky = s || "";  // the sky is the coach's state: "", "watch" or "stop"
const skyOf = stop => sky(!stop ? "" : stop.kind === "hold" ? "stop" : "watch");

const ICONS = {
  today: "M4 11l8-7 8 7v8a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z",
  chat: "M5 5h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-7l-5 4v-4H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z",
  plan: "M5 6h14a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1zM4 10.5h16M8.5 3.5V7M15.5 3.5V7",
  log: "M6 4h11a1 1 0 0 1 1 1v15H7a2 2 0 0 1-2-2V5a1 1 0 0 1 1-1zM5 18a2 2 0 0 1 2-2h11M9 8h5",
  trends: "M4 19V5M4 19h16M7.5 14.5l4-4.5 3 3 4.5-6",
  gear: "M4 7h9M17 7h3M4 17h3M11 17h9M17 7a2 2 0 1 1-4 0 2 2 0 0 1 4 0zM11 17a2 2 0 1 1-4 0 2 2 0 0 1 4 0z",
  close: "M6 6l12 12M18 6L6 18", back: "M15 5l-7 7 7 7", next: "M9 5l7 7-7 7", arrow: "M5 12h14M13 6l6 6-6 6", up: "M12 19V5M6 11l6-6 6 6", down: "M12 4v11M7 11l5 5 5-5M5 20h14",
  check: "M5 12.5l4.5 4.5L19 7.5", warn: "M12 4l9 16H3zM12 10v4M12 17v.01", stop: "M8 3h8l5 5v8l-5 5H8l-5-5V8zM12 8v5M12 16v.01",
  run: "M15.6 4.6a1.5 1.5 0 1 1-3 0 1.500 1.500 0 0 1 3 0zM7 10l3.800-2.200 3 1.400 1.700 2.800 3 .6M13 9.200L11 14l3.500 2.500-.8 4.500M11 14l-1.800 3.200-4.200.6",
  bolt: "M13 3L5 14h6l-1 7 8-11h-6z", road: "M9 4L5 20M15 4l4 16M12 5v2.500M12 11v2.500M12 17v2.500", dumb: "M4 9v6M7 7v10M17 7v10M20 9v6M7 12h10", flag: "M6 21V4M6 5h11l-2.500 4L17 13H6",
  leaf: "M5 19C5 10 10 5 20 5c0 10-5 14-12 13M5 19c2-5 5-8 9-9.500", moon: "M19 14.500A8 8 0 1 1 10 5a6.500 6.500 0 0 0 9 9.500z", pulse: "M3 12h4l2.500-6 4 12 2.500-6h5",
  heart: "M12 20s-7.500-4.600-7.500-10A4.300 4.300 0 0 1 12 7.200 4.300 4.300 0 0 1 19.500 10c0 5.400-7.500 10-7.500 10z", spark: "M12 4l1.800 5.200L19 11l-5.200 1.800L12 18l-1.800-5.200L5 11l5.200-1.800z",
  link: "M10 14a4 4 0 0 0 5.700 0l3-3a4 4 0 0 0-5.700-5.700l-1 1M14 10a4 4 0 0 0-5.700 0l-3 3a4 4 0 0 0 5.700 5.700l1-1", person: "M15.500 8a3.500 3.500 0 1 1-7 0 3.500 3.500 0 0 1 7 0zM5 20c.6-4 3.400-6 7-6s6.400 2 7 6",
  clock: "M20 12a8 8 0 1 1-16 0 8 8 0 0 1 16 0zM12 7.500V12l3 2", hill: "M3 19l6.500-11 4 6.500 2-3L21 19z", sun: "M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0zM12 3v2M12 19v2M3 12h2M19 12h2M5.600 5.600l1.400 1.400M17 17l1.400 1.400M5.600 18.400L7 17M17 7l1.400-1.400", target: "M20 12a8 8 0 1 1-16 0 8 8 0 0 1 16 0zM15.500 12a3.500 3.500 0 1 1-7 0 3.500 3.500 0 0 1 7 0z",
  phone: "M8 3h8a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM11 18h2", shield: "M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6z",
};
const icon = name => h("svg", {class: "i", viewBox: "0 0 24 24", "aria-hidden": "true"}, h("path", {d: ICONS[name]}));
const KIND = k => ({long: "road", strength: "dumb", race: "flag", easy: "run", recovery: "run", runwalk: "run", strides: "run"}[k] || "bolt");
const badge = (k, big) => h("span", {class: `badge k-${k}${big ? " l" : ""}`}, icon(KIND(k)));
const mark = (size, cls) => h("img", {src: "/static/icon.svg", alt: "", width: size, height: size, class: "logo " + (cls || "")});
const sign = (ic, c) => h("span", {class: "badge l sign", style: c && `--c:var(--${c})`}, icon(ic));  // one picture above a question or a warning
// A calm drawing for pages that have nothing to show yet
const scene = () => h("svg", {class: "scene", viewBox: "0 0 340 120", "aria-hidden": "true"}, h("circle", {class: "sun", cx: 262, cy: 38, r: 17}), h("path", {class: "far", d: "M0 84C50 50 92 52 136 76S236 46 340 72V120H0z"}), h("path", {class: "near", d: "M0 102C70 74 130 84 186 96S290 96 340 84V120H0z"}),
  h("path", {class: "way", d: "M16 121C40 108 100 116 112 101S78 86 92 74"}), h("path", {class: "stem", d: "M92 74V50"}), h("path", {class: "pennant", d: "M92 50h17l-5 6 5 6H92z"}));
// The plan as a road: a hill for every week, as high as that week is big, the runner where they are now, a flag at the end
function road(r, flag) {
  const W = 340, n = r.hills.length, x = i => 18 + (W - 40) * i / (n - 1), y = v => 82 - 46 * v, pt = r.hills.map((v, i) => [x(i), y(v)]), at = r.now ?? 0, end = pt[n - 1];
  const curve = ps => ps.map(([a, b], i) => i ? `C${(ps[i - 1][0] + a) / 2} ${ps[i - 1][1]} ${(ps[i - 1][0] + a) / 2} ${b} ${a} ${b}` : `L${a} ${b}`).join(""), fill = (ps, from, to) => `M${from} 96${curve(ps).replace(/^L\S+ /, `L${from} `)}${to > ps.at(-1)[0] ? `L${to} ${ps.at(-1)[1]}` : ""}V96z`;
  return h("svg", {class: "road", viewBox: `0 0 ${W} 98`, role: "img", "aria-label": `The road to your goal, ${r.now == null ? "not started yet" : `week ${at + 1} of ${n}`}. A higher hill is a bigger week.`},
    h("path", {class: "ahead", d: fill(pt, 0, W)}), at > 0 && h("path", {class: "ran", d: fill(pt.slice(0, at + 1), 0, 0)}), h("path", {class: "edge", d: "M" + curve(pt).slice(1)}), at > 0 && h("path", {class: "edge on", d: "M" + curve(pt.slice(0, at + 1)).slice(1)}),
    flag && [h("path", {class: "stem", d: `M${end[0]} ${end[1]}v-26`}), h("path", {class: "pennant", d: `M${end[0]} ${end[1] - 26}h17l-5 6 5 6h-17z`})],
    h("circle", {class: "me-dot", cx: pt[at][0], cy: pt[at][1] - 12, r: 12}), h("g", {transform: `translate(${pt[at][0] - 8} ${pt[at][1] - 20}) scale(.667)`}, h("path", {class: "me-run", d: ICONS.run})));
}
const tone = (text, t) => h("span", {class: "tone " + t}, {ok: icon("check"), warn: icon("warn"), stop: icon("stop")}[t], text);
const round = (name, label, href) => h("a", {class: "btn round", href, "aria-label": label}, icon(name));
const head = (title, back) => h("div", {class: "top"}, back && round("back", "Back", back), h("h1", {}, title), !back && round("gear", "Settings", "#settings"));
const cols = (a, b) => h("div", {class: "cols"}, h("div", {}, a), h("div", {}, b));  // side by side in a wide window, stacked on a phone
const grid = kids => h("div", {class: "grid"}, kids);
const title = (text, side) => h("div", {class: "title"}, h("h2", {}, text), side && h("span", {class: "s n"}, side));
const fold = (ic, text, ...kids) => h("details", {class: "fold", id: "fold-" + text.split(" ")[0].toLowerCase()}, h("summary", {}, icon(ic), h("span", {}, text), icon("next")), h("div", {}, ...kids));
// One choice out of a few: native radios, so arrow keys and screen readers work
const choose = (name, label, opts, value, pick) => h("fieldset", {class: "choose"}, h("legend", {}, label), h("div", {}, opts.map(([v, t]) => h("label", {}, h("input", {type: "radio", name, id: `${name}-${v}`, value: String(v), checked: v === value, onchange: () => pick(v)}), h("span", {}, t)))));
const dayRow = (on, changed) => h("div", {class: "days", role: "group", "aria-label": "Days"}, DAYS.map(n => h("button", {type: "button", class: on.has(n) ? "go" : "", "aria-pressed": String(on.has(n)), onclick: e => {
  on.has(n) ? on.delete(n) : on.add(n); e.currentTarget.classList.toggle("go"); e.currentTarget.setAttribute("aria-pressed", on.has(n)); if (changed) changed(); }}, n)));
const inWeek = on => DAYS.filter(n => on.has(n));
function dayPlan(days, long, plain) {  // running days, and which of them gets the long run
  const on = new Set(days), second = h("div"), draw = () => { const l = inWeek(on); long = on.has(long) ? long : on.has("Sun") ? "Sun" : on.has("Sat") ? "Sat" : l.at(-1); second.replaceChildren(...(l.length && !plain ? [choose("long", "Long run on", l.map(n => [n, n]), long, v => long = v)] : [])); };
  draw();
  return {el: [dayRow(on, draw), second], value: () => ({days: inWeek(on), long_day: long})};
}
// A text field where Enter sends and Shift+Enter makes a new line
function typeBox(props, send) {
  const i = h("textarea", {rows: 1, enterkeyhint: "send", ...props}), size = () => { i.style.height = "auto"; i.style.height = i.scrollHeight + 2 + "px"; };
  i.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); send(i.value); } });
  i.addEventListener("input", size); if (props.value) requestAnimationFrame(size);
  return i;
}
const sayBox = (props, send, after) => { const i = typeBox(props, send); return h("form", {class: "saybox", onsubmit: e => { e.preventDefault(); send(i.value); }}, i, after && h("span", {class: "s"}, after), h("button", {class: "go", "aria-label": "Send"}, icon("up"))); };
const stepBar = (n, of) => h("div", {class: "stepbar", "aria-hidden": "true"}, [...Array(of)].map((_, i) => h("i", {class: i < n - 1 ? "on" : i === n - 1 ? "on now" : ""})));
const baRows = rows => (rows || []).map(r => h("div", {class: "ba rows"}, h("span", {class: "s"}, r[0]), h("span", {class: "n"}, r[1] !== "" && h("span", {class: "was"}, String(r[1])), " ", h("b", {}, String(r[2])))));
const rangeText = r => `Based on ${r.basis}, so ${r.sure === "fairly sure" ? "I'm fairly sure" : "it's " + r.sure}.`;
// A native dialog: Escape closes it and focus stays inside. A bottom sheet on a phone.
function sheet(name, ...kids) {
  document.querySelector("dialog[open]")?.close();
  const box = h("div", {}, ...kids), d = h("dialog", {class: "sheet", "aria-label": name, onclick: e => e.target === d && d.close(), onclose: () => { d.remove(); if (d.changed) route(); }},
    h("div", {}, h("div", {class: "row"}, h("h2", {}, name), h("button", {class: "round", "aria-label": "Close", onclick: () => d.close()}, icon("close"))), box));
  document.body.append(d); d.showModal(); d.box = box; return d;
}
const effort = n => n <= 4 ? "a" : n <= 7 ? "b" : "c";
const rpeRow = pick => [h("div", {class: "rpe", role: "group", "aria-label": "Effort from 1 to 10"}, [...Array(10)].map((_, i) => h("button", {class: effort(i + 1), onclick: pick(i + 1), "aria-label": `RPE ${i + 1}`}, String(i + 1)))),
  h("div", {class: "ends"}, h("span", {}, "Very easy"), h("span", {}, "All out"))];

function ring({value, unit, frac, from, to, big}) {
  const id = "g" + from + (big ? "l" : ""), C = 263.9, arc = frac > 0 && h("circle", {class: "arc", cx: 50, cy: 50, r: 42, stroke: `url(#${id})`, "stroke-dasharray": C, "stroke-dashoffset": C});
  const fill = () => arc.setAttribute("stroke-dashoffset", C * (1 - Math.min(1, frac)));
  if (arc) route.at === location.hash ? fill() : requestAnimationFrame(() => requestAnimationFrame(fill));  // draw once, not on every refresh
  return h("div", {class: "ring" + (big ? " l" : "")}, h("svg", {viewBox: "0 0 100 100", "aria-hidden": "true"},
    h("defs", {}, h("linearGradient", {id, x1: 0, y1: 0, x2: 1, y2: 1}, h("stop", {offset: 0, style: `stop-color:var(--${from})`}), h("stop", {offset: 1, style: `stop-color:var(--${to})`}))),
    h("circle", {class: "track", cx: 50, cy: 50, r: 42}), arc), h("b", {}, value ?? "–", unit && h("small", {}, unit)));
}
function shape(profile, small) {
  if (!profile || profile.length < 2) return null;  // one steady block has no shape worth drawing
  const lo = 55, hi = 106;
  return h("div", {class: "shape" + (small ? " small" : ""), "aria-hidden": "true"}, profile.map(([s, a, b]) => h("i", {class: a >= 86 ? "h" : "", style: `flex:${s};height:${Math.max(14, Math.min(100, 100 * ((a + b) / 2 - lo) / (hi - lo)))}%`})));
}

// ---------- Today
const HOME = {rings: ["Week, recovery and sleep", true], week: ["This week", true], race: ["Race countdown", true], body: ["HRV and resting heart rate", false], load: ["Fitness and effort", false]};
let home = {};
try { home = JSON.parse(localStorage.home || "{}"); } catch { /* a broken setting falls back to the default */ }
const shown = k => home[k] ?? HOME[k][1];

async function today() {
  const d = await api("today"), stop = d.mode === "stop", pain = d.mode === "pain", calm = stop || pain, w = d.week, r = d.recovery;
  const g = d.goal, mins = g && g.kind === "start", s = d.session, ran = mins ? w.minutes : w.km, planned = mins ? w.plan_minutes : w.plan, u = mins ? "min" : unit;  // g is null for the older plan without a goal
  sky(stop ? "stop" : pain || d.easy_only ? "watch" : "");
  if (d.mode === "new") return firstDay(d);
  const extra = !calm && (shown("body") || shown("load")) ? (await api("trends")).metrics : [];
  const main = d.reassess ? h("div", {class: "btn-row even"}, h("button", {class: "go", onclick: act(async () => { await api("do/reassess", {better: true}); go("chat"); })}, "It feels fine"), h("button", {class: "card-btn", onclick: act(async () => { await api("do/reassess", {better: false}); go("chat"); })}, "It still hurts"))
    : stop || pain ? h("button", {class: "go big", onclick: () => go("chat")}, stop ? "See what to do" : "Talk to your coach")
    : h("button", {class: "go big", onclick: doing("finish")}, "I finished my run");
  const rate = d.waiting && !calm && h("div", {class: "card"}, h("h3", {}, `Your ${d.waiting_title} is in`), p("s", "Rate it in one tap, or use the button above to tell me in a sentence."), rpeRow(n => doing("finish", {text: `RPE ${n}`})))
    || d.waiting && pain && h("div", {class: "card"}, h("h3", {}, `Your ${d.waiting_title} is in`), p("s", "How it felt still helps me, also while you rest."), h("div", {class: "btn-row"}, h("button", {onclick: doing("finish")}, "Tell me how it felt")));
  const sayTitle = d.link === "plan" ? "Your call" : stop ? "What happens now" : pain ? "While you rest" : "From your coach";
  const say = d.note && (d.link || !rate) && h(d.link ? "a" : "div", {class: "card say", href: d.link && "#" + d.link}, h("h3", {}, sayTitle === "From your coach" && mark(26), sayTitle), p("", d.note), d.link && h("span", {class: "arrow"}, icon("arrow")));
  const brief = g && s && s.feel, sub = brief ? d.sub.replace(s.intent, "").trim() : d.sub;  // purpose and feel get their own lines
  const rings = [["distance", ring({value: Math.round(ran), unit: u, frac: planned ? ran / planned : 0, from: "week1", to: "week2"}), "Week", planned > ran ? `of ${Math.round(planned)} ${u}` : "all done", " n", true],
    ["recovery", ring({value: r.score != null ? Math.round(r.score) : null, frac: (r.score || 0) / 100, from: "rec1", to: "rec2"}), "Recovery", r.label, "", r.score != null],
    ["sleep", ring({value: r.sleep_score ?? null, frac: (r.sleep_score || 0) / 100, from: "slp1", to: "slp2"}), "Sleep", r.sleep || "No data", " n", r.sleep || r.sleep_score != null]].filter(x => !g || x[5]);
  show(dateBar(d), cols([
    h("div", {class: "decide"}, s ? h("div", {class: "who"}, badge(s.kind), p("eyebrow", "Next session")) : calm && sign(stop ? "stop" : "leaf", stop ? "stop" : "rec2"), h("h1", {}, d.headline), sub && p("sub", sub), s && shape(s.profile)),
    brief && h("div", {class: "card brief"}, p("", s.note), s.steps.length > 1 && p("s n steps", stepLine(s)), p("s", s.feel), cueList(s)),
    stop && h("div", {class: "card"}, h("h3", {}, "Happening now, or getting worse?"), p("", "Call your local emergency number. Do the same if it comes back at rest.")),
    h("div", {style: "margin-top:20px"}, main), rate,
    d.missed.length > 0 && h("div", {class: "card"}, h("h3", {}, `You missed ${d.missed.length > 1 ? d.missed.length + " runs in the last week" : lower(d.missed[0])}.`), p("s", `That happens, and you don't have to catch up. ${d.answer || ""}`), d.said && p("s", `Why you run, in your words: “${d.said}”`), h("div", {class: "btn-row"}, h("button", {onclick: doing("missed")}, "Tell me what happened"))),
    d.next && nextUp(d.next, d.headline === d.next.title),
    !calm && shown("rings") && rings.length > 1 && h("div", {class: "rings", style: rings.length < 3 && `grid-template-columns:repeat(${rings.length},1fr)`}, rings.map(([key, pic, name, word, n]) => h("a", {href: "#trends/" + key}, pic, h("div", {class: "name"}, icon(METRIC[key]), name), h("div", {class: "word" + n}, word)))),
    say,
    !calm && r.label === "Watch" && p("card s", r.words),
    d.easy_only && !stop && h("div", {class: "card"}, h("h3", {}, `Easy running only until ${nice(d.easy_only.until)}`), p("s", d.easy_only.why)),
    pain && !d.reassess && h("div", {class: "card row"}, h("span", {class: "badge", style: "--c:var(--rec2)"}, icon("leaf")), h("div", {class: "grow"}, h("h3", {}, d.rest.left ? `${d.rest.left} rest day${d.rest.left > 1 ? "s" : ""} to go` : "Last rest day"), p("s", `I'll ask about the ${d.rest.where} after ${d.rest.until}.`))),
    g && !calm && lifeRow(),
    !stop && h("a", {class: "ask", href: "#chat"}, icon("chat"), "Ask your coach anything")], [
    g && !calm && shown("race") && goalCard(g, d.road),
    !calm && shown("week") && h("a", {class: "card", href: "#plan"}, h("div", {class: "row"}, h("h3", {}, "This week"), h("span", {class: "s n"}, planned > ran ? `${ran} of ${planned} ${u}` : `${ran} ${u}`)),
      h("div", {class: "week7"}, w.days.map(x => { const s = x.items.filter(i => i.kind !== "strength")[0]; return h("div", {class: [s ? "k-" + s.kind : "", s ? {done: "d", planned: "p"}[s.status] || "" : "", x.today ? "t" : ""].join(" "), title: s ? `${s.title}, ${s.status}` : "Rest"}, h("b", {}, s && (s.status === "done" ? icon("check") : s.status === "planned" && icon(KIND(s.kind)))), x.day); })),
      p("xs", g && g.starts ? `Your first week starts on ${longDay(g.starts)}.` : "A tick is done, a picture is still to come." + (mins ? "" : " Pink is a hard day."))),
    extra.length > 0 && h("div", {class: "tiles"}, extra.filter(m => shown("body") && ["hrv", "rhr"].includes(m.key) || shown("load") && ["fitness", "effort"].includes(m.key)).map(tile)),
    !g && !calm && shown("race") && d.race && h("a", {class: "card", href: "#plan/season"}, h("div", {class: "row"}, h("span", {class: "badge k-race"}, icon("flag")), h("div", {class: "grow"}, h("h3", {}, d.race.name), p("s", `${d.phase} phase`)), h("div", {class: "mid-n"}, d.race.days, h("small", {}, "days"))), d.road && road(d.road, true)),
    Object.entries(d.sync || {}).filter(([, v]) => !v.ok || v.note).map(([, v]) => p("card s", `${v.error || v.note}. Everything else still works.`)),
    !calm && h("div", {class: "group"}, fold("gear", "Edit this screen", p("s", "Show only what helps you. This is kept on this device."), Object.entries(HOME).map(([k, [label]]) => h("label", {class: "check"}, h("input", {type: "checkbox", checked: shown(k), onchange: e => { home[k] = e.target.checked; localStorage.home = JSON.stringify(home); route(); }}), g && k === "race" ? "Your goal" : label))))]));
}

const dateBar = d => h("div", {class: "top"}, mark(40, "narrow"), h("div", {class: "when grow"}, d.date.split(" ")[0], h("b", {}, d.date.split(" ").slice(1).join(" "))), round("gear", "Settings", "#settings"));
const lower = x => /^[A-Z][a-z]/.test(x) ? x[0].toLowerCase() + x.slice(1) : x;
const clock = x => x.replace(/min(\d+)s/, "min $1 s");
const stepLine = s => s.steps.map(y => y.reps ? `${y.reps} × ${y.rows.map(r => `${r.name} ${clock(r.time)}`).join(" / ")}` : `${y.name} ${clock(y.time)}`).join(" · ");
const cueList = s => s.cues && s.cues.length > 0 && h("ul", {class: "cues"}, s.cues.map(x => h("li", {}, x)));
async function welcome() {  // the very first screen: what this is, what it needs, and what stays private
  const s = await api("settings"), found = s.brains.filter(b => b.ready), linked = !!(s.sync.intervals && s.sync.intervals.ok), local = found.filter(b => ["claude", "codex"].includes(b.kind)).map(b => b.label);
  const item = (ic, a, b, on) => h("div", {class: "setup"}, h("span", {class: "badge", style: `--c:var(--${on ? "ok" : "blue"})`}, icon(on ? "check" : ic)), h("div", {class: "grow"}, h("h3", {}, a), p("s", b)));
  sky("");
  show(h("div", {class: "welcome"}, h("div", {class: "decide"}, scene(), mark(72), h("h1", {}, "A running coach that adapts to you."), p("sub", "RunHarness lives on your computer. Your AI does the talking, and the training rules keep it honest.")), cols([
    title("What it does"), h("div", {class: "card"}, item("plan", "Builds your plan", "From a first run to a marathon, or just to stay fit. Already in training? It carries on from where you are."), item("chat", "Listens after every run", "Say how it went in one sentence. You get a clear answer, and the next session changes if it needs to."),
      item("bolt", "Lets you decide", "Change any week or workout, by tapping or in chat. If something is risky, it says why, and you choose."), item("trends", "Shows how you're doing", "Your weeks, recovery and fitness, in plain words."))], [
    title("What you need"), h("div", {class: "card"}, item("spark", "An AI", local.length ? `Found on this computer: ${local.join(" and ")}.` : found.length ? "Ready." : "Claude Code or Codex with your own subscription, an API key, or a local model. You can add it later.", found.length > 0),
      item("link", "Intervals.icu, if you use it", linked ? "Connected." : "Free. It brings in your runs, and can send workouts to some watches. Without it, you add runs by hand or from a file.", linked), item("person", "To be 18 or older", "And healthy enough to run. It gives training advice, not medical advice.")),
    title("What stays private"), h("div", {class: "card"}, p("s", "Your data is kept on this computer, with no account and no cloud of ours. When you ask for coaching, what's needed for the answer goes to the AI you chose. Keys are kept in your system's keychain."))]),
    h("div", {class: "startbar"}, h("button", {class: "go big", onclick: () => { localStorage.welcomed = "1"; go("today"); if (location.hash === "#today") route(); }}, "Get started"))));
}
async function firstDay(d) {  // the first day opens with the question itself
  if (!localStorage.welcomed && location.hash !== "#welcome") { history.replaceState(null, "", "#welcome"); document.body.dataset.page = "welcome"; return welcome(); }
  const st = await api("start"), going = st.screen !== "goal";
  show(dateBar(d), cols([h("div", {class: "decide"}, h("h1", {}, going ? "Your plan is waiting." : d.headline), p("sub", going ? "Carry on where you stopped. Your answers are still here." : d.sub)),
    h("div", {style: "margin-top:20px"}, going ? h("a", {class: "btn go big", href: "#start"}, "Carry on") : goalBox(st))], [
    h("div", {class: "card"}, h("h3", {}, "Two things that help"), p("s", "Both are optional, and both can wait."), [["spark", "Choose your AI", "It explains your plan and answers questions. Claude Code, Codex, an API key or a local model.", "#settings", d.setup.brain], ["link", "Connect Intervals.icu", "It brings in your runs, so I ask less.", "#settings/connections", d.setup.runs]]
      .map(([i, a, b, href, done]) => h("a", {class: "setup", href}, h("span", {class: "badge", style: `--c:var(--${done ? "ok" : "blue"})`}, icon(done ? "check" : i)), h("div", {class: "grow"}, h("h3", {}, a), p("s", done ? "Done" : b)), !done && icon("next"))))]));
}
function goalCard(g, r) {  // the part of Today that fits the goal
  const week = g.week ? `Week ${g.week} of ${g.of}` : g.starts ? `${g.of} weeks` : g.days > 0 ? `${g.of}-week plan` : `All ${g.of} weeks are done`;
  if (g.show === "countdown") return h("a", {class: "card", href: "#plan/season"}, h("div", {class: "row"}, h("span", {class: "badge k-race"}, icon("flag")), h("div", {class: "grow"}, h("h3", {}, g.name || "Race day"), p("s", `${week} · ${g.phase} phase`)), h("div", {class: "mid-n"}, g.days, h("small", {}, g.days === 1 ? "day" : "days"))),
    r && road(r, true),
    g.range && h("div", {class: "next"}, h("p", {class: "s"}, "Expected on race day: ", h("b", {class: "n"}, g.range)), p("xs", rangeText(g))));
  if (g.show === "consistency") return h("a", {class: "card", href: "#plan/season"}, h("h3", {}, g.streak > 1 ? `${g.streak} weeks in a row` : g.streak ? "One good week" : "Two runs make a week count"), p("s", g.line + "."),
    g.weeks.length > 0 && [h("div", {class: "dots", role: "img", "aria-label": g.weeks.map(w => `${w.now ? "This week" : "Week of " + nice(w.week)}: ${w.done} of ${w.plan} runs`).join("; ")}, g.weeks.map(w => h("div", {class: w.now ? "now" : ""}, h("span", {}, [...Array(w.plan)].map((_, i) => h("i", {class: i >= w.plan - w.done ? "on" : ""}))), w.now ? "Now" : nice(w.week)))), p("xs", "One column is a week. A filled dot is a run you did.")]);
  return h("a", {class: "card", href: "#plan/season"}, h("div", {class: "row"}, h("h3", {}, week), h("span", {class: "s"}, g.phase)), r ? road(r, true) : stepBar(g.week || (g.starts ? 0 : g.of + 1), g.of), p("s", g.line + "."));
}
const newGoal = async body => { await api("start", {restart: true}); await api("start", body); go("start"); };
const nextUp = (n, bare) => h("div", {class: "card"}, !bare && [h("h3", {}, n.title), p("s", n.text)], h("div", {class: "choices", style: bare && "margin:0"}, n.options.map(o => h("button", {onclick: act(() => newGoal({pick: o.goal.kind, say: o.label}))}, o.label))));
const lifeRow = () => h("div", {class: "group"}, fold("spark", "Need a change?", h("div", {class: "quick"}, [["plan", "I missed a run", doing("missed")], ["heart", "Not feeling 100%", doing("unwell")], ["sun", "Holiday or busy week", () => awaySheet()], ["leaf", "Too easy", doing("too_easy")], ["hill", "Too hard", doing("too_hard")], ["bolt", "Just one workout", workoutSheet]].map(([ic, t, on]) => h("button", {onclick: on}, icon(ic), t)))));

// ---------- Sheets: small changes to a plan. Each one comes back as a before and after to approve
function changeSheet(name, text, fields, what, body) {
  const note = h("p", {class: "hint", role: "status"}), d = sheet(name, text && p("s", text), ...fields, note, h("button", {class: "go big", onclick: act(async () => {
    try { note.textContent = ""; const r = await api("do/" + what, body()); d.changed = true; d.querySelector("h2").textContent = "Before and after"; d.box.replaceChildren(proposal(r.proposal)); }
    catch (x) { const b = x.data && x.data.better; note.textContent = x.message + (b ? ` I'd rather do this: ${lower(b.label)}. ${b.why}` : ""); }
  })}, "Show me before and after"));
}
const dateField = (label, id, props) => [h("label", {for: id}, label), h("input", {type: "date", id, ...props})], val = id => $("#" + id).value;
function awaySheet() {
  let mode = "none"; const t = iso();
  changeSheet("Holiday or busy week", "I shape the weeks around it. Nothing gets added back later.", [h("div", {class: "two"}, h("div", {}, dateField("First day", "a-from", {min: t, value: t})), h("div", {}, dateField("Last day", "a-to", {min: t, value: shift(t, 6)}))),
    choose("away", "Running in that time", [["none", "No running"], ["easy", "Easy only"], ["normal", "Normal"]], mode, v => mode = v)], "away", () => ({from: val("a-from"), to: val("a-to"), mode}));
}
function workoutSheet() {
  let minutes = 30, state = "ok";
  sheet("Just one workout", p("s", "For today, whatever the plan says. It never gets harder than your day allows."), choose("w-min", "Time you have", [20, 30, 45, 60].map(n => [n, n + " min"]), minutes, v => minutes = v), choose("w-legs", "Your legs", [["tired", "Tired"], ["ok", "OK"], ["fresh", "Fresh"]], state, v => state = v),
    h("button", {class: "go big", onclick: act(async () => { await api("do/workout", {minutes, state}); go("chat"); })}, "Give me a workout"));
}
// The coach's warning: what can go wrong, what I'd do, and the runner's own decision
function riskSheet(a, better, anyway) {
  const d = sheet(a.title, h("div", {class: "risk"}, h("div", {class: "warned"}, h("span", {class: "badge", style: "--c:var(--warn)"}, icon("warn")), p("", a.why)), p("s", h("b", {}, "What could go wrong: "), a.risk), a.advice && p("s", h("b", {}, "What I'd do: "), a.advice)),
    h("div", {class: "stack"}, better && h("button", {class: "go big", onclick: act(better.on)}, better.label), h("button", {class: better ? "" : "card-btn", onclick: act(anyway)}, "Do it anyway"), h("button", {class: "plain", onclick: () => d.close()}, "Leave it as it is")));
  return d;
}
// One change by the runner: done, or first the risk and then their call
async function mine(what, body, more) {
  const r = await api("do/" + what, {...body, ...more});
  if (r.ask) { const b = r.ask.better; return riskSheet(r.ask, b && {label: b.label, on: () => mine(what, {...body, ...b})}, () => mine(what, body, {sure: true})); }
  document.querySelector("dialog[open]")?.close(); toast(r.text); await route();
}
const numField = (label, id, value, after, props) => h("div", {}, h("label", {for: id}, label), h("div", {class: "unit"}, h("input", {id, type: "number", inputmode: "decimal", step: "any", min: 0, value: value ?? "", "data-was": String(value ?? ""), ...props}), h("span", {class: "s"}, after)));
const numOf = id => { const v = parseFloat($("#" + id)?.value); return v > 0 ? v : null; };
function weekSheet(w) {
  const long = Math.max(0, ...w.days.flatMap(x => x.items).filter(s => s.kind === "long").map(s => s.km || 0));
  sheet(`${w.title}: your numbers`, p("s", "Easy runs and the long run stretch or shrink to fit. Hard sessions stay as they are."), h("div", {class: "two"}, numField("Distance in total", "w-km", w.km, unit), numField("Longest run", "w-long", long || "", unit)),
    h("button", {class: "go big", onclick: act(async () => { const km = numOf("w-km"), l = numOf("w-long"); if (!km) return toast("Type a distance first."); await mine("week_km", {week: w.week, km, ...(l && l !== long && {long: l})}); })}, "Change the week"));
}
const KINDS = [["easy", "Easy run"], ["long", "Long run"], ["recovery", "Recovery jog"], ["strides", "Easy with strides"], ["intervals", "Intervals"], ["sub_t", "Threshold"], ["tempo", "Tempo"], ["hills", "Hill repeats"], ["fartlek", "Fartlek"], ["tenk", "10K effort"], ["hm", "Half-marathon effort"], ["mp", "Marathon effort"], ["strength", "Strength"]];
const REPS = {intervals: [5, 3, 2], sub_t: [3, 8, 2], tempo: [2, 12, 3], hills: [8, .75, 1.5], fartlek: [8, 1, 1.5], tenk: [4, 5, 2], hm: [3, 10, 3], mp: [2, 15, 3], runwalk: [8, 1, 1.5]};
let starting = false;  // a plan for someone who starts running: run-walk comes first
function editSheet(s, date, free) {  // s: a session to change, or a date to add one. free: days to choose from
  let kind = s ? s.kind : starting ? "runwalk" : "easy", by = "minutes"; const box = h("div"), kinds = starting || s && s.kind === "runwalk" ? [["runwalk", "Run-walk"], ...KINDS] : KINDS;
  const draw = () => {
    if (kind === "strength") by = "minutes";
    const now = s && s.kind === kind, r = REPS[kind] && (now && s.shape && s.shape.reps ? [s.shape.reps, s.shape.work_min, s.shape.rest_min] : REPS[kind]);
    box.replaceChildren(...(r ? [h("div", {class: "two three"}, numField("Repeats", "e-reps", r[0], "×"), numField("Each one", "e-work", r[1], "min"), numField("Rest", "e-rest", r[2], "min")), p("xs", "A warm-up and a cool-down are added.")]
      : [kind !== "strength" && choose("e-by", "Go by", [["minutes", "Time"], ["km", "Distance"]], by, v => { by = v; draw(); }), numField("How long", "e-size", now ? s[by] : by === "km" ? "" : 40, by === "km" ? unit : "min")]).filter(Boolean));
  };
  draw();
  const body = () => ({...(s ? {id: s.id} : {date}), kind, ...(REPS[kind] ? {reps: numOf("e-reps"), work_min: numOf("e-work"), rest_min: numOf("e-rest") ?? 0} : {[by === "km" && kind !== "strength" ? "km" : "minutes"]: numOf("e-size")})});
  sheet(s ? `Change ${lower(s.title)}` : free ? "Add a session" : `Add to ${longDay(date).split(" ")[0]}`, free && [h("label", {for: "e-day"}, "Day"), h("select", {id: "e-day", onchange: e => date = e.target.value}, free.map(x => h("option", {value: x.date}, longDay(x.date))))], h("label", {for: "e-kind"}, "Kind of session"), h("select", {id: "e-kind", onchange: e => { kind = e.target.value; draw(); }}, kinds.map(([k, t]) => h("option", {value: k, selected: k === kind}, t))), box,
    h("div", {class: "stack"}, h("button", {class: "go big", onclick: act(() => mine("edit", body()))}, s ? "Save the change" : "Add it"), s && h("button", {class: "plain danger", onclick: act(() => mine("edit", {id: s.id, remove: true}))}, "Take it off the plan")));
}
const DIALS = {volume: ["Volume", ["Much less", "Less", "As planned", "More", "Much more"]], difficulty: ["Difficulty", ["Much easier", "Easier", "As planned", "Harder", "Much harder"]]};
const dialSet = (now, turn) => h("div", {class: "dials"}, Object.entries(DIALS).map(([k, [name, words]]) => choose("dial-" + k, name, words.map((w, i) => [i - 2, w]), now[k] || 0, v => turn(k, v))));
const PLAN_ICON = {"Weekly distance": "road", "Running days": "plan", "Volume and difficulty": "gear", "Race day": "flag", "Add a smaller race": "target", "Time on a normal day": "clock", "Likes, terrain and strength": "hill", "Holiday or busy week": "sun"};
function planSheet(d) {  // everything about a plan that can change, one tap each
  const race = d.goal.kind === "race", t = d.today, flex = !["start", "recover"].includes(d.goal.kind), top = [d.season.filter(x => !x.race && x.week >= d.today), d.season.filter(x => !x.race)].find(x => x.length) || [], most = k => Math.round(Math.max(0, ...top.map(x => x[k] || 0))) || "";
  const goPeak = async more => { const b = {km: numOf("p-km"), long: numOf("p-long")}, run = async m => { const r = await api("do/peak", {...b, ...m}); if (r.ask) return riskSheet(r.ask, {label: "Take the safe version", on: () => run({safe: true})}, () => run({sure: true})); const s = sheet("Before and after", proposal(r.proposal)); s.changed = true; }; await run(more); };
  const items = [flex && ["Weekly distance", `Builds up to ${d.peak.km || most("km")} ${unit}, longest run ${d.peak.long || most("long_km")} ${unit}`, () => sheet("Weekly distance", p("s", "What the plan builds up to. I get you there step by step."), h("div", {class: "two"}, numField("Biggest week", "p-km", d.peak.km || most("km"), unit), numField("Longest run", "p-long", d.peak.long || most("long_km"), unit)), h("button", {class: "go big", onclick: act(() => goPeak())}, "Show me before and after"))],
    ["Running days", d.days.join(", "), () => { const x = dayPlan(d.days, d.long_day, d.goal.kind === "start"); changeSheet("Running days", "From next week.", x.el, "days", x.value); }],
    ["Volume and difficulty", "More or less, easier or harder", () => { const now = {...d.dials}; changeSheet("Volume and difficulty", "Small steps inside the safe limits. For an exact number, use Weekly distance.", [dialSet(now, (k, v) => now[k] = v)], "dials", () => ({dials: now})); }],
    race && ["Race day", d.race ? longDay(d.race.date) : "", () => changeSheet("Race day", "At least a week from now.", dateField("New date", "r-date", {min: shift(t, 7), value: d.race && d.race.date}), "race_date", () => ({date: val("r-date")}))],
    race && ["Add a smaller race", "On the way to the big one", () => { let km = 10; changeSheet("Add a smaller race", "At least 10 days before your main race. That week gets lighter.", [choose("t-km", "Distance", [[5, "5K"], [10, "10K"], [21.1, "Half"]], km, v => km = v), dateField("Day", "t-date", {min: shift(t, 3)}), h("label", {for: "t-name"}, "Name, if it has one"), h("input", {id: "t-name", maxlength: 60})], "tuneup", () => ({km, date: val("t-date"), name: val("t-name").trim()})); }],
    d.goal.kind !== "recover" && ["Time on a normal day", d.max_min ? `${d.max_min} min` : "No limit", () => { let m = d.max_min; changeSheet("Time on a normal day", "One run a week can take longer.", [choose("p-min", "At most", [[30, "30 min"], [45, "45 min"], [60, "1 h"], [90, "1 h 30"], [null, "No limit"]], m, v => m = v)], "prefs", () => ({max_min: m})); }],
    flex && ["Likes, terrain and strength", "What to leave out, and where you run", () => { const off = new Set(d.avoid), gym = new Set(d.strength_days); let land = d.terrain || "", lvl = d.level; const kinds = [["Intervals", ["intervals", "tenk"]], ["Threshold", ["sub_t"]], ["Tempo", ["tempo"]], ["Hills", ["hills"]], ["Fartlek", ["fartlek"]]];
      changeSheet("Likes, terrain and strength", "", [h("label", {}, "Leave these out"), h("div", {class: "btn-row chips"}, kinds.map(([n, ks]) => h("button", {type: "button", class: ks.every(k => off.has(k)) ? "go" : "", "aria-pressed": String(ks.every(k => off.has(k))), onclick: e => { const on = !ks.every(k => off.has(k)); ks.forEach(k => on ? off.add(k) : off.delete(k)); e.currentTarget.classList.toggle("go", on); e.currentTarget.setAttribute("aria-pressed", on); }}, n))),
        choose("p-land", "Mostly on", [["", "Mixed"], ["flat", "Flat"], ["trail", "Trail"], ["treadmill", "Treadmill"]], land, v => land = v), h("label", {}, "Strength days"), dayRow(gym), choose("p-lvl", "Running for", [["new", "Under a year"], ["regular", "1 to 3 years"], ["experienced", "Longer"]], lvl, v => lvl = v)], "prefs", () => ({avoid: [...off], terrain: land, strength_days: inWeek(gym), level: lvl})); }],
    ["Holiday or busy week", "No running, or easy only", awaySheet]].filter(Boolean);
  sheet("Change my plan", h("div", {class: "choices"}, items.map(([a, b, on]) => h("button", {onclick: on}, icon(PLAN_ICON[a]), h("span", {class: "grow"}, a, h("small", {}, b)), icon("next")))));
}

// ---------- Start: one question at a time, then the plan, before anything is saved
let typed = "", turning = false, dialTimer;
async function tell(body, keep) {
  if (tell.on) return;
  tell.on = true; view.classList.add("wait"); typed = keep || body.say || body.answer || "";
  const slow = setTimeout(() => toast("One moment."), 1200);
  try { const d = await api("start", body); view.classList.remove("wait"); if (location.hash === "#start") drawStart(d); else if (body.units) await route(); else go("start"); }
  catch (x) { toast(x.message); } finally { clearTimeout(slow); tell.on = false; view.classList.remove("wait"); }
}
const start = async () => drawStart(await api("start"));
const GOAL_ICON = {start: "run", race: "flag", general: "bolt", maintain: "leaf", comeback: "back", recover: "moon"};
function goalBox(d) {
  const text = () => (view.querySelector(".saybox textarea").value || "").trim();
  return [sayBox({placeholder: d.examples[0], "aria-label": "What you want from running, in your own words", value: (Array.isArray(typed) ? "" : typed) || d.said || ""}, () => text() && tell({say: text()})),
    d.hint && h("p", {class: "hint", role: "status"}, d.hint),
    h("div", {class: "goals"}, d.goals.map(x => h("button", {class: "card", onclick: () => tell({pick: x.kind, ...(text() && {say: text()})})}, h("span", {class: "badge g-" + x.kind}, icon(GOAL_ICON[x.kind] || "run")), h("b", {}, x.label), h("span", {class: "xs"}, x.text)))),
    choose("units", "Distances in", [["km", "km"], ["mi", "miles"]], d.units, v => tell({units: v}, text()))];
}
function question(d) {
  const q = d.question, reply = answer => tell({answer}), again = d.hint && !Array.isArray(typed) ? typed : "", named = {"aria-label": q.text};
  const chips = q.chips.length > 0 && h("div", {class: "choices"}, q.chips.map(c => h("button", {onclick: () => reply(c)}, c)));
  const box = q.placeholder && sayBox({placeholder: q.placeholder, value: again, ...named}, v => v.trim() && reply(v.trim())), next = (on, text) => h("button", {class: "go big", onclick: on}, text || "Continue");
  if (q.ui === "number") { const word = d.units === "mi" ? "miles" : "km"; return [chips, sayBox({placeholder: q.placeholder || "Or a number", value: again.replace(/ (miles|km)$/, ""), ...named}, v => v.trim() && reply(/^\d+([.,]\d+)?$/.test(v.trim()) ? `${v.trim().replace(",", ".")} ${word}` : v.trim()), word)]; }
  if (q.ui === "date") {
    const t = iso(), past = q.key === "race_done", min = past ? shift(t, -60) : shift(t, 7), mid = q.month && q.month + "-15", sunday = mid && shift(mid, (7 - new Date(mid + "T12:00").getDay()) % 7);
    const i = h("input", {type: "date", min, max: past ? t : shift(t, 550), value: sunday >= min ? sunday : "", ...named, oninput: () => name()}), b = next(() => i.value && reply(i.value)), name = () => { b.disabled = !i.value; b.textContent = i.value ? `${longDay(i.value)} ${i.value.slice(0, 4)}` : "Pick a day"; };
    name(); return [i, b];
  }
  if (q.ui === "past") {
    const rows = (d.hint && Array.isArray(typed) ? typed : q.past).map((x, i) => ({week: x.week, el: h("div", {class: "past"}, h("span", {}, i < q.past.length - 1 && h("small", {class: "xs"}, "Week of"), i < q.past.length - 1 ? nice(x.week) : "Last week"), [["km", "Distance"], ["long", "Longest run"]].map(([k, t]) => h("div", {class: "unit"}, h("input", {type: "number", inputmode: "decimal", step: "any", min: 0, "aria-label": `${t}, week of ${nice(x.week)}`, value: x[k] || "", "data-k": k}), h("span", {class: "s"}, d.units))))}));
    const read = (r, k) => parseFloat(r.el.querySelector(`[data-k=${k}]`).value) || 0;
    return [p("s quietly", q.linked ? "This is what I see in Intervals.icu." + (q.missing ? ` ${q.missing}, so add those yourself.` : "") : q.told || "No runs are connected yet, so type them in. "), !q.linked && h("a", {class: "btn plain quietly", href: "#settings/connections"}, "Or connect Intervals.icu first", icon("arrow")),
      h("div", {class: "card pasts"}, h("div", {class: "past xs"}, h("span"), h("span", {}, "In total"), h("span", {}, "Longest run")), rows.map(r => r.el)), next(() => { const past = rows.map(r => ({week: r.week, km: read(r, "km"), long: read(r, "long")})); return tell({past}, past); })];
  }
  if (q.ui === "days") {
    if (q.long) { const x = dayPlan(q.days, null); return [x.el, next(() => tell(x.value()))]; }
    const on = new Set(q.days); return [dayRow(on), next(() => tell({days: inWeek(on)}))];
  }
  if (q.ui === "multi") {
    const on = new Set(), i = typeBox({placeholder: q.placeholder, value: again, ...named}, () => done()), done = () => reply([...q.chips.filter(c => on.has(c)), i.value.trim()].filter(Boolean).join(", "));
    return [h("div", {class: "choices"}, q.chips.map(c => h("button", {"aria-pressed": "false", onclick: e => { on.has(c) ? on.delete(c) : on.add(c); e.currentTarget.setAttribute("aria-pressed", on.has(c)); }}, c, icon("check")))), h("div", {class: "saybox"}, i), next(done)];
  }
  return [chips, box];
}
function preview(d) {
  const v = d.plan, mins = v.metric === "minutes", seen = new Set(), dials = {...v.dials};
  const turn = (k, value) => { dials[k] = value; turning = true; clearTimeout(dialTimer); dialTimer = setTimeout(async () => {
    const sent = JSON.stringify(dials);
    try { const r = await api("start", {dials}); if (sent !== JSON.stringify(dials) || location.hash !== "#start") return; turning = false; drawStart(r); } catch (x) { turning = false; toast(x.message); }
  }, 350); };
  const item = s => { const told = seen.has(s.title); seen.add(s.title); return h("div", {class: "tw" + (s.hard ? " hard" : "")}, h("div", {class: "row k-" + s.kind}, icon(KIND(s.kind)), h("b", {class: "grow"}, s.title), !mins && s.km > 0 && h("span", {class: "s n"}, `${s.km} ${unit}`)), !told && [s.purpose && p("s", s.purpose), s.feel && p("xs", s.feel)]); };
  return [d.plan.note ? h("div", {class: "card say"}, h("h3", {}, mark(26), "From your coach"), p("", v.note)) : d.busy && !v.kept && h("div", {class: "card"}, p("think", "Your coach is looking it over.")), cols([
    title("Why it looks like this"), h("div", {class: "card why"}, v.why.map(x => p("", x))),
    v.told && [title("What you told me"), h("div", {class: "card"}, p("", `“${v.told.words}”`), v.told.used.length > 0 && p("s", `In the plan: ${v.told.used.join(". ")}.`), p("s", "Your coach remembers your words. Only what's listed as in the plan changes the sessions, so tell me in chat if something is missing."))],
    v.answer && [title("When something gets in the way"), h("div", {class: "card"}, p("", v.answer))],
    title("A typical week", amount(v.typical, mins)), h("div", {class: "card typical"}, v.typical.days.map(x => h("div", {class: x.items.length ? "" : "rest"}, h("span", {class: "s"}, x.day), h("div", {}, x.items.length ? x.items.map(item) : "Rest"))))], [
    title(v.rolling ? "Four weeks at a time" : `${v.weeks.length} weeks`, `from ${v.starts}`), h("div", {class: "card m-distance"}, weekBars(v.weeks, mins),
      h("dl", {class: "stats duo"}, stat("Longest run", mins ? `${Math.round(v.longest.minutes)} min` : `${v.longest.km} ${unit}`, `in week ${v.longest.week}`), stat("Biggest week", amount(v.biggest, mins), `week ${v.biggest.week}`)), v.rolling && p("s", "Then I look at what you really ran, and plan the next four.")),
    v.range && h("div", {class: "card"}, p("s", "Expected on race day"), h("div", {class: "mid-n"}, v.range.text), p("s", rangeText(v.range))),
    v.before_after && v.before_after.length > 0 && h("div", {class: "card prop"}, h("h3", {}, "Before and after"), baRows(v.before_after)),
    v.kept && p("xs quietly", v.kept),
    h("div", {class: "card"}, h("h3", {}, "Make it yours"), !mins && v.line.indexOf("Recover") !== 0 && [h("div", {class: "two"}, numField("Biggest week", "s-km", Math.round(v.peak.km), unit), numField("Longest run", "s-long", Math.round(v.peak.long_km), unit)), h("div", {class: "btn-row"}, h("button", {onclick: () => tell({peak: {km: numOf("s-km"), long: numOf("s-long")}})}, "Use my numbers"))], dialSet(dials, turn), h("p", {class: "hint", role: "status"}, d.hint || ""))]),
    h("div", {class: "startbar"}, h("button", {class: "go big", onclick: act(async () => { await api("start", {accept: true}); go("today"); })}, "Start this plan"))];
}
const ASK_ICON = {distance: "road", date: "plan", training: "run", health: "heart", can_run: "clock", level: "trends", aim: "target", best: "clock", focus: "target", cause: "back", cleared: "shield", weeks_off: "moon", max_min: "clock", days: "plan", km: "road", before_km: "road", past: "log", extras: "chat", strength_days: "dumb", race_done: "flag", block: "hill", why: "sun"};
function drawStart(d) {
  if (d.screen === "stop") return go("today");
  clearTimeout(timer);
  const q = d.question, at = d.screen + (q ? q.key : ""), again = view.querySelector(".start")?.dataset.at === at, focus = again && document.activeElement.id, dial = () => view.querySelector(".dials"), y = again && dial()?.getBoundingClientRect().top;
  const leave = act(async () => { if (d.switch) await api("start", {cancel: true}); typed = ""; go(d.switch ? "plan" : "today"); }), back = h("button", {class: "round", "aria-label": "Back", onclick: () => tell({back: true})}, icon("back"));
  const head = (big, ...text) => h("div", {class: "decide"}, h("h1", {tabindex: -1}, big), ...text), c = d.clearance, n = d.declined;
  const body = q ? [d.line && h("div", {class: "quiet"}, p("s", d.line), h("button", {class: "plain", onclick: () => tell({restart: true, keep: true})}, "Not right?")), sign(ASK_ICON[q.key] || "chat", "blue"), head(q.text, q.help && p("sub", q.help)), h("p", {class: "hint", role: "status"}, d.hint || ""), question(d)]
    : c ? [sign("shield", "warn"), head(c.title), h("div", {class: "card"}, p("", c.text)), h("div", {class: "btn-row"}, c.can_continue && h("button", {class: "go", onclick: () => tell({cleared: true})}, "I've been cleared by a professional"), h("button", {class: "card-btn", onclick: () => tell({back: true})}, "Go back"))]
    : n ? [sign(n.can ? "warn" : "shield", "warn"), head(n.can ? "This one carries a risk." : "I wouldn't do that.", p("sub", n.why)), n.training && h("div", {class: "card"}, h("h3", {}, "Already training for it?"), p("s", "Tell me what you've been running, and I carry on from there."), h("div", {class: "btn-row"}, h("button", {class: "go", onclick: () => tell({choose: "training"})}, "Yes, count my training"))), n.risk && h("div", {class: "card"}, p("s", "What could go wrong"), p("", n.risk)), n.better && h("div", {class: "card"}, p("s", "What I'd do instead"), h("h2", {}, n.better.label), p("", n.better.why), h("button", {class: "go big", onclick: () => tell({choose: "better"})}, "Let's do that")),
        n.other && h("div", {class: "quiet other"}, h("div", {}, h("b", {}, n.other.label), p("s", n.other.why)), h("button", {class: "card-btn", onclick: () => tell({choose: "other"})}, "Choose this")), h("div", {class: "btn-row"}, n.can && h("button", {class: "card-btn", onclick: () => { const s = sheet("Keep your goal anyway?", h("div", {class: "risk"}, p("", n.goal + "."), p("s", n.risk), p("s", "It's your body and your call. I'll still build it in steps your body can take, and you see the whole plan before you start.")), h("div", {class: "stack"}, h("button", {class: "go big", onclick: () => { s.close(); tell({choose: "anyway"}); }}, "Yes, keep my goal"), h("button", {onclick: () => s.close()}, "Let me think"))); }}, "Keep my goal anyway"), h("button", {class: "plain", onclick: () => tell({back: true})}, "Back"))]
    : d.plan ? [head(d.plan.line), preview(d)]
    : [head("What do you want from running?", p("sub", d.switch ? "Your history stays. You'll see before and after." : "Say it in your own words. A few short questions, and you get a plan with the reason for it.")), h("div", {style: "margin-top:20px"}, goalBox(d)), d.switch && h("div", {class: "btn-row"}, h("button", {class: "card-btn", onclick: leave}, "Cancel"))];
  sky(c && c.can_continue ? "watch" : "");
  show(h("div", {class: "start" + (d.plan ? "" : " one"), "data-at": at}, h("div", {class: "top"}, d.back ? back : h("span"), q ? h("div", {class: "grow"}, h("span", {class: "xs"}, `Question ${d.step[0]} of ${d.step[1]}`), stepBar(...d.step)) : null, h("button", {class: "round", "aria-label": d.switch ? "Cancel and keep my plan" : "Close", onclick: leave}, icon("close"))), body));
  if (d.plan && d.plan.ask) { const a = d.plan.ask; let chosen = false; const s = riskSheet(a, {label: "Take the safe version", on: () => { chosen = true; s.close(); return tell({peak: a.safe.km && a.safe.long ? a.safe : {km: a.safe.km || a.km, long: a.safe.long || a.long}}); }}, () => { chosen = true; s.close(); return tell({peak: {km: a.km, long: a.long, sure: true}}); }); s.addEventListener("close", () => chosen || api("start", {peak: false})); }
  if (!again) { scrollTo(0, 0); view.querySelector("h1").focus({preventScroll: true}); }
  else { if (y != null && scrollY) scrollBy(0, dial().getBoundingClientRect().top - y); if (focus) document.getElementById(focus)?.focus({preventScroll: true}); }
  if (d.plan && (d.busy || !again && !d.plan.note && !d.plan.kept)) timer = setTimeout(watchStart, 1500);
}
async function watchStart() {  // the coach may still be reading the plan. Nothing polls once it is done
  let d; try { d = await api("start"); } catch { timer = setTimeout(watchStart, 5000); return; }
  if (location.hash !== "#start") return;
  if (d.busy || turning) { timer = setTimeout(watchStart, 1500); return; }
  const mine = ["s-km", "s-long"].map(i => document.getElementById(i)).filter(e => e && e.value !== e.dataset.was);
  drawStart(d);  // always the plan that "Start this plan" would save. Numbers being typed are put back
  for (const e of mine) { const n = document.getElementById(e.id); if (n) n.value = e.value; }
}

// ---------- Chat
let last = 0, timer, lastAsk = null;
async function chat() {
  last = 0; lastAsk = null;
  const box = h("div", {class: "msgs", id: "msgs", "aria-live": "polite"}), quick = h("div", {id: "quick"});
  const input = typeBox({placeholder: "Type anything", "aria-label": "Message to your coach"}, () => send());
  const send = async text => {
    text = (text ?? input.value).trim(); if (!text) return;
    try { await api("chat/send", {text}); input.value = ""; input.style.height = ""; quick.replaceChildren(); poll(); } catch (e) { toast(e.message); }
  };
  show(h("div", {class: "top chat-top"}, round("close", "Close chat", "#today"), h("h1", {}, "Coach"), round("gear", "Settings", "#settings")), box,
    h("div", {class: "composer"}, h("div", {}, quick, h("form", {onsubmit: e => { e.preventDefault(); send(); }}, input, h("button", {class: "go", "aria-label": "Send"}, icon("up"))))));
  chat.send = send; await poll();
}
async function poll() {
  clearTimeout(timer);
  if (location.hash !== "#chat") return;
  let d; try { d = await api("chat?after=" + last); } catch (e) { toast(e.message); timer = setTimeout(poll, 5000); return; }
  const box = $("#msgs"); if (!box) return;
  sky(d.hold ? "stop" : "");
  box.querySelector(".think")?.remove();
  let first = null;
  for (const m of d.messages) { const e = message(m, d); box.append(e); if (m.role === "coach") first = e; last = m.id; lastAsk = m; }
  if (last) box.querySelector(".hello")?.remove();
  else if (!box.childNodes.length) box.append(h("div", {class: "hello"}, mark(72), h("h2", {}, "What's on your mind?"), p("", "Tell me about a run, ask a question, or start with one of these.")));
  if (d.busy) box.append(p("think", d.busy));
  quickRow(d);
  if (d.messages.length || d.busy) {  // go to the end, but never past the first line of the newest answer
    const end = document.body.scrollHeight - innerHeight, top = first ? first.getBoundingClientRect().top + scrollY - 96 : end;
    scrollTo(0, Math.min(end, top));
  }
  timer = d.busy ? setTimeout(poll, 900) : null;  // nothing polls while nothing is happening
}
function quickRow(d) {
  const q = $("#quick"), m = lastAsk && lastAsk.role === "coach" ? lastAsk.meta : {}, send = t => () => chat.send(t), run = (name, body) => act(async () => { await api("do/" + name, body); poll(); });
  const row = (...kids) => q.replaceChildren(h("div", {class: "quick"}, ...kids));
  if (d.busy) return q.replaceChildren();
  if (d.hold) return row(h("button", {onclick: run("lift", {how: "doctor"})}, "A doctor has cleared me"), h("button", {onclick: run("lift", {how: "not_a_symptom"})}, "I wasn't describing a symptom"));
  if (m.kind === "error" && d.retry) return row(h("button", {class: "go", onclick: run("retry")}, "Try again"), h("a", {class: "btn", href: "#settings"}, "Switch brain"));
  if (m.kind === "ask" && d.flow) {
    if (m.ui === "days") return q.replaceChildren(dayPicker(m.chips || []));
    if (m.ui === "date") { const i = h("input", {type: "date", "aria-label": "Date"}); return row(i, h("button", {onclick: () => i.value && chat.send(i.value)}, "Use this date")); }
    return q.replaceChildren(...[m.ui === "rpe" && rpeRow(n => send(`RPE ${n}`)), (m.chips || []).length && h("div", {class: "quick"}, m.chips.map(c => h("button", {onclick: send(c)}, c)))].flat().filter(Boolean));
  }
  if (d.flow) return q.replaceChildren();
  row(h("button", {onclick: run("finish")}, "Just ran"), h("button", {onclick: run("review")}, "Weekly review"), h("button", {onclick: () => { const i = $(".composer textarea"); i.value = "I missed "; i.focus(); }}, "Missed one"));
}
function dayPicker(extra) {
  const on = new Set();
  return h("div", {}, dayRow(on), h("div", {class: "quick"}, h("button", {class: "go", onclick: () => on.size && chat.send(inWeek(on).join(", "))}, "Done"), extra.map(x => h("button", {onclick: () => chat.send(x)}, x))));
}
function message(m) {
  const k = m.meta.kind;
  if (m.role === "me") return h("div", {class: "me"}, m.text);
  if (k === "stop") return stopbox(m.text);
  if (k === "debrief" && m.run) return h("div", {class: "coach"}, h("div", {class: "card"}, debrief(m.run.debrief, null, m.run), h("a", {class: "btn plain", href: "#run/" + m.run.id}, "See the run", icon("arrow"))), m.proposal && proposal({...m.proposal, reason: ""}));
  if (k === "review" && m.review) return h("div", {class: "coach"}, h("div", {class: "card"}, review(m.review)), m.proposal && proposal({...m.proposal, reason: m.proposal.reason === m.review.next_week ? "" : m.proposal.reason}));
  const cal = m.meta.calendar_question && h("div", {class: "btn-row"}, h("button", {class: "go", onclick: act(async () => { await api("settings", {calendar_ok: true}); const r = await api("do/push"); toast(r.problems.length ? r.problems[0] : "Written to your calendar and checked."); })}, "Write to my calendar"), h("button", {onclick: e => { e.currentTarget.parentNode.remove(); }}, "Not now"));
  return h("div", {class: "coach" + (k === "error" ? " err" : "")}, m.text, m.proposal && proposal(m.proposal), cal,
    m.meta.start && h("div", {class: "btn-row"}, h("button", {class: "go", onclick: act(() => newGoal({say: m.meta.start}))}, "Set up the new goal")),
    m.meta.note && p("tag", m.meta.note), (m.meta.citations || []).map(c => h("blockquote", {class: "card s"}, `“${c.quote}”\n${c.source}`)));
}
const stopbox = (text, cls) => { const [a, ...rest] = text.split("\n\n"); return h("div", {class: "stopbox " + (cls || ""), role: "alert"}, h("h2", {}, a), rest.map(t => p("", t))); };
const stopCard = s => s && h("div", {style: "margin-top:14px"}, stopbox(s.title + "\n\n" + s.text, s.kind === "pain" ? "pain" : ""));
const flagLine = f => p("flagline " + f.level, h("b", {}, f.title + ". "), f.evidence);
const stat = (k, v, unit) => v != null && v !== false && h("div", {}, h("dt", {}, k), h("dd", {}, v, unit && h("small", {class: "xs"}, " " + unit)));
function debrief(d, prop, run) {
  if (!d) return null;
  if (d.stop) return stopbox(d.evidence);
  const n = d.next_session, did = d.decision && d.decision.text, main = (d.flags || []).find(f => ["act", "stop", "block"].includes(f.level)) || (d.flags || []).find(f => f.level === "warn");
  return h("div", {class: "debrief"}, h("h2", {}, d.headline), run && h("dl", {class: "stats", style: "margin:4px 0 14px"}, stat("Distance", run.km, unit), stat("Average HR", run.avg_hr), stat("Effort", run.feedback.rpe, "of 10")),
    p("", d.evidence), p("", d.meaning), main && (d.flag_note ? p("flagline " + main.level, d.flag_note) : flagLine(main)),
    d.next && h("div", {class: "next"}, h("h3", {}, did ? "What changes" : "Next"), p("", d.next)), prop && proposal({...prop, reason: ""}), !prop && n && did && p("s", `Next run: ${n.day}, ${n.title}.`));
}
const review = r => h("div", {class: "debrief"}, h("h2", {}, r.verdict + "."), p("", h("b", {}, r.headline)), p("", r.evidence), p("", r.meaning), h("div", {class: "flags"}, (r.flags || []).filter(f => f.level !== "info").slice(0, 2).map(flagLine)), h("div", {class: "next"}, h("h3", {}, "Next week"), p("", r.next_week)));

// ---------- Proposals
function proposal(x) {
  const card = h("div", {class: "card prop"});
  const decide = what => act(async () => {
    const r = await api(`proposal/${x.id}/${what}`);
    const box = card.closest("dialog"); if (box) { box.changed = true; box.close(); }
    if (location.hash === "#chat") { x.status = what !== "reject" ? "approved" : "rejected"; card.replaceWith(proposal(x)); poll(); }
    else { toast(what !== "reject" ? "Done." : "Okay, your plan stays as it was."); if (!box) await route(); }
    if ((r.calendar_question || r.ask) && location.hash !== "#chat") go("chat");
  });
  const same = c => c.before && c.after && c.before.title === c.after.title && c.before.date === c.after.date;
  const state = {approved: ["Approved", "ok"], rejected: ["You said no", ""], replaced: ["Replaced by a newer proposal", ""], blocked: ["Goes past your limits", "bad"]}[x.status];
  card.append(...[h("h3", {}, x.title), x.summary && p("s n", minus(x.summary)), x.reason && p("s", minus(x.reason))].filter(Boolean));
  const days = x.changes.map(c => {
    const moved = c.after && c.before && c.after.date !== c.before.date;
    return h("div", {class: "ba"}, h("span", {class: "xs"}, x.kind === "plan" ? [c.day.slice(0, 3), h("br"), nice(c.date).replace(/ \d{4}$/, "")] : c.day.slice(0, 3)), h("div", {}, same(c) ? p("same", c.after.title + " (no change)") : [c.before && p("was", c.before.title), p("now", c.after ? c.after.title + (moved ? `, ${c.after.day}` : "") : ["week", "plan"].includes(x.kind) ? "Rest" : "Full rest"), x.kind === "pain" && c.after && p("xs", c.after.note)]));
  });
  if (x.kind === "plan") {  // the few rows that matter first, the weeks and days behind one tap
    const mins = (x.rows || []).some(r => / min$/.test(r[2])), more = h("details", {class: "more"}, h("summary", {}, "See the weeks and days", icon("next")), (x.weeks || []).length > 1 && h("div", {class: "m-distance"}, weekBars(x.weeks, mins)), days);
    card.append(...[baRows(x.rows), !(x.rows || []).length && p("s", "The totals stay the same. Only the days below change."), (days.length > 0 || (x.weeks || []).length > 1) && more].flat().filter(Boolean));
    if (!(x.rows || []).length) more.open = true;
  } else card.append(...days, ...baRows(x.rows));
  card.append(...(x.flags || []).filter(f => f.level !== "info" && x.kind !== "pain").map(flagLine));
  if (x.status === "pending") card.append(h("div", {class: "btn-row even"}, h("button", {class: x.risk ? "" : "go", onclick: decide("approve")}, x.risk ? "Do it anyway" : "Approve"), h("button", {onclick: decide("reject")}, x.risk ? "Leave my plan" : "Reject")));
  else if (state) { card.append(p("tag " + state[1], state[0])); if (x.status === "blocked") card.append(h("div", {class: "btn-row"}, h("button", {onclick: decide("reject")}, "Leave my plan"), x.kind === "week" && h("button", {class: "plain", onclick: decide("anyway")}, "Do it anyway"))); }
  return card;
}

// ---------- Plan
const step = s => h("div", {class: "step" + (s.hard ? " h" : "")}, h("div", {}, s.name, h("span", {class: "xs"}, " " + clock(s.time))), h("span", {class: "s n"}, s.hr));
let drag = null;  // the session on its way to another day
const canMove = (s, today) => s.status === "planned" && !s.off && s.kind !== "race" && s.date >= today;
const dragging = s => ({draggable: "true", ondragstart: e => { drag = s; e.dataTransfer.setData("text/plain", s.title); e.dataTransfer.effectAllowed = "move"; }, ondragend: () => { drag = null; document.querySelectorAll(".drop").forEach(x => x.classList.remove("drop")); }});
const dropping = (date, today) => date >= today ? {ondragover: e => { if (drag && drag.date !== date) { e.preventDefault(); e.currentTarget.classList.add("drop"); } }, ondragleave: e => { if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.classList.remove("drop"); },
  ondrop: act(async e => { e.preventDefault(); e.currentTarget.classList.remove("drop"); if (drag) await move(drag, date); })} : {};
async function move(s, date, sure) {
  const r = await api("do/move", {id: s.id, to: date, sure: !!sure}), to = (label, d, ok, cls) => h("button", {class: cls, onclick: act(() => move(s, d, ok))}, label);
  document.querySelector("dialog[open]")?.close();
  if (r.ok) { if (r.text) toast(r.text); await route(); return document.querySelector(`#day${date} summary`)?.focus({preventScroll: true}); }
  if (!r.warn) return toast(r.why);
  const d = sheet(`${s.title} on ${longDay(date).split(" ")[0]}`, p("flagline warn", r.warn), h("div", {class: "stack"}, r.better && to(`Move to ${r.better.day} instead`, r.better.date, false, "go big"), r.can_force && to("Move it anyway", date, true, ""), h("button", {onclick: () => d.close()}, "Leave it where it is")));
}
function moveSheet(s, days, today) {
  const there = x => x.items.find(i => i.kind !== "strength" && i.status !== "missed"), other = h("input", {type: "date", id: "m-date", min: today, max: shift(today, 60)});
  sheet(`Move ${lower(s.title)}`, h("div", {class: "choices"}, days.filter(x => x.date >= today && x.date !== s.date).map(x => h("button", {onclick: act(() => move(s, x.date))}, h("span", {}, `${x.day} ${x.num}`, h("small", {}, there(x) ? `Swaps with ${lower(there(x).title)}` : "Free")), icon("next")))),
    h("label", {for: "m-date"}, "Or another date"), h("div", {class: "row"}, other, h("button", {onclick: act(async () => { if (other.value) await move(s, other.value); })}, "Move")));
}
function sessionCard(s, x, o) {  // o: {today, days, mins} for a plan where sessions can move
  const right = s.status === "done" ? tone("Done", "ok") : s.status === "missed" ? tone("Missed", "") : s.off ? tone("On hold", "warn") : h("span", {class: "s n"}, s.km && !(o && o.mins) ? `${s.km} ${unit}` : ""), free = o && canMove(s, o.today);
  return h("details", {class: "card" + (s.off || s.status === "missed" ? " off" : ""), id: "day" + x.date, ...(free && dragging(s)), ...(o && dropping(x.date, o.today))}, h("summary", {}, h("div", {class: "sess"}, badge(s.kind), h("div", {}, h("b", {}, s.title), h("span", {class: "xs"}, [x.today ? "Today" : `${x.day.slice(0, 3)} ${x.num}`, s.hr_cap && !s.hard && `HR ${s.hr_cap} or lower`].filter(Boolean).join(" · "))), right), !s.off && shape(s.profile, true)),
    h("div", {class: "open"}, (s.note || s.intent) && p("s", s.note || s.intent), s.feel && p("s", s.feel), cueList(s), s.steps.map(y => y.reps ? h("div", {class: "reps"}, p("xs", `Repeat ${y.reps} times`), y.rows.map(step)) : step(y)),
      s.origin === "calendar" && p("xs", "From your calendar, not made by RunHarness."), s.sync_error && p("err-text", s.sync_error), s.run_id && h("a", {class: "btn plain", href: "#run/" + s.run_id}, "See the run", icon("arrow")),
      free && h("div", {class: "btn-row"}, h("button", {onclick: () => editSheet(s)}, "Change"), h("button", {onclick: () => moveSheet(s, o.days, o.today)}, "Move"))));
}
const later = (name, label) => h("div", {class: "btn-row"}, h("button", {onclick: act(async () => {
  const n = (await api("chat?after=0")).messages.at(-1)?.id || 0; await api("do/" + name); toast("Writing. This can take a minute.");
  let t; do { await new Promise(r => setTimeout(r, 1500)); t = await api("chat?after=" + n); } while (t.busy);
  const err = t.messages.find(m => m.meta.kind === "error"); if (err) toast(err.text); if (location.hash.startsWith("#plan")) await route();
})}, label));
async function plan(tab) {
  const d = await api("plan"), at = tab || "week"; skyOf(d.stop);
  if (d.new) return show(head("Plan"), stopCard(d.stop), h("div", {class: "card"}, scene(), h("h3", {}, "Your plan starts with a few questions"), p("s", "Then you see the whole plan and the reason for it. Nothing counts until you start it."), h("div", {class: "btn-row"}, h("a", {class: "btn go", href: "#start"}, "Choose a goal"))), grid(d.proposals.map(proposal)));
  const g = d.goal, mins = g && g.kind === "start", rolling = g && ["general", "maintain"].includes(g.kind), o = {today: d.today, mins};
  starting = !!mins;
  const seg = h("nav", {class: "seg", "aria-label": "Plan"}, [["week", "This week"], ["next", "Next week"], ["season", rolling ? "Four weeks" : g && g.kind !== "race" ? "All weeks" : "Season"]].map(([k, t]) => h("a", {href: k === "week" ? "#plan" : "#plan/" + k, "aria-current": k === at && "page"}, t)));
  const w = d.weeks[at === "next" ? 1 : 0], soon = g && d.season.length && d.season[0].week > d.today && d.season[0].week, set = g ? w.days.some(x => x.items.length) || !soon : w.planned, jump = x => e => { e.preventDefault(); const c = document.getElementById("day" + x.date); if (!c) return; c.open = true; c.scrollIntoView({block: "center", behavior: "smooth"}); };
  const ranCard = (r, x) => h("a", {class: "card entry", id: x.items.length ? null : "day" + x.date, href: "#run/" + r.id}, badge("easy"), h("div", {}, h("b", {}, r.title), h("span", {class: "xs"}, [x.today ? "Today" : `${x.day.slice(0, 3)} ${x.num}`, mins ? r.time : r.km && `${r.km} ${unit}`].filter(Boolean).join(" · "))), tone("Done", "ok"));
  const rests = w.days.filter(x => !x.items.length && x.date >= d.today);
  const week = () => [h("div", {class: "card"}, h("div", {class: "row"}, h("h3", {}, set ? "Planned" : soon ? `Starts on ${longDay(soon)}` : "Not planned yet"), (set || !g) && h("span", {class: "s n"}, mins ? w.time : `${w.km} ${unit} · ${w.time}`)),
      h("div", {class: "strip", style: "margin-top:10px"}, w.days.map(x => { const s = x.items.find(i => i.kind !== "strength") || (x.ran[0] ? {...x.ran[0], kind: "easy", status: "done"} : x.items[0]); return h("a", {href: location.hash, class: [x.today ? "t" : "", s && !s.off ? "k-" + s.kind : ""].join(" "), ...(s && canMove(s, d.today) ? dragging(s) : {draggable: "false"}), ...dropping(x.date, d.today), onclick: jump(x), "aria-label": `${x.day} ${x.num}, ${s ? s.title : "rest"}`}, h("span", {class: "narrow"}, x.day[0]), h("span", {class: "wide"}, x.day.slice(0, 3)), h("b", {}, x.num), s && !s.off ? icon(s.status === "done" ? "check" : KIND(s.kind)) : h("i"),
        h("span", {class: "wide what"}, s ? s.title : set ? "Rest" : "–"), s && s.km > 0 && !mins && h("span", {class: "wide"}, `${s.km} ${unit}`)); })),
      g && w.days.some(x => x.items.some(s => canMove(s, d.today))) && h("p", {class: "xs wide hintline"}, "Drag a session to another day, or open it to change it."), !d.stop && h("div", {class: "btn-row"}, set && !mins && w.days.some(x => x.items.some(s => canMove(s, d.today))) && h("button", {onclick: () => weekSheet(w)}, "Change this week's distance"), rests.length > 0 && !(g && !set) && h("button", {class: "wide", onclick: () => editSheet(null, rests[0].date, rests)}, "Add a session"))),
    w.flags.length > 0 && h("div", {class: "flags"}, w.flags.map(flagLine)),
    g && !set && !d.stop && p("card s", at === "next" ? "Nothing is planned for this week yet." : `${d.goal.trained ? "Until then, carry on the way you train now." : "Until then, nothing is planned."} Your first sessions are under Next week.`), g && !set ? grid(w.days.map(x => x.ran.map(r => ranCard(r, x)))) : grid(w.days.map(x => x.items.length || x.ran.length ? [x.items.map(s => sessionCard(s, x, {...o, days: w.days})), x.ran.map(r => ranCard(r, x))] : h("div", {class: "restday", id: "day" + x.date}, set && icon("moon"), h("span", {}, x.today ? "Today" : `${x.day} ${x.num}`), h("span", {}, set ? "Rest" : g ? "" : "Not planned yet"), x.date >= d.today && !d.stop && h("button", {class: "plain", "aria-label": `Add a session on ${x.day}`, onclick: () => editSheet(null, x.date)}, "Add")))),
    d.calendar === "on" && w.unsynced.length > 0 && h("div", {class: "card"}, p("s", `${w.unsynced.length} not on your calendar yet. ${w.unsynced[0]}`), h("div", {class: "btn-row"}, h("button", {onclick: act(async () => { const r = await api("do/push"); toast(r.problems[0] || "Written and checked."); route(); })}, "Try the calendar again"))),
    d.calendar === "ask" && p("card s", "Your calendar is connected, but I won't write to it until you allow it in Settings."),
    !d.stop && h("div", {style: "margin-top:20px"}, h("button", {class: "go big", onclick: doing("review")}, "Weekly review"))];
  const doc = (n, keys) => h("div", {class: "debrief"}, h("h3", {}, n.headline), Object.entries(keys).map(([k, t]) => n[k] && [p("xs", h("b", {}, t)), p("s", n[k])]));
  const tomorrow = new Date(Date.parse(d.today) + 864e5).toISOString().slice(0, 10), when = h("input", {type: "date", min: tomorrow, value: tomorrow, id: "testday"});
  const test = kind => act(async () => { const r = await api("do/test", {kind, date: when.value}); toast(r.status === "blocked" ? r.flags[0].evidence : "Proposed. Approve it at the top."); await route(); scrollTo(0, 0); });
  const tools = () => [h("div", {class: "group"}, fold("flag", "Race plan", d.race_plan ? [doc(d.race_plan, {pacing: "Pacing", heart_rate: "Heart rate", fueling: "Fueling", kit: "Kit", morning: "Race morning", rough_patch: "The rough patch", unknowns: "Still unknown"}), h("table", {style: "margin-top:12px"}, Object.entries(d.race_plan.splits).map(([g, s]) => h("tr", {}, h("td", {}, "Goal " + g), h("td", {}, s.finish), h("td", {}, `${s.pace_per_km} per ${unit === "mi" ? "mile" : "km"}`))))] : p("s", d.race ? "Pacing, heart rate, fueling and what to do when it gets hard." : "Add a race first."), d.race && later("race", d.race_plan ? "Write it again" : "Write my race plan")),
      fold("log", "Phase review", d.phase_review ? doc(d.phase_review, {worked: "What worked", didnt: "What didn't", niggles: "Niggles", goal: "The goal", next_phase: "Next phase"}) : p("s", "Best done at the end of a phase."), later("phase", "Review this phase")),
      fold("bolt", "Tests", p("s", "The easy-pace test checks that your easy cap is right. The 30-minute time trial finds your threshold. Each one replaces a hard session."), h("label", {for: "testday"}, "Day"), when, h("div", {class: "btn-row"}, h("button", {onclick: test("test_lt1")}, "Easy-pace test (LT1)"), h("button", {onclick: test("test_tt")}, "30-min time trial"))))];
  // Every week of a goal plan is one row. Its sessions load when it opens
  const weekRow = (x, i) => { const box = h("div"); return h("details", {class: "fold wk", ontoggle: async e => { if (!e.currentTarget.open || box.childNodes.length) return; box.replaceChildren(p("s", "Loading")); try { const r = await api("week/" + x.week), list = r.days.flatMap(y => y.items.map(s => sessionCard(s, y, {...o, days: r.days}))); if (!mins && r.days.some(y => y.items.some(s => canMove(s, d.today)))) list.push(h("div", {class: "btn-row"}, h("button", {onclick: () => weekSheet(r)}, "Change this week's distance"))); box.replaceChildren(...(list.length ? list : [p("s", x.off ? "No running this week." : "Nothing planned.")])); } catch (err) { box.replaceChildren(p("s", err.message)); } }},
    h("summary", {}, h("span", {}, `Week ${i + 1}`, h("small", {}, [nice(x.week), x.now && "this week", x.race ? (mins ? "your 5K" : "race week") : x.off ? "off" : x.phase, x.down && !x.race && !x.off && "lighter"].filter(Boolean).join(" · "))), h("span", {class: "s n amount"}, x.off && !x.km ? "" : x.done != null && !mins ? `${x.done} of ${amount(x, mins)}` : amount(x, mins)), icon("next")), box); };
  const planOnly = mins || rolling || !d.season.some(x => x.done != null);  // nothing run yet: show the shape, not plan against actual
  const goalSeason = () => cols([h("div", {class: "card m-distance"}, h("h3", {}, rolling ? "The next four weeks" : mins ? "Your minutes, week by week" : "The road there"), planOnly ? weekBars(d.season, mins) : seasonChart(d.season), p("xs", rolling ? "Four weeks at a time. Then I look at what you really ran, and plan the next four." : planOnly ? (d.season.some(x => x.down) ? "Pale weeks are lighter on purpose." : "Tap a bar to read it.") : "Solid is what you ran, pale is still to come, and the line is the plan.")),
    d.away.length > 0 && h("div", {class: "card"}, h("h3", {}, "Time off"), d.away.map(a => h("div", {class: "quiet"}, p("s", `${nice(a.from)} to ${nice(a.to)}, ${a.mode === "none" ? "no running" : "easy only"}`), h("button", {class: "plain", onclick: act(async () => { const r = await api("do/away", {from: a.from, to: a.to, mode: "normal"}); sheet("Run as normal", proposal(r.proposal)); })}, "Run as normal")))),
    d.tuneups.length > 0 && h("div", {class: "card"}, h("h3", {}, "Smaller races"), d.tuneups.map(x => p("s", `${x.name || `${x.km} ${unit}`}, ${longDay(x.date)}`))),
    h("div", {class: "group"}, d.season.map(weekRow))], g.kind === "race" ? tools() : []);
  const season = () => g ? goalSeason() : cols([d.race && h("div", {class: "card row"}, h("span", {class: "badge k-race"}, icon("flag")), h("div", {class: "grow"}, h("h3", {}, d.race.name), p("s", `${nice(d.race.date)} · ${d.phase} phase`)), h("div", {class: "mid-n"}, Math.round((Date.parse(d.race.date) - Date.parse(d.today)) / 864e5), h("small", {}, "days"))),
    d.season.length > 0 && h("div", {class: "card m-distance"}, h("h3", {}, "The road there"), seasonChart(d.season), p("xs", "Solid is what you ran, pale is still to come, and the line is the plan.")),
    d.season.length > 0 && h("div", {class: "group"}, fold("plan", "Week by week", h("table", {}, h("tr", {}, ["Week", "Phase", "Plan", "Long run", "Ran"].map(x => h("th", {}, x))), d.season.map(x => h("tr", {}, h("td", {}, nice(x.week)), h("td", {}, x.race ? "Race" : x.phase + (x.down ? ", light" : "")), h("td", {}, `${x.km} ${unit}`), h("td", {}, x.long_km ? `${x.long_km} ${unit}` : ""), h("td", {}, x.done != null ? `${x.done} ${unit}` : ""))))))], tools());
  show(head("Plan"), g && h("div", {class: "card goal"}, h("div", {class: "row"}, h("span", {class: "badge g-" + g.kind}, icon(GOAL_ICON[g.kind] || "run")), h("h2", {class: "grow"}, g.line)), !d.stop && h("div", {class: "btn-row"}, h("button", {onclick: () => planSheet(d)}, "Change my plan"), h("a", {class: "btn plain", href: "#start"}, "Change goal"))), !d.stop && d.next && nextUp(d.next), seg, stopCard(d.stop), grid(d.proposals.map(proposal)), at === "season" ? season() : week());
}

// ---------- Charts: one series each, tap or hover to read a value
function chartBox(caption, svg) { return h("figure", {}, caption, svg); }
function bars(rows, {value, target, cls, label, read, band, H = 160, max, first, every, tops, W = 340}) {
  const top = tops ? 20 : 8, base = H - 20, hi = max ?? Math.max(1, ...rows.map(r => Math.max(value(r) || 0, target ? target(r) || 0 : 0))) * 1.05, bw = W / rows.length, y = v => base - (base - top) * v / hi;
  const cap = h("figcaption", {}, read(rows.findLast(r => r.now) || rows.at(first ? 0 : -1))), svg = h("svg", {viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": rows.map(read).join("; ")}, band && h("rect", {class: "band", x: 0, width: W, y: y(band[1]), height: y(band[0]) - y(band[1])}), h("line", {class: "grid", x1: 0, x2: W, y1: base, y2: base}));
  every ??= Math.ceil(rows.length / 6);
  rows.forEach((r, i) => { const x = i * bw, w = Math.min(26, bw - 3), v = value(r) || 0;
    if (v) svg.append(h("rect", {class: "bar " + (cls ? cls(r) : ""), x: x + (bw - w) / 2, y: y(v), width: w, height: Math.max(1, base - y(v)), rx: Math.min(6, w / 2)}));
    if (target && target(r)) svg.append(h("line", {class: "mark", x1: x + (bw - w) / 2 - 1, x2: x + (bw + w) / 2 + 1, y1: y(target(r)), y2: y(target(r))}));
    if (label && i % every === 0 && label(r)) svg.append(h("text", {x: Math.min(W - 20, Math.max(20, x + bw / 2)), y: H - 5, "text-anchor": "middle"}, label(r)));
    if (tops && v && (r.now || v === Math.max(...rows.map(q => value(q) || 0)))) svg.append(h("text", {class: "top-n", x: x + bw / 2, y: y(v) - 5, "text-anchor": "middle"}, tops(v)));
    svg.append(h("rect", {x, y: 0, width: bw, height: H, fill: "transparent", onpointerenter: () => cap.textContent = read(r), onclick: () => cap.textContent = read(r)})); });
  return chartBox(cap, svg);
}
function line(pts, {read, cap: limit, limitText, band, scale, H = 160, start, end}) {
  const W = 340, base = H - 20, ok = pts.filter(x => x.v != null); if (ok.length < 2) return p("s", "Not enough data yet.");
  const all = ok.map(x => x.v).concat(limit ?? [], band || []), span = Math.max(...all) - Math.min(...all) || 1, lo = scale ? Math.min(scale[0], ...all) : Math.min(...all) - span * .08, hi = scale ? scale[1] : Math.max(...all) + span * .14;
  const X = i => 6 + (W - 12) * i / (pts.length - 1), Y = v => base - (base - 8) * (v - lo) / (hi - lo);
  let d = "", pen = false; pts.forEach((x, i) => { if (x.v == null) { pen = false; return; } d += `${pen ? "L" : "M"}${X(i).toFixed(1)} ${Y(x.v).toFixed(1)}`; pen = true; });
  const caption = h("figcaption", {}, read(ok.at(-1))), dot = h("circle", {class: "dot", r: 5.500, cx: X(pts.lastIndexOf(ok.at(-1))), cy: Y(ok.at(-1).v)});
  const svg = h("svg", {viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": read(ok.at(-1)), onpointermove: e => { const b = svg.getBoundingClientRect(), i = Math.round((pts.length - 1) * Math.min(1, Math.max(0, (e.clientX - b.left) / b.width))), x = pts[i]; if (x && x.v != null) { caption.textContent = read(x); dot.setAttribute("cx", X(i)); dot.setAttribute("cy", Y(x.v)); } }},
    band && h("rect", {class: "band", x: 0, width: W, rx: 6, y: Y(band[1]), height: Y(band[0]) - Y(band[1])}), h("line", {class: "grid", x1: 0, x2: W, y1: base, y2: base}),
    limit != null && h("line", {class: "cap", x1: 0, x2: W, y1: Y(limit), y2: Y(limit)}), limit != null && h("text", {x: W - 2, y: Y(limit) - 5, "text-anchor": "end"}, limitText),
    h("path", {class: "ln", d}), dot, h("text", {x: 2, y: H - 5}, start || ""), h("text", {x: W - 2, y: H - 5, "text-anchor": "end"}, end || ""));
  return chartBox(caption, svg);
}
// The weekly shape of a plan: lighter weeks lighter, the race week marked, nothing else on the axis
const weekBars = (ws, mins) => bars(ws, {value: w => mins ? w.minutes : w.km, cls: w => w.race ? "race" : w.down || w.off ? "down" : "", every: 1, first: true, H: 120, label: w => w === ws[0] ? "Week 1" : w.race ? (mins ? "5K" : "Race") : "",
  read: w => `Week ${ws.indexOf(w) + 1}: ${w.off ? "off" : w.race && !w.km ? "" : amount(w, mins)}${w.long_min && !w.race && !w.off ? `, longest run ${mins ? w.long_min + " min" : `${w.long_km} ${unit}`}` : ""}${w.race ? (mins ? ", with your 5K" : w.km ? ", plus the race" : "the race") : w.down ? ", a lighter week" : ""}`});
const amount = (w, mins) => mins ? `${Math.round(w.minutes)} min` : `${Math.round(w.km)} ${unit}`;
const seasonChart = s => bars(s, {value: r => r.done != null && !r.now ? r.done : r.km, target: r => r.done != null ? r.km : null, cls: r => r.done != null ? (r.now ? "now" : "") : "down", label: r => nice(r.week), read: r => `${r.now ? "This week" : "Week of " + nice(r.week)}: ${r.done != null ? `${r.done} ${unit} run, ` : ""}${r.km} ${unit} in the season plan${r.down ? ", lighter week" : r.race ? ", race week" : ""}`, H: 150});

// ---------- Log
const LOGS = {km: ["Distance", w => w.km, v => `${v} ${unit}`], minutes: ["Time", w => w.minutes, hm], long_km: ["Longest run", w => w.long_km, v => `${v} ${unit}`], runs: ["Runs", w => w.runs, v => `${v} run${v === 1 ? "" : "s"}`]};
function mileage(ws, mins) {  // every week at a glance, before the list of runs
  const box = h("div"), key = () => LOGS[localStorage.logBy] ? localStorage.logBy : mins ? "minutes" : "km", full = ws.filter(w => !w.now).slice(-4);
  const draw = () => { const [name, get, text] = LOGS[key()], avg = full.length && full.reduce((a, w) => a + get(w), 0) / full.length, now = ws.at(-1), r1 = v => key() === "minutes" ? Math.round(v) : Math.round(v * 10) / 10;
    box.replaceChildren(h("dl", {class: "stats"}, stat("This week", text(r1(get(now)))), full.length > 0 && stat(`${full.length}-week average`, text(r1(avg))), stat("Biggest", text(r1(Math.max(...ws.map(get)))))),
      ws.length < 2 ? "" : bars(ws, {value: get, cls: w => w.now ? "now" : "", tops: v => key() === "minutes" ? hm(v) : String(Math.round(v)), label: w => w.now ? "Now" : nice(w.week), H: 170, W: innerWidth < 900 ? 340 : 1000, read: w => `${w.now ? "This week so far" : "Week of " + nice(w.week)}: ${text(r1(get(w)))}${key() === "km" && w.runs ? ` in ${w.runs} run${w.runs === 1 ? "" : "s"}` : ""}${w.typed ? ", as you told me" : ""}`})); };
  draw();
  return h("div", {class: "card m-distance mileage"}, h("h3", {}, "Week by week"), choose("log-by", "Show", Object.entries(LOGS).filter(([k]) => !mins || !/km/.test(k)).map(([k, [n]]) => [k, n]), key(), k => { localStorage.logBy = k; draw(); }), box);
}
async function log() {
  const all = await api("log"), d = all.runs, up = h("input", {type: "file", accept: ".fit,.tcx,.gpx,.csv", id: "file", onchange: act(async e => { const f = e.target.files[0]; if (!f) return; toast(await upload(f, "run")); route(); })});
  sky("");
  const weeks = [...new Set(d.map(r => r.week))], prior = d[0] && new Date(Date.parse(d[0].this_week) - 6048e5).toISOString().slice(0, 10);
  const entry = r => h("a", {class: "card entry", href: "#run/" + r.id}, badge(r.kind), h("div", {}, h("b", {}, r.headline || r.title), h("span", {class: "xs"}, [r.day.split(" ").slice(0, 2).join(" "), r.headline ? r.title : "Tap to add how it felt", r.km && !/\d.?(km|mi)\b/.test(r.title) && `${r.km} ${unit}`].filter(Boolean).join(" · ")), r.pain.length > 0 && tone(r.pain.join(", "), "warn")), r.rpe && h("span", {class: "score " + effort(r.rpe), title: "Effort, 1 to 10", "aria-label": `Effort ${r.rpe} of 10`}, r.rpe));
  show(head("Log"), !d.length && h("div", {class: "card"}, scene(), p("s", "No runs yet. They appear here after your first one.")), all.weeks.length > 0 && mileage(all.weeks, all.minutes),
    weeks.map(w => { const rs = d.filter(r => r.week === w), sum = all.weeks.find(x => x.week === w); return [title(w === rs[0].this_week ? "This week" : w === prior ? "Last week" : "Week of " + nice(w), `${sum ? sum.km : Math.round(rs.reduce((a, r) => a + (r.km || 0), 0) * 10) / 10} ${unit}`), grid(rs.map(entry))]; }),
    h("div", {class: "group", style: "margin-top:24px"}, fold("down", "Add a run from a file", p("s", "FIT, TCX, GPX or CSV. A run that is already here is kept once."), h("label", {for: "file"}, "File"), up)));
}
async function upload(f, kind, name) {
  const r = await fetch(`/api/upload?kind=${kind}&name=${encodeURIComponent(f.name)}${name ? "&title=" + encodeURIComponent(name) : ""}`, {method: "POST", headers: {"x-runharness": "1", "content-type": "application/octet-stream"}, body: f}), d = await r.json();
  if (!r.ok) throw new Error(d.error); return d.text;
}
function versus(r) {  // the plan and the run as two bars on one scale
  const a = r.planned.km, b = r.km, text = `Planned: ${r.planned.title}${a ? `, ${a} ${unit}` : ""}.`; if (!a || !b) return p("xs planned", text);
  return h("div", {class: "vs"}, [["Planned", a, ""], ["You ran", b, "on"]].map(([t, v, c]) => h("div", {}, h("span", {class: "s"}, t), h("i", {class: c, style: `width:${100 * v / Math.max(a, b)}%`}), h("b", {class: "n"}, `${v} ${unit}`))), p("xs", text));
}
async function run(id) {
  const r = await api("run/" + id), f = r.feedback || {}; sky(r.debrief && r.debrief.stop ? "stop" : "");
  show(h("div", {class: "top"}, round("back", "All runs", "#log")), h("div", {class: `hero k-${r.kind}`}, badge(r.kind, true), h("h1", {}, r.title), p("s", r.day)), cols([
    h("div", {class: "card"}, h("dl", {class: "stats"}, stat("Distance", r.km, unit), stat("Time", r.time), stat("Pace", r.pace, "/" + unit), stat("Average HR", r.avg_hr), stat("Effort", f.rpe, "of 10"), stat("Session load", r.load)), r.planned && versus(r)),
    r.debrief ? h("div", {class: "card"}, debrief(r.debrief, null)) : h("div", {class: "card"}, h("h3", {}, "No debrief yet"), p("s", "Tell me how it felt, and I'll look at it with you."), h("div", {class: "btn-row"}, h("button", {class: "go", onclick: doing("finish", {run_id: id})}, "Tell me how it felt"))),
    r.debrief && r.debrief.proposal && proposal({...r.debrief.proposal, reason: ""}),
    (f.words || []).length > 0 && [title("What you said"), h("blockquote", {class: "card"}, f.words.join("\n"))]], [
    r.series && [title("Heart rate"), h("div", {class: "card m-fitness"}, line(r.series.hr.map((v, i) => ({v, i})), {read: x => `${Math.round(x.i * r.series.dt / 60)} min: HR ${x.v}`, cap: r.cap, limitText: `cap ${r.cap}`, start: "0", end: r.time}),
      r.split && [h("div", {class: "split", "aria-hidden": "true"}, ["e", "m", "hh"].map((c, i) => r.split[i] > 0 && h("i", {class: c, style: `flex:${r.split[i]}`}))), h("div", {class: "keyline"}, [["e", "Easy"], ["m", "Moderate"], ["hh", "Hard"]].map(([c, t], i) => h("span", {}, h("i", {class: c}), `${t} ${r.split[i]}%`)))])],
    r.reps.length > 0 && [title("Reps"), h("div", {class: "card"}, h("table", {}, h("tr", {}, ["", "Time", "Pace", "HR"].map(x => h("th", {}, x))), r.reps.map(x => h("tr", {}, h("td", {}, x.name), h("td", {}, x.time), h("td", {}, x.pace), h("td", {}, x.hr ?? "–")))))],
    p("xs", h("span", {style: "display:block;margin:16px 4px"}, [r.device, r.sources.length && "from " + r.sources.map(s => ({intervals: "Intervals.icu", file: "a file"}[s] || s)).join(" and ")].filter(Boolean).join(", ")))]));
}

// ---------- Trends: words first, the evidence one tap away
const METRIC = {recovery: "leaf", sleep: "moon", hrv: "pulse", rhr: "heart", distance: "road", easy: "run", fitness: "trends", effort: "bolt"};
const fmt = (m, v) => m.fmt === "min" ? hm(v) : `${v}${m.unit === "%" ? "%" : m.unit.startsWith("of") || m.unit.startsWith("in") || !m.unit ? "" : " " + m.unit}`;
function spark(m) {
  const s = m.series.slice(m.bars ? -10 : -21), v = s.map(x => x.v).filter(x => x != null); if (v.length < 2) return null;
  const lo = m.bars ? 0 : Math.min(...v), hi = Math.max(...v), y = x => 28 - 24 * (x - lo) / (hi - lo || 1), x = i => 3 + 114 * i / (s.length - 1); let d = "", pen = false;
  if (!m.bars) s.forEach((p, i) => { if (p.v == null) { pen = false; return; } d += `${pen ? "L" : "M"}${x(i).toFixed(1)} ${y(p.v).toFixed(1)}`; pen = true; });
  return h("div", {class: "spark"}, h("svg", {viewBox: "0 0 120 30", width: "100%", height: "100%", preserveAspectRatio: "none", "aria-hidden": "true"}, m.bars ? s.map((p, i) => p.v && h("rect", {class: "bar" + (p.now ? " now" : ""), x: i * 120 / s.length + 1, y: y(p.v), width: 90 / s.length, height: 30 - y(p.v), rx: 2})) : h("path", {class: "ln", d, "vector-effect": "non-scaling-stroke"})));
}
const number = (m, cls) => h("div", {class: cls}, m.value ?? "–", m.value != null && m.unit && h("small", {}, m.unit));
const tile = m => h("a", {class: "card m-" + m.key, href: "#trends/" + m.key}, h("div", {class: "name"}, icon(METRIC[m.key]), m.name), number(m, "mid-n"), tone(m.status, m.tone), spark(m));
// Everything on one page: each number is a row, and its chart opens right under it. Nothing sends you away and back
function metricRow(m, open) {
  const read = x => `${m.bars ? (x.now ? "This week so far" : "Week of " + nice(x.date)) : nice(x.date)}: ${x.v == null ? "no data" : fmt(m, x.v)}${x.target ? `, plan ${x.target} ${unit}` : ""}`;
  const chart = () => m.bars ? bars(m.series, {value: x => x.v, target: m.key === "distance" ? x => x.target : null, cls: x => x.now ? "now" : "", label: x => nice(x.date), read, band: m.band, max: m.scale && m.scale[1]}) : line(m.series, {read, band: m.band, scale: m.scale, start: nice(m.series[0].date), end: "today"});
  const box = h("div"), fill = () => box.childNodes.length || box.append(m.range && p("s", minus(m.range)), chart(), ...[m.band && p("xs", m.shade), p("s means", m.means), h("details", {class: "how"}, h("summary", {}, "How it's worked out"), p("s", m.how))].filter(Boolean));
  if (open) fill();
  return h("details", {class: `fold metric m-${m.key}`, id: "m-" + m.key, open, ontoggle: e => e.currentTarget.open && fill()}, h("summary", {}, icon(METRIC[m.key]), h("span", {}, m.name, h("small", {class: m.tone === "warn" || m.tone === "stop" ? "watch" : ""}, m.status)), spark(m), h("b", {class: "n"}, m.value ?? "–", m.value != null && m.unit && h("small", {}, " " + m.unit)), icon("next")), box);
}
async function trends(key) {
  const d = await api("trends"), group = g => { const ms = d.metrics.filter(x => x.group === g), one = ms.find(m => m.key === key) ? key : ms[0] && ms[0].key; return ms.length > 0 && [title(g), h("div", {class: "group metrics"}, ms.map(m => metricRow(m, m.key === one)))]; };
  skyOf(d.stop);
  show(head("Trends"), d.stop ? stopCard(d.stop) : h("div", {class: "card"}, h("h3", {}, d.flags.length ? (d.flags.length > 1 ? `${d.flags.length} things to watch` : "One thing to watch") : d.lead), d.flags.length ? h("div", {class: "flags"}, d.flags.map(flagLine)) : p("s", d.lead.startsWith("No data") ? "Connect Intervals.icu in Settings, and your runs and nights appear here." : "Sleep, heart and training all look normal for you.")),
    cols([group("Training"), d.tests.length > 0 && [title("Tests"), h("div", {class: "card"}, d.tests.map(t => p("s", `${nice(t.date)}: ${t.ok ? (t.kind === "test_tt" ? `threshold HR ${t.lthr}, ${t.threshold_pace} per km` : `${t.drift_pct}% drift at HR ${t.hr}`) : t.why}`)))]], group("Body")));
  if (key) requestAnimationFrame(() => document.getElementById("m-" + key)?.scrollIntoView({block: "start"}));
}

// ---------- Settings
async function settings(open) {
  const d = await api("settings"), pr = d.profile, save = (body, msg) => act(async () => { await api("settings", typeof body === "function" ? body() : body); toast(msg || "Saved."); route(); });
  sky("");
  const field = (label, id, value, more) => [h("label", {for: id}, label), h("input", {id, value: value ?? "", ...more})], num = id => { const v = $("#" + id).value; return v === "" ? null : +v; };
  const keyBox = (name, label) => [h("label", {for: "k-" + name}, label), h("input", {id: "k-" + name, type: "password", autocomplete: "off", placeholder: d.keys[name] ? "Saved in your keychain" : "Paste it here", disabled: !d.local || d.demo}),
    h("div", {class: "btn-row"}, h("button", {disabled: !d.local || d.demo, onclick: act(async () => { const v = $("#k-" + name).value; if (!v) return toast("Paste the key first."); await api("key", {name, value: v}); toast("Saved in your keychain."); route(); })}, "Save key"), d.keys[name] && h("button", {class: "danger", onclick: act(async () => { await api("key", {name, value: ""}); route(); })}, "Remove"))];
  const b = d.brain, chosen = d.brains.find(x => x.kind === b.kind);
  const radio = x => h("label", {class: "check"}, h("input", {type: "radio", name: "brain", checked: x.kind === b.kind, onchange: save({brain: {kind: x.kind, model: "", url: x.kind === b.kind ? b.url : ""}}, `${x.label} is your brain now. Same coach, same data.`)}), h("span", {}, x.label, !x.ready && h("span", {class: "xs", style: "display:block"}, x.need)));
  const st = n => { const s = d.sync[n]; return s ? (s.ok ? `Working. Last checked ${s.at.replace("T", " ")}.` : s.error + ".") : "Not connected."; };
  const g = pr.goal, runDays = new Set(pr.days), gym = new Set(pr.strength_days), guessed = (g || !pr.onboarded) && String(pr.thresholds_from || "").startsWith("estimated");
  const distances = choose("units", "Distances in", [["km", "km"], ["mi", "miles"]], pr.units || "km", v => act(async () => { await api("start", {units: v}); unit = v; toast(v === "mi" ? "Distances are in miles now." : "Distances are in kilometres now."); route(); })());
  const zones_ = fold("heart", "Zones and thresholds", p("s", guessed ? "You go by effort for now, and that works well. If you know your threshold heart rate from a test, add it here and I can use heart rate too." : `Threshold HR is ${pr.thresholds_from}. Changing it moves every zone.`), field("Threshold heart rate", "f-lthr", guessed ? "" : pr.lthr, {type: "number", inputmode: "numeric"}), field("Max heart rate", "f-max", guessed ? "" : pr.max_hr, {type: "number", inputmode: "numeric"}), field("HRV baseline", "f-hb", pr.hrv_base, {type: "number", placeholder: "Learned from your data"}), field("HRV, low end of normal", "f-hl", pr.hrv_low, {type: "number", placeholder: "Learned from your data"}), field("Resting HR baseline", "f-rb", pr.rhr_base, {type: "number", placeholder: "Learned from your data"}),
        h("div", {class: "btn-row"}, h("button", {class: "go", onclick: save(() => ({profile: {...(num("f-lthr") && {lthr: num("f-lthr")}), ...(num("f-max") && {max_hr: num("f-max")}), hrv_base: num("f-hb"), hrv_low: num("f-hl"), rhr_base: num("f-rb")}}))}, "Save zones")), !guessed && h("table", {style: "margin-top:16px"}, d.zones.map(z => h("tr", {}, h("td", {}, z.name), h("td", {}, z.to ? (z.from ? `HR ${z.from}–${z.to}` : `up to HR ${z.to}`) : `above HR ${z.from - 1}`))))),
    limits_ = fold("shield", "Coaching limits", p("s", "Your numbers. Red flags such as chest pain or dizziness always stop training, and can't be changed."), d.limits.map(l => h("div", {class: "lim"}, field(l.label + (l.value !== l.default ? ` (default ${l.default})` : ""), "l-" + l.key, l.value, {type: "number", step: "any", min: l.min, max: l.max}))), h("div", {class: "btn-row"}, h("button", {class: "go", onclick: save(() => ({limits: Object.fromEntries(d.limits.map(l => [l.key, +$("#l-" + l.key).value]))}))}, "Save limits")));
  show(head("Settings", "#today"), d.demo && p("card s", "This is the demo. Nothing here is real, and nothing is kept."), cols([
    title("Your coach's brain"), h("div", {class: "card"}, p("s", "The AI that writes. Your data, plan and limits stay here whichever you choose. What a debrief needs is sent to it."), h("div", {style: "margin-top:8px"}, d.brains.map(radio)),
      chosen && [chosen.key && keyBox(chosen.kind, "API key"), chosen.url && field("Address", "b-url", b.url, {placeholder: "http://localhost:11434/v1"}), chosen.kind !== "demo" && [field("Model", "b-model", b.model || chosen.model, {placeholder: "Your account's default"}), h("div", {class: "btn-row"}, h("button", {onclick: save(() => ({brain: {kind: b.kind, model: $("#b-model").value.trim(), url: chosen.url ? $("#b-url").value.trim() : ""}}))}, "Save"), h("button", {onclick: act(async () => { toast("Asking it for a sign of life."); const r = await api("brain/test"); toast(r.ok ? `It works. ${r.seconds} s.` : r.error); })}, "Test"))]])], [
    title("You"), h("div", {class: "group"},
      fold("person", "You and your week", distances, g ? [p("s", "Change your running days, volume or dates in Plan. You see before and after there."), h("div", {class: "btn-row"}, h("a", {class: "btn", href: "#plan"}, "Open Plan"))]
          : [h("label", {}, "Running days"), dayRow(runDays), h("label", {for: "f-long"}, "Long run"), h("select", {id: "f-long"}, pr.days.map(x => h("option", {selected: x === pr.long_day}, x)))],
        h("label", {}, "Strength days"), dayRow(gym), !g && ["A", "B", "C"].map(x => field("Goal " + x, "f-g" + x, (pr.goals || {})[x])), field("Why you run", "f-why", pr.why), field("What usually gets in the way", "f-block", pr.block), field("Injuries", "f-inj", pr.injuries), field("Climate and terrain", "f-cli", pr.climate),
        h("div", {class: "btn-row"}, h("button", {class: "go", onclick: save(() => ({profile: {...(!g && {days: inWeek(runDays), long_day: $("#f-long").value, goals: {A: $("#f-gA").value, B: $("#f-gB").value, C: $("#f-gC").value}}), strength_days: inWeek(gym), why: $("#f-why").value, block: $("#f-block").value, injuries: $("#f-inj").value, climate: $("#f-cli").value}}))}, "Save"), h("a", {class: "btn", href: "#start"}, "Change your goal"))),
      ...(guessed ? [limits_, zones_] : [zones_, limits_])),
    title("Data"), h("div", {class: "group"},
      fold("link", "Connections", h("h3", {}, "Intervals.icu"), p("s", st("intervals")), p("s", "Your runs come from here, and workouts are written here. It can pass them on to some watches, such as Garmin. You'll find the key at Intervals.icu under Settings, Developer."), keyBox("intervals", "API key"),
        d.calendar !== "off" && h("label", {class: "check"}, h("input", {type: "checkbox", checked: d.calendar === "on", onchange: act(async e => { await api("settings", {calendar_ok: e.target.checked}); toast(e.target.checked ? "I can write approved workouts to your calendar." : "I won't write to your calendar."); })}), "Write approved workouts to my calendar"),
        h("h3", {style: "margin-top:26px"}, "COROS"), p("s", d.coros === "on" ? st("coros") : "Adds sleep, HRV and resting heart rate. RunHarness only reads from it."), !d.demo && h("div", {class: "btn-row"}, h("button", {disabled: !d.local, onclick: act(async () => { await api("coros"); toast("Finish signing in on the COROS page that opens."); })}, d.coros === "off" ? "Connect COROS" : "Connect again")),
        h("h3", {style: "margin-top:26px"}, "Garmin"), p("s", "Connect Garmin inside Intervals.icu, and its runs arrive here too."), h("div", {class: "btn-row"}, h("button", {onclick: act(async () => { await api("do/sync"); toast("Checking for new data."); setTimeout(route, 2500); })}, "Check now")), !d.local && p("s", "Keys and sign-ins can only be changed on your computer.")),
      fold("log", "Training sources", p("s", "Articles, notes or transcripts you trust. Answers to training questions quote them."), d.docs.map(x => h("div", {class: "row", style: "padding:8px 0"}, h("span", {}, x.title, x.author && h("span", {class: "xs"}, `, ${x.author}`)), h("button", {class: "plain danger", onclick: act(async () => { await api("source/" + x.id, {}, "DELETE"); route(); })}, "Remove"))),
        field("Title", "s-title", ""), field("Author", "s-author", ""), h("label", {for: "s-text"}, "Text"), h("textarea", {id: "s-text", rows: 5}), h("div", {class: "btn-row"}, h("button", {onclick: act(async () => { await api("source", {title: $("#s-title").value, author: $("#s-author").value, text: $("#s-text").value}); toast("Added."); route(); })}, "Add")), h("label", {for: "s-file"}, "Or add .txt and .md files"), h("input", {id: "s-file", type: "file", multiple: true, accept: ".txt,.md", onchange: act(async e => { for (const f of e.target.files) await upload(f, "source"); toast("Added."); route(); })})),
      fold("phone", "Use it on your phone", d.lan ? [p("s", `On the same Wi-Fi, open ${d.lan} on your phone and enter this code.`), p("n", h("b", {id: "code", style: "font-size:28px;letter-spacing:.12em"}, "")), h("button", {disabled: !d.local, onclick: act(async () => { $("#code").textContent = (await api("pair-code")).code; })}, "Pair a phone"), p("xs", "The code works once, for 10 minutes. Your home network can see this traffic, so use it only on Wi-Fi you trust.")] : p("s", "Start RunHarness with --phone to allow other devices. They must pair with a code first."), d.devices > 0 && h("button", {class: "danger", onclick: act(async () => { await api("forget"); toast("All phones are signed out."); route(); })}, `Sign out ${d.devices} paired device${d.devices > 1 ? "s" : ""}`)),
      h("a", {class: "btn plain about", href: "#welcome"}, "What RunHarness can do", icon("arrow")), fold("down", "Export", p("s", "Everything RunHarness knows, in one JSON file. Keys are not in it."), h("div", {class: "btn-row"}, h("a", {class: "btn", href: "/api/export", download: true}, "Download my data"))))]));
  const f = open && document.getElementById("fold-" + open); if (f) { f.open = true; f.scrollIntoView(); }
}

// ---------- Routing
$("#tabs").append(h("div", {class: "brand wide"}, h("img", {src: "/static/icon.svg", alt: "", width: 34, height: 34}), "RunHarness"),
  ...[["today", "Today"], ["chat", "Coach"], ["plan", "Plan"], ["log", "Log"], ["trends", "Trends"]].map(([k, t]) => h("a", {href: "#" + k}, icon(k), t)), h("a", {href: "#settings", class: "wide"}, icon("gear"), "Settings"));
async function route() {
  clearTimeout(timer); document.querySelector("dialog[open]")?.close();
  const [name, id] = (location.hash.slice(1) || "today").split("/"), pages = {today, start, chat, welcome, plan: () => plan(id), log, trends: () => trends(id), settings: () => settings(id), run: () => run(id)};
  const tab = name === "run" ? "log" : name === "start" ? "plan" : name, open = [...view.querySelectorAll("details.fold[open] > summary")].map(s => s.textContent), same = route.at === location.hash, y = scrollY;
  document.body.dataset.page = name;
  document.querySelectorAll("#tabs a").forEach(a => a.hash === "#" + tab ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  try { if (!unit && name !== "today") await api("today"); await (pages[name] || today)(); } catch (e) { show(h("h1", {}, "That didn't load"), p("s", e.message), h("div", {class: "btn-row"}, h("button", {onclick: route}, "Try again"))); }
  if (same) view.querySelectorAll("details.fold > summary").forEach(s => { if (open.includes(s.textContent)) s.parentNode.open = true; });
  if (!["chat", "start"].includes(name) && !(name === "settings" && id && !same)) scrollTo(0, same ? y : 0);
  route.at = location.hash;
}
addEventListener("hashchange", route);
// A refresh never takes away what the runner is typing or choosing
const refresh = () => { const a = document.activeElement, box = view.querySelector(".saybox textarea"); if (["", "#today"].includes(location.hash) && !document.querySelector("dialog[open]") && !(a && a.matches("input, textarea")) && !(box && box.value)) route(); };
addEventListener("visibilitychange", () => { if (!document.hidden) location.hash === "#chat" ? poll() : refresh(); });
route();
// Pull new data once when the app opens, then refresh Today
api("do/sync").then(() => setTimeout(refresh, 2500)).catch(() => {});
