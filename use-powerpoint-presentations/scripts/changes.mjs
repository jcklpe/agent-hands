import fs from 'node:fs';
import path from 'node:path';
import {createHash, randomUUID} from 'node:crypto';
import {fail, hash, operationFiles, readJSON} from './core.mjs';
import {PRESETS, TRIGGERS} from './slide-copy.mjs';

// Validates a reviewed change file, binds it to one read of the presentation and checks the saved result.
export const KIND = 'agent-hands-powerpoint-changes-v1';
const MAX_OPERATIONS = 50, MAX_IMAGE = 4_000_000;
export const GEOMETRY = {Rectangle: 'rect', RoundRectangle: 'roundRect', Ellipse: 'ellipse', Triangle: 'triangle', Diamond: 'diamond', Chevron: 'chevron', RightArrow: 'rightArrow', LeftArrow: 'leftArrow', UpArrow: 'upArrow', DownArrow: 'downArrow', Line: 'line'};
const ALIGN = {Left: 'l', Center: 'ctr', Right: 'r', Justify: 'just'};
const FIELDS = {
  text: ['slide', 'shape', 'text', 'find', 'replace'], cell: ['slide', 'shape', 'row', 'column', 'text'],
  format: ['slide', 'shape', 'find', 'font', 'size', 'bold', 'italic', 'underline', 'color', 'align', 'bullets', 'fill', 'line', 'lineWeight'],
  place: ['slide', 'shape', 'left', 'top', 'width', 'height', 'rotation', 'layer'], 'alt-text': ['slide', 'shape', 'text'],
  'add-text': ['slide', 'name', 'text', 'left', 'top', 'width', 'height'], 'add-shape': ['slide', 'name', 'geometry', 'text', 'left', 'top', 'width', 'height'],
  'add-image': ['slide', 'name', 'file', 'altText', 'left', 'top', 'width', 'height'], 'add-table': ['slide', 'name', 'values', 'left', 'top', 'width', 'height'],
  'delete-shape': ['slide', 'shape'], 'add-slide': ['name', 'layout', 'after'], 'delete-slide': ['slide'], 'move-slide': ['slide', 'to'], layout: ['slide', 'layout'],
  notes: ['slide', 'text'], animate: ['slide', 'sequence', 'replaceExisting']
};
export const COPY_OPS = ['notes', 'animate'];
const TEXT_TYPES = ['TextBox', 'GeometricShape', 'Placeholder'];
const bad = (index, message) => fail('unsupported_change', `Operation ${index + 1}: ${message}`);
const isText = (value, max, multiline = true) => typeof value === 'string' && value.length <= max && !(multiline ? /[\x00-\x08\x0b-\x1f\x7f\uD800-\uDFFF]/ : /[\x00-\x1f\x7f\uD800-\uDFFF]/).test(value);
const isName = value => typeof value === 'string' && /^[A-Za-z0-9][A-Za-z0-9 _.-]{0,79}$/.test(value);
const isPoint = (value, min = -4000) => typeof value === 'number' && Number.isFinite(value) && value >= min && value <= 4000;
const isRef = (value, pattern) => typeof value === 'string' && (pattern.test(value) || /^new:.+/.test(value) && isName(value.slice(4)));
const isSlide = value => isRef(value, /^[0-9]{1,10}(#[0-9]{1,20})?$/), isShape = value => isRef(value, /^[0-9]{1,10}$/);
export const lines = text => text.replace(/\r\n|[\r\v]/g, '\n');
export const occurrences = (text, find) => text.split(find).length - 1;

export function imageInfo(bytes) {
  if (bytes.length > 24 && bytes.subarray(0, 8).equals(Buffer.from('89504e470d0a1a0a', 'hex'))) return {type: 'png', width: bytes.readUInt32BE(16), height: bytes.readUInt32BE(20)};
  if (bytes[0] === 0xff && bytes[1] === 0xd8) for (let i = 2; i + 9 < bytes.length;) {
    if (bytes[i] !== 0xff) break;
    const marker = bytes[i + 1], size = bytes.readUInt16BE(i + 2);
    if (marker >= 0xc0 && marker <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(marker)) return {type: 'jpeg', height: bytes.readUInt16BE(i + 5), width: bytes.readUInt16BE(i + 7)};
    i += 2 + size;
  }
  fail('unsupported_image', 'Use a PNG or JPEG image.');
}
export function readImage(file, expected) {
  const absolute = path.resolve(file);
  let bytes;
  try { const stat = fs.lstatSync(absolute); if (!stat.isFile() || stat.size > MAX_IMAGE) throw new Error('size'); bytes = fs.readFileSync(absolute); }
  catch { fail('unsupported_image', 'Use a regular PNG or JPEG file of at most 4 MB.'); }
  const digest = createHash('sha256').update(bytes).digest('hex');
  if (expected && digest !== expected) fail('preview_mismatch', 'An image file changed after the preview. Make a new preview.');
  return {file: absolute, sha256: digest, base64: bytes.toString('base64'), ...imageInfo(bytes)};
}
// Shape and field checks that need no presentation.
export function validateChanges(input) {
  if (!input || input.version !== 1 || Object.keys(input).some(k => !['version', 'operations'].includes(k)) || !Array.isArray(input.operations) || !input.operations.length || input.operations.length > MAX_OPERATIONS) fail('unsupported_change', `Use {"version": 1, "operations": [...]} with 1–${MAX_OPERATIONS} operations.`);
  const slides = new Set(), names = new Set(), seen = new Set();
  return input.operations.map((raw, index) => {
    const op = raw && typeof raw === 'object' ? {...raw} : {};
    const allowed = FIELDS[op.op];
    if (!allowed) bad(index, `unknown operation. Use one of ${Object.keys(FIELDS).join(', ')}.`);
    for (const key of Object.keys(op)) if (key !== 'op' && !allowed.includes(key)) bad(index, `${op.op} does not take "${key}".`);
    if (allowed.includes('slide')) {
      if (!isSlide(op.slide)) bad(index, 'slide must be an exact ID from inspect, or new:NAME for a slide added earlier in this file.');
      if (op.slide.startsWith('new:') && !slides.has(op.slide)) bad(index, 'this slide is not added earlier in the file.');
    }
    if (allowed.includes('shape')) {
      if (!isShape(op.shape)) bad(index, 'shape must be an exact ID from inspect, or new:NAME for a shape added earlier in this file.');
      if (op.shape.startsWith('new:') && !names.has(`${op.slide} ${op.shape}`)) bad(index, 'this shape is not added earlier in the file.');
    }
    const key = ['place', 'alt-text', 'layout', 'notes', 'animate', 'delete-shape', 'delete-slide', 'move-slide'].includes(op.op) && `${op.op} ${op.slide} ${op.shape || ''}`;
    const cellKey = op.op === 'cell' && `cell ${op.slide} ${op.shape} ${op.row} ${op.column}`;
    for (const k of [key, cellKey].filter(Boolean)) { if (seen.has(k)) bad(index, `only one ${op.op} is allowed for the same target.`); seen.add(k); }
    const geometry = (needed) => {
      for (const k of ['left', 'top']) if (op[k] === undefined ? needed.includes(k) : !isPoint(op[k])) bad(index, `${k} must be a number of points.`);
      for (const k of ['width', 'height']) if (op[k] === undefined ? needed.includes(k) : !isPoint(op[k], 0)) bad(index, `${k} must be a positive number of points.`);
    };
    if (allowed.includes('name')) {
      if (!isName(op.name)) bad(index, 'name must be 1–80 letters, digits, spaces, dots, dashes or underscores.');
      const set = op.op === 'add-slide' ? slides : names, value = op.op === 'add-slide' ? `new:${op.name}` : `${op.slide} new:${op.name}`;
      if (set.has(value)) bad(index, 'that name is already used in this file.');
      set.add(value);
    }
    switch (op.op) {
      case 'text':
        if ((op.text === undefined) === (op.find === undefined)) bad(index, 'give either text, or find and replace.');
        if (op.text !== undefined ? op.replace !== undefined || !isText(op.text, 20000) : !isText(op.find, 1000, false) || !op.find.trim() || !isText(op.replace, 5000, false) || op.find === op.replace) bad(index, 'text must be ordinary characters; find and replace stay within one paragraph.');
        break;
      case 'cell':
        if (![op.row, op.column].every(n => Number.isInteger(n) && n >= 1 && n <= 200) || !isText(op.text, 5000)) bad(index, 'row and column start at 1 and text must be ordinary characters.');
        break;
      case 'format': {
        if (!Object.keys(op).some(k => !['op', 'slide', 'shape', 'find'].includes(k)) || op.find !== undefined && (!isText(op.find, 1000, false) || !op.find.trim())) bad(index, 'give at least one property to set; find stays within one paragraph.');
        for (const k of ['bold', 'italic', 'underline', 'bullets']) if (op[k] !== undefined && typeof op[k] !== 'boolean') bad(index, `${k} must be true or false.`);
        if (op.size !== undefined && !(typeof op.size === 'number' && op.size >= 1 && op.size <= 400)) bad(index, 'size must be 1–400 points.');
        if (op.font !== undefined && !isName(op.font)) bad(index, 'font must be a plain font name.');
        if (op.align !== undefined && !ALIGN[op.align]) bad(index, `align must be one of ${Object.keys(ALIGN).join(', ')}.`);
        for (const k of ['color', 'fill', 'line']) if (op[k] !== undefined && !/^#[0-9A-Fa-f]{6}$/.test(op[k]) && !(k !== 'color' && op[k] === 'none')) bad(index, `${k} must be #RRGGBB${k === 'color' ? '' : ' or none'}.`);
        if (op.lineWeight !== undefined && !(typeof op.lineWeight === 'number' && op.lineWeight > 0 && op.lineWeight <= 100)) bad(index, 'lineWeight must be a positive number of points.');
        if (op.find !== undefined && ['align', 'bullets', 'fill', 'line', 'lineWeight'].some(k => op[k] !== undefined)) bad(index, 'find applies only to font properties.');
        break;
      }
      case 'place':
        geometry([]);
        if (Object.keys(op).length < 4) bad(index, 'give a position, size, rotation or layer.');
        if (op.rotation !== undefined && !isPoint(op.rotation, -360)) bad(index, 'rotation must be degrees.');
        if (op.layer !== undefined && !['front', 'back'].includes(op.layer)) bad(index, 'layer must be front or back.');
        break;
      case 'alt-text': if (!isText(op.text, 2000)) bad(index, 'text must be ordinary characters.'); break;
      case 'add-text': geometry(['left', 'top', 'width', 'height']); if (!isText(op.text, 20000) || !op.text) bad(index, 'text must be ordinary characters.'); break;
      case 'add-shape': geometry(['left', 'top', 'width', 'height']); if (!GEOMETRY[op.geometry]) bad(index, `geometry must be one of ${Object.keys(GEOMETRY).join(', ')}.`); if (op.text !== undefined && (!isText(op.text, 20000) || op.geometry === 'Line')) bad(index, 'text must be ordinary characters and a line holds none.'); break;
      case 'add-image': {
        geometry(['left', 'top']);
        if (typeof op.file !== 'string' || !op.file || !isText(op.altText, 2000) || !op.altText.trim()) bad(index, 'give an image file and its alt text.');
        if (op.width === undefined && op.height === undefined) bad(index, 'give a width, a height or both.');
        break;
      }
      case 'add-table':
        geometry(['left', 'top', 'width', 'height']);
        if (!Array.isArray(op.values) || !op.values.length || op.values.length > 50 || !op.values.every(r => Array.isArray(r) && r.length && r.length <= 20 && r.length === op.values[0].length && r.every(c => isText(c, 2000)))) bad(index, 'values must be rows of equal length holding text, at most 50 by 20.');
        break;
      case 'add-slide':
        if (typeof op.layout !== 'string' || !op.layout || op.after !== 'start' && !isSlide(op.after)) bad(index, 'give a layout from inspect and the slide it follows, or "start".');
        if (op.after.startsWith?.('new:') && (!slides.has(op.after) || op.after === `new:${op.name}`)) bad(index, 'the slide it follows is not added earlier in the file.');
        break;
      case 'move-slide': if (!Number.isInteger(op.to) || op.to < 1) bad(index, 'to is the new position, starting at 1.'); break;
      case 'layout': if (typeof op.layout !== 'string' || !op.layout) bad(index, 'give a layout from inspect.'); break;
      case 'notes': if (!isText(op.text, 20000)) bad(index, 'text must be ordinary characters.'); break;
      case 'animate':
        if (!Array.isArray(op.sequence) || op.sequence.length > 50 || op.replaceExisting !== undefined && typeof op.replaceExisting !== 'boolean') bad(index, 'sequence must be a list of steps.');
        for (const step of op.sequence) if (!step || Object.keys(step).some(k => !['shape', 'effect', 'trigger'].includes(k)) || !isShape(step.shape) || step.shape.startsWith('new:') || !['appear', 'fade'].includes(step.effect) || !['click', 'with', 'after'].includes(step.trigger)) bad(index, 'each step needs a shape ID, an effect of appear or fade, and a trigger of click, with or after.');
        if (new Set(op.sequence.map(s => s.shape)).size !== op.sequence.length) bad(index, 'each shape can appear once in the sequence.');
        break;
    }
    return op;
  });
}
const findSlide = (deck, id) => deck.slides.find(s => s.id === id);
export const cloudId = id => id.split('#')[0];
// Binds the operations to one session read, resolving layouts and image files, and predicts the text and slide order they produce.
export function planChanges(input, deck, saved, files = readImage) {
  const operations = validateChanges(input), order = deck.slides.map(s => s.id), texts = new Map(), removed = new Set(), summary = [], slideIds = new Set();
  const created = new Map();
  const layout = (value, index) => {
    const found = deck.layouts.filter(l => l.id === value || l.name === value);
    if (found.length !== 1) bad(index, found.length ? 'that layout name is used more than once; use its ID.' : 'that layout is not in this presentation.');
    return found[0];
  };
  const shapeFor = (op, index) => {
    if (op.shape.startsWith('new:')) return created.get(`${op.slide} ${op.shape}`);
    if (op.slide.startsWith('new:')) bad(index, 'a slide added in this file has no known shapes yet. Add it, apply, then inspect again.');
    const found = findSlide(deck, op.slide)?.shapes.filter(s => s.id === op.shape);
    if (found?.length !== 1) bad(index, 'that shape is not on that slide.');
    return found[0];
  };
  operations.forEach((op, index) => {
    if (op.slide && !op.slide.startsWith('new:')) {
      if (!findSlide(deck, op.slide)) bad(index, 'that slide is not in this presentation.');
      slideIds.add(op.slide);
    }
    if (op.slide && removed.has(op.slide) || op.after && removed.has(op.after) || op.shape && removed.has(`${op.slide} ${op.shape}`)) bad(index, 'its target is deleted earlier in this file.');
    const shape = op.shape ? shapeFor(op, index) : undefined, key = `${op.slide} ${op.shape}`;
    const savedShape = shape && !op.shape.startsWith('new:') ? saved.slides.find(s => s.id === cloudId(op.slide))?.shapes.find(s => s.id === op.shape) : undefined;
    const line = {operation: index + 1, op: op.op, slide: op.slide, ...(op.slide && !op.slide.startsWith('new:') ? {slideNumber: deck.slides.findIndex(s => s.id === op.slide) + 1} : {}), ...(shape ? {shape: op.shape, shapeName: shape.name} : {})};
    const current = () => texts.get(key) ?? lines(shape.text ?? '');
    if (['text', 'format'].includes(op.op) && (op.op === 'text' || op.find !== undefined || ['font', 'size', 'bold', 'italic', 'underline', 'color', 'align', 'bullets'].some(k => op[k] !== undefined)) && (typeof shape.text !== 'string' || !TEXT_TYPES.includes(shape.type))) bad(index, 'that shape holds no editable text.');
    if (['format', 'place', 'alt-text'].includes(op.op) && shape.type === 'Group' && op.op === 'format') bad(index, 'a group cannot be formatted as a whole.');
    switch (op.op) {
      case 'text': {
        const before = current();
        if (op.find !== undefined && occurrences(before, op.find) !== 1) bad(index, 'find must occur exactly once in that shape.');
        const after = op.find !== undefined ? before.replace(op.find, () => op.replace) : lines(op.text);
        if (after === before) bad(index, 'the text is already that.');
        const runs = savedShape?.body?.paragraphs.flatMap(p => p.runs) || [];
        if (runs.some(r => r.field) || runs.some(r => r.props.link) && op.find === undefined) bad(index, 'that shape holds a field or link that replacing all its text would remove. Use find and replace around it.');
        texts.set(key, after); Object.assign(line, {before, after});
        if (op.find === undefined && new Set(runs.filter(r => r.text.trim()).map(r => JSON.stringify(r.props))).size > 1) line.note = 'This shape mixes text formats, and replacing all its text can drop some. Use find and replace to keep them.';
        break;
      }
      case 'cell': {
        const cell = shape.table?.[op.row - 1]?.[op.column - 1];
        if (cell === undefined) bad(index, 'that table cell does not exist.');
        Object.assign(line, {row: op.row, column: op.column, before: lines(cell), after: op.text});
        break;
      }
      case 'format': {
        const text = current();
        if (op.find !== undefined && occurrences(text, op.find) !== 1) bad(index, 'find must occur exactly once in that shape.');
        const {op: _, slide, shape: __, ...set} = op; Object.assign(line, {set});
        break;
      }
      case 'place': { const {op: _, slide, shape: __, ...set} = op; Object.assign(line, {before: {left: shape.left, top: shape.top, width: shape.width, height: shape.height}, set}); break; }
      case 'alt-text': Object.assign(line, {before: shape.altText ?? '', after: op.text}); break;
      case 'delete-shape': removed.add(key); Object.assign(line, {removes: {name: shape.name, type: shape.type, ...(shape.text ? {text: shape.text} : {})}}); break;
      case 'add-text': case 'add-shape': case 'add-image': case 'add-table': {
        const there = op.slide.startsWith('new:') ? [] : findSlide(deck, op.slide).shapes;
        if (there.some(s => s.name === op.name)) bad(index, 'a shape on that slide already has that name.');
        if (op.op === 'add-image') {
          const image = files(op.file), ratio = image.width / image.height;
          op.width ??= Math.round(op.height * ratio * 100) / 100; op.height ??= Math.round(op.width / ratio * 100) / 100;
          op.file = image.file; op.sha256 = image.sha256;
          if (Math.abs(op.width / op.height - ratio) / ratio > 0.02) line.note = 'The size given changes the image proportions.';
        }
        created.set(`${op.slide} new:${op.name}`, {name: op.name, type: {'add-text': 'TextBox', 'add-table': 'Table'}[op.op] || 'GeometricShape', text: op.op === 'add-text' || op.op === 'add-shape' && op.geometry !== 'Line' ? op.text || '' : undefined, table: op.values, left: op.left, top: op.top, width: op.width, height: op.height, altText: op.altText});
        const {op: _, slide, ...adds} = op; Object.assign(line, {adds});
        break;
      }
      case 'add-slide': {
        op.layoutId = layout(op.layout, index).id; op.layoutName = layout(op.layout, index).name;
        const at = op.after === 'start' ? 0 : order.indexOf(op.after) + 1;
        if (op.after !== 'start' && !at) bad(index, 'the slide it follows is not in this presentation.');
        order.splice(at, 0, `new:${op.name}`); Object.assign(line, {name: op.name, layout: op.layoutName, position: at + 1});
        break;
      }
      case 'delete-slide': {
        if (order.length === 1) bad(index, 'the last slide cannot be deleted.');
        order.splice(order.indexOf(op.slide), 1); removed.add(op.slide);
        if (op.slide.startsWith('new:')) bad(index, 'a slide added in this file cannot be deleted in it.');
        Object.assign(line, {removes: {slide: line.slideNumber, texts: findSlide(deck, op.slide).shapes.map(s => s.text).filter(Boolean)}});
        break;
      }
      case 'move-slide':
        if (op.to > order.length) bad(index, 'that position is past the last slide.');
        order.splice(order.indexOf(op.slide), 1); order.splice(op.to - 1, 0, op.slide); Object.assign(line, {to: op.to});
        break;
      case 'layout': { const l = layout(op.layout, index); op.layoutId = l.id; op.layoutName = l.name; Object.assign(line, {before: findSlide(deck, op.slide)?.layout ?? '', after: l.name}); break; }
      case 'notes': case 'animate': {
        if (op.slide.startsWith('new:')) bad(index, 'notes and animations on a slide added in this file need a second file after it is applied.');
        const own = saved.slides.find(s => s.id === cloudId(op.slide));
        if (own) {
          if (own.hasComments) bad(index, 'that slide has comments, and replacing it with a copy could lose them.');
          if (own.alternateContent) bad(index, 'that slide holds content this tool cannot compare after copying.');
          if (saved.customShows) bad(index, 'the presentation has custom shows that refer to slides by identity.');
          if (saved.slides.some(s => s.slideLinks.includes(own.part))) bad(index, 'a link in the presentation jumps to that slide, and replacing it with a copy would break the link.');
          if (own.media || own.shapes.some(s => s.media)) bad(index, 'that slide holds audio or video, which PowerPoint on the web drops from an inserted copy.');
        }
        if (op.op === 'notes') { Object.assign(line, {before: own?.notes ?? '', after: op.text}); if (own && own.notes === op.text) bad(index, 'the notes are already that.'); }
        else {
          if (own?.animated && !op.replaceExisting) bad(index, 'that slide already has animations. Set replaceExisting to replace all of them.');
          if (op.slide.startsWith('new:')) bad(index, 'a slide added in this file has no known shapes yet.');
          for (const step of op.sequence) if (!findSlide(deck, op.slide).shapes.some(s => s.id === step.shape)) bad(index, 'a shape in the sequence is not on that slide.');
          Object.assign(line, {existingAnimations: !!own?.animated, sequence: op.sequence});
        }
        break;
      }
    }
    summary.push(line);
  });
  // Later text can move a formatted passage, so formatting must still name one place at the end.
  operations.forEach((op, index) => { if (op.op === 'format' && op.find !== undefined) { const key = `${op.slide} ${op.shape}`; const shape = shapeFor(op, index); if (occurrences(texts.get(key) ?? lines(shape.text ?? ''), op.find) !== 1) bad(index, 'a later text change removes the passage this formats.'); } });
  const copied = [...new Set(operations.filter(o => COPY_OPS.includes(o.op)).map(o => o.slide))];
  for (const slide of copied) if (removed.has(slide)) fail('unsupported_change', 'A slide that is deleted cannot also receive notes or animations.');
  const baseline = {order: deck.slides.map(s => s.id), slides: Object.fromEntries([...slideIds].map(id => [id, findSlide(deck, id)]))};
  return {operations, summary, baseline, expected: {order, texts: [...texts].map(([key, text]) => ({slide: key.split(' ')[0], shape: key.slice(key.indexOf(' ') + 1), text})), copied}};
}
export function makeChangePlan(target, planned, untouched) {
  const plan = {version: 1, kind: KIND, id: randomUUID(), created: new Date().toISOString(), target, ...planned, untouched};
  return {...plan, hash: hash(plan)};
}
export function verifyChangePlan(plan, expectedHash) {
  const {hash: digest, ...content} = plan;
  if (plan.kind !== KIND || plan.version !== 1 || digest !== hash(content) || digest !== expectedHash) fail('preview_mismatch', 'The supplied hash does not match this PowerPoint preview.');
  validateChanges({version: 1, operations: plan.operations.map(({sha256, layoutId, layoutName, ...op}) => op)});
}
export const loadPlan = (account, id) => { const files = operationFiles(account, id), plan = readJSON(files.plan); if (plan.id !== id) fail('preview_mismatch', 'The operation identity does not match its stored filename.'); return {files, plan}; };
// The text a slide shows, without identities, so unrelated slides can be reported when they change.
export const slideDigest = slide => hash({layout: slide.layout, notes: slide.notes, shapes: slide.shapes.map(({id, ...s}) => s)});
// Saved and open text must agree on every targeted slide before anything is sent.
export function savedMatches(baseline, saved) {
  if (baseline.order.map(cloudId).join() !== saved.order.join()) return false;
  return Object.entries(baseline.slides).every(([id, slide]) => {
    const own = saved.slides.find(s => s.id === cloudId(id));
    return own && slide.shapes.every(shape => {
      const match = own.shapes.filter(s => s.id === shape.id);
      if (match.length !== 1 || match[0].name !== shape.name) return false;
      if (typeof shape.text === 'string' && TEXT_TYPES.includes(shape.type)) return lines(match[0].body?.text ?? '') === lines(shape.text);
      return shape.table ? JSON.stringify((match[0].table || []).map(r => r.map(lines))) === JSON.stringify(shape.table.map(r => r.map(lines))) : true;
    });
  });
}
const near = (a, b, tolerance = 1) => typeof a === 'number' && Math.abs(a - b) <= tolerance;
function passage(body, find) {
  if (find === undefined) return body.paragraphs.flatMap(p => p.runs).filter(r => r.text.trim());
  for (const p of body.paragraphs) {
    const text = p.runs.map(r => r.text).join(''), start = text.indexOf(find);
    if (start < 0) continue;
    let at = 0;
    return p.runs.filter(r => { const from = at; at += r.text.length; return at > start && from < start + find.length; });
  }
  return [];
}
function formatted(shape, op) {
  if (op.fill !== undefined && (op.fill === 'none' ? shape.fill !== 'none' : shape.fill !== op.fill.toUpperCase())) return false;
  if (op.line !== undefined && (op.line === 'none' ? shape.line?.color !== 'none' : shape.line?.color !== op.line.toUpperCase())) return false;
  if (op.lineWeight !== undefined && !near(shape.line?.weight, op.lineWeight, 0.1)) return false;
  const body = shape.body, font = ['font', 'size', 'bold', 'italic', 'underline', 'color'].filter(k => op[k] !== undefined);
  if (font.length || op.align || op.bullets !== undefined) {
    if (!body) return false;
    const runs = passage(body, op.find);
    if (font.length && !runs.length) return false;
    for (const key of font) for (const { props } of runs) {
      const value = props[key];
      // PowerPoint may leave out a property that already has its off or inherited value, so only an explicit contradiction fails an off switch.
      if (typeof op[key] === 'boolean' ? (value ?? false) !== op[key] : key === 'color' ? value !== op[key].toUpperCase() : value !== op[key]) return false;
    }
    const filled = body.paragraphs.filter(p => p.runs.some(r => r.text.trim()));
    if (op.align && !filled.every(p => (p.align ?? 'l') === ALIGN[op.align])) return false;
    if (op.bullets === false && filled.some(p => p.bullets === true) || op.bullets === true && filled.some(p => p.bullets === false)) return false;
  }
  return true;
}
// Checks each operation against a fresh download. Slides are matched by identity, or by position for ones this plan creates or copies.
export function verifyChanges(plan, saved) {
  // Saved files carry only slide numbers, and PowerPoint gives a deleted slide's number to the next new one. A number from a slide this plan deletes may therefore return on a slide it adds.
  const deleted = new Set(plan.operations.filter(o => o.op === 'delete-slide').map(o => cloudId(o.slide)));
  const base = new Set(plan.baseline.order.map(cloudId).filter(id => !deleted.has(id))), copied = new Set(plan.expected.copied), tokens = plan.expected.order, resolved = new Map();
  const orderOk = tokens.length === saved.order.length && tokens.every((token, i) => {
    const id = saved.order[i], replaced = token.startsWith('new:') || copied.has(token);
    if (!replaced && cloudId(token) !== id || replaced && base.has(id)) return false;
    resolved.set(token, saved.slides[i]); return true;
  });
  // When the order differs, unchanged identities can still be checked one by one.
  if (!orderOk) { resolved.clear(); for (const token of tokens) { const own = saved.slides.find(s => s.id === cloudId(token)); if (own) resolved.set(token, own); } }
  const finalText = new Map(plan.expected.texts.map(t => [`${t.slide} ${t.shape}`, t.text]));
  const gone = new Set(plan.operations.filter(o => o.op === 'delete-shape').map(o => `${o.slide} ${o.shape}`));
  const shapeOn = (slide, ref) => { const found = slide.shapes.filter(s => ref.startsWith('new:') ? s.name === ref.slice(4) : s.id === ref); return found.length === 1 ? found[0] : undefined; };
  const placed = new Map(plan.operations.filter(o => o.op === 'place').map(o => [`${o.slide} ${o.shape}`, o]));
  const box = (shape, want) => ['left', 'top', 'width', 'height'].every(k => want[k] === undefined || near(shape[k], want[k]));
  const results = plan.operations.map((op, index) => {
    const key = `${op.slide} ${op.shape}`;
    let ok;
    if (op.op === 'delete-slide') ok = orderOk || !saved.order.includes(cloudId(op.slide));
    else if (op.op === 'move-slide' || op.op === 'add-slide') { ok = orderOk; if (op.op === 'add-slide' && ok) ok = resolved.get(`new:${op.name}`).layout === op.layoutName; }
    else {
      const slide = resolved.get(op.slide), shape = slide && op.shape ? shapeOn(slide, op.shape) : undefined;
      if (!slide) ok = plan.operations.some(o => o.op === 'delete-slide' && o.slide === op.slide);
      else if (op.op === 'delete-shape') ok = !shape;
      else if (op.shape && gone.has(key)) ok = !shape;
      else if (op.shape && !shape) ok = false;
      else switch (op.op) {
        case 'text': ok = lines(shape.body?.text ?? '') === finalText.get(key); break;
        case 'cell': ok = lines(shape.table?.[op.row - 1]?.[op.column - 1] ?? '') === lines(op.text); break;
        case 'format': ok = formatted(shape, op); break;
        case 'place': ok = box(shape, op) && (op.rotation === undefined || near(((shape.rotation ?? 0) - op.rotation + 540) % 360 - 180, 0, 0.5)); break;
        case 'alt-text': ok = shape.altText === op.text; break;
        case 'layout': ok = slide.layout === op.layoutName; break;
        case 'notes': ok = lines(slide.notes) === lines(op.text); break;
        case 'animate': ok = slide.animated === op.sequence.length > 0 && JSON.stringify(slide.animations) === JSON.stringify(op.sequence.map(s => ({shape: s.shape, effect: `entr-${PRESETS[s.effect]}`, trigger: TRIGGERS[s.trigger]}))); break;
        default: {
          const added = shapeOn(slide, `new:${op.name}`), addKey = `${op.slide} new:${op.name}`;
          if (gone.has(addKey)) { ok = !added; break; }
          ok = !!added && (placed.has(addKey) || op.op === 'add-table' || ['add-text', 'add-shape'].includes(op.op) ? near(added.left, placed.get(addKey)?.left ?? op.left) && near(added.top, placed.get(addKey)?.top ?? op.top) && (placed.has(addKey) || near(added.width, op.width, op.op === 'add-table' ? 5 : 1)) : box(added, op));
          if (ok && op.op === 'add-text') ok = lines(added.body?.text ?? '') === (finalText.get(addKey) ?? lines(op.text));
          if (ok && op.op === 'add-shape') ok = added.geometry === GEOMETRY[op.geometry] && lines(added.body?.text ?? '') === (finalText.get(addKey) ?? lines(op.text ?? ''));
          if (ok && op.op === 'add-image') ok = added.fill === 'image' && added.altText === (plan.operations.find(o => o.op === 'alt-text' && `${o.slide} ${o.shape}` === addKey)?.text ?? op.altText);
          if (ok && op.op === 'add-table') ok = JSON.stringify((added.table || []).map(r => r.map(lines))) === JSON.stringify(withCells(plan, addKey, op.values));
        }
      }
    }
    return {operation: index + 1, op: op.op, verified: !!ok};
  });
  const otherSlidesChanged = plan.untouched.filter(u => { const now = saved.slides.find(s => s.id === u.id); return !now || slideDigest(now) !== u.digest; }).map(u => u.id);
  // With slides added or deleted, an unchanged-looking order can hide a deletion plus an addition under the same number.
  const unchanged = !plan.operations.some(o => ['add-slide', 'delete-slide'].includes(o.op)) && savedMatches(plan.baseline, saved) && results.every(r => !r.verified);
  const status = orderOk && results.every(r => r.verified) ? 'cloud_changes_verified' : unchanged ? 'original_content_observed' : 'cloud_conflict_or_unverified';
  return {status, slideOrderVerified: orderOk, operations: results, otherSlidesChanged};
}
function withCells(plan, key, values) {
  const table = values.map(r => r.map(lines));
  for (const op of plan.operations) if (op.op === 'cell' && `${op.slide} ${op.shape}` === key) table[op.row - 1][op.column - 1] = lines(op.text);
  return table;
}
