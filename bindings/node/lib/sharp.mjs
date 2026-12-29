// The native side of the package: what sharp's C++ addon offers, on top of the turboimg engine.
// This file replaces sharp's own `sharp.mjs`, which looked for a prebuilt libvips addon.

import { createRequire } from "node:module"
import { availableParallelism } from "node:os";

import blob from './blob.mjs';

const require = createRequire(import.meta.url);

let addon;
try {
  addon = require(`../build/${process.platform}-${process.arch}/turboimg.node`);
} catch (err) {
  throw new Error(`Could not load the turboimg engine for ${process.platform}-${process.arch}: ${err.message}`);
}

// Pictures in CMYK that carry no profile are read with this one, the same as in libvips.
addon.setInks(require.resolve('../lib/profiles/cmyk.icm'));

const kinds = { pipeline: 0, metadata: 1, stats: 2, distance: 3 };

// Put binary fields back where the JSON points at them.
const parse = (json, blobs) => {
  const info = JSON.parse(json);
  if (blobs) {
    for (const key in info) {
      const value = info[key];
      if (value && typeof value === 'object' && 'at' in value && 'len' in value) {
        info[key] = blobs.subarray(value.at, value.at + value.len);
      }
    }
  }
  if (info.gainMap) info.gainMap = { image: info.gainMap };
  return info;
};

const job = (kind, options, done) => {
  const { blob: opts, inputs } = blob(options);
  const fileOut = kind === kinds.pipeline && options.fileOut ? options.fileOut : null;
  addon.run(kind, opts, inputs, fileOut, (error, json, blobs, data) => {
    if (error) return done(new Error(error));
    const info = parse(json, blobs);
    if (info.error !== undefined) return done(new Error(info.error));
    if (info.warnings) {
      for (const warning of info.warnings) options.debuglog?.(warning);
      delete info.warnings;
    }
    done(null, info, data);
  });
};

const pipeline = (options, callback) => {
  job(kinds.pipeline, options, (err, info, data) => {
    if (err) {
      callback(err);
    } else if (options.fileOut) {
      callback(null, info);
    } else {
      callback(null, options.typedArrayOut ? new Uint8Array(data) : data, info);
    }
    options.queueListener(addon.counters().queue);
  });
  options.queueListener(addon.counters().queue);
};

// Reading the header of a file already in memory takes a few microseconds, far less than handing the
// work to another thread and back, so that is done at once. The answer still comes later, as always.
const QUICK_BYTES = 1 << 20;
const metadata = (options, callback) => {
  const { buffer } = options.input;
  if (!ArrayBuffer.isView(buffer) || buffer.byteLength > QUICK_BYTES) {
    return job(kinds.metadata, { input: options.input }, callback);
  }
  const { blob: opts, inputs } = blob({ input: options.input });
  const [error, json, blobs] = addon.run(kinds.metadata, opts, inputs, null, null);
  const info = error ? { error } : parse(json, blobs);
  process.nextTick(info.error === undefined ? () => callback(null, info) : () => callback(new Error(info.error)));
};
const stats = (options, callback) => job(kinds.stats, { input: options.input }, callback);

/** The largest colour difference between two files of the same shape. Used by tests. */
const _maxColourDistance = (a, b) => {
  const { blob: opts, inputs } = blob({ pair: [{ file: a }, { file: b }] });
  const [error, json] = addon.run(kinds.distance, opts, inputs, null, null);
  if (error) throw new Error(error);
  const info = JSON.parse(json);
  if (info.error !== undefined) throw new Error(info.error);
  return info.distance;
};

// Results are never kept, so there are no files or items to count, and those limits only read back. The
// memory is that of the big buffers finished jobs leave for the next ones.
const MB = 1024 * 1024;
const limits = { memory: 50, files: 20, items: 100 };
const cache = (memory, files, items) => {
  if (Number.isInteger(memory)) limits.memory = memory;
  if (Number.isInteger(files)) limits.files = files;
  if (Number.isInteger(items)) limits.items = items;
  const { current, high } = Number.isInteger(memory) ? addon.memory(memory * MB) : addon.memory();
  return {
    memory: { current: Math.round(current / MB), high: Math.round(high / MB), max: limits.memory },
    files: { current: 0, max: limits.files },
    items: { current: 0, max: limits.items }
  };
};

// How many threads one job may use. Jobs that run at the same time share the processor in any case.
let threads = availableParallelism();
const concurrency = (n) => {
  if (Number.isInteger(n)) {
    threads = n > 0 ? Math.min(n, 1024) : availableParallelism();
    addon.threads(n > 0 ? threads : 0);
  }
  return threads;
};

// The engine picks its own loops for the processor it runs on. This only reads back.
let vectors = true;
const simd = (on) => {
  if (typeof on === 'boolean') vectors = on;
  return vectors;
};

const suffixes = {
  jpeg: ['.jpg', '.jpeg', '.jpe', '.jfif'],
  png: ['.png'],
  webp: ['.webp'],
  tiff: ['.tif', '.tiff'],
  gif: ['.gif'],
  svg: ['.svg', '.svgz', '.svg.gz']
};

const format = () => {
  const formats = {};
  for (const id of ['jpeg', 'png', 'webp', 'tiff', 'magick', 'openslide', 'dz', 'ppm', 'fits', 'gif', 'svg', 'heif', 'pdf', 'vips', 'jp2', 'jxl', 'rad', 'dcraw']) {
    const can = id in suffixes;
    formats[id] = {
      id,
      input: { file: can, buffer: can, stream: can, ...(can ? { fileSuffix: suffixes[id] } : {}) },
      output: { file: can, buffer: can, stream: can }
    };
  }
  // Drawings can only be read.
  formats.svg.output = { file: false, buffer: false, stream: false };
  // libvips' own files are read and written on disk only.
  formats.vips = {
    id: 'vips',
    input: { file: true, buffer: false, stream: false, fileSuffix: ['.v', '.vips'] },
    output: { file: true, buffer: false, stream: false }
  };
  // Pyramids of tiles can only be written.
  formats.dz.output = { file: true, buffer: true, stream: true };
  formats.raw = {
    id: 'raw',
    input: { file: false, buffer: true, stream: true },
    output: { file: false, buffer: true, stream: true }
  };
  return formats;
};

// The version of libvips whose results the engine reproduces.
const libvipsVersion = () => ({ semver: '8.18.8', isGlobal: false, isWasm: false });

const blocked = new Set();
const block = (operations, state) => {
  for (const name of operations) {
    if (state) blocked.add(name); else blocked.delete(name);
  }
};

export default {
  pipeline,
  metadata,
  stats,
  cache,
  concurrency,
  counters: () => addon.counters(),
  simd,
  format,
  libvipsVersion,
  block,
  _maxColourDistance,
  _isUsingJemalloc: () => true,
  _isUsingX64V2: () => true
};
