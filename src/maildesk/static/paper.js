// Marks, the dial, reading time and the report. Everything works from what the server put on the page.
const $ = (s) => document.querySelector(s), $$ = (s) => [...document.querySelectorAll(s)];

function fail() {
  $("#toast").textContent = "That did not save. Check your connection and try again.";
  setTimeout(() => { $("#toast").textContent = ""; }, 5000);
}
async function post(path, body, type = "application/json") {
  const reply = await fetch(path, { method: "POST", headers: { "Content-Type": type }, body, keepalive: true });
  if (!reply.ok || reply.redirected) throw new Error("not saved");
}
const mark = (story, name, on = true, seconds = 0) => post("/mark", JSON.stringify({ story, mark: name, on, seconds }));

// ---------- marks ----------
const EITHER = [["more", "less", "skip"], ["paywall", "broken"]];
for (const button of $$("[data-mark]")) {
  button.addEventListener("click", async () => {
    const { story, mark: name } = button.dataset, on = button.getAttribute("aria-pressed") !== "true";
    try { await mark(story, name, on); } catch { return fail(); }
    const rivals = (EITHER.find((g) => g.includes(name)) || []).filter((m) => m !== name);
    for (const b of $$(`[data-story="${story}"]`)) {
      if (b.dataset.mark === name) b.setAttribute("aria-pressed", on);
      else if (on && rivals.includes(b.dataset.mark)) b.setAttribute("aria-pressed", false);
    }
    refreshReport();
  });
}
addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });   // coming back shows what you opened

// ---------- the dial: shortens the list to the minutes you have, and never adds to it ----------
const dial = $("#dial");
if (dial) {
  const items = [...dial.querySelectorAll("i")].map((i) => ({ id: i.dataset.id, min: +i.dataset.min, title: i.dataset.title }));
  const all = items.reduce((n, i) => n + i.min, 0), COLORS = ["#ffcf24", "#bfe3ff", "#12a06b", "#ff9ec4", "#fff4f0", "#ff6a2b", "#8fa5ff"];
  const at = (min, r) => { const a = min * Math.PI / 30 - Math.PI / 2; return `${160 + r * Math.cos(a)} ${160 + r * Math.sin(a)}`; };
  const wedge = (from, to, fill) => `<path d="M160 160L${at(from, 122)}A122 122 0 ${to - from > 30 ? 1 : 0} 1 ${at(Math.min(to, from + 59.9), 122)}z" fill="${fill}" stroke="#1b1116" stroke-width="2"/>`;
  const choices = [5, 10, 20].filter((n) => n < all && items.some((i) => i.min <= n));
  dial.innerHTML = `<p class="hq">How long do you have?</p>
    <svg class="dial" viewBox="0 0 320 320" role="slider" tabindex="0" aria-label="Minutes you have" aria-valuemin="1" aria-valuemax="60"></svg>
    <div class="seg">${choices.map((n) => `<button data-n="${n}">${n}</button>`).join("")}<button data-n="${all}">All ${items.length}, ${all} min</button></div>
    <a class="b go" id="go"></a><ol class="run"></ol>`;
  const face = dial.querySelector("svg"), ticks = Array.from({ length: 12 }, (_, i) => {
    const [x, y] = at(i * 5, 146).split(" ");
    return `<text x="${x}" y="${y}" font-size="14" font-weight="600" fill="#1b1116">${i ? i * 5 : 60}</text>`;
  }).join("");
  let have = all;
  function draw(n) {
    have = Math.max(1, Math.min(60, Math.round(n)));
    const run = []; let used = 0;
    for (const i of items) if (used + i.min <= have || (have === 60 && all > 60)) { run.push(i); used += i.min; }
    let from = 0;
    const wedges = run.map((i, k) => { const w = wedge(from, Math.min(from + i.min, 60), COLORS[k % COLORS.length]); from += i.min; return w; }).join("");
    const [kx, ky] = at(have, 122).split(" ");
    face.innerHTML = `${ticks}<circle cx="160" cy="160" r="128" fill="#1b1116"/>${wedges}<line x1="160" y1="160" x2="${kx}" y2="${ky}" stroke="#fff" stroke-width="3"/>
      <circle cx="${kx}" cy="${ky}" r="13" fill="#fff" stroke="#1b1116" stroke-width="4"/><circle cx="160" cy="160" r="48" fill="#cf1020"/>
      <text x="160" y="153" font-size="40" font-weight="850" fill="#fff">${have}</text><text x="160" y="182" font-size="13" font-weight="650" fill="#fff">minutes</text>`;
    face.setAttribute("aria-valuenow", have);
    face.setAttribute("aria-valuetext", `${have} minutes, ${run.length} pieces fit`);
    const go = $("#go");
    go.textContent = run.length ? `Start ${used} minute${used === 1 ? "" : "s"}` : "Nothing that short this week";
    go.setAttribute("aria-disabled", !run.length);
    if (run.length) go.href = `/read/${run[0].id}?run=${run.map((i) => i.id).join(",")}`; else go.removeAttribute("href");
    dial.querySelector(".run").replaceChildren(...run.map((i) => {
      const li = document.createElement("li"), b = document.createElement("b"), t = document.createElement("span");
      b.textContent = i.min; t.textContent = i.title; li.append(b, t); return li;
    }));
    for (const b of dial.querySelectorAll(".seg button")) b.setAttribute("aria-pressed", +b.dataset.n === have);
  }
  const point = (e) => {
    const box = face.getBoundingClientRect(), x = e.clientX - box.left - box.width / 2, y = e.clientY - box.top - box.height / 2;
    draw(((Math.atan2(y, x) * 30 / Math.PI + 75) % 60) || 60);
  };
  face.addEventListener("pointerdown", (e) => { face.setPointerCapture(e.pointerId); point(e); });
  face.addEventListener("pointermove", (e) => { if (face.hasPointerCapture(e.pointerId)) point(e); });
  face.addEventListener("keydown", (e) => {
    const step = { ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1, PageUp: 5, PageDown: -5 }[e.key];
    if (step) { e.preventDefault(); draw(have + step); }
  });
  for (const b of dial.querySelectorAll(".seg button")) b.addEventListener("click", () => draw(+b.dataset.n));
  dial.hidden = false;
  draw(all);
}

