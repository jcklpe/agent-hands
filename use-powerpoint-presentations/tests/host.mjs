// A small PowerPoint stand-in: it runs the real add-in against an in-memory deck and can save that deck as a package.
import fs from 'node:fs';
import vm from 'node:vm';
import {createRequire} from 'node:module';
import {deckModel} from '../scripts/deck.mjs';
const {zipSync, unzipSync, strToU8, strFromU8} = createRequire(new URL('../../use-word-documents/package.json', import.meta.url))('fflate');
const REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships';
const NS = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"';
const esc = t => t.replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
const GEOMETRY = {Rectangle: 'rect', Ellipse: 'ellipse', Line: 'line'};
export const chars = (text, props = {}) => [...text].map(c => ({c, props: {...props}}));
export const textOf = shape => shape.chars.map(x => x.c).join('');
export const layouts = [{id: 'L1', name: 'Title and Content'}, {id: 'L2', name: 'Blank'}, {id: 'L3', name: 'Two Content'}];
export const box = (id, name, text, extra = {}) => ({id, name, type: 'TextBox', left: 10, top: 20, width: 200, height: 40, altText: '', chars: chars(text), ...extra});
export const slide = (id, shapes, extra = {}) => ({id, layout: 'Title and Content', shapes, notes: '', timing: '', ...extra});

