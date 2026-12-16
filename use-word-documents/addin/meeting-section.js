// Insert a meeting before an exact anchor, or relocate an exact trailing meeting block.
globalThis.AgentHandsMeeting = (() => {
  const normalize = text => text.replace(/[\r\f\u0001\u0005\ufffc]/g, '').replace(/\v/g, '\n').replace(/\u00a0/g, ' ');
  const meaningful = texts => texts.map(normalize).filter(text => text.trim());
  const same = (a, b) => JSON.stringify(meaningful(a)) === JSON.stringify(meaningful(b));
  const plain = (value, max) => typeof value === 'string' && value.trim() && value.length <= max && !/[\x00-\x1f]/.test(value);
  const fields = (value, keys) => value && typeof value === 'object' && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
  const fail = code => { throw Object.assign(new Error(code), {code}); };
  const marker = 'Career resource hub diagram placeholder';

  function validate(spec) {
    if (spec.dividerOnly && fields(spec,['anchor','title','replace','divider','dividerOnly'])) {
      if (spec.dividerOnly !== true || spec.divider !== true || !plain(spec.anchor,100) ||
          !plain(spec.title,100) || spec.anchor === spec.title || !Array.isArray(spec.replace) ||
          spec.replace.length > 100 || spec.replace[0] !== spec.title ||
          spec.replace.some(text=>typeof text !== 'string' || text.length > 2000)) fail('invalid_meeting_section');
      return spec;
    }
    const {divider, dividerOnly, replace, ...base} = spec;
    if ((divider !== undefined && divider !== true) ||
        (dividerOnly !== undefined && (dividerOnly !== true || !divider || !replace)) ||
        (replace !== undefined && (spec.retire || !Array.isArray(replace) || replace.length > 35 ||
          replace[0] !== spec.title || replace.some(text => typeof text !== 'string' || text.length > 2000) ||
          (!dividerOnly && !same(meaningful(replace).slice(-2), ['Notes','Follow ups'])))) ||
        !(fields(base, ['anchor','title','agenda','additional']) ||
          fields(base, ['anchor','retire','title','agenda','additional','diagram'])) ||
        !plain(spec.anchor,100) || !plain(spec.title,100) || spec.anchor === spec.title ||
        (spec.retire !== undefined && (!Array.isArray(spec.retire) || spec.retire.length < 2 || spec.retire.length > 30 ||
        spec.retire[0] !== spec.title || spec.retire.some(text => typeof text !== 'string' || text.length > 2000))) ||
        !Array.isArray(spec.agenda) || spec.agenda.length < 1 || spec.agenda.length > 12 ||
        !Array.isArray(spec.additional) || spec.additional.length < 1 || spec.additional.length > 12 ||
        !spec.additional.every(text => plain(text,500)) || (spec.retire !== undefined && (!fields(spec.diagram,['png','alt']) ||
        !plain(spec.diagram.alt,350) || typeof spec.diagram.png !== 'string' || spec.diagram.png.length > 160000 ||
        !/^iVBORw0KGgo[A-Za-z0-9+/]+={0,2}$/.test(spec.diagram.png)))) fail('invalid_meeting_section');
    for (const row of spec.agenda) {
      if (!fields(row,['parts']) || !Array.isArray(row.parts) || row.parts.length < 1 || row.parts.length > 10) fail('invalid_agenda_row');
      for (const part of row.parts) {
        if (typeof part === 'string' && plain(part,450)) continue;
        if (!fields(part,['label','address']) || !plain(part.label,150) || !plain(part.address,2000)) fail('invalid_agenda_link');
        const url = URL.parse(part.address);
        if (!url || url.protocol !== 'https:' || url.username || url.password) fail('invalid_agenda_link');
      }
    }
    return spec;
  }

  function layout(spec) {
    const agenda = spec.agenda.map(row => ({
      text: row.parts.map(part => typeof part === 'string' ? part : part.label).join(' '),
      links: row.parts.filter(part => typeof part !== 'string').map(part => ({text:part.label,address:part.address})),
    }));
    const rows = [
      {text:spec.title,style:'Heading1'},
      {text:'Agenda',style:'Heading2'},
      ...agenda.map(row=>({...row,style:'Normal',list:'agenda'})),
      {text:'Additional Information',style:'Heading2'},
      ...spec.additional.map(text=>({text,style:'Normal',list:'additional'})),
      ...(spec.diagram ? [{text:marker,style:'Normal'}] : []),
      {text:'Notes',style:'Heading2'},
      {text:'',style:'Normal'},
      {text:'Follow ups',style:'Heading2'},
      {text:'',style:'Normal'},
    ];
    return {agenda,rows,text:rows.filter(row=>row.text!==marker).map(row=>row.text)};
  }

  function locate(spec, texts) {
    const anchor = texts.indexOf(spec.anchor), start = texts.indexOf(spec.title), tail = texts.lastIndexOf(spec.title);
    if (spec.replace) {
      if (start < 0 || start !== tail || anchor <= start || texts.lastIndexOf(spec.anchor) !== anchor ||
          !same(texts.slice(start,anchor),spec.replace)) fail('meeting_anchors_changed');
      return {anchor,tail:texts.length,start,resuming:false};
    }
    if (!spec.retire) {
      if (anchor < 0 || texts.lastIndexOf(spec.anchor) !== anchor || start !== -1) fail('meeting_anchors_changed');
      return {anchor,tail:texts.length,start:anchor,resuming:false};
    }
    if (anchor < 0 || tail <= anchor || texts.lastIndexOf(spec.anchor) !== anchor ||
        !same(texts.slice(tail),spec.retire)) fail('meeting_anchors_changed');
    const resuming = start !== tail;
    if (resuming) {
      const pending = layout(spec).rows.map(row=>row.text);
      if(start>=anchor || !same(texts.slice(start,anchor),pending) || anchor-start!==pending.length ||
         texts.filter(text=>text===spec.title).length!==2 || texts.filter(text=>text===marker).length!==1)fail('meeting_anchors_changed');
    } else if (texts.includes(marker)) fail('meeting_anchors_changed');
    return {anchor,tail,start:resuming?start:anchor,resuming};
  }

  async function insertDivider(context, current, anchor) {
    const index = current.findIndex(p => normalize(p.text) === anchor);
    if (index < 0) fail('meeting_anchors_changed');
    const pkg = '<pkg:package xmlns:pkg="http://schemas.microsoft.com/office/2006/xmlPackage">' +
      '<pkg:part pkg:name="/_rels/.rels" pkg:contentType="application/vnd.openxmlformats-package.relationships+xml"><pkg:xmlData><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships></pkg:xmlData></pkg:part>' +
      '<pkg:part pkg:name="/word/document.xml" pkg:contentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"><pkg:xmlData><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:color="000000" w:sz="6" w:space="1"/></w:pBdr></w:pPr><w:r><w:t xml:space="preserve">&#160;</w:t></w:r></w:p><w:p/></w:body></w:document></pkg:xmlData></pkg:part></pkg:package>';
    current[index].getRange('Start').insertOoxml(pkg,'Before');
    await context.sync();
  }

  async function run(context, job, guard, paragraphs, before) {
    const spec = job.spec.meeting;
    const {anchor,tail,start,resuming} = locate(spec,before);
    const body = context.document.body;
    const tailRange = index => paragraphs.items[index].getRange('Start').expandTo(body.getRange('End'));
    const replaceRange = spec.replace ? paragraphs.items[start].getRange('Start')
      .expandTo(paragraphs.items[anchor-1].getRange('End')) : null;
    if (spec.retire || replaceRange) {
      const reviewed = replaceRange ?? tailRange(tail);
      const comments = reviewed.getComments(), revisions = reviewed.getTrackedChanges();
      comments.load('items/id'); revisions.load('items/type');
      await context.sync();
      if (comments.items.length || revisions.items.length) fail('meeting_tail_has_review_evidence');
    }
    await guard();
    paragraphs.load('items/text'); await context.sync();
    if (!same(paragraphs.items.map(p=>p.text),before)) fail('stale_preview');
    if (job.action === 'paragraphs-inspect') return {status:'paragraphs_ready'};
    if (job.action !== 'paragraphs-apply') fail('unsupported_operation');

    if (spec.dividerOnly) {
      try {
        await insertDivider(context, paragraphs.items, spec.anchor);
        context.document.save(); await context.sync();
        return {status:'paragraphs_save_returned'};
      } catch (error) {
        return {status:'uncertain_after_dispatch',code:'insert_divider:'+(error.code || 'office_error')};
      }
    }
    const expected = layout(spec);
    let stage = 'insert_paragraphs';
    try {
      const readCurrent = async () => {
        const currentParagraphs = body.getRange('Whole').paragraphs;
        currentParagraphs.load('items/text');
        await context.sync();
        return currentParagraphs.items;
      };
      const rows = [];
      if(resuming) {
        expected.rows.forEach((row,index)=>rows.push({...row,paragraph:paragraphs.items[start+index]}));
      } else {
        let next = paragraphs.items[anchor];
        for (const row of [...expected.rows].reverse()) {
          const paragraph = next.insertParagraph(row.text,'Before');
          paragraph.styleBuiltIn = row.style;
          paragraph.keepWithNext = row.style.startsWith('Heading');
          rows.unshift({...row,paragraph});
          next = paragraph;
        }
        await context.sync();
      }
      let currentParagraphs = resuming ? paragraphs.items : await readCurrent();
      let current = currentParagraphs.map(p=>p.text);
      const isMarker=text=>normalize(text).trim()===marker;
      const markerIndex = current.findIndex(isMarker);
      const planned=[...before.slice(0,spec.replace?anchor:start),...expected.text,...before.slice(anchor)];
      if ((spec.diagram && (markerIndex < 0 || current.findLastIndex(isMarker) !== markerIndex)) ||
          !same(current.filter((_,index)=>index!==markerIndex),planned)) {
        const wanted=meaningful(planned);
        const observed=meaningful(current.filter((_,index)=>index!==markerIndex));
        const firstDiff=wanted.findIndex((text,index)=>text!==observed[index]);
        fail(`meeting_insertion_unverified:${current.length}:${markerIndex}:${firstDiff}:${current.indexOf(spec.anchor)}:${current.indexOf(spec.title)}`);
      }
      stage = 'create_lists';
      const lists = Object.fromEntries(['agenda','additional'].map(group=>{
        const [first,...rest] = rows.filter(row=>row.list===group);
        const list = first.paragraph.startNewList();
        list.setLevelBullet(0,'Solid');
        list.load('id');
        return [group,{list,rest}];
      }));
      await context.sync();
      for(const {list,rest} of Object.values(lists))for(const row of rest)row.paragraph.attachToList(list.id,0);
      stage = 'add_links';
      const links = rows.flatMap(row=>(row.links??[]).map(link=>{
        const matches = row.paragraph.getRange('Content').search(link.text,{matchCase:true,matchWildcards:false,matchWholeWord:false,ignorePunct:false,ignoreSpace:false});
        matches.load('items/text');
        return {...link,matches};
      }));
      await context.sync();
      for(const {text,address,matches} of links){
        if(matches.items.length!==1||matches.items[0].text!==text)fail('meeting_link_target_unverified');
        matches.items[0].hyperlink=address;
      }
      if (spec.diagram) {
        stage = 'insert_diagram';
        const picture = currentParagraphs[markerIndex].getRange('Content').insertInlinePictureFromBase64(spec.diagram.png,'Replace');
        picture.width = 440;
        picture.height = 185.5;
        picture.altTextTitle = 'Career Resource Hub structure';
        picture.altTextDescription = spec.diagram.alt;
        await context.sync();
        currentParagraphs = await readCurrent();
        current = currentParagraphs.map(p=>p.text);
        const trailing = current.lastIndexOf(spec.title);
        if (!same(current,planned) ||
            !same(current.slice(trailing),spec.retire)) fail('meeting_replacement_unverified');
        stage = 'remove_trailing_copy';
        currentParagraphs[trailing].getRange('Start').expandTo(body.getRange('End')).delete();
        await context.sync();
      } else {
        current = (await readCurrent()).map(p=>p.text);
        if (!same(current,planned)) fail('meeting_insertion_unverified');
      }
      if (spec.replace) {
        stage = 'remove_prior_section';
        replaceRange.delete();
        await context.sync();
      }
      if (spec.divider) {
        stage = 'insert_divider';
        await insertDivider(context, await readCurrent(), spec.anchor);
      }
      if (spec.replace || spec.divider) {
        const final = (await readCurrent()).map(p=>p.text);
        if (!same(final,[...before.slice(0,start),...expected.text,...before.slice(anchor,tail)])) fail('meeting_final_order_unverified');
      }
      context.document.save(); await context.sync();
      return {status:'paragraphs_save_returned'};
    } catch (error) {
      return {status:'uncertain_after_dispatch',code:stage+':'+(error.code || 'office_error')};
    }
  }

  return {validate,layout,locate,run,meaningful,same};
})();
