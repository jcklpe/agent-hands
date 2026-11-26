import path from 'node:path';
import {createRequire} from 'node:module';
import {fail, hash} from './core.mjs';
import {attrs, has, nodes, one, rels, resolvePart, xml} from './cloud.mjs';
import {deckModel} from './deck.mjs';
const require = createRequire(new URL('../../use-word-documents/package.json', import.meta.url));
const {unzipSync, zipSync, strFromU8, strToU8} = require('fflate');

// Office.js has no speaker notes or animation calls. These edits change one exported slide, whose copy then replaces the original only after it has been compared with it.
const REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships';
const NS = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"';
const HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n';
const escape = text => text.replace(/[&<>]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;'}[c]));
const unsupported = message => fail('slide_copy_unsupported', message);
const relsName = part => part.replace(/([^/]+)$/, '_rels/$1.rels');
const relative = (from, to) => path.posix.relative(path.posix.dirname(from), to);

function open(base64) {
  const bytes = Buffer.from(base64, 'base64');
  let total = 0;
  const entries = unzipSync(new Uint8Array(bytes), {filter(entry) { total += entry.originalSize; if (total > 64_000_000) unsupported('The exported slide is too large.'); return true; }});
  const model = deckModel(bytes);
  if (model.slides.length !== 1) unsupported('PowerPoint did not export exactly one slide.');
  return {entries, slide: model.slides[0]};
}
const textAt = (entries, name) => entries[name] ? strFromU8(entries[name]) : unsupported('The exported slide is missing a required part.');
function addRel(entries, owner, type, target, absoluteType = false) {
  const name = relsName(owner), existing = entries[name] ? textAt(entries, name) : `${HEAD}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>`;
  const used = entries[name] ? rels(entries[name]).map(r => r['@_Id']) : [];
  let n = 1; while (used.includes(`rId${n}`)) n++;
  if (!existing.includes('</Relationships>')) unsupported('The exported slide has an unexpected relationship part.');
  entries[name] = strToU8(existing.replace('</Relationships>', `<Relationship Id="rId${n}" Type="${absoluteType ? type : `${REL}/${type}`}" Target="${relative(owner, target)}"/></Relationships>`));
  return `rId${n}`;
}
function addType(entries, part, type) {
  const types = textAt(entries, '[Content_Types].xml');
  entries['[Content_Types].xml'] = strToU8(types.replace('</Types>', `<Override PartName="/${part}" ContentType="${type}"/></Types>`));
}
const paragraphs = text => text.split('\n').map(line => line ? `<a:p><a:r><a:rPr lang="en-US"/><a:t>${escape(line)}</a:t></a:r></a:p>` : '<a:p><a:endParaRPr lang="en-US"/></a:p>').join('');
const placeholder = (id, name, ph, body = '') => `<p:sp><p:nvSpPr><p:cNvPr id="${id}" name="${name}"/><p:cNvSpPr><a:spLocks noGrp="1"${ph.includes('sldImg') ? ' noRot="1" noChangeAspect="1"' : ''}/></p:cNvSpPr><p:nvPr><p:ph ${ph}/></p:nvPr></p:nvSpPr><p:spPr/>${body}</p:sp>`;
const tree = shapes => `<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>${shapes}</p:spTree></p:cSld>`;
function ensureNotesMaster(entries) {
  const main = 'ppt/presentation.xml', found = rels(entries[relsName(main)]).find(r => r['@_Type'] === `${REL}/notesMaster`);
  if (found) return resolvePart('ppt', found['@_Target']);
  const theme = Object.keys(entries).find(n => /^ppt\/theme\/theme\d+\.xml$/.test(n));
  if (!theme) unsupported('The exported slide has no theme to base notes on.');
  const copy = 'ppt/theme/themeAgentNotes.xml', master = 'ppt/notesMasters/notesMaster1.xml';
  entries[copy] = entries[theme];
  const box = (x, y, cx, cy) => `<a:xfrm><a:off x="${x}" y="${y}"/><a:ext cx="${cx}" cy="${cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>`;
  const shapes = placeholder(2, 'Slide Image Placeholder 1', 'type="sldImg" idx="2"').replace('<p:spPr/>', `<p:spPr>${box(685800, 1143000, 5486400, 3086100)}</p:spPr>`) + placeholder(3, 'Notes Placeholder 2', 'type="body" sz="quarter" idx="3"', '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US"/><a:t>Click to edit Master text styles</a:t></a:r></a:p></p:txBody>').replace('<p:spPr/>', `<p:spPr>${box(685800, 4400550, 5486400, 3600450)}</p:spPr>`);
  entries[master] = strToU8(`${HEAD}<p:notesMaster ${NS}>${tree(shapes).replace('<p:cSld>', '<p:cSld><p:bg><p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef></p:bg>')}<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/></p:notesMaster>`);
  addRel(entries, master, 'theme', copy);
  addType(entries, copy, 'application/vnd.openxmlformats-officedocument.theme+xml');
  addType(entries, master, 'application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml');
  const id = addRel(entries, main, 'notesMaster', master), text = textAt(entries, main);
  if (!/<\/p:sldMasterIdLst>/.test(text)) unsupported('The exported slide has no slide master list.');
  entries[main] = strToU8(text.replace('</p:sldMasterIdLst>', `</p:sldMasterIdLst><p:notesMasterIdLst><p:notesMasterId r:id="${id}"/></p:notesMasterIdLst>`));
  return master;
}
function setNotes(entries, slidePart, text) {
  const found = rels(entries[relsName(slidePart)]).find(r => r['@_Type'] === `${REL}/notesSlide`);
  if (found) {
    const part = resolvePart(path.posix.dirname(slidePart), found['@_Target']), source = textAt(entries, part);
    const bodies = [...source.matchAll(/<p:sp>(?:(?!<\/p:sp>)[\s\S])*?<\/p:sp>|<p:sp [^>]*>(?:(?!<\/p:sp>)[\s\S])*?<\/p:sp>/g)].filter(m => /<p:ph\b[^>]*\btype="body"/.test(m[0]));
    if (bodies.length !== 1) unsupported('That slide has an unexpected notes layout.');
    const changed = bodies[0][0].replace(/(<p:txBody>[\s\S]*?)<a:p(?:>|\/>| )[\s\S]*<\/p:txBody>/, (_, head) => `${head}${paragraphs(text)}</p:txBody>`);
    if (changed === bodies[0][0]) unsupported('That slide has an unexpected notes layout.');
    entries[part] = strToU8(source.replace(bodies[0][0], () => changed));
    return;
  }
  const master = ensureNotesMaster(entries);
  let n = 1; while (entries[`ppt/notesSlides/notesSlide${n}.xml`]) n++;
  const part = `ppt/notesSlides/notesSlide${n}.xml`;
  entries[part] = strToU8(`${HEAD}<p:notes ${NS}>${tree(placeholder(2, 'Slide Image Placeholder 1', 'type="sldImg"') + placeholder(3, 'Notes Placeholder 2', 'type="body" idx="1"', `<p:txBody><a:bodyPr/><a:lstStyle/>${paragraphs(text)}</p:txBody>`))}<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>`);
  addRel(entries, part, 'notesMaster', master); addRel(entries, part, 'slide', slidePart);
  addType(entries, part, 'application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml');
  addRel(entries, slidePart, 'notesSlide', part);
}
export const TRIGGERS = {click: 'clickEffect', with: 'withEffect', after: 'afterEffect'}, PRESETS = {appear: 1, fade: 10};
// A plain entrance sequence. Each click starts a step; "with" and "after" join the step already started.
export function timing(sequence) {
  if (!sequence.length) return '';
  let id = 2; const next = () => ++id, steps = [];
  for (const step of sequence) { if (step.trigger === 'click' || !steps.length) steps.push([]); steps.at(-1).push(step); }
  const effect = step => {
    const node = TRIGGERS[step.trigger], target = `<p:tgtEl><p:spTgt spid="${step.shape}"/></p:tgtEl>`;
    const open = `<p:par><p:cTn id="${next()}" presetID="${PRESETS[step.effect]}" presetClass="entr" presetSubtype="0" fill="hold" nodeType="${node}"><p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>`;
    const show = `<p:set><p:cBhvr><p:cTn id="${next()}" dur="1" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst></p:cTn>${target}<p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr><p:to><p:strVal val="visible"/></p:to></p:set>`;
    const fade = step.effect === 'fade' ? `<p:animEffect transition="in" filter="fade"><p:cBhvr><p:cTn id="${next()}" dur="500"/>${target}</p:cBhvr></p:animEffect>` : '';
    return `${open}${show}${fade}</p:childTnLst></p:cTn></p:par>`;
  };
  const clicks = steps.map(group => {
    const outer = `<p:par><p:cTn id="${next()}" fill="hold"><p:stCondLst><p:cond delay="indefinite"/>${group[0].trigger === 'click' ? '' : '<p:cond evt="onBegin" delay="0"><p:tn val="2"/></p:cond>'}</p:stCondLst><p:childTnLst>`;
    // Effects that follow another wait until it finishes, so each starts its own inner group.
    const parts = []; let offset = 0;
    for (const step of group) { if (step.trigger === 'after' || !parts.length) parts.push({delay: offset, steps: []}); parts.at(-1).steps.push(step); offset += step.effect === 'fade' ? 500 : 1; }
    return `${outer}${parts.map(part => `<p:par><p:cTn id="${next()}" fill="hold"><p:stCondLst><p:cond delay="${part.delay}"/></p:stCondLst><p:childTnLst>${part.steps.map(effect).join('')}</p:childTnLst></p:cTn></p:par>`).join('')}</p:childTnLst></p:cTn></p:par>`;
  });
  return `<p:timing><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst><p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq"><p:childTnLst>${clicks.join('')}</p:childTnLst></p:cTn><p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst><p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst></p:seq></p:childTnLst></p:cTn></p:par></p:tnLst></p:timing>`;
}
function setTiming(entries, part, sequence) {
  let source = textAt(entries, part).replace(/<p:timing(?:\s[^>]*)?\/>|<p:timing[\s>][\s\S]*?<\/p:timing>/, '');
  if (/<p:timing[\s/>]/.test(source)) unsupported('That slide has unexpected animation data.');
  const tail = source.match(/(<p:extLst>(?:(?!<\/p:extLst>)[\s\S])*<\/p:extLst>)?\s*<\/p:sld>\s*$/);
  if (!tail) unsupported('The exported slide has an unexpected ending.');
  // Only a slide-level extension list follows the timing; one inside the shape tree is never directly before the closing tag.
  source = source.slice(0, tail.index) + timing(sequence) + source.slice(tail.index);
  entries[part] = strToU8(source);
}
export function editCopy(base64, {notes, sequence, replaceExisting}) {
  const {entries, slide} = open(base64);
  if (slide.media || slide.shapes.some(s => s.media)) unsupported('That slide holds audio or video, which PowerPoint on the web drops from an inserted copy.');
  if (sequence) {
    if (slide.animated && !replaceExisting) unsupported('That slide already has animations.');
    for (const step of sequence) if (slide.shapes.filter(s => s.id === step.shape).length !== 1) unsupported('A shape in the sequence is not in the exported slide.');
    setTiming(entries, slide.part, sequence);
  }
  if (notes !== undefined) setNotes(entries, slide.part, notes);
  for (const [name, data] of Object.entries(entries)) if (/\.(xml|rels)$/.test(name) && data.length < 4_000_000) xml(data);
  const edited = Buffer.from(zipSync(entries)).toString('base64');
  return {base64: edited, before: slide, expected: open(edited).slide};
}
// What a copy must keep. Identities and part names may change; content, places, formatting and animation order may not.
export function copyContent(slide) {
  const names = Object.fromEntries(slide.shapes.map(s => [s.id, s.name]));
  return {layout: slide.layout, notes: slide.notes, media: slide.media, images: slide.images, animated: slide.animated, animations: slide.animations.map(a => ({...a, shape: names[a.shape] ?? null})), shapes: slide.shapes.map(({id, ...shape}) => shape)};
}
export const sameCopy = (expected, actual) => hash(copyContent(expected)) === hash(copyContent(actual));
// Where two copies differ, as field paths only, so a report never repeats slide content.
export function copyDifferences(expected, actual, limit = 12) {
  const out = [];
  const walk = (a, b, at) => {
    if (out.length >= limit) return;
    if (a && b && typeof a === 'object' && typeof b === 'object') { for (const key of new Set([...Object.keys(a), ...Object.keys(b)])) walk(a[key], b[key], at ? `${at}.${key}` : key); }
    else if (JSON.stringify(a) !== JSON.stringify(b)) out.push(at);
  };
  walk(copyContent(expected), copyContent(actual), '');
  return out;
}
export const exportedSlide = base64 => open(base64).slide;
