// Every time on this page was measured, on 3072 x 2048 photos. WALL holds the second at which each photo was finished.
const WALL = [
  [0.1705, 0.3303, 0.4834, 0.6439, 0.8191, 0.9866, 1.139, 1.315, 1.468, 1.623, 1.787, 1.939],
  [0.0166, 0.0326, 0.0477, 0.066, 0.0839, 0.0999, 0.1152, 0.1323, 0.149, 0.1661, 0.1811, 0.1953, 0.2132, 0.2292, 0.2444, 0.2598, 0.2774, 0.2961, 0.314, 0.3287, 0.3445, 0.3602, 0.3745, 0.3898, 0.4063, 0.4211, 0.4353, 0.4525, 0.4691, 0.485, 0.5002, 0.5177, 0.5343, 0.5512, 0.568, 0.5842, 0.6037, 0.6217, 0.6384, 0.6565, 0.6748, 0.6944, 0.7128, 0.7276, 0.7442, 0.7613, 0.7762, 0.7943, 0.8126, 0.8282, 0.8431, 0.8612, 0.8779, 0.8932, 0.9081, 0.9241, 0.9409, 0.9577, 0.9732, 0.9876, 1.004, 1.021, 1.036, 1.051, 1.068, 1.088, 1.105, 1.12, 1.135, 1.152, 1.166, 1.183, 1.199, 1.215, 1.23, 1.248, 1.266, 1.284, 1.299, 1.315, 1.332, 1.349, 1.365, 1.379, 1.396, 1.412, 1.427, 1.442, 1.459, 1.477, 1.495, 1.51, 1.526, 1.542, 1.556, 1.573, 1.59, 1.606, 1.621, 1.638, 1.657, 1.673, 1.688, 1.706, 1.723, 1.74, 1.757, 1.772, 1.788, 1.804, 1.819, 1.834, 1.851, 1.87, 1.887, 1.901, 1.916, 1.932, 1.946, 1.962, 1.979, 1.994],
];
const JOBS = [
  {"pic":"median","name":"Remove noise","what":"Cleaning the specks out of a grainy photo.","them":2498,"us":1.741,"who":"Pillow"},
  {"pic":"blur","name":"Blur","what":"Softening a photo, for a background or to hide something.","them":101.9,"us":3.219,"who":"Pillow"},
  {"pic":"sharpen","name":"Sharpen","what":"Bringing out the fine detail.","them":127.9,"us":2.516,"who":"Pillow"},
  {"pic":"rotate","name":"Rotate","what":"Turning a photo by a few degrees.","them":202.7,"us":3.236,"who":"Pillow"},
  {"pic":"quantize","name":"Fewer colours","what":"Cutting a photo down to 64 colours.","them":281,"us":4.047,"who":"Pillow"},
  {"pic":"compress","name":"Compress","what":"Making a JPEG smaller: 1,121 KB becomes 653 KB, and you can’t see the change.","them":291.4,"us":15.31,"who":"sharp"},
  {"pic":"logo","name":"Add a logo","what":"Resizing a photo and putting a logo on it.","them":67.5,"us":6.795,"who":"sharp"},
];

const $ = (id) => document.getElementById(id);
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;

// The race
const tiles = WALL.map((times, lane) => times.map((_, i) => {
  const tile = $("w" + lane).appendChild(document.createElement("i")), n = i % 24;
  return [tile, `${(n % 6) * 20}% ${Math.floor(n / 6) * 100 / 3}%`];
}));
let running = 0;
function show(s) {
  $("clock").textContent = Math.min(2, s).toFixed(2) + " s";
  WALL.forEach((times, lane) => {
    let done = 0;
    times.forEach((at, i) => { const on = s >= at; done += on; tiles[lane][i][0].style.backgroundPosition = on ? tiles[lane][i][1] : ""; });
    $("n" + lane).textContent = done;
  });
}
function race() {
  cancelAnimationFrame(running);
  const start = performance.now() + 350;
  (function step(now) { const s = Math.max(0, (now - start) / 1000); show(s); if (s < 2) running = requestAnimationFrame(step); })(performance.now());
}
$("again").onclick = race;
show(2);
if (!calm) { const sheet = new Image(); sheet.onload = race; sheet.src = "img/photos.webp"; }

// Tabs: click, or the arrow keys
function tabs(list, pick) {
  const all = [...list.children];
  const choose = (i, focus) => { all.forEach((b, n) => { b.setAttribute("aria-selected", n === i); b.tabIndex = n === i ? 0 : -1; }); if (focus) all[i].focus(); pick(i); };
  all.forEach((b, i) => {
    b.onclick = () => choose(i);
    b.onkeydown = (e) => { const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (d) choose((i + d + all.length) % all.length, true); };
  });
  choose(0);
}

// The jobs
const cmp = $("cmp"), slider = cmp.querySelector("input");
slider.oninput = () => cmp.style.setProperty("--at", `calc(22px + (100% - 44px) * ${slider.value / 100})`);
const ms = (t) => (t >= 100 ? Math.round(t).toLocaleString("en-US") : t.toFixed(1)) + " ms";
const gain = (g) => (g >= 9.95 ? Math.floor(g).toLocaleString("en-US") : (Math.floor(g * 10) / 10).toFixed(1)) + "x"; // never rounded up
for (const j of JOBS) { const b = $("jobtabs").appendChild(document.createElement("button")); b.role = "tab"; b.textContent = j.name; }
tabs($("jobtabs"), (i) => {
  const j = JOBS[i];
  cmp.querySelector(".before").src = `img/${j.pic}-before.webp`;
  cmp.querySelector(".after").src = `img/${j.pic}-after.webp`;
  cmp.querySelector(".after").alt = `A photo after this job: ${j.name.toLowerCase()}`;
  slider.value = j.pic === "logo" ? 20 : 50; slider.oninput(); // the logo sits in the middle
  $("gain").textContent = gain(j.them / j.us); $("what").textContent = `faster than ${j.who}. ${j.what}`;
  $("them").textContent = j.who; $("t0").textContent = ms(j.them); $("t1").textContent = ms(j.us);
  $("b1").style.width = `${100 * j.us / j.them}%`;
  if (!calm) for (const b of ["b0", "b1"]) $(b).animate([{ transform: "scaleX(0)" }, { transform: "none" }], { duration: 400, easing: "cubic-bezier(.2,.8,.2,1)" });
});

// The code, and its copy buttons
const samples = document.querySelectorAll(".tint > .code");
tabs($("langs"), (i) => samples.forEach((s, n) => { s.hidden = n !== i; }));
for (const box of document.querySelectorAll(".code")) {
  const b = box.appendChild(document.createElement("button")); b.textContent = "Copy";
  b.onclick = async () => {
    const text = [...box.querySelector("pre").childNodes].filter((n) => n.nodeName !== "DEL").map((n) => n.textContent).join("").trim();
    try { await navigator.clipboard.writeText(text); b.textContent = "Copied"; } catch { b.textContent = "Couldn’t copy"; }
    setTimeout(() => { b.textContent = "Copy"; }, 1500);
  };
}
