// Runs sharp's own unit tests, unedited, against the package in bindings/node.
//
//   node tests/run_sharp_suite.mjs [names] [--verbose] [--jobs N] [--timeout seconds]
//
// The tests load `../../`, `../../dist/*.cjs` and `../fixtures`, and write next to the fixtures. So
// each run gets a scratch folder laid out like sharp's repository: a fresh copy of its tests, with
// `dist` and `package.json` being ours. Nothing here loads the real sharp.
//
// SHARP_SRC (default ~/ti/sharp-src) is a checkout of sharp 0.35.6. SHARP_TEST_MODULES (default
// ~/ti/sharp-tests/node_modules) holds the tests' own packages: exif-reader, icc, semver, yauzl.

import { spawn } from 'node:child_process';
import { cpSync, mkdtempSync, readdirSync, rmSync, symlinkSync } from 'node:fs';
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
symlinkSync(path.join(ours, 'dist'), path.join(scratch, 'dist'));
symlinkSync(path.join(ours, 'package.json'), path.join(scratch, 'package.json'));
symlinkSync(modules, path.join(scratch, 'node_modules'));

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
    try { process.kill(-child.pid, 'SIGKILL'); } catch {}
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
for (const r of results) {
  for (const f of r.failures) console.log(`FAIL ${r.file}: ${f.name}\n     ${f.text.slice(0, verbose ? 2000 : 240)}${verbose ? '\n     ' + f.where : ''}`);
  if (r.crash) console.log(`CRASH ${r.file}\n${r.crash}`);
}
console.log('\nfile                              pass  fail  skip');
for (const r of results) {
  console.log(`${r.file.padEnd(32)}${String(r.pass).padStart(6)}${String(r.fail).padStart(6)}${String(r.skip).padStart(6)}${r.stopped ? '  stopped: out of time' : ''}${r.crash ? '  crashed' : ''}`);
  for (const k in total) total[k] += r[k];
}
console.log(`${'total'.padEnd(32)}${String(total.pass).padStart(6)}${String(total.fail).padStart(6)}${String(total.skip).padStart(6)}`);
process.exitCode = total.fail || results.some((r) => r.crash || r.stopped) ? 1 : 0;
