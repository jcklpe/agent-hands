import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {randomUUID} from 'node:crypto';
import {validateChanges, planChanges, makeChangePlan, verifyChangePlan, verifyChanges, imageInfo, savedMatches, slideDigest, cloudId} from '../scripts/changes.mjs';
import {applyChanges, inspectDeck, renderSlide} from '../scripts/change-run.mjs';
import {editCopy, exportedSlide, timing} from '../scripts/slide-copy.mjs';
import {operationFiles, readJSON} from '../scripts/core.mjs';
import {box, chars, createHost, save, slide, textOf} from './host.mjs';

const png = (() => { const b = Buffer.alloc(40); Buffer.from('89504e470d0a1a0a', 'hex').copy(b); b.writeUInt32BE(200, 16); b.writeUInt32BE(100, 20); return b; })();
const table = () => ({id: '9', name: 'Table A', type: 'Table', left: 1, top: 1, width: 100, height: 50, altText: '', table: [['a', 'b'], ['c', 'd']]});
const deck = () => [
  slide('256#1', [box('2', 'Title', 'Original title', {type: 'Placeholder'}), box('3', 'Body', 'Keep this phrase here')], {notes: 'Old note'}),
  slide('257#2', [box('2', 'Title', 'Second', {type: 'Placeholder'}), table(), box('4', 'Spare', 'Remove me')]),
  slide('258#3', [box('2', 'Title', 'Untouched')])
];
function workspace() {
  const dir = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'powerpoint-changes-')));
  fs.mkdirSync(path.join(dir, 'plans')); const image = path.join(dir, 'p.png'); fs.writeFileSync(image, png);
  return {dir, image, account: {pptDir: dir}, done: () => fs.rmSync(dir, {recursive: true, force: true})};
}
async function prepare(host, operations) {
  const open = await inspectDeck(host.bridge), saved = await host.saved(), {summary, ...planned} = planChanges({version: 1, operations}, open, saved);
  const targeted = new Set(Object.keys(planned.baseline.slides).map(cloudId));
  return {summary, plan: makeChangePlan({alias: 'demo'}, planned, saved.slides.filter(s => !targeted.has(s.id)).map(s => ({id: s.id, digest: slideDigest(s)})))};
}
const run = (host, plan, files) => applyChanges({bridge: host.bridge, plan, files, saved: host.saved, confirmIdentity: async () => {}, pause: 0});
const refuses = (operations, code = 'unsupported_change') => assert.throws(() => validateChanges({version: 1, operations}), {code});

