// Runs sharp's own unit tests, unedited, against the package in bindings/node.
//
//   node tests/run_sharp_suite.mjs [names] [--verbose] [--jobs N] [--timeout seconds]
//
// The tests load `../../`, `../../dist/*.cjs` and `../fixtures`, and write next to the fixtures. So
// each run gets a scratch folder laid out like sharp's repository: a fresh copy of its tests, with
// `dist` and `package.json` being ours. Nothing here loads the real sharp.
//
// SHARP_SRC (default ~/ti/sharp-src) is a checkout of sharp 0.35.6. SHARP_TEST_MODULES holds the
// tests' own packages; `tools/dev.sh sharp` sets it.
//
// Failures listed in sharp_known_failures.txt are counted and printed like any other, by cause, but
// the exit status is 1 only when something else failed.

import { spawn } from 'node:child_process';
import { cpSync, mkdtempSync, readdirSync, readFileSync, rmSync, symlinkSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const ours = path.join(root, 'bindings/node');
const source = process.env.SHARP_SRC || path.join(homedir(), 'ti/sharp-src');
const modules = process.env.SHARP_TEST_MODULES || path.join(homedir(), 'ti/sharp-tests/node_modules');

const args = process.argv.slice(2);
const flag = (name) => { const i = args.indexOf(name); return i < 0 ? false : (args.splice(i, 1), true); };
const value = (name, usual) => { const i = args.indexOf(name); return i < 0 ? usual : Number(args.splice(i, 2)[1]); };
const verbose = flag('--verbose');
const jobs = value('--jobs', 4);
const seconds = value('--timeout', 180);

const scratch = mkdtempSync(path.join(tmpdir(), 'ti-sharp-'));
cpSync(path.join(source, 'test'), path.join(scratch, 'test'), { recursive: true });
// 'junction' only means something on Windows, where a real symlink takes administrator rights.
symlinkSync(path.join(ours, 'dist'), path.join(scratch, 'dist'), 'junction');
cpSync(path.join(ours, 'package.json'), path.join(scratch, 'package.json'));
symlinkSync(modules, path.join(scratch, 'node_modules'), 'junction');

const wanted = args.map((a) => path.basename(a).replace(/\.js$/, ''));
const files = readdirSync(path.join(scratch, 'test/unit'))
  .filter((f) => f.endsWith('.js') && (wanted.length === 0 || wanted.includes(f.slice(0, -3))));

const runFile = (file) => new Promise((resolve) => {
  const child = spawn(process.execPath, ['--test', '--test-reporter=tap', '--test-timeout=60000', path.join('test/unit', file)],
    { cwd: scratch, env: { ...process.env, NODE_TEST_CONTEXT: undefined }, detached: true });
  let out = '';
  let stopped = false;
  child.stdout.on('data', (d) => { out += d; });
  child.stderr.on('data', (d) => { out += d; });
  const timer = setTimeout(() => {
    stopped = true;
    try { process.kill(process.platform === 'win32' ? child.pid : -child.pid, 'SIGKILL'); } catch {}
  }, seconds * 1000);
  child.on('close', () => {
    clearTimeout(timer);
    resolve(read(file, out, stopped));
  });
});

// Reads the TAP output: leaf tests only, with the first lines of each failure's message.
const read = (file, out, stopped) => {
  const result = { file, pass: 0, fail: 0, skip: 0, stopped, failures: [], crash: '' };
  const lines = out.split('\n');
  const names = [];
  for (let i = 0; i < lines.length; i++) {
    const sub = /^(\s*)# Subtest: (.*)$/.exec(lines[i]);
    if (sub) names[sub[1].length / 4] = sub[2];
    const point = /^(\s*)(not )?ok \d+ - (.*?)( # SKIP.*)?$/.exec(lines[i]);
    if (!point) continue;
    let end = i + 1;
    while (end < lines.length && lines[end].trim() !== '...') end++;
    const block = lines.slice(i + 1, end);
    if (block.some((l) => /type: 'suite'/.test(l))) continue;
    const depth = point[1].length / 4;
    if (depth === 0 && point[3].endsWith(file)) {
      if (point[2] && result.pass + result.fail === 0) result.crash = block.concat(lines.slice(-30)).join('\n');
      continue;
    }
    if (point[4]) result.skip++;
    else if (point[2]) {
      result.fail++;
      const at = block.findIndex((l) => /^\s*error: /.test(l));
      const text = at < 0 ? '' : block.slice(at, at + (verbose ? 14 : 3)).map((l) => l.trim()).join(' ').replace(/^error: (\|-)?\s*/, '');
      const where = block.find((l) => /test\/unit\/.*:\d+:\d+/.test(l) && !/location:/.test(l));
      result.failures.push({ name: names.slice(1, depth).concat(point[3]).join(' > '), text, where: where ? where.trim() : '' });
    } else result.pass++;
  }
  if (result.pass + result.fail + result.skip === 0 && !result.crash) result.crash = out.slice(-1500);
  return result;
};

const print = (r, f) => console.log(
  `FAIL ${r.file}: ${f.name}\n     ${f.text.slice(0, verbose ? 2000 : 240)}${verbose ? '\n     ' + f.where : ''}`);

const results = [];
const queue = files.slice();
try {
  await Promise.all(Array.from({ length: Math.min(jobs, files.length) }, async () => {
    while (queue.length) results.push(await runFile(queue.shift()));
  }));
} finally {
  rmSync(scratch, { recursive: true, force: true });
}

results.sort((a, b) => a.file.localeCompare(b.file));
const total = { pass: 0, fail: 0, skip: 0 };
const known = new Map();
let cause = '';
for (const line of readFileSync(path.join(root, 'tests/sharp_known_failures.txt'), 'utf8').split(/\r?\n/)) {
  if (line.startsWith('## ')) cause = line.slice(3);
  else if (line && !line.startsWith('#')) known.set(line, cause);
}
const causes = new Map();
let fresh = 0;
for (const r of results) {
  for (const f of r.failures) {
    const why = known.get(`${r.file}: ${f.name}`);
    if (why) causes.set(why, (causes.get(why) || 0) + 1);
    else fresh++;
    known.delete(`${r.file}: ${f.name}`);
    if (!why || verbose) print(r, f);
  }
  if (r.crash) console.log(`CRASH ${r.file}\n${r.crash}`);
}
console.log('\nfile                              pass  fail  skip');
for (const r of results) {
  console.log(`${r.file.padEnd(32)}${String(r.pass).padStart(6)}${String(r.fail).padStart(6)}${String(r.skip).padStart(6)}${r.stopped ? '  stopped: out of time' : ''}${r.crash ? '  crashed' : ''}`);
  for (const k in total) total[k] += r[k];
}
console.log(`${'total'.padEnd(32)}${String(total.pass).padStart(6)}${String(total.fail).padStart(6)}${String(total.skip).padStart(6)}`);

if (causes.size) console.log('\nKnown failures, by cause (tests/sharp_known_failures.txt)');
for (const [why, n] of [...causes].sort((a, b) => b[1] - a[1])) console.log(`${String(n).padStart(6)}  ${why}`);
const ran = new Set(results.filter((r) => !r.crash && !r.stopped).map((r) => r.file));
for (const name of known.keys()) if (ran.has(name.split(': ')[0])) console.log(`  now passes, take it off the list: ${name}`);
console.log(`${fresh} failures not on the list`);
process.exitCode = fresh || results.some((r) => r.crash || r.stopped) ? 1 : 0;