function bodyXML(list) {
  return list.reduce((all, x) => { if (x.c === '\n') all.push([]); else all.at(-1).push(x); return all; }, [[]]).map(par => {
    const runs = par.reduce((all, x) => { const key = JSON.stringify(x.props); if (all.at(-1)?.key === key) all.at(-1).text += x.c; else all.push({key, text: x.c, props: x.props}); return all; }, []);
    const align = par[0]?.props.align;
    return `<a:p>${align ? `<a:pPr algn="${align}"/>` : ''}${runs.map(r => { const p = r.props; return `<a:r><a:rPr lang="en-US"${p.bold !== undefined ? ` b="${p.bold ? 1 : 0}"` : ''}${p.size ? ` sz="${p.size * 100}"` : ''}>${p.color ? `<a:solidFill><a:srgbClr val="${p.color.slice(1)}"/></a:solidFill>` : ''}${p.link ? '<a:hlinkClick r:id="x"/>' : ''}</a:rPr><a:t>${esc(r.text)}</a:t></a:r>`; }).join('')}</a:p>`;
  }).join('');
}
const E = n => Math.round(n * 12700);
function shapeXML(s) {
  const xfrm = tag => `<${tag}${s.rotation ? ` rot="${s.rotation * 60000}"` : ''}><a:off x="${E(s.left)}" y="${E(s.top)}"/><a:ext cx="${E(s.width)}" cy="${E(s.height)}"/></${tag}>`, id = `<p:cNvPr id="${s.id}" name="${esc(s.name)}"${s.altText ? ` descr="${esc(s.altText)}"` : ''}/>`;
  if (s.table) return `<p:graphicFrame><p:nvGraphicFramePr>${id}<p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>${xfrm('p:xfrm')}<a:graphic><a:graphicData><a:tbl>${s.table.map(r => `<a:tr>${r.map(c => `<a:tc><a:txBody>${bodyXML(chars(c))}</a:txBody></a:tc>`).join('')}</a:tr>`).join('')}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>`;
  const fill = s.fill === 'image' ? '<a:blipFill><a:blip r:embed="rImg"/></a:blipFill>' : s.fill === 'none' ? '<a:noFill/>' : s.fill ? `<a:solidFill><a:srgbClr val="${s.fill.slice(1)}"/></a:solidFill>` : '';
  const line = s.line ? `<a:ln${s.lineWeight ? ` w="${E(s.lineWeight)}"` : ''}>${s.line === 'none' ? '<a:noFill/>' : `<a:solidFill><a:srgbClr val="${s.line.slice(1)}"/></a:solidFill>`}</a:ln>` : '';
  return `<p:sp><p:nvSpPr>${id}<p:cNvSpPr/><p:nvPr>${s.type === 'Placeholder' ? '<p:ph type="body"/>' : ''}</p:nvPr></p:nvSpPr><p:spPr>${xfrm('a:xfrm')}${s.geometry ? `<a:prstGeom prst="${s.geometry}"><a:avLst/></a:prstGeom>` : ''}${fill}${line}</p:spPr><p:txBody><a:bodyPr/><a:lstStyle/>${bodyXML(s.chars || [])}</p:txBody></p:sp>`;
}
const relations = list => `<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">${list.map(([id, type, target]) => `<Relationship Id="${id}" Type="${REL}/${type}" Target="${target}"/>`).join('')}</Relationships>`;
export function save(slides) {
  const files = {'[Content_Types].xml': '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"></Types>', 'ppt/theme/theme1.xml': '<a:theme/>',
    'ppt/presentation.xml': `<p:presentation ${NS}><p:sldMasterIdLst/>`.replace('<p:sldMasterIdLst/>', '<p:sldMasterIdLst><p:sldMasterId id="1" r:id="m1"/></p:sldMasterIdLst>') + `<p:sldIdLst>${slides.map((s, i) => `<p:sldId id="${s.id.split('#')[0]}" r:id="s${i}"/>`).join('')}</p:sldIdLst></p:presentation>`,
    'ppt/_rels/presentation.xml.rels': relations(slides.map((s, i) => [`s${i}`, 'slide', `slides/slide${i + 1}.xml`]))};
  layouts.forEach((l, i) => { files[`ppt/slideLayouts/slideLayout${i + 1}.xml`] = `<p:sldLayout ${NS}><p:cSld name="${l.name}"><p:spTree/></p:cSld></p:sldLayout>`; });
  slides.forEach((s, i) => {
    const rels = [['l', 'slideLayout', `../slideLayouts/slideLayout${layouts.findIndex(l => l.name === s.layout) + 1}.xml`], ['rImg', 'image', '../media/image1.png']];
    if (s.comments) rels.push(['c', 'comments', '../comments/c.xml']);
    if (s.linksTo !== undefined) rels.push(['j', 'slide', `slide${s.linksTo}.xml`]);
    if (s.notes) {
      rels.push(['n', 'notesSlide', `../notesSlides/notesSlide${i + 1}.xml`]);
      files[`ppt/notesSlides/notesSlide${i + 1}.xml`] = `<p:notes ${NS}><p:cSld><p:spTree><p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes"/><p:cNvSpPr/><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>${bodyXML(chars(s.notes))}</p:txBody></p:sp></p:spTree></p:cSld></p:notes>`;
    }
    const timing = s.timing;
    files[`ppt/slides/slide${i + 1}.xml`] = `<p:sld ${NS}><p:cSld><p:spTree>${s.shapes.map(shapeXML).join('')}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>${timing}<p:extLst><p:ext uri="x"/></p:extLst></p:sld>`;
    files[`ppt/slides/_rels/slide${i + 1}.xml.rels`] = relations(rels);
  });
  return Buffer.from(zipSync(Object.fromEntries(Object.entries(files).map(([k, v]) => [k, strToU8(v)]))));
}
export function createHost(slides, hooks = {}) {
  const deck = {slides, nextSlide: 900, nextShape: 50}, sent = [];
  const fontOf = list => new Proxy({load() {}}, {get: (t, k) => k in t ? t[k] : (v => k === 'underline' ? v : v)(list[0]?.props[k]), set: (t, k, v) => { for (const x of list) x.props[k] = v; return true; }});
  const range = (shape, from = 0, length = Infinity) => ({
    load() {}, get text() { return textOf(shape).slice(from, from + length); },
    set text(v) { const props = shape.chars[from]?.props || {}; shape.chars.splice(from, Math.min(length, shape.chars.length - from), ...chars(v, props)); },
    getSubstring: (a, b) => range(shape, a, b), get font() { return fontOf(shape.chars.slice(from, from + length).filter(x => x.c !== '\n')); },
    paragraphFormat: {set horizontalAlignment(v) { for (const x of shape.chars) x.props.align = {Left: 'l', Center: 'ctr', Right: 'r'}[v]; }, bulletFormat: {set visible(v) {}}}
  });
  const shapeObject = (owner, s) => new Proxy(s, {get(t, k) {
    if (k === 'load') return () => {};
    if (k === 'altTextDescription') return t.altText;
    if (k === 'textFrame') return {textRange: range(t)};
    if (k === 'getTextFrameOrNullObject') return () => t.chars ? {load() {}, isNullObject: false, textRange: range(t)} : {load() {}, isNullObject: true};
    if (k === 'placeholderFormat') return {load() {}, type: 'Body'};
    if (k === 'getTable') return () => ({load() {}, get values() { return t.table; }, getCellOrNullObject: (r, c) => ({set text(v) { t.table[r][c] = v; }})});
    if (k === 'fill') return {clear() { t.fill = 'none'; }, setSolidColor(v) { t.fill = v.toUpperCase(); }, setImage() { t.fill = 'image'; }};
    if (k === 'lineFormat') return {set visible(v) { if (!v) t.line = 'none'; }, set color(v) { t.line = v.toUpperCase(); }, set weight(v) { t.lineWeight = v; }};
    if (k === 'setZOrder') return where => { owner.shapes.splice(owner.shapes.indexOf(t), 1); where === 'BringToFront' ? owner.shapes.push(t) : owner.shapes.unshift(t); };
    if (k === 'delete') return () => owner.shapes.splice(owner.shapes.indexOf(t), 1);
    return t[k];
  }, set(t, k, v) { t[k === 'altTextDescription' ? 'altText' : k] = v; return true; }});
  const add = (owner, s) => { const made = {id: String(deck.nextShape++), altText: '', name: 'New', fresh: true, ...s}; owner.shapes.push(made); return shapeObject(owner, made); };
  // Like PowerPoint on the web, a slide added while the page is open cannot be looked up by the ID it reports.
  const pick = (list, id, what) => { const found = list.find(x => x.id === id); if (!found || found.fresh) throw Object.assign(new Error(`${what} not found`), {code: 'GeneralException'}); return found; };
  const slideObject = s => ({
    get id() { return s.id; }, layout: {load() {}, get name() { return s.layout; }},
    shapes: {load() {}, get items() { return s.shapes.map(x => shapeObject(s, x)); }, getItem: id => shapeObject(s, pick(s.shapes, id, 'Shape')), getItemAt: i => shapeObject(s, s.shapes[i]),
      addTextBox: (t, o) => add(s, {type: 'TextBox', chars: chars(t), geometry: 'rect', ...o}), addGeometricShape: (g, o) => add(s, {type: 'GeometricShape', geometry: GEOMETRY[g], chars: [], ...o}),
      addLine: (g, o) => add(s, {type: 'Line', geometry: 'line', chars: [], ...o}), addTable: (r, c, o) => { const {values, ...rest} = o; return add(s, {type: 'Table', table: values.map(x => [...x]), ...rest}); }},
    moveTo(i) { deck.slides.splice(deck.slides.indexOf(s), 1); deck.slides.splice(i, 0, s); }, delete() { deck.slides.splice(deck.slides.indexOf(s), 1); },
    applyLayout(l) { s.layout = l.name; }, exportAsBase64: () => ({value: save([s]).toString('base64')}), getImageAsBase64: () => ({value: Buffer.from('image').toString('base64')})
  });
  const context = {sync: async () => { if (hooks.sync) hooks.sync(deck); }, presentation: {
    slides: {load() {}, get items() { return deck.slides.map(slideObject); }, getItem: id => slideObject(pick(deck.slides, id, 'Slide')), getItemAt: i => slideObject(deck.slides[i]), add: o => deck.slides.push(slide(`${deck.nextSlide++}#1`, [], {layout: layouts.find(l => l.id === o.layoutId).name, fresh: true}))},
    slideMasters: {load() {}, items: [{id: 'M1', name: 'Master', layouts: {load() {}, items: layouts}}], getItem: () => ({layouts: {getItem: id => layouts.find(l => l.id === id)}})},
    insertSlidesFromBase64(base64, options) {
      const read = deckModel(Buffer.from(base64, 'base64')).slides[0], at = deck.slides.findIndex(s => s.id === options.targetSlideId), from = deck.slides[at];
      const copy = {...structuredClone(from), id: `${deck.nextSlide++}#1`, fresh: true, shapes: structuredClone(from.shapes).map(x => ({...x, fresh: false})), notes: read.notes, timing: strFromU8(unzipSync(new Uint8Array(Buffer.from(base64, 'base64')))[read.part]).match(/<p:timing>[\s\S]*<\/p:timing>/)?.[0] || ''};
      hooks.copy?.(copy, deck); deck.slides.splice(at + 1, 0, copy);
    }
  }};
  const target = {origin: 'https://example.sharepoint.com', canonicalPath: '/sites/demo/Test.pptx'};
  const source = fs.readFileSync(new URL('../addin/app.js', import.meta.url), 'utf8');
  async function command(action, data = {}, beforeDispatch) {
    sent.push(action); hooks.before?.(action, deck);
    beforeDispatch?.();
    let report, served = false, finish; const done = new Promise(r => finish = r);
    const job = JSON.parse(JSON.stringify({id: 'job', action, ...data}));
    const sandbox = {URL, document: {getElementById: () => ({textContent: ''})}, window: {agentHandsRunToken: 'x'}, setTimeout: cb => setTimeout(cb, 0),
      Office: {onReady: async () => {}, AsyncResultStatus: {Succeeded: 'ok'}, DocumentMode: {ReadWrite: 'rw'}, context: {host: 'PowerPoint', platform: 'OfficeOnline', requirements: {isSetSupported: () => !hooks.oldHost}, document: {mode: hooks.readOnly ? 'ro' : 'rw', settings: {get: () => true}, getFilePropertiesAsync: cb => cb({status: 'ok', value: {url: target.origin + target.canonicalPath}})}}},
      PowerPoint: {ShapeType: {textBox: 'TextBox', geometricShape: 'GeometricShape'}, run: async cb => cb(context)},
      fetch: async (route, options) => {
        let value = {ok: true};
        if (route === './config') value = {target, maxText: 200000, maxSlides: 100, maxShapes: 5000};
        else if (route === './next') { if (served) { finish(); throw new Error('end'); } served = true; value = job; }
        else { const body = JSON.parse(options.body); if (body.id === 'job') report = body; }
        return {ok: true, json: async () => value};
      }};
    await vm.runInNewContext(source, sandbox); await done;
    if (hooks.lost === action) throw Object.assign(new Error('lost'), {code: 'uncertain_after_dispatch'});
    return report;
  }
  return {deck, sent, bridge: {command}, saved: async () => deckModel(save(hooks.savedDeck?.(deck) || deck.slides))};
}
