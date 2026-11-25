'use strict';
// Fixed commands against one exact presentation: bounded reads, one guarded substring edit, a reviewed list of changes, and a checked slide copy.
(async () => {
  const status = document.getElementById('status'), token = window.agentHandsRunToken;
  if (!token) { status.textContent = 'Waiting for the owned Agent Hands browser.'; return; }
  const headers = {'X-Agent-Hands': token, 'Content-Type': 'application/json'};
  const request = async (route, body) => {
    const response = await fetch(`./${route}`, {method: body ? 'POST' : 'GET', headers, ...(body ? {body: JSON.stringify(body)} : {}), cache: 'no-store'});
    if (!response.ok) throw new Error('Bridge refused');
    return response.json();
  };
  const cfg = await request('config');
  const refuse = code => { throw Object.assign(new Error(code), {code}); };
  const properties = () => new Promise((resolve, reject) => Office.context.document.getFilePropertiesAsync(r => r.status === Office.AsyncResultStatus.Succeeded ? resolve(r.value) : reject(new Error('Identity unavailable'))));
  async function checkTarget() {
    const props = await properties(), url = new URL(props.url);
    const guid = (url.searchParams.get('sourcedoc') || '').replace(/[{}]/g, '').toLowerCase();
    if (url.origin !== cfg.target.origin || !(cfg.target.guid && url.pathname.endsWith('/Doc.aspx') && guid === cfg.target.guid || decodeURIComponent(url.pathname) === cfg.target.canonicalPath)) refuse('target_mismatch');
    return props.url;
  }
  const settingsCall = method => new Promise((resolve, reject) => Office.context.document.settings[method](r => r.status === Office.AsyncResultStatus.Succeeded ? resolve() : reject(new Error('Settings operation failed'))));
  async function read(context) {
    const slides = context.presentation.slides; slides.load('items/id'); await context.sync();
    if (!slides.items.length || slides.items.length > cfg.maxSlides) refuse('presentation_too_large');
    for (const slide of slides.items) slide.shapes.load('items/id,items/name,items/type');
    await context.sync();
    const supportedTypes=[PowerPoint.ShapeType.textBox,PowerPoint.ShapeType.geometricShape];
    const entries=slides.items.flatMap(slide=>slide.shapes.items.map(shape=>({slide,shape})));
    if(entries.length>cfg.maxShapes)refuse('presentation_too_large');
    for(const {shape} of entries)if(supportedTypes.includes(shape.type))shape.textFrame.textRange.load('text');
    await context.sync();
    const result=entries.map(({slide,shape})=>({slideId:slide.id,shapeId:shape.id,name:shape.name,type:shape.type,supported:supportedTypes.includes(shape.type),...(supportedTypes.includes(shape.type)?{text:shape.textFrame.textRange.text}:{})}));
    if(result.reduce((n,s)=>n+(s.text?.length||0),0)>cfg.maxText)refuse('presentation_too_large');
    return {result, entries};
  }
  const round = value => typeof value === 'number' ? Math.round(value * 100) / 100 : null;
  // A plain snapshot of the presentation. Previews store it and every later step compares it exactly.
  async function inspect(context) {
    const slides = context.presentation.slides, masters = context.presentation.slideMasters;
    slides.load('items/id'); masters.load('items/id,items/name'); await context.sync();
    if (!slides.items.length || slides.items.length > cfg.maxSlides) refuse('presentation_too_large');
    for (const master of masters.items) master.layouts.load('items/id,items/name');
    for (const slide of slides.items) { slide.layout.load('id,name'); slide.shapes.load('items/id,items/name,items/type,items/left,items/top,items/width,items/height,items/rotation,items/altTextDescription'); }
    await context.sync();
    const entries = slides.items.flatMap(slide => slide.shapes.items.map(shape => ({shape})));
    if (entries.length > cfg.maxShapes) refuse('presentation_too_large');
    for (const entry of entries) {
      const {shape} = entry;
      if (shape.type === 'Table') { entry.table = shape.getTable(); entry.table.load('values'); }
      else if (['TextBox', 'GeometricShape', 'Placeholder', 'Callout', 'Freeform'].includes(shape.type)) { entry.frame = shape.getTextFrameOrNullObject(); entry.frame.load('hasText'); }
      if (shape.type === 'Placeholder') { entry.placeholder = shape.placeholderFormat; entry.placeholder.load('type'); }
    }
    await context.sync();
    for (const entry of entries) if (entry.frame && !entry.frame.isNullObject) { entry.range = entry.frame.textRange; entry.range.load('text'); }
    await context.sync();
    let chars = 0, at = 0;
    const result = slides.items.map(slide => ({id: slide.id, layout: slide.layout.name, shapes: slide.shapes.items.map(() => {
      const {shape, table, range, placeholder} = entries[at++];
      chars += (range?.text.length || 0) + (table ? table.values.flat().join('').length : 0);
      return {id: shape.id, name: shape.name, type: shape.type, ...(placeholder ? {placeholder: placeholder.type} : {}), left: round(shape.left), top: round(shape.top), width: round(shape.width), height: round(shape.height), ...(shape.rotation ? {rotation: round(shape.rotation)} : {}), altText: shape.altTextDescription || '', ...(range ? {text: range.text} : {}), ...(table ? {table: table.values} : {})};
    })}));
    if (chars > cfg.maxText) refuse('presentation_too_large');
    return {layouts: masters.items.flatMap(master => master.layouts.items.map(layout => ({id: layout.id, name: layout.name, master: master.id, masterName: master.name}))), slides: result};
  }
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  async function requireSnapshot(context, baseline) {
    const now = await inspect(context);
    if (!same(now.slides.map(s => s.id), baseline.order)) refuse('stale_preview');
    for (const [id, slide] of Object.entries(baseline.slides)) if (!same(now.slides.find(s => s.id === id), slide)) refuse('stale_preview');
    return now;
  }
  const slideIds = async context => { const slides = context.presentation.slides; slides.load('items/id'); await context.sync(); return slides.items.map(s => s.id); };
  async function makeChanges(context, job, started) {
    const layouts = (await requireSnapshot(context, job.baseline)).layouts, made = new Map(), session = [];
    const slideOf = ref => context.presentation.slides.getItem(ref.startsWith('new:') ? made.get(ref) : ref);
    const shapeOf = op => slideOf(op.slide).shapes.getItem(op.shape.startsWith('new:') ? made.get(`${op.slide} ${op.shape}`) : op.shape);
    const layoutOf = id => { const found = layouts.find(l => l.id === id); if (!found) refuse('stale_preview'); return context.presentation.slideMasters.getItem(found.master).layouts.getItem(id); };
    const passage = async (range, find) => {
      if (find === undefined) return range;
      range.load('text'); await context.sync();
      const start = range.text.indexOf(find);
      if (start < 0 || range.text.indexOf(find, start + 1) >= 0) refuse('passage_not_unique');
      return range.getSubstring(start, find.length);
    };
    await checkTarget();
    for (let index = 0; index < job.operations.length; index++) {
      const op = job.operations[index];
      started(index);
      if (op.op === 'text') { const range = await passage(shapeOf(op).textFrame.textRange, op.find); range.text = op.find === undefined ? op.text : op.replace; }
      else if (op.op === 'cell') shapeOf(op).getTable().getCellOrNullObject(op.row - 1, op.column - 1).text = op.text;
      else if (op.op === 'format') {
        const shape = shapeOf(op);
        if (op.fill) { if (op.fill === 'none') shape.fill.clear(); else shape.fill.setSolidColor(op.fill); }
        if (op.line) { if (op.line === 'none') shape.lineFormat.visible = false; else { shape.lineFormat.visible = true; shape.lineFormat.color = op.line; } }
        if (op.lineWeight !== undefined) shape.lineFormat.weight = op.lineWeight;
        const font = {font: 'name', size: 'size', bold: 'bold', italic: 'italic', underline: 'underline', color: 'color'}, wanted = Object.keys(font).filter(key => op[key] !== undefined);
        if (wanted.length || op.align !== undefined || op.bullets !== undefined) {
          const range = await passage(shape.textFrame.textRange, op.find), value = key => key === 'underline' ? op.underline ? 'Single' : 'None' : op[key];
          for (const key of wanted) range.font[font[key]] = value(key);
          if (op.align !== undefined) range.paragraphFormat.horizontalAlignment = op.align;
          if (op.bullets !== undefined) range.paragraphFormat.bulletFormat.visible = op.bullets;
          await context.sync();
          if (wanted.length) {
            range.font.load(wanted.map(key => font[key]).join(',')); await context.sync();
            for (const key of wanted) if (String(range.font[font[key]]).toLowerCase() !== String(value(key)).toLowerCase()) session.push({operation: index + 1, property: key, matches: false});
          }
        }
      } else if (op.op === 'place') {
        const shape = shapeOf(op);
        for (const key of ['left', 'top', 'width', 'height', 'rotation']) if (op[key] !== undefined) shape[key] = op[key];
        if (op.layer) shape.setZOrder(op.layer === 'front' ? 'BringToFront' : 'SendToBack');
      } else if (op.op === 'alt-text') shapeOf(op).altTextDescription = op.text;
      else if (op.op.startsWith('add-') && op.op !== 'add-slide') {
        const shapes = slideOf(op.slide).shapes, box = {left: op.left, top: op.top, width: op.width, height: op.height};
        let shape;
        if (op.op === 'add-text') shape = shapes.addTextBox(op.text, box);
        else if (op.op === 'add-table') shape = shapes.addTable(op.values.length, op.values[0].length, {values: op.values, ...box});
        else if (op.geometry === 'Line') shape = shapes.addLine('Straight', box);
        else shape = shapes.addGeometricShape(op.op === 'add-image' ? 'Rectangle' : op.geometry, box);
        if (op.op === 'add-shape' && op.text) shape.textFrame.textRange.text = op.text;
        if (op.op === 'add-image') { shape.fill.setImage(op.base64); shape.lineFormat.visible = false; shape.altTextDescription = op.altText; }
        shape.name = op.name; shape.load('id'); await context.sync();
        made.set(`${op.slide} new:${op.name}`, shape.id);
      } else if (op.op === 'delete-shape') shapeOf(op).delete();
      else if (op.op === 'add-slide') {
        const before = await slideIds(context);
        context.presentation.slides.add({layoutId: op.layoutId}); await context.sync();
        const added = (await slideIds(context)).filter(id => !before.includes(id));
        if (added.length !== 1) refuse('added_slide_not_identified');
        made.set(`new:${op.name}`, added[0]);
        const after = op.after.startsWith('new:') ? made.get(op.after) : op.after;
        context.presentation.slides.getItem(added[0]).moveTo(op.after === 'start' ? 0 : before.indexOf(after) + 1);
      } else if (op.op === 'delete-slide') slideOf(op.slide).delete();
      else if (op.op === 'move-slide') slideOf(op.slide).moveTo(op.to - 1);
      else if (op.op === 'layout') slideOf(op.slide).applyLayout(layoutOf(op.layoutId));
      else refuse('unsupported_operation');
      await context.sync();
    }
    return {status: 'session_changes_returned', made: Object.fromEntries(made), session, after: await inspect(context), cloudPersistence: 'requires_independent_download'};
  }
  const exported = async (context, id) => { const value = context.presentation.slides.getItem(id).exportAsBase64(); await context.sync(); return value.value; };
  async function copySlide(context, job, started) {
    if (job.action === 'export-slide') { await requireSnapshot(context, job.baseline); return {status: 'exported', base64: await exported(context, job.slideId)}; }
    if (job.action === 'insert-copy') {
      const before = await requireSnapshot(context, job.baseline);
      await checkTarget(); started(0);
      context.presentation.insertSlidesFromBase64(job.base64, {formatting: job.formatting, targetSlideId: job.slideId}); await context.sync();
      const now = await inspect(context), ids = now.slides.map(s => s.id), added = ids.filter(id => !job.baseline.order.includes(id));
      if (added.length !== 1 || ids.indexOf(added[0]) !== ids.indexOf(job.slideId) + 1) return {status: 'copy_not_identified', added: added.length};
      return {status: 'copy_inserted', newId: added[0], layoutsAdded: now.layouts.length - before.layouts.length, snapshot: now.slides.find(s => s.id === added[0]), base64: await exported(context, added[0])};
    }
    // The caller has compared the copy with the original by now. The original goes only if nobody changed it meanwhile.
    const now = await inspect(context), original = now.slides.find(s => s.id === job.slideId), copy = now.slides.find(s => s.id === job.newId);
    if (!original || !copy) refuse('copy_not_identified');
    const keepCopy = job.keep === 'copy' && same(original, job.baseline.slides[job.slideId]) && same(copy, job.copy);
    await checkTarget(); started(0);
    context.presentation.slides.getItem(keepCopy ? job.slideId : job.newId).delete(); await context.sync();
    const ids = await slideIds(context);
    if (ids.includes(keepCopy ? job.slideId : job.newId)) refuse('slide_still_present');
    return {status: keepCopy ? 'original_replaced' : 'copy_removed', order: ids, after: await inspect(context)};
  }
  async function execute(job) {
    let dispatched = false, operation;
    try {
      await checkTarget();
      if (['inspect', 'render', 'change', 'export-slide', 'insert-copy', 'finish-copy'].includes(job.action)) {
        if (!Office.context.requirements.isSetSupported('PowerPointApi', '1.10')) refuse('powerpoint_api_unavailable');
        if (!['inspect', 'render', 'export-slide'].includes(job.action) && Office.context.document.mode !== Office.DocumentMode.ReadWrite) refuse('read_only');
        const started = index => { dispatched = true; operation = index + 1; };
        return {id: job.id, ...await PowerPoint.run(async context => {
          if (job.action === 'inspect') return {status: 'inspected', ...await inspect(context)};
          if (job.action === 'render') { const image = context.presentation.slides.getItem(job.slideId).getImageAsBase64({width: job.width}); await context.sync(); return {status: 'rendered', base64: image.value}; }
          return job.action === 'change' ? makeChanges(context, job, started) : copySlide(context, job, started);
        })};
      }
      if (!Office.context.requirements.isSetSupported('PowerPointApi','1.4')) refuse('powerpoint_api_unavailable');
      const outcome = await PowerPoint.run(async context => {
        const {result, entries} = await read(context);
        if (job.action === 'read') return {status:'read_ok',shapes:result};
        if (Office.context.document.mode !== Office.DocumentMode.ReadWrite) refuse('read_only');
        if (job.action === 'enable-startup') {
          if (!Office.context.requirements.isSetSupported('AddinCommands','1.1')) refuse('commands_unavailable');
          Office.context.document.settings.set('Office.AutoShowTaskpaneWithDocument',true);
          dispatched = true; await settingsCall('saveAsync'); await settingsCall('refreshAsync');
          if (Office.context.document.settings.get('Office.AutoShowTaskpaneWithDocument') !== true) refuse('startup_unverified');
          return {status:'startup_saved'};
        }
        if (job.action !== 'replace') refuse('unsupported_operation');
        const edit = job.edit;
        if (!edit || typeof edit.before !== 'string' || typeof edit.after !== 'string' || typeof edit.name !== 'string' || typeof edit.find !== 'string' || !edit.find || edit.find.length > 255 || /[\x00-\x1f]/.test(edit.find) || typeof edit.replacement !== 'string' || edit.replacement.length > 1000 || /[\x00-\x1f]/.test(edit.replacement) || edit.replacement === edit.find || /[\uD800-\uDFFF]/.test(edit.before + edit.replacement) || edit.after !== edit.before.replace(edit.find,()=>edit.replacement)) refuse('unsupported_edit');
        const selected = result.filter(s => s.slideId === edit.slideId && s.shapeId === edit.shapeId && s.name === edit.name && s.type === edit.type && s.supported);
        if (selected.length !== 1 || selected[0].text !== edit.before || edit.before.split(edit.find).length !== 2) refuse('stale_preview');
        const shape = entries.find(e => e.slide.id === edit.slideId && e.shape.id === edit.shapeId).shape, range = shape.textFrame.textRange;
        await checkTarget(); range.load('text'); await context.sync();
        if (range.text !== edit.before) refuse('stale_preview');
        dispatched = true;
        range.getSubstring(edit.before.indexOf(edit.find),edit.find.length).text = edit.replacement;
        await context.sync(); range.load('text'); await context.sync();
        if (range.text !== edit.after) refuse('session_result_unverified');
        return {status:'session_text_verified',shapeId:edit.shapeId,text:range.text,cloudPersistence:'requires_independent_download'};
      });
      return {id:job.id,...outcome};
    } catch (error) { return {id:job.id,status:dispatched?'uncertain_after_dispatch':'refused_before_mutation',code:error.code||'office_error',message:String(error.message||'').slice(0,500),...(operation?{operation}:{})}; }
  }
  await Office.onReady();
  try {
    if (Office.context.host !== 'PowerPoint' || Office.context.platform !== 'OfficeOnline') refuse('unsupported_host');
    await request('report',{id:'ready',host:Office.context.host,platform:Office.context.platform,url:await checkTarget(),automaticStartup:Office.context.document.settings.get('Office.AutoShowTaskpaneWithDocument')===true});
    status.textContent='Connected to the owned PowerPoint session.';
    while(true) {
      const job=await request('next');
      if(job) {const result=await execute(job);status.textContent=JSON.stringify({status:result.status,code:result.code});await request('report',result);}
      await new Promise(resolve=>setTimeout(resolve,500));
    }
  } catch {status.textContent='Disconnected or target refused.';}
})().catch(()=>{document.getElementById('status').textContent='PowerPoint bridge unavailable.';});