test('change files accept only known, complete and unambiguous operations', () => {
  const at = {slide: '256#1', shape: '3'};
  validateChanges({version: 1, operations: [{op: 'text', ...at, find: 'a', replace: 'b'}, {op: 'add-slide', name: 'New', layout: 'Blank', after: '256#1'}, {op: 'add-text', slide: 'new:New', name: 'Box', text: 'x', left: 1, top: 1, width: 10, height: 10}, {op: 'format', slide: 'new:New', shape: 'new:Box', bold: true}]});
  for (const operation of [{op: 'script'}, {op: 'text', ...at, text: 'a', find: 'b', replace: 'c'}, {op: 'text', ...at, text: 'a', size: 4}, {op: 'format', ...at}, {op: 'format', ...at, find: 'a'}, {op: 'format', ...at, color: 'red'}, {op: 'format', ...at, find: 'a', fill: '#FFFFFF'}, {op: 'place', ...at, left: 'x'}, {op: 'place', ...at, width: -2}, {op: 'delete-shape', slide: '256#1', shape: 'first'}, {op: 'text', slide: 'new:Missing', shape: '3', text: 'a'}, {op: 'add-image', slide: '256#1', name: 'P', file: 'x.png', left: 1, top: 1, width: 5}, {op: 'add-table', slide: '256#1', name: 'T', values: [['a'], ['b', 'c']], left: 1, top: 1, width: 5, height: 5}, {op: 'animate', slide: '256#1', sequence: [{shape: '3', effect: 'spin', trigger: 'click'}]}, {op: 'move-slide', slide: '256#1', to: 0}, {op: 'notes', slide: '256#1', text: 'bad\u0007'}]) refuses([operation]);
  refuses([{op: 'place', ...at, left: 1}, {op: 'place', ...at, top: 1}]);
  refuses([{op: 'cell', ...at, row: 1, column: 1, text: 'a'}, {op: 'cell', ...at, row: 1, column: 1, text: 'b'}]);
  refuses([]); assert.throws(() => validateChanges({operations: [{op: 'notes', slide: '1', text: ''}]}), {code: 'unsupported_change'});
});
test('a preview shows before and after and refuses targets it cannot keep safe', async () => {
  const open = async slides => { const host = createHost(slides); return [await inspectDeck(host.bridge), await host.saved()]; };
  const plan = async (operations, slides = deck()) => planChanges({version: 1, operations}, ...await open(slides));
  const {summary} = await plan([{op: 'text', slide: '256#1', shape: '3', find: 'phrase', replace: 'passage'}, {op: 'cell', slide: '257#2', shape: '9', row: 2, column: 1, text: 'new'}, {op: 'notes', slide: '256#1', text: 'New note'}, {op: 'move-slide', slide: '258#3', to: 1}]);
  assert.deepEqual([summary[0].before, summary[0].after], ['Keep this phrase here', 'Keep this passage here']);
  assert.deepEqual([summary[1].before, summary[2].before, summary[2].after, summary[3].slideNumber], ['c', 'Old note', 'New note', 3]);
  const refused = (operations, slides) => assert.rejects(plan(operations, slides), {code: 'unsupported_change'});
  await refused([{op: 'text', slide: '256#1', shape: '3', find: 'absent', replace: 'x'}]);
  await refused([{op: 'text', slide: '256#1', shape: '77', text: 'x'}]);
  await refused([{op: 'layout', slide: '256#1', layout: 'No such layout'}]);
  await refused([{op: 'add-text', slide: '256#1', name: 'Title', text: 'x', left: 1, top: 1, width: 1, height: 1}]);
  await refused([{op: 'delete-shape', slide: '256#1', shape: '3'}, {op: 'text', slide: '256#1', shape: '3', text: 'x'}]);
  await refused([{op: 'format', slide: '256#1', shape: '3', find: 'phrase', bold: true}, {op: 'text', slide: '256#1', shape: '3', text: 'gone'}]);
  const linked = deck(); linked[0].shapes[1].chars = [...chars('See '), ...chars('link', {link: true})];
  await refused([{op: 'text', slide: '256#1', shape: '3', text: 'x'}], linked);
  for (const extra of [{comments: true}, {linked: true}, {timing: timing([{shape: '3', effect: 'fade', trigger: 'click'}])}]) {
    const slides = deck(); if (extra.linked) slides[2].linksTo = 1; else Object.assign(slides[0], extra);
    await refused([extra.timing ? {op: 'animate', slide: '256#1', sequence: []} : {op: 'notes', slide: '256#1', text: 'New'}], slides);
  }
  const mixed = deck(); mixed[0].shapes[1].chars = [...chars('a'), ...chars('b', {bold: true})];
  assert.match((await plan([{op: 'text', slide: '256#1', shape: '3', text: 'x'}], mixed)).summary[0].note, /mixes text formats/);
});
test('a whole change file is applied once, checked in the saved deck and leaves other slides alone', async () => {
  const w = workspace(), host = createHost(deck());
  try {
    const {plan} = await prepare(host, [
      {op: 'text', slide: '256#1', shape: '2', text: 'New title'}, {op: 'text', slide: '256#1', shape: '3', find: 'phrase', replace: 'passage'},
      {op: 'format', slide: '256#1', shape: '3', find: 'passage', bold: true, color: '#aa0011'}, {op: 'format', slide: '256#1', shape: '2', size: 30, align: 'Center', fill: '#eeeeee', line: 'none'},
      {op: 'place', slide: '256#1', shape: '3', left: 50, top: 60, rotation: 15, layer: 'front'}, {op: 'alt-text', slide: '256#1', shape: '3', text: 'Body text'},
      {op: 'cell', slide: '257#2', shape: '9', row: 1, column: 2, text: 'changed'}, {op: 'delete-shape', slide: '257#2', shape: '4'}, {op: 'layout', slide: '257#2', layout: 'Two Content'},
      {op: 'add-slide', name: 'Added', layout: 'Blank', after: '256#1'}, {op: 'add-text', slide: 'new:Added', name: 'Words', text: 'Hello\nthere', left: 5, top: 5, width: 100, height: 30},
      {op: 'format', slide: 'new:Added', shape: 'new:Words', bold: true}, {op: 'add-shape', slide: 'new:Added', name: 'Oval', geometry: 'Ellipse', left: 5, top: 80, width: 40, height: 40, text: 'in'},
      {op: 'add-image', slide: 'new:Added', name: 'Picture', file: w.image, altText: 'A picture', left: 9, top: 9, width: 100}, {op: 'add-table', slide: 'new:Added', name: 'Grid', values: [['1', '2']], left: 1, top: 1, width: 90, height: 20}
    ]);
    verifyChangePlan(plan, plan.hash);
    const files = operationFiles(w.account, plan.id), final = await run(host, plan, files);
    assert.deepEqual(final.verification.operations.filter(o => !o.verified), []);
    assert.equal(final.status, 'cloud_changes_verified'); assert.equal(host.sent.filter(a => a === 'change').length, 1);
    assert.deepEqual(final.verification.otherSlidesChanged, []); assert.equal(textOf(host.deck.slides[0].shapes.find(s => s.id === '3')), 'Keep this passage here');
    assert.equal(host.deck.slides[1].shapes.find(s => s.name === 'Picture').height, 50); assert.equal(readJSON(files.journal).status, 'cloud_changes_verified');
    await assert.rejects(run(host, plan, files), {code: 'stale_preview'});
    host.deck.slides.at(-1).shapes[0].chars = chars('Someone else');
    assert.deepEqual(verifyChanges(plan, await host.saved()).otherSlidesChanged, ['258']);
    host.deck.slides[1].shapes[0].chars[0].props.bold = false;
    assert.deepEqual(verifyChanges(plan, await host.saved()).operations.filter(o => !o.verified).map(o => o.op), ['format']);
  } finally { w.done(); }
});
test('slides are moved, added and deleted in the reviewed order', async () => {
  const w = workspace(), host = createHost(deck());
  try {
    const {plan} = await prepare(host, [{op: 'move-slide', slide: '258#3', to: 1}, {op: 'delete-slide', slide: '257#2'}, {op: 'add-slide', name: 'First', layout: 'Blank', after: 'start'}]);
    const final = await run(host, plan, operationFiles(w.account, plan.id));
    assert.equal(final.status, 'cloud_changes_verified'); assert.deepEqual(host.deck.slides.map(s => s.id), ['900#1', '258#3', '256#1']);
    // PowerPoint reuses a deleted slide's number for the next new slide; the saved file cannot tell them apart.
    const reused = createHost(deck()), next = await prepare(reused, [{op: 'delete-slide', slide: '257#2'}, {op: 'add-slide', name: 'Again', layout: 'Blank', after: '258#3'}]);
    reused.deck.nextSlide = 257;
    assert.equal((await run(reused, next.plan, operationFiles(w.account, next.plan.id))).status, 'cloud_changes_verified');
  } finally { w.done(); }
});
test('stale, unsaved, read-only and unsupported sessions are refused before anything is sent', async () => {
  const w = workspace();
  try {
    const operations = [{op: 'text', slide: '256#1', shape: '3', text: 'x'}];
    const moved = createHost(deck()), first = await prepare(moved, operations); moved.deck.slides.reverse();
    await assert.rejects(run(moved, first.plan, operationFiles(w.account, first.plan.id)), {code: 'stale_preview'});
    const edited = createHost(deck()), second = await prepare(edited, operations); edited.deck.slides[0].shapes[0].left = 99;
    await assert.rejects(run(edited, second.plan, operationFiles(w.account, second.plan.id)), {code: 'stale_preview'});
    const unsaved = createHost(deck()), third = await prepare(unsaved, operations), stale = deck(); stale[0].shapes[1].chars = chars('Not saved yet');
    await assert.rejects(applyChanges({bridge: unsaved.bridge, plan: third.plan, files: operationFiles(w.account, third.plan.id), saved: async () => (await createHost(stale).saved()), confirmIdentity: async () => {}, pause: 0}), {code: 'cloud_baseline_mismatch'});
    const late = createHost(deck(), {before: (action, d) => { if (action === 'change') d.slides[0].shapes[0].left = 77; }}), fourth = await prepare(late, operations);
    const final = await run(late, fourth.plan, operationFiles(w.account, fourth.plan.id));
    assert.equal(final.status, 'refused_before_mutation'); assert.equal(textOf(late.deck.slides[0].shapes[1]), 'Keep this phrase here');
    const viewer = createHost(deck(), {readOnly: true}), fifth = await prepare(viewer, operations);
    assert.equal((await run(viewer, fifth.plan, operationFiles(w.account, fifth.plan.id))).code, 'read_only');
    assert.equal((await createHost(deck(), {oldHost: true}).bridge.command('inspect')).code, 'powerpoint_api_unavailable');
    const image = createHost(deck()), sixth = await prepare(image, [{op: 'add-image', slide: '256#1', name: 'P', file: w.image, altText: 'x', left: 1, top: 1, width: 5}]);
    fs.appendFileSync(w.image, 'changed');
    await assert.rejects(run(image, sixth.plan, operationFiles(w.account, sixth.plan.id)), {code: 'preview_mismatch'});
    assert.throws(() => verifyChangePlan({...sixth.plan, operations: []}, sixth.plan.hash), {code: 'preview_mismatch'});
  } finally { w.done(); }
});
test('a failure part way is reported as uncertain, names where it stopped and is not repeated', async () => {
  const w = workspace();
  const host = createHost(deck(), {sync: d => { if (d.slides[0].shapes[0].altText === 'Two') throw new Error('Lost'); }});
  try {
    const {plan} = await prepare(host, [{op: 'alt-text', slide: '256#1', shape: '3', text: 'One'}, {op: 'alt-text', slide: '256#1', shape: '2', text: 'Two'}, {op: 'notes', slide: '256#1', text: 'Never reached'}]);
    const files = operationFiles(w.account, plan.id), final = await run(host, plan, files);
    assert.equal(final.status, 'uncertain_after_dispatch'); assert.equal(final.stoppedAtOperation, 2); assert.ok(!host.sent.includes('insert-copy'));
    assert.equal(readJSON(files.journal).replayAllowed, false);
    const lost = createHost(deck(), {lost: 'change'}), next = await prepare(lost, [{op: 'alt-text', slide: '256#1', shape: '3', text: 'One'}]), nextFiles = operationFiles(w.account, next.plan.id);
    await assert.rejects(run(lost, next.plan, nextFiles), {code: 'uncertain_after_dispatch'});
    assert.equal(readJSON(nextFiles.journal).status, 'uncertain_after_dispatch'); assert.equal(verifyChanges(next.plan, await lost.saved()).status, 'cloud_changes_verified');
    const before = createHost(deck()), idle = await prepare(before, [{op: 'alt-text', slide: '256#1', shape: '3', text: 'One'}]);
    assert.equal(verifyChanges(idle.plan, await before.saved()).status, 'original_content_observed');
  } finally { w.done(); }
});
test('notes and animations replace a slide only with a copy that matches it', async () => {
  const w = workspace();
  try {
    const operations = [{op: 'text', slide: '256#1', shape: '3', find: 'phrase', replace: 'passage'}, {op: 'notes', slide: '256#1', text: 'New note\nSecond line & more'}, {op: 'animate', slide: '256#1', sequence: [{shape: '2', effect: 'fade', trigger: 'click'}, {shape: '3', effect: 'appear', trigger: 'after'}]}];
    const host = createHost(deck()), {plan} = await prepare(host, operations), final = await run(host, plan, operationFiles(w.account, plan.id));
    assert.deepEqual(final.verification.operations.filter(o => !o.verified), []); assert.equal(final.status, 'cloud_changes_verified');
    assert.equal(final.copies[0].status, 'original_replaced'); assert.equal(host.deck.slides.length, 3); assert.equal(host.deck.slides[0].notes, 'New note\nSecond line & more'); assert.deepEqual((await host.saved()).slides[0].animations.map(a => [a.shape, a.effect, a.trigger]), [['2', 'entr-10', 'clickEffect'], ['3', 'entr-1', 'afterEffect']]);
    for (const copy of [c => { c.timing = ''; }, c => { c.shapes.pop(); }, c => { c.layout = 'Blank'; }, c => { c.notes = 'Lost'; }]) {
      const lossy = createHost(deck(), {copy}), next = await prepare(lossy, operations), result = await run(lossy, next.plan, operationFiles(w.account, next.plan.id));
      assert.equal(result.copies[0].status, 'copy_removed'); assert.deepEqual(lossy.deck.slides.map(s => s.id), ['256#1', '257#2', '258#3']); assert.equal(lossy.deck.slides[0].notes, 'Old note'); assert.equal(result.status, 'uncertain_after_dispatch');
    }
    const raced = createHost(deck(), {before: (a, d) => { if (a === 'finish-copy') d.slides[0].shapes[0].chars = chars('A colleague typed'); }}), other = await prepare(raced, operations), kept = await run(raced, other.plan, operationFiles(w.account, other.plan.id));
    assert.equal(kept.copies[0].status, 'copy_removed'); assert.equal(textOf(raced.deck.slides[0].shapes[0]), 'A colleague typed'); assert.equal(raced.deck.slides.length, 3);
    const unsent = createHost(deck(), {before: (a, d) => { if (a === 'export-slide') d.slides[0].shapes[0].left = 5; }}), last = await prepare(unsent, operations.slice(1)), files = operationFiles(w.account, last.plan.id), none = await run(unsent, last.plan, files);
    assert.equal(none.status, 'not_dispatched'); assert.ok(!fs.existsSync(files.journal));
  } finally { w.done(); }
});
test('an exported slide gains notes with or without existing ones, and ordered animations', () => {
  const source = save([slide('256#1', [box('2', 'A', 'One'), box('3', 'B', 'Two')])]).toString('base64');
  const added = editCopy(source, {notes: 'First <note>'});
  assert.equal(added.before.notes, ''); assert.equal(exportedSlide(added.base64).notes, 'First <note>');
  const animated = editCopy(added.base64, {notes: 'Changed', sequence: [{shape: '3', effect: 'appear', trigger: 'click'}]});
  assert.equal(animated.expected.notes, 'Changed'); assert.deepEqual(animated.expected.animations, [{shape: '3', effect: 'entr-1', trigger: 'clickEffect'}]); assert.deepEqual(animated.expected.shapes, added.expected.shapes);
  assert.throws(() => editCopy(animated.base64, {sequence: []}), {code: 'slide_copy_unsupported'});
  assert.equal(editCopy(animated.base64, {sequence: [], replaceExisting: true}).expected.animated, false);
  assert.throws(() => editCopy(source, {sequence: [{shape: '77', effect: 'fade', trigger: 'click'}]}), {code: 'slide_copy_unsupported'});
  const ids = [...timing([{shape: '2', effect: 'fade', trigger: 'click'}, {shape: '3', effect: 'fade', trigger: 'with'}, {shape: '4', effect: 'appear', trigger: 'click'}]).matchAll(/<p:cTn id="(\d+)"/g)].map(m => Number(m[1]));
  assert.equal(new Set(ids).size, ids.length);
});
test('images are identified by content and rendering never overwrites a file', async () => {
  assert.deepEqual(imageInfo(png), {type: 'png', width: 200, height: 100}); assert.throws(() => imageInfo(Buffer.from('GIF89a')), {code: 'unsupported_image'});
  const w = workspace(), host = createHost(deck()), out = path.join(w.dir, `${randomUUID()}.png`);
  try { assert.equal((await renderSlide(host.bridge, '256#1', out)).status, 'rendered'); await assert.rejects(renderSlide(host.bridge, '256#1', out), {code: 'invalid_arguments'}); await assert.rejects(renderSlide(host.bridge, 'first', `${out}.png`), {code: 'invalid_shape'}); } finally { w.done(); }
  const host2 = createHost(deck()), open = await inspectDeck(host2.bridge), saved = await host2.saved();
  assert.equal(savedMatches({order: open.slides.map(s => s.id), slides: Object.fromEntries(open.slides.map(s => [s.id, s]))}, saved), true);
});