// ---------- reading: only time with the page in view counts ----------
const reading = $("[data-reading]");
if (reading) {
  const id = reading.dataset.reading, enough = Math.max(20, reading.dataset.minutes * 15);   // a quarter of the expected time
  let unsent = 0, total = 0, atEnd = false, finished = false, lastMove = Date.now();
  const send = () => { if (unsent) { const n = unsent; unsent = 0; mark(id, "opened", true, n).catch(() => { unsent = Math.min(60, unsent + n); }); } };
  const check = () => { if (atEnd && total >= enough && !finished) { finished = true; mark(id, "finished").catch(() => { finished = false; }); } };
  for (const event of ["scroll", "pointerdown", "keydown"]) addEventListener(event, () => { lastMove = Date.now(); }, { passive: true });
  addEventListener("scroll", () => {
    const end = $("#end").getBoundingClientRect().top + scrollY - innerHeight;
    $("#bar").style.transform = `scaleX(${Math.min(1, scrollY / Math.max(1, end))})`;
  }, { passive: true });
  setInterval(() => {
    if (document.visibilityState !== "visible" || Date.now() - lastMove > 120000) return;    // asleep on the table
    unsent++; total++; check();
    if (unsent >= 15) send();
  }, 1000);
  new IntersectionObserver(([e]) => { atEnd = e.isIntersecting; check(); }).observe($("#end"));
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") send(); });
  addEventListener("pagehide", send);
}

// ---------- find in this issue ----------
const find = $("#find");
if (find) find.addEventListener("input", () => {
  const words = find.value.toLowerCase().split(/\s+/).filter(Boolean);
  for (const r of $$(".rowb")) r.hidden = !words.every((w) => r.dataset.find.includes(w));
  for (const d of $$("details")) d.open = words.length > 0;
  for (const box of [...$$(".src"), ...$$(".sec")]) box.hidden = !box.querySelector(".rowb:not([hidden])");
});

// ---------- the report ----------
const report = $("#report");
async function refreshReport() {
  if (!report) return;
  const reply = await fetch(`/issue/${report.dataset.issue}/report.txt`).catch(() => null);
  if (reply && reply.ok && !reply.redirected) $("#text").value = await reply.text();
}
if (report) {
  const form = $("#verdict");
  let wait;
  const save = async () => {
    clearTimeout(wait);
    try {
      await post(`/issue/${report.dataset.issue}/verdict`, new URLSearchParams(new FormData(form)).toString(), "application/x-www-form-urlencoded");
    } catch { return fail(); }
    await refreshReport();
  };
  form.addEventListener("submit", (e) => e.preventDefault());
  form.addEventListener("change", save);
  form.addEventListener("input", (e) => { if (e.target.id === "comment") { clearTimeout(wait); wait = setTimeout(save, 700); } });
  $("#copy").addEventListener("click", async () => {
    await save();
    try { await navigator.clipboard.writeText($("#text").value); $("#copied").textContent = "Copied."; }
    catch { $("#text").select(); $("#copied").textContent = "Select and copy the text below."; }
  });
}
