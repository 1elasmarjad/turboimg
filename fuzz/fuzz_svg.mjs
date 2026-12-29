// Draws hostile and damaged SVGs with our Node package. Each must give a picture or a plain error, in
// bounded time and memory: the process never dies and the engine never traps.
//
//   tools/dev.sh node fuzz/fuzz_svg.mjs [--seconds 60] [--seed 1] [--replay FILE]
//
// Files that break us are saved to build/fuzz/. Runs with one seed make the same files.

import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { drawings } from '../tests/sharp_svg_set.mjs';

const here = fileURLToPath(import.meta.url);
const root = path.dirname(path.dirname(here));
const sharp = createRequire(import.meta.url)(path.join(root, 'bindings/node'));
const out = path.join(root, 'build/fuzz');

const option = (name, other) => { const i = process.argv.indexOf(`--${name}`); return i < 0 ? other : process.argv[i + 1]; };
const seconds = Number(option('seconds', 60));
const seed = Number(option('seed', 1));

// No file may take longer than this, nor the process hold more than this.
const MOST_MS = 8000;
const MOST_MB = 5000;

const head = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"';
const svg = (body, size = 'width="200" height="200"') => `${head} ${size}>${body}</svg>`;
const times = (n, text) => Array.from({ length: n }, (_, i) => (typeof text === 'function' ? text(i) : text)).join('');
const nested = (n, a, b, inner = '') => a.repeat(n) + inner + b.repeat(n);
const href = (text) => `data:image/svg+xml;base64,${Buffer.from(text).toString('base64')}`;
const matryoshka = (n) => { let s = svg('<rect width="9" height="9"/>', ''); for (let i = 0; i < n; i++) s = svg(`<image href="${href(s)}"/><image x="9" href="${href(s)}"/>`, ''); return s; };

