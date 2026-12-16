// Shared by the bounded CLI and add-in. No document-provided code is executed.
globalThis.AgentHandsParagraphs = (() => {
  const fail = code => { throw Object.assign(new Error(code), {code}); };
  function bodyPackage(rows) {
    const w='http://schemas.openxmlformats.org/wordprocessingml/2006/main';
    const rel='http://schemas.openxmlformats.org/officeDocument/2006/relationships';
    const esc=text=>text.replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
    let listId=0, inList=false;
    const body=rows.map(row=>{
      const f=row.format;
      const listed=row.listLevel!==undefined;
      if(listed&&!inList)listId++;
      inList=listed;
      const numbering=listed?`<w:numPr><w:ilvl w:val="${row.listLevel}"/><w:numId w:val="${listId}"/></w:numPr>`:'';
      const spacing=f.spaceBefore!==undefined||f.spaceAfter!==undefined
        ?`<w:spacing${f.spaceBefore===undefined?'':` w:before="${Math.round(f.spaceBefore*20)}"`}${f.spaceAfter===undefined?'':` w:after="${Math.round(f.spaceAfter*20)}"`}/>`:'';
      const runs=(row.runs??[{text:row.text}]).map(run=>{
        const properties=(run.bold??f.bold?'<w:b/>':'')+(run.italic?'<w:i/>':'')+
          (f.size===undefined?'':`<w:sz w:val="${Math.round(f.size*2)}"/>`);
        return `<w:r>${properties?`<w:rPr>${properties}</w:rPr>`:''}<w:t xml:space="preserve">${esc(run.text)}</w:t></w:r>`;
      }).join('');
      return `<w:p><w:pPr><w:pStyle w:val="${f.style}"/>${f.keepWithNext?'<w:keepNext/>':''}${f.pageBreakBefore?'<w:pageBreakBefore/>':''}${numbering}${spacing}</w:pPr>${runs}</w:p>`;
    }).join('');
    const level=(i,format,label,left)=>`<w:lvl w:ilvl="${i}"><w:start w:val="1"/><w:numFmt w:val="${format}"/><w:lvlText w:val="${label}"/><w:lvlJc w:val="left"/><w:pPr><w:tabs><w:tab w:val="num" w:pos="${left}"/></w:tabs><w:ind w:left="${left}" w:hanging="270"/></w:pPr></w:lvl>`;
    const nums=Array.from({length:listId},(_,i)=>`<w:num w:numId="${i+1}"><w:abstractNumId w:val="0"/><w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride></w:num>`).join('');
    const part=(name,type,xml)=>`<pkg:part pkg:name="${name}" pkg:contentType="${type}"><pkg:xmlData>${xml}</pkg:xmlData></pkg:part>`;
    const relationships=(type,target)=>`<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="${rel}/${type}" Target="${target}"/></Relationships>`;
    const relType='application/vnd.openxmlformats-package.relationships+xml';
    const wordType='application/vnd.openxmlformats-officedocument.wordprocessingml.';
    return '<pkg:package xmlns:pkg="http://schemas.microsoft.com/office/2006/xmlPackage">'+
      part('/_rels/.rels',relType,relationships('officeDocument','word/document.xml'))+
      part('/word/document.xml',wordType+'document.main+xml',`<w:document xmlns:w="${w}"><w:body>${body}</w:body></w:document>`)+
      part('/word/_rels/document.xml.rels',relType,relationships('numbering','numbering.xml'))+
      part('/word/numbering.xml',wordType+'numbering+xml',`<w:numbering xmlns:w="${w}"><w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="multilevel"/>${level(0,'decimal','%1.',480)}${level(1,'bullet','•',960)}</w:abstractNum>${nums}</w:numbering>`)+
      '</pkg:package>';
  }

  function validate(spec) {
    if (!spec || Object.keys(spec).some(k=>!['paragraphs','links','append','resolveComments','replyComment','acceptInsertions','replaceBody','meeting','trackChanges','bulletLists','remove'].includes(k)) || !Array.isArray(spec.paragraphs) || spec.paragraphs.length>500 || !Array.isArray(spec.links) || spec.links.length>100 || !Array.isArray(spec.append) || spec.append.length>80) fail('invalid_paragraph_spec');
    if(spec.replyComment!==undefined){
      const reply=spec.replyComment;
      const fields=['id','content','authorName','text'];
      if(!reply||Object.keys(reply).some(key=>!fields.includes(key))||fields.some(key=>typeof reply[key]!=='string'||!reply[key].trim()||reply[key].length>12000)||/[\x00-\x1f]/.test(reply.text))fail('invalid_comment_reply');
      if(Object.keys(spec).some(key=>!['paragraphs','links','append','replyComment'].includes(key))||spec.paragraphs.length||spec.links.length||spec.append.length)fail('mixed_comment_reply');
    }
    if(spec.resolveComments!==undefined && (!Array.isArray(spec.resolveComments)||spec.resolveComments.length>30||new Set(spec.resolveComments.map(c=>c.id)).size!==spec.resolveComments.length||spec.resolveComments.some(c=>!c||Object.keys(c).some(k=>!['id','content','authorName'].includes(k))||['id','content','authorName'].some(k=>typeof c[k]!=='string'||!c[k]||c[k].length>12000))))fail('invalid_comment_resolution');
    if(spec.acceptInsertions!==undefined && (!Array.isArray(spec.acceptInsertions)||!spec.acceptInsertions.length||spec.acceptInsertions.length>20||spec.acceptInsertions.some(x=>!x||Object.keys(x).some(k=>!['id','author','date','text'].includes(k))||['id','author','date','text'].some(k=>typeof x[k]!=='string')||!x.id||!x.author||!Number.isFinite(Date.parse(x.date))||x.text.length>12000)||new Set(spec.acceptInsertions.map(x=>x.id)).size!==spec.acceptInsertions.length))fail('invalid_insertion_acceptance');
    if(spec.replaceBody!==undefined && (!Array.isArray(spec.replaceBody)||!spec.replaceBody.length||spec.replaceBody.length>80||spec.replaceBody.some(x=>!x||Object.keys(x).some(k=>!['text','format','listLevel','runs'].includes(k))||typeof x.text!=='string'||!x.text||x.text.length>12000||/[\x00-\x1f]/.test(x.text))))fail('invalid_body_replacement');
    if((spec.acceptInsertions||spec.replaceBody)&&(spec.paragraphs.length||spec.links.length||spec.append.length||spec.resolveComments?.length||(spec.acceptInsertions&&spec.replaceBody)))fail('mixed_structural_edit');
    if(spec.meeting!==undefined) {
      if(spec.paragraphs.length||spec.links.length||spec.append.length||spec.resolveComments||spec.acceptInsertions||spec.replaceBody)fail('mixed_structural_edit');
      globalThis.AgentHandsMeeting.validate(spec.meeting);
    }
    if(spec.trackChanges!==undefined && (typeof spec.trackChanges!=='boolean' || !spec.paragraphs.length ||
      spec.links.length || spec.append.length || spec.resolveComments || spec.acceptInsertions || spec.replaceBody || spec.meeting ||
      spec.paragraphs.some(p=>!p || typeof p.before!=='string' || typeof p.after!=='string' || p.before===p.after ||
        !p.before.trim() || !p.after.trim() || /[\r\n\v\t]/.test(p.before+p.after) || p.format || p.spacing || p.inlineLink || p.inlinePicture)))fail('invalid_tracked_text_edit');
    if(spec.bulletLists!==undefined || spec.remove!==undefined) {
      const plain=(text,limit)=>typeof text==='string' && text.trim() && text.length<=limit && !/[\x00-\x1f]/.test(text);
      const target=row=>row && Number.isInteger(row.index) && row.index>=0 && row.index<=10000 && plain(row.before,2000);
      const lists=spec.bulletLists, remove=spec.remove??[];
      if(!Array.isArray(lists)||!lists.length||lists.length>8||
         lists.some(row=>!target(row)||Object.keys(row).some(k=>!['index','before','items','position'].includes(k))||
           !['Before','After'].includes(row.position)||!Array.isArray(row.items)||!row.items.length||row.items.length>30||
           row.items.some(item=>!plain(item,2000)))||
         !Array.isArray(remove)||remove.length>30||remove.some(row=>!target(row)||Object.keys(row).some(key=>!['index','before','bullet'].includes(key))||(row.bullet!==undefined&&row.bullet!==true))||
         new Set(lists.map(row=>row.index+row.position)).size!==lists.length||new Set(remove.map(row=>row.index)).size!==remove.length||
         remove.some(row=>lists.some(list=>list.index===row.index))||
         spec.paragraphs.length||spec.links.length||spec.append.length||spec.resolveComments||spec.acceptInsertions||spec.replaceBody||spec.meeting||spec.trackChanges!==undefined)
        fail('invalid_bullet_list_edit');
    }
    const seen=new Set();
    const style=x=>{
      if (!x || Object.keys(x).some(k=>!['style','size','bold','spaceBefore','spaceAfter','keepWithNext','pageBreakBefore'].includes(k)) || !['Normal','Title','Subtitle','Heading1','Heading2','Heading3','Caption'].includes(x.style)) fail('invalid_paragraph_style');
      for(const k of ['size','spaceBefore','spaceAfter']) if(x[k]!==undefined&&(!Number.isFinite(x[k])||x[k]<0||x[k]>36))fail('invalid_paragraph_style');
      for(const k of ['bold','keepWithNext','pageBreakBefore'])if(x[k]!==undefined&&typeof x[k]!=='boolean')fail('invalid_paragraph_style');
    };
    let inSteps=false;
    for(const x of spec.replaceBody||[]){
      style(x.format);
      if(x.runs!==undefined&&(!Array.isArray(x.runs)||x.runs.length>80||
        x.runs.some(r=>!r||typeof r.text!=='string'||Object.keys(r).some(k=>!['text','bold','italic'].includes(k))||
          ['bold','italic'].some(k=>r[k]!==undefined&&typeof r[k]!=='boolean'))||
        x.runs.map(r=>r.text).join('')!==x.text)) fail('invalid_body_runs');
      if(x.listLevel!==undefined && (![0,1].includes(x.listLevel)||x.format.style!=='Normal'||(x.listLevel===1&&!inSteps)))fail('invalid_nested_list');
      inSteps=x.listLevel!==undefined;
    }
    for(const p of spec.paragraphs) {
      if(!p || Object.keys(p).some(k=>!['index','before','after','format','spacing','inlineLink','inlinePicture'].includes(k)) || !Number.isInteger(p.index)||p.index<0||p.index>10000||seen.has(p.index)||typeof p.before!=='string'||(p.after!==undefined&&(typeof p.after!=='string'||p.after.length>12000||/[\x00-\x08\x0b-\x1f]/.test(p.after))))fail('invalid_paragraph_edit');
      seen.add(p.index);if(p.format)style(p.format);
      if(p.spacing!==undefined) {
        const spacing=p.spacing;
        if(!spacing || p.format || p.after!==undefined || p.inlineLink || p.inlinePicture ||
          Object.keys(spacing).length!==2 || !['spaceBefore','spaceAfter'].every(k=>Number.isInteger(spacing[k])&&spacing[k]>=0&&spacing[k]<=36))fail('invalid_paragraph_spacing');
      }
      if(p.inlineLink!==undefined) {
        const link=p.inlineLink;
        if(!link||Object.keys(link).some(k=>!['text','address'].includes(k))||typeof link.text!=='string'||!link.text.trim()||link.text.length>120||/[\x00-\x1f]/.test(link.text)||typeof link.address!=='string'||link.address.length>2000)fail('invalid_inline_link');
        const address=URL.parse(link.address);
        if(!address||address.protocol!=='https:'||address.username||address.password||(p.after??p.before).split(link.text).length!==2||p.before.split(link.text).length!==2)fail('invalid_inline_link');
      }
      if(p.inlinePicture!==undefined) {
        const item=p.inlinePicture;
        const label=value=>typeof value==='string'&&value.trim()&&value.length<=500&&!/[\x00-\x1f]/.test(value);
        if(!item||Object.keys(item).some(k=>!['beforeAlt','alt','png','width','height','insertBefore'].includes(k))||
           p.after!==undefined||p.format||p.inlineLink||spec.append.length||
           (item.insertBefore===true ? (!p.before.trim()||item.beforeAlt!==undefined||spec.paragraphs.length!==1||spec.links.length||spec.trackChanges!==undefined) :
             (item.insertBefore!==undefined||p.before.trim()||!label(item.beforeAlt)||item.beforeAlt===item.alt))||!label(item.alt)||
           typeof item.png!=='string'||item.png.length>160000||!/^iVBORw0KGgo[A-Za-z0-9+/]+={0,2}$/.test(item.png)||
           ![item.width,item.height].every(n=>Number.isFinite(n)&&n>0&&n<=480))fail('invalid_inline_picture');
      }
    }
    for(const x of spec.append) {if(!x||Object.keys(x).some(k=>!['text','format'].includes(k))||typeof x.text!=='string'||!x.text||x.text.length>12000||/[\x00-\x1f]/.test(x.text))fail('invalid_append');style(x.format);}
    for(const l of spec.links) {if(!l||Object.keys(l).some(k=>!['before','after'].includes(k)))fail('invalid_link');const a=new URL(l.before),b=new URL(l.after);if(a.protocol!=='https:'||b.protocol!=='https:'||a.origin!==b.origin||a.username||a.password||b.username||b.password||l.before===l.after)fail('invalid_link');}
    return spec;
  }
  const normalize = x=>x.replace(/[\r\f\u0005]/g,'').replace(/\v/g,'\n').replace(/\u00a0/g,' ');
  async function currentText(context,paragraphs) {
    const results=paragraphs.items.map(p=>p.getReviewedText('Current'));
    await context.sync();
    return results.map(r=>r.value);
  }
  async function run(context,job,Word,guard) {
    let dispatched=false;
    try {
      const spec=validate(job.spec), paragraphs=context.document.body.paragraphs;
      paragraphs.load('items/text');context.document.load('changeTrackingMode');await context.sync();
      const mode=context.document.changeTrackingMode;
      if(spec.trackChanges ? !['TrackAll','TrackMineOnly'].includes(mode) : mode!=='Off')fail(spec.trackChanges?'tracking_required':'tracking_enabled');
      if(job.trackingMode!==undefined&&job.trackingMode!==mode)fail('tracking_mode_changed');
      const before=spec.trackChanges!==undefined?await currentText(context,paragraphs):paragraphs.items.map(p=>p.text);
      if(JSON.stringify(before.map(normalize))!==JSON.stringify(job.before.map(normalize)))fail('stale_preview');
      if(spec.meeting)return await globalThis.AgentHandsMeeting.run(context,job,guard,paragraphs,before);
      for(const row of [...(spec.bulletLists??[]),...(spec.remove??[])]) {
        if(before[row.index]===undefined||normalize(before[row.index])!==normalize(row.before))fail('stale_list_target');
      }
      const accepted=[];
      if(spec.acceptInsertions?.length){
        const changes=context.document.body.getTrackedChanges();changes.load('items/author,items/date,items/text,items/type');await context.sync();
        for(const wanted of spec.acceptInsertions){const matches=changes.items.filter(c=>c.type==='Added'&&c.author===wanted.author&&new Date(c.date).getTime()===Date.parse(wanted.date)&&normalize(c.text)===normalize(wanted.text));if(matches.length!==1)fail('stale_insertion');accepted.push(matches[0]);}
      }
      if(spec.replaceBody){const comments=context.document.body.getComments(),changes=context.document.body.getTrackedChanges();comments.load('items/id');changes.load('items/type');await context.sync();if(comments.items.length||changes.items.length)fail('reviewed_body_replacement_refused');}
      const resolved=[];
      let replyTarget;
      if(spec.resolveComments?.length||spec.replyComment){
        const comments=context.document.body.getComments();comments.load('items/id,items/content,items/authorName,items/resolved');await context.sync();
        for(const requested of spec.resolveComments||[spec.replyComment]){const matches=comments.items.filter(c=>normalize(c.content).replace(/\s/g,'')===normalize(requested.content).replace(/\s/g,'')&&c.authorName===requested.authorName);if(matches.length!==1||matches[0].resolved)fail('stale_comment');if(spec.replyComment)replyTarget=matches[0];else resolved.push(matches[0]);}
      }
      const targets=[], replacements=[], inlineLinks=[], pictures=[];
      const findLinkText=(p,text)=>p.getRange('Content').search(text.replace(/\^/g,'^^'),{matchCase:true,matchWildcards:false,matchWholeWord:false,ignorePunct:false,ignoreSpace:false});
      for(const edit of spec.paragraphs) {
        const p=paragraphs.items[edit.index];if(!p||normalize(before[edit.index])!==normalize(edit.before))fail('stale_paragraph');
        if(edit.inlinePicture) {
          const range=p.getRange('Content'), images=range.inlinePictures, comments=range.getComments(), changes=range.getTrackedChanges();
          images.load('items/altTextDescription,items/altTextTitle');
          comments.load('items/id');changes.load('items/type');
          await context.sync();
          if(comments.items.length||changes.items.length||
             (edit.inlinePicture.insertBefore ? images.items.length!==0 :
               (images.items.length!==1||images.items[0].altTextDescription!==edit.inlinePicture.beforeAlt)))fail('stale_picture');
          pictures.push({image:images.items[0],anchor:p,...edit.inlinePicture});
        }
        if(edit.inlineLink) {
          const matches=findLinkText(p,edit.inlineLink.text), existing=p.getRange('Content').getHyperlinkRanges();
          matches.load('items/text');existing.load('items/hyperlink');
          await context.sync();
          if(existing.items.length||matches.items.length!==1||matches.items[0].text!==edit.inlineLink.text)fail('inline_link_target_unavailable');
          inlineLinks.push({p,...edit.inlineLink});
        }
        if(edit.after!==undefined && edit.after!==edit.before) {
          const oldText=edit.before.replace(/[\r\f\u0005]/g,'').replace(/\v/g,'\n'),newText=edit.after.replace(/[\r\f\u0005]/g,'').replace(/\v/g,'\n');let left=0,right=0;
          while(left<oldText.length&&left<newText.length&&oldText[left]===newText[left])left++;
          while(right<oldText.length-left&&right<newText.length-left&&oldText.at(-1-right)===newText.at(-1-right))right++;
          // Anchor a pure insertion to an adjacent literal character so Word search stays bounded and nonempty.
          if(left+right===oldText.length&&oldText.length){if(left>0)left-= /[\uDC00-\uDFFF]/.test(oldText[left-1])?2:1;else right-= /[\uD800-\uDBFF]/.test(oldText[0])?2:1;}
          // Retain enough surrounding literal text to identify a small insertion/deletion uniquely within its paragraph.
          while(oldText.split(oldText.slice(left,oldText.length-right)).length!==2 && (left||right)) {if(left)left=Math.max(0,left-16);else right=Math.max(0,right-16);}
          const find=oldText.slice(left,oldText.length-right),replacement=newText.slice(left,newText.length-right);
          const comments=p.getComments();comments.load('items/id');
          const changes=p.getRange('Content').getTrackedChanges();changes.load('items/type');
          await context.sync();if(changes.items.length)fail('revision_in_changed_paragraph');
          if(spec.trackChanges!==undefined && comments.items.length)fail('tracked_edit_comment_overlap');
          if(comments.items.length && left+right<2)fail('comment_boundary_replacement_refused_'+edit.index);
          if(!find)fail('empty_search_unsupported');
          const searchText=find.replace(/\^/g,'^^').replace(/\n/g,'^l').replace(/\t/g,'^t');
          if(find.includes('\n') && !comments.items.length) {
            replacements.push({range:p.getRange('Content'),text:edit.after});
          } else if(find.includes('\n')) {
            // Word Online search does not consistently match manual line breaks. Search literal endpoints, then verify the complete expanded span before any dispatch.
            const lines=find.split('\n'),head=lines[0],tail=lines.at(-1);
            if(!head||!tail||head.length>255||tail.length>255)fail('unsupported_line_break_span_'+edit.index);
            const opts={matchCase:true,matchWildcards:false,matchWholeWord:false,ignorePunct:false,ignoreSpace:false};
            const a=p.getRange('Content').search(head.replace(/\^/g,'^^'),opts),b=p.getRange('Content').search(tail.replace(/\^/g,'^^'),opts);
            a.load('items/text');b.load('items/text');await context.sync();
            if(a.items.length!==1||b.items.length!==1)fail('ambiguous_edit_'+edit.index);
            const span=a.items[0].expandTo(b.items[0]);span.load('text');await context.sync();
            if(normalize(span.text)!==normalize(find))fail('line_break_span_mismatch');
            replacements.push({range:span,text:replacement});
          } else if(searchText.length<=255) {
            const matches=p.getRange('Content').search(searchText,{matchCase:true,matchWildcards:false,matchWholeWord:false,ignorePunct:false,ignoreSpace:false});matches.load('items/text');await context.sync();
            if(matches.items.length!==1||normalize(matches.items[0].text)!==normalize(find))fail('ambiguous_edit_'+edit.index+'_'+matches.items.length);
            replacements.push({range:matches.items[0],text:replacement});
          } else {
            if(spec.trackChanges!==undefined)fail('tracked_search_too_long');
            if(comments.items.length)fail('comment_boundary_replacement_refused_'+edit.index);
            replacements.push({range:p.getRange('Content'),text:edit.after});
          }
        }
        targets.push({p,format:edit.format,spacing:edit.spacing});
      }
      const links=[];
      if(spec.links.length) {
        const ranges=context.document.body.getRange('Content').getHyperlinkRanges();ranges.load('items/hyperlink');await context.sync();
        for(const l of spec.links) {const matches=ranges.items.filter(r=>r.hyperlink===l.before);if(!matches.length)fail('link_not_found');for(const r of matches)links.push({range:r,address:l.after});}
      }
      await guard();
      paragraphs.load('items/text');context.document.load('changeTrackingMode');await context.sync();
      if(context.document.changeTrackingMode!==mode)fail('tracking_mode_changed');
      const latest=spec.trackChanges!==undefined?await currentText(context,paragraphs):paragraphs.items.map(p=>p.text);
      if(JSON.stringify(latest.map(normalize))!==JSON.stringify(before.map(normalize)))fail('stale_preview');
      if(job.action==='paragraphs-inspect')return {status:'paragraphs_ready',before,trackingMode:mode};
      if(job.action!=='paragraphs-apply')fail('unsupported_operation');
      const format=(p,f)=>{if(!f)return;p.styleBuiltIn=f.style;p.font.name='Aptos';p.font.size=f.size??11;p.font.color='#000000';p.font.bold=f.bold??false;p.font.italic=false;for(const k of ['spaceBefore','spaceAfter','keepWithNext','pageBreakBefore'])if(f[k]!==undefined)p[k]=f[k];};
      dispatched=true;
      if(spec.replaceBody){
        context.document.body.insertOoxml(bodyPackage(spec.replaceBody),'Replace');
      }
      for(const block of spec.bulletLists??[]) {
        const first=paragraphs.items[block.index].insertParagraph(block.items[0],block.position);
        first.styleBuiltIn='Normal';
        const list=first.startNewList();
        list.setLevelBullet(0,Word.ListBullet.solid);
        for(const item of block.items.slice(1))list.insertParagraph(item,'End');
      }
      for(const row of spec.remove??[])paragraphs.items[row.index].delete();
      for(const c of accepted)c.accept();
      for(const r of replacements)r.range.insertText(r.text,'Replace');
      for(const x of targets){
        format(x.p,x.format);
        if(x.spacing){x.p.spaceBefore=x.spacing.spaceBefore;x.p.spaceAfter=x.spacing.spaceAfter;}
      }
      for(const l of links)l.range.hyperlink=l.address;
      for(const x of spec.append)format(context.document.body.insertParagraph(x.text,'End'),x.format);
      if(replyTarget)replyTarget.reply(spec.replyComment.text);
      for(const c of resolved)c.resolved=true;
      for(const {image,anchor,insertBefore,png,alt,width,height} of pictures){
        const paragraph=insertBefore?anchor.insertParagraph('','Before'):null;
        if(paragraph)paragraph.styleBuiltIn='Normal';
        const replacement=paragraph ? paragraph.getRange('Content').insertInlinePictureFromBase64(png,'Start') :
          image.getRange('Whole').insertInlinePictureFromBase64(png,'Replace');
        if(image)replacement.altTextTitle=image.altTextTitle;
        replacement.altTextDescription=alt;
        replacement.width=width;
        replacement.height=height;
      }
      if(inlineLinks.length) {
        const matches=inlineLinks.map(link=>findLinkText(link.p,link.text));
        for(const match of matches)match.load('items/text');
        await context.sync();
        for(const [i,link] of inlineLinks.entries()) {
          if(matches[i].items.length!==1||matches[i].items[0].text!==link.text)fail('inline_link_target_changed');
          matches[i].items[0].hyperlink=link.address;
        }
      }
      await context.sync();context.document.save();await context.sync();
      return {status:'paragraphs_save_returned'};
    }catch(e){return {status:dispatched?'uncertain_after_dispatch':'refused_before_mutation',code:e.code||'office_error'};}
  }
  return {validate,run,currentText};
})();
