// Packs a job's options into the one compact blob the engine reads, and lists the inputs it needs.
//
// Each entry is: key length (1 byte), key, type (1 byte), payload. Types: 0 false, 1 true, 2 number
// (f64), 3 text (u32 length, UTF-8), 4 numbers (u32 count, f64s), 5 object (u32 length, entries),
// 6 list of objects (u32 length, then each as u32 length and entries). Options that still have their
// default value are left out; the engine knows the same defaults.

import { basename } from 'node:path';

const defaults = {
  topOffsetPre: -1, leftOffsetPre: -1, widthPre: -1, heightPre: -1,
  topOffsetPost: -1, leftOffsetPost: -1, widthPost: -1, heightPost: -1,
  width: -1, height: -1, canvas: 'crop', position: 0, angle: 0, rotationAngle: 0,
  extendTop: 0, extendBottom: 0, extendLeft: 0, extendRight: 0, extendWith: 'background',
  affineIdx: 0, affineIdy: 0, affineOdx: 0, affineOdy: 0, affineInterpolator: 'bilinear',
  kernel: 'lanczos3', fastShrinkOnLoad: true, negateAlpha: true, medianSize: 0, blurSigma: 0,
  precision: 'integer', minAmpl: 0.2, sharpenSigma: 0, sharpenM1: 1, sharpenM2: 2, sharpenX1: 2,
  sharpenY2: 10, sharpenY3: 20, threshold: 0, thresholdGrayscale: true, trimThreshold: -1,
  trimMargin: 0, dilateWidth: 0, erodeWidth: 0, gamma: 0, gammaOut: 0, normaliseLower: 1,
  normaliseUpper: 99, claheWidth: 0, claheHeight: 0, claheMaxSlope: 3, brightness: 1, saturation: 1,
  hue: 0, lightness: 0, extractChannel: -1, ensureAlpha: -1, colourspace: 'srgb',
  colourspacePipeline: 'last', fileOut: '', formatOut: 'input', keepMetadata: 0,
  withMetadataOrientation: -1, withMetadataDensity: 0, withIccProfile: '', withExifMerge: true,
  withXmp: '', loop: -1, jpegQuality: 80, jpegChromaSubsampling: '4:2:0', jpegOptimiseCoding: true,
  jpegQuantisationTable: 0, pngCompressionLevel: 6, pngQuality: 100, pngEffort: 7, pngBitdepth: 8,
  pngDither: 1, webpQuality: 80, webpAlphaQuality: 100, webpPreset: 'default', webpEffort: 4,
  gifBitdepth: 8, gifEffort: 7, gifDither: 1, gifInterFrameMaxError: 0, gifInterPaletteMaxError: 3,
  gifReuse: true, tiffQuality: 80, tiffCompression: 'jpeg', tiffPredictor: 'horizontal',
  tiffBitdepth: 0, tiffTileHeight: 256, tiffTileWidth: 256, tiffXres: 1, tiffYres: 1,
  tiffResolutionUnit: 'inch', rawDepth: 'uchar', timeoutSeconds: 0, booleanFileIn: ''
};

// Options for formats and features this build does not have.
const unused = /^(heif|jxl|jp2|tile[A-Z]|pdf|openSlide|svg[A-Z]|debuglog|queueListener|streamOut|typedArrayOut|resolveWithObject|booleanBufferIn)/;

// What each key's value may be without being sent: its default, and `false` where there is none.
const quiet = new Map(Object.entries(defaults));
const never = Symbol('never sent');
for (const key of ['buffer', 'file', 'withExif', 'withIccProfile']) quiet.set(key, never);
const quietValue = (key) => {
  let value = quiet.get(key);
  if (value === undefined) quiet.set(key, value = unused.test(key) ? never : false);
  return value;
};

let bytes = Buffer.allocUnsafe(8192);
let at = 0;

const reserve = (n) => {
  if (at + n > bytes.length) {
    const bigger = Buffer.allocUnsafe(Math.max(bytes.length * 2, at + n));
    bytes.copy(bigger, 0, 0, at);
    bytes = bigger;
  }
};

const head = (key, type) => {
  reserve(key.length + 16);
  bytes[at++] = key.length;
  at += bytes.latin1Write(key, at);
  bytes[at++] = type;
};

const sized = (write) => {
  reserve(4);
  const start = at;
  at += 4;
  write();
  bytes.writeUInt32LE(at - start - 4, start);
};

const entry = (key, value, inputs) => {
  switch (typeof value) {
    case 'boolean':
      head(key, value ? 1 : 0);
      break;
    case 'number':
      head(key, 2);
      at = bytes.writeDoubleLE(value, at);
      break;
    case 'string':
      head(key, 3);
      sized(() => {
        reserve(value.length * 3);
        at += bytes.utf8Write(value, at);
      });
      break;
    case 'object':
      if (Array.isArray(value)) {
        if (value.length === 0) return;
        if (typeof value[0] === 'object') {
          head(key, 6);
          sized(() => { for (const one of value) sized(() => object(one, inputs)); });
        } else {
          head(key, 4);
          reserve(4 + value.length * 8);
          at = bytes.writeUInt32LE(value.length, at);
          for (const n of value) at = bytes.writeDoubleLE(Number(n), at);
        }
      } else {
        head(key, 5);
        sized(() => object(value, inputs));
      }
  }
};

const isBytes = (value) => ArrayBuffer.isView(value) || Array.isArray(value);

// An image source names its bytes by their place in the list of inputs.
const object = (o, inputs) => {
  if (typeof o.file === 'string') {
    entry('slot', inputs.push(o.file) - 1);
    entry('file', o.file);
  } else if (isBytes(o.buffer)) {
    entry('slot', inputs.push(Array.isArray(o.buffer) ? Buffer.concat(o.buffer) : o.buffer) - 1);
  }
  for (const key in o) {
    const value = o[key];
    if (value === undefined || value === null) continue;
    const usual = quietValue(key);
    if (value === usual || usual === never) continue;
    entry(key, value, inputs);
  }
};

const exifKey = /^exif-ifd([0-9]+)-(.+)$/;

/**
 * @param {Object} options - the options of a Sharp instance
 * @returns {{blob: Buffer, inputs: Array<Buffer|string>}} `blob` is only valid until the next call
 */
export default (options) => {
  at = 0;
  const inputs = [];
  const { withExif, withIccProfile } = options;
  object(options, inputs);
  // Tiles have many options that nobody else needs.
  if (options.formatOut === 'dz' || /\.(dzi|zip|szi)$/i.test(options.fileOut)) {
    for (const key in options) {
      if (/^tile[A-Z]/.test(key) && options[key] !== '') entry(key, options[key], inputs);
    }
    if (options.fileOut) entry('tileName', basename(options.fileOut), inputs);
  }
  if (withExif) {
    const tags = [];
    for (const [key, text] of Object.entries(withExif)) {
      const [, dir, name] = exifKey.exec(key) || [];
      if (name) tags.push({ dir: Number(dir), name, text: String(text) });
    }
    entry('withExif', tags, inputs);
  }
  if (withIccProfile) {
    entry('withIccProfile', withIccProfile);
    if (!['srgb', 'p3', 'cmyk'].includes(withIccProfile)) entry('iccSlot', inputs.push(withIccProfile) - 1);
  }
  return { blob: bytes.subarray(0, at), inputs };
};