const hostile = {
  'deep groups': svg(nested(200, '<g opacity=".9">', '</g>', '<rect width="200" height="200"/>')),
  'deeper groups': svg(nested(100000, '<g>', '</g>')),
  'deep and never closed': `${head}>${'<g>'.repeat(300000)}`,
  'wide': svg(times(300000, '<g/>')),
  'huge size': svg('<rect width="100%" height="100%"/>', 'width="1e9" height="1e9"'),
  'endless size': svg('', 'width="1e999" height="1e999"'),
  'no number': svg('<rect width="NaN" height="Infinity"/><circle r="1e308" stroke="red" stroke-width="1e308"/>'),
  'large layers': svg(nested(30, '<g opacity=".9" style="isolation:isolate">', '</g>', '<rect width="30000" height="8000"/>'), 'width="30000" height="8000"'),
  'large filter': svg(`<filter id="f" x="0" y="0" width="1" height="1">${times(100, (i) => `<feGaussianBlur stdDeviation="${i}"/>`)}</filter><rect width="8000" height="8000" filter="url(#f)"/>`, 'width="8000" height="8000"'),
  'blur of everything': svg('<filter id="f" x="-1e9" y="-1e9" width="1e10" height="1e10"><feGaussianBlur stdDeviation="1e9"/></filter><rect width="99" height="99" filter="url(#f)"/>'),
  'morphology': svg('<filter id="f"><feMorphology radius="1e9"/><feMorphology operator="dilate" radius="500"/></filter><rect width="199" height="199" filter="url(#f)"/>'),
  'turbulence': svg('<filter id="f"><feTurbulence baseFrequency="1e9" numOctaves="1000000000" seed="1e99"/></filter><rect width="199" height="199" filter="url(#f)"/>'),
  'convolve': svg(`<filter id="f"><feConvolveMatrix order="60" kernelMatrix="${times(3600, '1 ')}"/></filter><rect width="1999" height="1999" filter="url(#f)"/>`, 'width="2000" height="2000"'),
  'use of itself': svg('<g id="a"><use href="#a"/></g><use id="b" href="#b"/><use id="c" href="#d"/><use id="d" href="#c"/><svg id="e"><use href="#e"/></svg>'),
  'use bomb': svg(`<g id="g0"><rect width="9" height="9"/></g>${times(40, (i) => `<g id="g${i + 1}"><use href="#g${i}"/><use href="#g${i}" x="1"/><use href="#g${i}" y="1"/></g>`)}`),
  'use bomb in bounds': `${head}><g opacity=".5">${times(40, (i) => (i ? `<g id="g${i}" opacity=".5"><use href="#g${i - 1}"/><use href="#g${i - 1}" x="1"/></g>` : '<g id="g0"><rect width="9" height="9"/></g>'))}</g></svg>`,
  'clip of itself': svg('<clipPath id="a" clip-path="url(#b)"><rect width="99" height="99" clip-path="url(#a)"/></clipPath><clipPath id="b" clip-path="url(#a)"><rect width="99" height="99"/></clipPath><rect width="99" height="99" clip-path="url(#a)"/>'),
  'mask of itself': svg('<mask id="a" mask="url(#a)"><rect width="99" height="99" mask="url(#a)"/></mask><rect width="99" height="99" mask="url(#a)"/>'),
  'mask bomb': svg(`${times(40, (i) => `<mask id="m${i}"><g mask="url(#m${i + 1})"><rect width="99" height="99" fill="#fff" mask="url(#m${i + 1})"/><rect width="50" height="99" fill="#fff" mask="url(#m${i + 1})"/></g></mask>`)}<rect width="99" height="99" mask="url(#m0)"/>`),
  'pattern of itself': svg('<pattern id="p" width="9" height="9" patternUnits="userSpaceOnUse"><rect width="9" height="9" fill="url(#p)"/></pattern><rect width="99" height="99" fill="url(#p)"/>'),
  'pattern bomb': svg(`${times(40, (i) => `<pattern id="p${i}" width=".5" height=".5"><rect width="99" height="99" fill="url(#p${i + 1})"/><rect width="99" height="98" fill="url(#p${i + 1})"/></pattern>`)}<rect width="199" height="199" fill="url(#p0)"/>`),
  'marker of itself': svg('<marker id="m" markerWidth="9" markerHeight="9"><path d="M0 0L9 9L9 0" marker-start="url(#m)" marker-mid="url(#m)"/></marker><path d="M0 0L9 9L99 0" marker-mid="url(#m)"/>'),
  'markers': svg(`<marker id="m" markerWidth="900" markerHeight="900"><circle r="400"/></marker><path d="M0 0${times(100000, (i) => `L${i % 200} ${i % 77}`)}" marker-mid="url(#m)"/>`),
  'gradient of itself': svg('<linearGradient id="a" href="#b"/><linearGradient id="b" href="#a"/><rect width="99" height="99" fill="url(#a)"/>'),
  'many stops': svg(`<linearGradient id="a">${times(100000, (i) => `<stop offset="${i / 1e5}" stop-color="#${(i % 4096).toString(16).padStart(3, '0')}"/>`)}</linearGradient><rect width="199" height="199" fill="url(#a)"/>`),
  'entity bomb': `<!DOCTYPE svg [<!ENTITY a "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa">${times(20, (i) => `<!ENTITY ${'bcdefghijklmnopqrstuvw'[i]} "${times(10, `&${'abcdefghijklmnopqrstuvw'[i]};`)}">`)}]>${svg('<text>&u;</text>')}`,
  'entity bomb of elements': `<!DOCTYPE svg [<!ENTITY a "<g/>">${times(20, (i) => `<!ENTITY ${'bcdefghijklmnopqrstuvw'[i]} "${times(10, `&${'abcdefghijklmnopqrstuvw'[i]};`)}">`)}]>${svg('&u;')}`,
  'entity of itself': `<!DOCTYPE svg [<!ENTITY a "&b;"><!ENTITY b "&a;">]>${svg('<text>&a;</text>')}`,
  'entity from a file': `<!DOCTYPE svg [<!ENTITY a SYSTEM "file:///etc/passwd"><!ENTITY % b SYSTEM "http://127.0.0.1/"> %b;]>${svg('<text>&a;</text>')}`,
  'stylesheet bomb': svg(`<style>${times(20000, (i) => `g g g g * .c${i} > rect:first-child{fill:red}`)}</style>${times(2000, '<g><g><g><g><rect class="a b c" width="9" height="9"/></g></g></g></g>')}`),
  'stylesheet of junk': svg(`<style>${times(5000, '@media{{{([')} a{b:c;;;}}}</style><rect width="9" height="9"/>`),
  'long path': svg(`<path d="M0 0${times(500000, (i) => `L${(i * 7919) % 200} ${(i * 104729) % 200}`)}" stroke="red" fill-rule="evenodd"/>`),
  'long round stroke': svg(`<path d="M0 0${times(100000, (i) => `L${(i * 7919) % 200} ${(i * 104729) % 200}`)}" stroke="red" fill="none" stroke-width="90" stroke-linejoin="round"/>`),
  'tiny dashes': svg('<path d="M0 0L1e6 1e6" stroke="red" stroke-width="3" stroke-dasharray="1e-6 1e-6"/><circle r="1e9" stroke="blue" stroke-dasharray=".001"/>'),
  'far away': svg('<path d="M-1e30 -1e30L1e30 1e30L1e300 0C1e38 1e38 -1e38 1e38 5 5z" stroke="red" stroke-width="1e20"/><rect x="1e18" width="1e18" height="1e18"/>'),
  'huge arcs': svg('<path d="M0 0A1e20 1e-20 45 1 1 1e10 1e10A0 0 0 0 0 5 5 A 1e-300 1 0 0 1 9 9" stroke="red"/>'),
  'odd matrices': svg('<g transform="matrix(1e200 0 0 1e200 0 0)"><rect width="9" height="9"/></g><g transform="scale(0)"><rect width="9" height="9"/></g><g transform="matrix(1e-200 1 1 1e200 1e300 0) skewX(90)"><text>x</text></g>'),
  'huge letters': svg('<text font-size="1e9">A</text><text font-size="100000" y="50000">Ag</text><text font-size="1e-9">A</text><text letter-spacing="1e30">AB</text>'),
  'a long text': svg(`<text font-size="9">${times(200000, 'word ')}</text>`),
  'all of unicode': svg(`<text>${times(60000, (i) => ([0x26, 0x3c].includes(i) || i < 32 || (i >= 0xd800 && i < 0xe000) ? ' ' : String.fromCodePoint(i)))}</text>`),
  'deep spans': svg(`<text>${nested(200, '<tspan dx="1" text-decoration="underline">', '</tspan>', 'x')}</text>`),
  'tref of its own text': svg('<text id="t">a<tref href="#t"/></text><text id="u"><tref href="#v"/></text><text id="v"><tref href="#u"/></text>'),
  'picture in picture': matryoshka(7),
  'many large pictures': svg(`<image id="i" width="9" height="9" href="data:image/png;base64,PICTURE"/>${times(3000, (i) => `<use href="#i" x="${i % 100}"/>`)}`),
  'broken pictures': svg(['png;base64,iVBORw0KGgo=', 'png;base64,', 'jpeg;base64,/9j/4AAQ', 'gif;base64,R0lGODlh', 'webp;base64,UklGRg==', 'svg+xml,<svg', ',,,', ';base64'].map((d) => `<image width="9" height="9" href="data:image/${d.replace('<', '&lt;')}"/>`).join('')),
  'tiny pattern': svg('<pattern id="p" width="1e-9" height="1e-9" patternUnits="userSpaceOnUse"><rect width="1" height="1"/></pattern><rect width="199" height="199" fill="url(#p)"/>'),
  'huge pattern': svg('<pattern id="p" width="1e9" height="1e9" patternUnits="userSpaceOnUse"><rect width="1" height="1"/></pattern><rect width="199" height="199" fill="url(#p)"/>'),
  'tiny view': svg('<rect width="1" height="1"/>', 'width="200" height="200" viewBox="0 0 1e-300 1e-300"'),
  'odd view': svg('<rect width="1" height="1"/>', 'viewBox="-1e308 -1e308 1e308 1e308"')
};

