// Times our Node package against the real sharp on everyday jobs.
//
//   tools/w node-bench [words] [--ms N] [--rounds N] [--ours]
//
// Each engine runs in processes of its own, with sharp's settings left at their defaults, and the
// two take turns so a busy moment on the machine hurts both. Every time is the best round's median
// for one job after another; "at once" is jobs a second with eight in flight, as a server runs them.
// Inputs come from sharp's own fixtures and are read into memory first.

import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { homedir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const here = fileURLToPath(import.meta.url);
const root = path.resolve(path.dirname(here), '..');
const REAL = process.env.SHARP_REF || path.join(homedir(), 'ti/sharp-ref/node_modules/sharp');
const OURS = path.join(root, 'bindings/node');
const fixture = (name) => readFileSync(path.join(process.env.SHARP_SRC || path.join(homedir(), 'ti/sharp-src'), 'test/fixtures', name));

const JPG = fixture('2569067123_aca715a2ee_o.jpg'); // 2725x2225
const PNG = fixture('alpha-premultiply-2048x1536-paper.png');
const SMALL = fixture('Landscape_1.jpg'); // 600x450
const WEBP = fixture('4.webp');
const OVER = fixture('alpha-premultiply-1024x768-paper.png');
const GIF = fixture('rotating-squares.gif');
const LABEL = Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" width="600" height="120"><defs><linearGradient id="g"><stop stop-color="#024"/><stop offset="1" stop-color="#08a"/></linearGradient></defs><rect width="600" height="120" rx="24" fill="url(#g)" opacity=".8"/><text x="300" y="75" font-family="sans-serif" font-size="42" fill="#fff" text-anchor="middle">A title over a photo</text></svg>');

const cases = {
  'metadata jpeg': (s) => s(JPG).metadata(),
  'metadata png': (s) => s(PNG).metadata(),
  'jpeg to jpeg, 720 wide': (s) => s(JPG).resize(720).jpeg().toBuffer(),
  'jpeg to mozjpeg, 720 wide': (s) => s(JPG).resize(720).jpeg({ mozjpeg: true }).toBuffer(),
  'jpeg to mozjpeg, full size': (s) => s(JPG).jpeg({ mozjpeg: true }).toBuffer(),
  'jpeg to jpeg, 200x200': (s) => s(JPG).resize(200, 200).jpeg().toBuffer(),
  'small jpeg to jpeg, 200 wide': (s) => s(SMALL).resize(200).jpeg().toBuffer(),
  'jpeg to webp, 720 wide': (s) => s(JPG).resize(720).webp().toBuffer(),
  'jpeg to png, 720 wide': (s) => s(JPG).resize(720).png().toBuffer(),
  'jpeg to jpeg, full size': (s) => s(JPG).jpeg().toBuffer(),
  'jpeg to webp, full size': (s) => s(JPG).webp().toBuffer(),
  'png to png, 720 wide': (s) => s(PNG).resize(720).png().toBuffer(),
  'png to webp, 720 wide': (s) => s(PNG).resize(720).webp().toBuffer(),
  'webp to jpeg, 320 wide': (s) => s(WEBP).resize(320).jpeg().toBuffer(),
  'gif to png, 100 wide': (s) => s(GIF).resize(100).png().toBuffer(),
  'blur 5, jpeg out': (s) => s(JPG).resize(1440).blur(5).jpeg().toBuffer(),
  'blur 5, raw out': (s) => s(JPG).blur(5).raw().toBuffer(),
  'sharpen, jpeg out': (s) => s(JPG).resize(1440).sharpen().jpeg().toBuffer(),
  'composite, jpeg out': (s) => s(JPG).resize(1440).composite([{ input: OVER, top: 100, left: 100 }]).jpeg().toBuffer(),
  'svg text over jpeg, 720 wide': (s) => s(JPG).resize(720).composite([{ input: LABEL, gravity: 'south' }]).jpeg().toBuffer(),
  'svg to png': (s) => s(LABEL).png().toBuffer(),
  'rotate 90, jpeg out': (s) => s(JPG).rotate(90).resize(720).jpeg().toBuffer(),
  'stats': (s) => s(SMALL).stats(),
};

const args = process.argv.slice(2);
const option = (name, or) => (args.includes(name) ? Number(args[args.indexOf(name) + 1]) : or);
const words = args.filter((a, i) => !a.startsWith('--') && !['--ms', '--rounds', '--child'].includes(args[i - 1]));
const names = Object.keys(cases).filter((n) => words.length === 0 || words.some((w) => n.includes(w)));
const budget = option('--ms', 400);

async function child(where) {
  const sharp = require(where);
  const out = {};
  for (const name of names) {
    const job = cases[name];
    for (let i = 0; i < 3; i++) await job(sharp);
    const times = [];
    const end = performance.now() + budget;
    while (performance.now() < end || times.length < 5) {
      const t = performance.now();
      await job(sharp);
      times.push(performance.now() - t);
    }
    times.sort((a, b) => a - b);
    let left = Math.max(16, Math.min(400, Math.round((budget * 4) / times[times.length >> 1])));
    const total = left;
    const t = performance.now();
    await Promise.all(Array.from({ length: 8 }, async () => { while (left-- > 0) await job(sharp); }));
    out[name] = { ms: times[times.length >> 1], rate: (total * 1000) / (performance.now() - t) };
  }
  process.stdout.write(JSON.stringify(out));
}

function measure(where) {
  const pass = ['--ms', String(budget), '--child', where, ...words];
  return JSON.parse(execFileSync(process.execPath, [here, ...pass], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'] }));
}

function main() {
  const best = { [REAL]: {}, [OURS]: {} };
  for (let r = 0; r < option('--rounds', 3); r++) {
    for (const where of args.includes('--ours') ? [OURS] : [REAL, OURS]) {
      for (const [name, got] of Object.entries(measure(where))) {
        const b = (best[where][name] ??= { ms: Infinity, rate: 0 });
        b.ms = Math.min(b.ms, got.ms);
        b.rate = Math.max(b.rate, got.rate);
      }
    }
  }
  const row = (...c) => console.log(c[0].padEnd(32) + c.slice(1).map((v) => String(v).padStart(11)).join(''));
  row('job', 'sharp ms', 'ours ms', 'speedup', 'sharp/s', 'ours/s', 'at once');
  for (const name of names) {
    const a = best[REAL][name];
    const b = best[OURS][name];
    if (!a) { row(name, '', b.ms.toFixed(3), '', '', b.rate.toFixed(0)); continue; }
    row(name, a.ms.toFixed(3), b.ms.toFixed(3), `${(a.ms / b.ms).toFixed(1)}x`, a.rate.toFixed(0), b.rate.toFixed(0), `${(b.rate / a.rate).toFixed(1)}x`);
  }
}

if (args.includes('--child')) await child(args[args.indexOf('--child') + 1]);
else main();
