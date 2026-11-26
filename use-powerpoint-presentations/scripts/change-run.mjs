import fs from 'node:fs';
import path from 'node:path';
import {fail, hash, markDispatch, operationFiles, readJSON, sleep, writeJSON} from './core.mjs';
import {download} from './cloud.mjs';
import {deckModel} from './deck.mjs';
import {COPY_OPS, cloudId, makeChangePlan, planChanges, readImage, savedMatches, slideDigest, verifyChanges} from './changes.mjs';
import {copyDifferences, editCopy, exportedSlide, sameCopy} from './slide-copy.mjs';

export const savedDeck = (account, target) => download(account, target, deckModel);
// Office's own error names and locations describe the API, not the document, so they are safe to show.
const refused = (result, fallback) => /^[a-z][a-z_]+$/.test(result.code || '') ? fail(result.code, 'PowerPoint refused the request.') : fail(fallback, `PowerPoint refused the request${result.code ? ` with ${result.code}` : ''}${result.location ? ` at ${result.location}` : ''}${result.message ? `: ${result.message.slice(0, 200)}` : ''}.`);
export async function inspectDeck(bridge) {
  const result = await bridge.command('inspect');
  if (result.status !== 'inspected') refused(result, 'inspect_failed');
  return {layouts: result.layouts, slides: result.slides};
}
export async function inspectOutput(bridge, account, target) {
  const deck = await inspectDeck(bridge), saved = await savedDeck(account, target);
  return {
    status: 'inspected', target: {drive: target.drive, item: target.item, name: target.name},
    savedMatchesOpen: savedMatches({order: deck.slides.map(s => s.id), slides: Object.fromEntries(deck.slides.map(s => [s.id, s]))}, saved),
    layouts: deck.layouts.map(({id, name, masterName}) => ({id, name, master: masterName})),
    slides: deck.slides.map((slide, i) => {
      const own = saved.slides.find(s => s.id === cloudId(slide.id));
      return {number: i + 1, ...slide, ...(own ? {notes: own.notes, animated: own.animated, media: own.media > 0, comments: own.hasComments} : {})};
    })
  };
}
export async function renderSlide(bridge, slide, out, width = 1280) {
  if (!/^[0-9]{1,10}(#[0-9]{1,20})?$/.test(slide || '')) fail('invalid_shape', 'Use the exact slide ID returned by inspect.');
  if (!out || !/\.png$/i.test(out) || fs.existsSync(out)) fail('invalid_arguments', 'Give a new .png path for --out.');
  const result = await bridge.command('render', {slideId: slide, width}, undefined, 60_000, true);
  if (result.status !== 'rendered') refused(result, 'render_failed');
  const bytes = Buffer.from(result.base64, 'base64');
  fs.writeFileSync(path.resolve(out), bytes, {mode: 0o600, flag: 'wx'});
  return {status: 'rendered', slide, out: path.resolve(out), bytes: bytes.length};
}
export async function previewChanges(bridge, account, target, file) {
  let input;
  try { const stat = fs.statSync(file); if (!stat.isFile() || stat.size > 1_000_000) throw new Error('size'); input = JSON.parse(fs.readFileSync(file, 'utf8')); }
  catch { fail('invalid_arguments', 'Give a readable JSON change file of at most 1 MB.'); }
  const deck = await inspectDeck(bridge), saved = await savedDeck(account, target), planned = planChanges(input, deck, saved);
  if (!savedMatches(planned.baseline, saved)) fail('cloud_baseline_mismatch', 'The saved presentation does not match the open one. Wait for synchronization, then preview again.');
  const {summary, ...stored} = planned, targeted = new Set(Object.keys(planned.baseline.slides).map(cloudId));
  const plan = makeChangePlan(target, stored, saved.slides.filter(s => !targeted.has(s.id)).map(s => ({id: s.id, digest: slideDigest(s)})));
  writeJSON(operationFiles(account, plan.id).plan, plan, true);
  return {status: 'preview', operation: plan.id, hash: plan.hash, name: target.name, changes: summary, limitations: `Someone editing a targeted slide after the last check can still race with this.${planned.expected.copied.length ? ' Notes and animations replace the slide with a checked copy, which gets a new identity; an edit made to the original in the last moment before the swap is lost.' : ''}`};
}
// One operation list, sent once. Nothing here retries a write.
export async function applyChanges({bridge, plan, files, confirmIdentity, saved, pause = 2000, formatting = 'UseDestinationTheme'}) {
  const current = await inspectDeck(bridge), baseline = plan.baseline;
  if (hash(current.slides.map(s => s.id)) !== hash(baseline.order) || Object.entries(baseline.slides).some(([id, slide]) => hash(current.slides.find(s => s.id === id)) !== hash(slide))) fail('stale_preview', 'A targeted slide or the slide order changed. No edit was sent; make a new preview.');
  if (!savedMatches(baseline, await saved())) fail('cloud_baseline_mismatch', 'The saved presentation changed after preview. No edit was sent.');
  const direct = plan.operations.filter(op => !COPY_OPS.includes(op.op)).map(op => op.op === 'add-image' ? {...op, base64: readImage(op.file, op.sha256).base64} : op);
  await confirmIdentity();
  const dispatch = () => { if (!fs.existsSync(files.journal)) markDispatch(files.journal, plan); };
  const record = extra => fs.existsSync(files.journal) && writeJSON(files.journal, {operation: plan.id, hash: plan.hash, time: new Date().toISOString(), ...extra});
  let deck = current, made = {}, session = [], outcome = {sessionStatus: 'not_needed'};
  if (direct.length) {
    const result = await bridge.command('change', {operations: direct, baseline}, dispatch, 180_000);
    const at = result.operation ? plan.operations.indexOf(plan.operations.filter(op => !COPY_OPS.includes(op.op))[result.operation - 1]) + 1 : undefined;
    outcome = {sessionStatus: result.status, ...(result.code ? {code: result.code} : {}), ...(result.location ? {location: result.location} : {}), ...(result.status !== 'session_changes_returned' && at ? {stoppedAtOperation: at} : {})};
    record({status: 'uncertain_after_dispatch', ...outcome});
    if (result.status === 'session_changes_returned') { deck = result.after; made = result.made; session = result.session; }
  }
  if (['not_needed', 'session_changes_returned'].includes(outcome.sessionStatus)) for (const slide of plan.expected.copied) {
    const copy = await replaceWithCopy({bridge, deck, plan, slide, id: made[slide] || slide, formatting, dispatch});
    outcome.copies = [...outcome.copies || [], copy.report];
    record({status: 'uncertain_after_dispatch', ...outcome});
    if (!copy.deck) break;
    deck = copy.deck;
  }
  let verification = {status: 'cloud_unverified'};
  if (fs.existsSync(files.journal)) for (let attempt = 0; attempt < 8; attempt++) {
    // Reads may be repeated while PowerPoint saves. No write is.
    verification = verifyChanges(plan, await saved());
    if (verification.status === 'cloud_changes_verified') break;
    await sleep(pause);
  }
  const sent = fs.existsSync(files.journal);
  const status = verification.status === 'cloud_changes_verified' ? verification.status : outcome.sessionStatus === 'refused_before_mutation' ? 'refused_before_mutation' : sent ? 'uncertain_after_dispatch' : 'not_dispatched';
  const final = {operation: plan.id, hash: plan.hash, status, ...outcome, ...(session.length ? {sessionDifferences: session} : {}), verification, replayAllowed: false, time: new Date().toISOString()};
  if (sent) writeJSON(files.journal, final);
  return final;
}
async function replaceWithCopy({bridge, deck, plan, slide, id, formatting, dispatch}) {
  const ops = plan.operations.filter(op => op.slide === slide), notes = ops.find(o => o.op === 'notes'), animate = ops.find(o => o.op === 'animate');
  const snapshot = deck.slides.find(s => s.id === id), baseline = {order: deck.slides.map(s => s.id), slides: {[id]: snapshot}};
  const stop = (status, extra = {}) => ({report: {slide, status, ...extra}});
  const source = await bridge.command('export-slide', {slideId: id, baseline}, undefined, 120_000, true);
  if (source.status !== 'exported') return stop('not_exported', {code: source.code});
  let edited;
  try { edited = editCopy(source.base64, {notes: notes?.text, sequence: animate?.sequence, replaceExisting: animate?.replaceExisting}); }
  catch (error) { return stop('not_copied', {code: error.code || 'copy_failed', reason: error.code ? error.message : undefined}); }
  const inserted = await bridge.command('insert-copy', {slideId: id, baseline, base64: edited.base64, formatting}, dispatch, 180_000, true);
  if (inserted.status !== 'copy_inserted') return stop(inserted.status, {code: inserted.code, note: 'An extra copy of that slide may remain next to it.'});
  const mismatch = [];
  try {
    if (inserted.layoutsAdded !== 0) mismatch.push('layouts_added');
    const copied = exportedSlide(inserted.base64);
    if (!sameCopy(edited.expected, copied)) mismatch.push(...copyDifferences(edited.expected, copied).map(field => `saved_content:${field}`));
    if (!sameShown(snapshot, inserted.snapshot)) mismatch.push('open_content');
  } catch { mismatch.push('unreadable_copy'); }
  const matches = !mismatch.length;
  const finished = await bridge.command('finish-copy', {slideId: id, newId: inserted.newId, keep: matches ? 'copy' : 'original', baseline, copy: inserted.snapshot}, undefined, 120_000);
  if (!['original_replaced', 'copy_removed'].includes(finished.status)) return stop(finished.status, {code: finished.code, note: 'An extra copy of that slide may remain next to it.'});
  if (finished.status === 'copy_removed') return stop('copy_removed', {reason: matches ? 'The original or the copy changed meanwhile, so the original was kept.' : 'The copy did not match the original, so the original was kept.', ...(mismatch.length ? {mismatch} : {}), ...(inserted.layoutsAdded ? {layoutsAdded: inserted.layoutsAdded} : {})});
  return {report: {slide, status: 'original_replaced', newSlide: inserted.newId}, deck: finished.after};
}
const shown = slide => ({layout: slide.layout, shapes: slide.shapes.map(({id, ...shape}) => shape)});
export const sameShown = (a, b) => hash(shown(a)) === hash(shown(b));
export async function verifyPlanned(account, target, plan, journalFile) {
  return {...verifyChanges(plan, await savedDeck(account, target)), operation: plan.id, dispatch: fs.existsSync(journalFile) ? readJSON(journalFile).status : 'not_dispatched', replayAllowed: false};
}