// Repeatable random numbers.
const dice = (n) => { let s = n >>> 0; return (k) => { s = (s + 0x6d2b79f5) >>> 0; let t = Math.imul(s ^ (s >>> 15), 1 | s); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) % k; }; };

const words = ['0', '-1', '1e9', '-1e9', '1e-9', '1e38', 'NaN', '100%', '-50%', '.', '', '9'.repeat(400), 'url(#a)', 'url(#p)', 'url(#g)', 'url(#f)', 'url(#c)', 'url(#m)', '#a', 'none', 'inherit', 'blur(9px)', 'rotate(45)', 'scale(-1e5)', '1em', '1in', '&lt;', '&#0;', '&#x10ffff;'];

/** One of the drawings with some of its text changed: values swapped, parts repeated, removed or moved. */
const damaged = (n) => {
  const roll = dice(n);
  let s = drawings[roll(drawings.length)].svg;
  if (roll(4) === 0) { const other = drawings[roll(drawings.length)].svg; const [a, b] = [s.lastIndexOf('</svg>'), other.indexOf('>') + 1]; if (a > 0) s = s.slice(0, a) + other.slice(b); }
  for (let i = 1 + roll(6); i > 0; i--) {
    const values = [...s.matchAll(/="([^"]*)"/g)];
    const kind = roll(6);
    if (kind < 3 && values.length) {
      const v = values[roll(values.length)];
      s = s.slice(0, v.index + 2) + words[roll(words.length)] + s.slice(v.index + 2 + v[1].length);
    } else if (kind === 3) {
      const at = roll(s.length + 1); const n2 = roll(60);
      s = s.slice(0, at) + s.slice(at, at + n2).repeat(roll(9)) + s.slice(at + n2);
    } else if (kind === 4) {
      const [a, b] = [roll(s.length + 1), roll(s.length + 1)];
      s = s.slice(0, a) + s.slice(b, b + roll(200)) + s.slice(a);
    } else {
      const at = roll(s.length + 1);
      s = s.slice(0, at) + String.fromCharCode(32 + roll(96)) + s.slice(at + 1);
    }
  }
  return s;
};

