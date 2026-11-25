import path from 'node:path';
import {MAX_SLIDES, MAX_SHAPES, MAX_TEXT, fail} from './core.mjs';
import {parts, xml, nodes, one, attrs, has, resolvePart, rels} from './cloud.mjs';

// Reads a saved presentation into the plain structure that previews and verification compare. It never changes the package.
const EMU = 12700;
const child = (list, key) => list ? nodes(list, key)[0]?.[key] : undefined;
const last = type => type.split('/').at(-1);
const round = value => Math.round(value * 100) / 100;
const textOf = list => (list || []).map(n => n['#text'] ?? '').join('');

function runProps(run) {
  const node = nodes(run, 'a:rPr')[0], props = {};
  if (!node) return props;
  const a = attrs(node), body = node['a:rPr'];
  for (const [key, name] of [['b', 'bold'], ['i', 'italic']]) if (a[`@_${key}`] !== undefined) props[name] = ['1', 'true'].includes(a[`@_${key}`]);
  if (a['@_u'] !== undefined) props.underline = a['@_u'] !== 'none';
  if (a['@_sz'] !== undefined) props.size = Number(a['@_sz']) / 100;
  const color = nodes(child(body, 'a:solidFill') || [], 'a:srgbClr')[0];
  if (color) props.color = `#${attrs(color)['@_val'].toUpperCase()}`;
  const latin = nodes(body, 'a:latin')[0];
  if (latin) props.font = attrs(latin)['@_typeface'];
  if (nodes(body, 'a:hlinkClick').length) props.link = true;
  return props;
}
// Every character keeps its own run, so a passage's formatting can be checked exactly.
function bodyModel(body) {
  const paragraphs = nodes(body, 'a:p').map(node => {
    const runs = [], paragraph = {runs};
    for (const n of node['a:p']) {
      if (n['a:pPr'] !== undefined) {
        const align = attrs(n)['@_algn'];
        if (align) paragraph.align = align;
        if (has(n['a:pPr'], ['a:buNone'])) paragraph.bullets = false;
        else if (has(n['a:pPr'], ['a:buChar', 'a:buAutoNum', 'a:buBlip'])) paragraph.bullets = true;
      } else if (n['a:r']) runs.push({text: nodes(n['a:r'], 'a:t').map(t => textOf(t['a:t'])).join(''), props: runProps(n['a:r'])});
      else if (n['a:br'] !== undefined) runs.push({text: '\n', props: {}});
      else if (n['a:fld']) runs.push({text: nodes(n['a:fld'], 'a:t').map(t => textOf(t['a:t'])).join(''), props: {}, field: true});
    }
    return paragraph;
  });
  return {paragraphs, text: paragraphs.map(p => p.runs.map(r => r.text).join('')).join('\n')};
}
function frame(xfrmNode) {
  if (!xfrmNode) return {};
  const body = Object.entries(xfrmNode).find(([k]) => k !== ':@')[1], off = nodes(body, 'a:off')[0], ext = nodes(body, 'a:ext')[0], rot = attrs(xfrmNode)['@_rot'];
  return {...(off ? {left: round(attrs(off)['@_x'] / EMU), top: round(attrs(off)['@_y'] / EMU)} : {}), ...(ext ? {width: round(attrs(ext)['@_cx'] / EMU), height: round(attrs(ext)['@_cy'] / EMU)} : {}), ...(rot ? {rotation: round(rot / 60000)} : {})};
}
function paint(list, relationships) {
  if (nodes(list, 'a:noFill').length) return 'none';
  const solid = nodes(child(list, 'a:solidFill') || [], 'a:srgbClr')[0];
  if (solid) return `#${attrs(solid)['@_val'].toUpperCase()}`;
  const blip = nodes(child(list, 'a:blipFill') || [], 'a:blip')[0];
  if (blip) return last(relationships.find(r => r['@_Id'] === attrs(blip)['@_r:embed'])?.['@_Type'] || '') === 'image' ? 'image' : 'unresolved';
  return undefined;
}
const KINDS = {'p:sp': ['p:nvSpPr', 'p:spPr'], 'p:pic': ['p:nvPicPr', 'p:spPr'], 'p:cxnSp': ['p:nvCxnSpPr', 'p:spPr'], 'p:graphicFrame': ['p:nvGraphicFramePr', null], 'p:grpSp': ['p:nvGrpSpPr', 'p:grpSpPr'], 'p:contentPart': [null, null]};
function shapeModel(kind, node, relationships) {
  const body = node[kind], [nv, pr] = KINDS[kind];
  if (!nv) return {kind: 'contentPart', id: '', name: ''};
  const identity = attrs(one(one(body, nv)[nv], 'p:cNvPr')), shape = {kind: kind.slice(2), id: identity['@_id'], name: identity['@_name'] ?? '', altText: identity['@_descr'] || ''};
  if (!/^[0-9]{1,10}$/.test(shape.id)) fail('invalid_pptx', 'Ambiguous shape identity.');
  const ph = nodes(child(one(body, nv)[nv], 'p:nvPr') || [], 'p:ph')[0];
  if (ph) shape.placeholder = attrs(ph)['@_type'] || 'obj';
  const properties = pr ? child(body, pr) || [] : body;
  Object.assign(shape, frame(nodes(properties, pr ? 'a:xfrm' : 'p:xfrm')[0]));
  if (pr) {
    const fill = paint(properties, relationships), line = nodes(properties, 'a:ln')[0], geometry = nodes(properties, 'a:prstGeom')[0];
    if (fill) shape.fill = fill;
    if (geometry) shape.geometry = attrs(geometry)['@_prst'];
    if (line) shape.line = {...(paint(line['a:ln'], relationships) ? {color: paint(line['a:ln'], relationships)} : {}), ...(attrs(line)['@_w'] ? {weight: round(attrs(line)['@_w'] / EMU)} : {})};
  }
  const text = child(body, 'p:txBody');
  if (text) Object.assign(shape, {body: bodyModel(text)});
  const table = kind === 'p:graphicFrame' ? child(child(child(body, 'a:graphic'), 'a:graphicData'), 'a:tbl') : undefined;
  if (table) shape.table = nodes(table, 'a:tr').map(row => nodes(row['a:tr'], 'a:tc').map(cell => bodyModel(child(cell['a:tc'], 'a:txBody') || []).text));
  if (has(body, ['a:videoFile', 'a:audioFile', 'p14:media'])) shape.media = true;
  return shape;
}
export function slideXMLModel(bytes, relationships = []) {
  const slide = one(xml(bytes), 'p:sld')['p:sld'], tree = one(one(slide, 'p:cSld')['p:cSld'], 'p:spTree')['p:spTree'];
  const shapes = tree.flatMap(node => Object.keys(KINDS).filter(kind => node[kind]).map(kind => shapeModel(kind, node, relationships)));
  const timing = child(slide, 'p:timing'), animations = [];
  const find = (list, key) => (list || []).flatMap(n => Object.entries(n).flatMap(([k, value]) => k === key ? [n] : Array.isArray(value) ? find(value, key) : []));
  // Each effect is one preset node; anything inside it repeats the same target.
  const walk = list => (list || []).forEach(n => Object.entries(n).forEach(([key, value]) => {
    if (key === 'p:cTn' && attrs(n)['@_presetClass']) animations.push({shape: attrs(find(value, 'p:spTgt')[0] || {})['@_spid'] ?? null, effect: `${attrs(n)['@_presetClass']}-${attrs(n)['@_presetID']}`, trigger: attrs(n)['@_nodeType'] || ''});
    else if (Array.isArray(value)) walk(value);
  }));
  walk(timing && child(timing, 'p:tnLst'));
  // Alternate content hides shapes from this reader, so a slide holding it cannot be compared shape by shape.
  return {shapes, animated: find(timing, 'p:spTgt').length > 0, animations, alternateContent: nodes(tree, 'mc:AlternateContent').length > 0};
}
const REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/';
export function deckModel(bytes) {
  const wanted = /^ppt\/(presentation\.xml|_rels\/presentation\.xml\.rels|slides\/[^/]+\.xml|slides\/_rels\/[^/]+\.rels|slideLayouts\/[^/]+\.xml|notesSlides\/[^/]+\.xml)$/;
  const entries = parts(bytes, name => wanted.test(name)), presentation = one(xml(entries['ppt/presentation.xml']), 'p:presentation')['p:presentation'];
  const relationships = rels(entries['ppt/_rels/presentation.xml.rels']), list = nodes(child(presentation, 'p:sldIdLst') || [], 'p:sldId');
  if (!list.length || list.length > MAX_SLIDES) fail('presentation_too_large', 'This capability supports 1–100 slides.');
  let count = 0, chars = 0;
  const slides = list.map(node => {
    const id = attrs(node)['@_id'], match = relationships.filter(r => r['@_Id'] === attrs(node)['@_r:id'] && r['@_Type'] === REL + 'slide' && r['@_TargetMode'] !== 'External');
    if (!/^[0-9]{1,10}$/.test(id) || match.length !== 1) fail('invalid_pptx', 'Slide relationship is unavailable.');
    const part = resolvePart('ppt', match[0]['@_Target']), relName = part.replace(/([^/]+)$/, '_rels/$1.rels');
    const own = entries[relName] ? rels(entries[relName]) : [], internal = own.filter(r => r['@_TargetMode'] !== 'External');
    const target = type => internal.filter(r => last(r['@_Type']) === type).map(r => resolvePart(path.posix.dirname(part), r['@_Target']));
    const layoutPart = target('slideLayout')[0], notesPart = target('notesSlide')[0], model = slideXMLModel(entries[part], own);
    const layout = layoutPart && entries[layoutPart] ? attrs(one(one(xml(entries[layoutPart]), 'p:sldLayout')['p:sldLayout'], 'p:cSld'))['@_name'] || '' : '';
    let notes = '';
    if (notesPart && entries[notesPart]) notes = notesText(entries[notesPart]);
    count += model.shapes.length;
    chars += notes.length + model.shapes.reduce((n, s) => n + (s.body?.text.length || 0) + (s.table ? s.table.flat().join('').length : 0), 0);
    if (count > MAX_SHAPES || chars > MAX_TEXT * 2) fail('presentation_too_large', 'Presentation exceeds the bounded shape or text limit.');
    return {id, part, layout, notes, ...model, media: target('video').length + target('audio').length + target('media').length, images: target('image').length, hasComments: internal.some(r => last(r['@_Type']) === 'comments'), slideLinks: target('slide')};
  });
  if (new Set(slides.map(s => s.id)).size !== slides.length) fail('invalid_pptx', 'Ambiguous slide identity.');
  return {slides, order: slides.map(s => s.id), customShows: nodes(presentation, 'p:custShowLst').length > 0};
}
export function notesText(bytes) {
  const tree = one(one(one(xml(bytes), 'p:notes')['p:notes'], 'p:cSld')['p:cSld'], 'p:spTree')['p:spTree'];
  const body = nodes(tree, 'p:sp').find(n => attrs(nodes(child(child(n['p:sp'], 'p:nvSpPr'), 'p:nvPr') || [], 'p:ph')[0] || {})['@_type'] === 'body');
  return body ? bodyModel(child(body['p:sp'], 'p:txBody') || []).text : '';
}