const text = async (name) => {
  if (name.startsWith('#')) return damaged(Number(name.slice(1)));
  if (name.startsWith('/')) return fs.readFileSync(name);
  const s = hostile[name];
  if (!s.includes('PICTURE')) return s;
  const flat = await sharp({ create: { width: 5000, height: 5000, channels: 3, background: 'red' } }).png().toBuffer();
  return s.replace('PICTURE', flat.toString('base64'));
};

const draw = async (name) => {
  const d = Buffer.from(await text(name));
  const start = performance.now();
  let end = 'drawn';
  // A drawing without a size may turn out as large as sharp allows, which says nothing about us.
  try { await sharp(d, { limitInputPixels: name.startsWith('#') ? 4e6 : 268402689 }).raw().toBuffer(); } catch (e) { end = e.message; }
  const ms = performance.now() - start;
  const mb = process.resourceUsage().maxRSS / 1024;
  if (/engine status/.test(end)) return `trap: ${end}`;
  if (ms > MOST_MS) return `took ${(ms / 1000).toFixed(1)} s`;
  if (mb > MOST_MB) return `took ${mb.toFixed(0)} MB`;
  return { end, ms, mb };
};

if (process.argv[2] === '--child') {
  // Names come in on the command line; one line goes out before each, so that a death has a name.
  for (const name of process.argv.slice(3)) {
    fs.writeSync(1, `> ${name}\n`);
    const r = await draw(name);
    fs.writeSync(1, `${JSON.stringify(typeof r === 'string' ? { bad: r } : r)}\n`);
  }
  process.exit(0);
}

let bad = 0;
const ends = new Map();
const run = async (names, loud) => {
  while (names.length) {
    const child = spawnSync(process.execPath, [here, '--child', ...names], { encoding: 'utf8', maxBuffer: 1e9, timeout: 60000 + names.length * 1000 });
    const lines = child.stdout.split('\n').filter(Boolean);
    let last = 0;
    const fail = async (name, why) => {
      bad++;
      fs.mkdirSync(out, { recursive: true });
      const file = path.join(out, `${name.replace(/\W+/g, '-')}.svg`);
      fs.writeFileSync(file, await text(name));
      console.log(`BAD ${name}: ${why}; saved to ${file}`);
    };
    for (let i = 0; i < lines.length; i += 2) {
      const name = lines[i].slice(2);
      last = names.indexOf(name) + 1;
      if (i + 1 >= lines.length) { await fail(name, `the process died (${child.signal ?? child.status})`); continue; }
      const r = JSON.parse(lines[i + 1]);
      if (r.bad) { await fail(name, r.bad); continue; }
      if (loud) console.log(`${name.padEnd(26)} ${r.ms.toFixed(0).padStart(6)} ms  ${r.end.slice(0, 90)}`);
      const kind = r.end === 'drawn' ? 'drawn' : 'refused';
      ends.set(kind, (ends.get(kind) ?? 0) + 1);
    }
    if (last === 0) throw new Error(child.stderr);
    names = names.slice(last);
  }
};

const replay = option('replay');
if (replay) {
  await run([path.resolve(replay)], true);
} else {
  for (const name of Object.keys(hostile)) await run([name], process.argv.includes('-v'));
  const start = Date.now();
  for (let i = 0; Date.now() - start < seconds * 1000; i += 200) await run(Array.from({ length: 200 }, (_, k) => `#${seed * 1e6 + i + k}`));
}
console.log(`${[...ends].map(([k, n]) => `${n} ${k}`).join(', ')}, ${bad} bad`);
process.exitCode = bad ? 1 : 0;
