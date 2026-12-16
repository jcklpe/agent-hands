import {unzipSync,strFromU8} from 'fflate';
import {XMLParser,XMLValidator} from 'fast-xml-parser';
import {createHash} from 'node:crypto';
import {fail} from './core.mjs';
import {commentEvidence,sameReviewEvidence} from './tail-core.mjs';
import '../addin/meeting-section.js';
import '../addin/paragraphs.js';
export const validateParagraphs=globalThis.AgentHandsParagraphs.validate;
export const normalized=x=>x.replace(/[\r\f\u0005]/g,'').replace(/\v/g,'\n').replace(/\u00a0/g,' ');
export function insertionText(node){if(typeof node==='string')return node;if(Array.isArray(node))return node.map(insertionText).join('');if(!node||typeof node!=='object')return '';return Object.entries(node).filter(([k])=>!k.startsWith('@_')).map(([k,v])=>k==='t'||k==='#text'?insertionText(v):typeof v==='object'?insertionText(v):'').join('');}
export function validateResolutionTargets(snapshot,spec){
  if(spec.replaceBody&&(snapshot.unsafeBody||snapshot.anchors.length||snapshot.review.comments||snapshot.review.insertions.length||Object.keys(snapshot.media).length))fail('unsupported_body_replacement','Reviewed or embedded body content cannot be replaced.');
  for(const t of spec.acceptInsertions||[]){const matches=snapshot.review.insertions.filter(x=>x['@_id']===t.id&&x['@_author']===t.author&&Date.parse(x['@_date'])===Date.parse(t.date)&&normalized(insertionText(x))===normalized(t.text));if(matches.length!==1)fail('stale_insertion','Saved insertion differs.');}

  const raw=snapshot.review?.comments?.comments?.comment,comments=Array.isArray(raw)?raw:raw?[raw]:[];
  const text=node=>typeof node==='string'?node:Array.isArray(node)?node.map(text).join(''):node&&typeof node==='object'?Object.entries(node).filter(([k])=>!k.startsWith('@_')).map(([k,v])=>(k==='t'||k==='#text')?text(v):typeof v==='object'?text(v):'').join(''):'';
  for(const target of spec.resolveComments||(spec.replyComment?[spec.replyComment]:[])){const matches=comments.filter(c=>c['@_id']===target.id&&c['@_author']===target.authorName&&normalized(text(c)).trim()===normalized(target.content).trim());if(matches.length!==1||snapshot.commentStates[target.id]||snapshot.commentParents?.[target.id])fail('stale_comment','The saved comment differs or is already resolved.');}
}
export function paragraphSnapshot(bytes, includeLinkPositions=false, includeMeeting=false, includePictures=false, includeTrackedText=false, includeSpacing=false, includeCommentParents=false) {
  let size=0;
  const entries=unzipSync(new Uint8Array(bytes),{filter:e=>{size+=e.originalSize;if(size>64000000||e.originalSize<0)fail('oversized_document','DOCX exceeds the readback bound.');return true;}});
  const parse=file=>{const xml=strFromU8(entries[file]);if(/<!DOCTYPE|<!ENTITY/.test(xml)||XMLValidator.validate(xml)!==true)fail('invalid_document','Invalid XML.');return new XMLParser({preserveOrder:true,removeNSPrefix:true,ignoreAttributes:false,trimValues:false,parseTagValue:false}).parse(xml);};
  const body=parse('word/document.xml').find(x=>x.document)?.document.find(x=>x.body)?.body;
  if(!body)fail('invalid_document','Missing document body.');
  const text=nodes=>nodes.map(n=>n.t?n.t.map(x=>x['#text']??'').join(''):n.tab?'\t':n.br?(n[':@']?.['@_type']==='page'?'':'\n'):Object.entries(n).filter(([k,v])=>k!==':@'&&Array.isArray(v)).map(([,v])=>text(v)).join('')).join('');
  const all=[],direct=[],anchors=[],links=[];
  const linkPositions=[], meetingParagraphs=[], pictures=[];
  function descendants(nodes,key) {
    return nodes.flatMap(node=>Object.entries(node).flatMap(([name,children])=>name===key?[node]:Array.isArray(children)?descendants(children,key):[]));
  }
  const numberFormats=new Map();
  if(includeMeeting && entries['word/numbering.xml']){
    const definitions=parse('word/numbering.xml').find(x=>x.numbering)?.numbering??[];
    const attr=(item,name)=>item?.[':@']?.['@_'+name];
    const abstract=new Map(definitions.filter(x=>x.abstractNum).map(x=>[
      attr(x,'abstractNumId'),new Map(x.abstractNum.filter(y=>y.lvl).map(y=>[attr(y,'ilvl'),attr(y.lvl.find(z=>z.numFmt),'val')]))
    ]));
    for(const number of definitions.filter(x=>x.num)){
      const formats=new Map(abstract.get(attr(number.num.find(x=>x.abstractNumId),'val')));
      for(const override of number.num.filter(x=>x.lvlOverride)){
        const level=override.lvlOverride.find(x=>x.lvl);
        const format=attr(level?.lvl.find(x=>x.numFmt),'val');
        if(format)formats.set(attr(override,'ilvl'),format);
      }
      numberFormats.set(attr(number,'numId'),formats);
    }
  }
  function walk(nodes,top=false,owner=null){
    for(const n of nodes){
      let paragraph=owner;
      if(n.p){
        const value=normalized(text(n.p));
        paragraph={all:all.length,direct:top?direct.length:null};
        all.push(value);
        if(top)direct.push(value);
        if(includeMeeting){
          const props=n.p.find(x=>x.pPr)?.pPr??[];
          const num=props.find(x=>x.numPr)?.numPr??[];
          const val=(items,key)=>items.find(x=>x[key])?.[':@']?.['@_val'];
          const spacing=props.find(x=>x.spacing)?.[':@'];
          const list=props.find(x=>x.numPr)?.numPr;
          const plainRemoval=n.p.every(node=>node.pPr||node.r?.every(run=>run.rPr||run.t)||Object.keys(node).every(k=>k===':@')) &&
            ['pPrChange','rPrChange','sectPr'].every(kind=>!descendants(n.p,kind).length);
          const directFont=descendants(n.p,'rFonts').length>0;
          meetingParagraphs.push({position:paragraph,plainRemoval,directFont,divider:props.some(node=>node.pBdr?.some(border=>border.bottom)),style:val(props,'pStyle'),...(includeSpacing?{list,spacing,numberFormat:numberFormats.get(val(num,'numId'))?.get(val(num,'ilvl')??'0')}:{}),bullet:numberFormats.get(val(num,'numId'))?.get(val(num,'ilvl')??'0')==='bullet',images:[]});
        }
      }
      for(const [k,v] of Object.entries(n)){
        if(['commentRangeStart','commentRangeEnd','commentReference'].includes(k))anchors.push({kind:k,id:n[':@']?.['@_id']});
        if(k==='hyperlink'){links.push({id:n[':@']?.['@_id'],text:text(v)});linkPositions.push(paragraph);}
        if(includeMeeting && k==='docPr' && paragraph)meetingParagraphs[paragraph.all].images.push(n[':@']?.['@_descr']);
        if(includePictures && k==='inline' && paragraph) {
          const descriptions=descendants(v,'docPr'), images=descendants(v,'blip');
          if(descriptions.length===1 && images.length===1) {
            pictures.push({position:paragraph,alt:descriptions[0][':@']?.['@_descr'],id:images[0][':@']?.['@_embed']});
          }
        }
        if(Array.isArray(v))walk(v,false,paragraph);
      }
    }
  }
  walk(body,true);
  const rels={};if(entries['word/_rels/document.xml.rels'])for(const n of parse('word/_rels/document.xml.rels').find(x=>x.Relationships)?.Relationships||[])if(n.Relationship)rels[n[':@']['@_Id']]=n[':@'];
  const media={};for(const [p,data] of Object.entries(entries))if(p.startsWith('word/media/'))media[p]=createHash('sha256').update(data).digest('hex');
  const commentStates={},commentParents={};
  if(entries['word/comments.xml']){
    const comments=parse('word/comments.xml').find(x=>x.comments)?.comments||[];
    const states=entries['word/commentsExtended.xml']?(parse('word/commentsExtended.xml').find(x=>x.commentsEx)?.commentsEx||[]):[];
    const commentIds=new Map(comments.filter(n=>n.comment).map(n=>[n.comment.filter(x=>x.p).at(-1)?.[':@']?.['@_paraId'],n[':@']['@_id']]));
    for(const state of states.filter(n=>n.commentEx)){
      const attributes=state[':@'];
      if(attributes?.['@_paraIdParent'])commentParents[commentIds.get(attributes['@_paraId'])]=commentIds.get(attributes['@_paraIdParent']);
    }
    for(const n of comments.filter(n=>n.comment)){const ps=n.comment.filter(x=>x.p),pid=ps.at(-1)?.[':@']?.['@_paraId'];const state=states.find(x=>x.commentEx&&x[':@']?.['@_paraId']===pid);commentStates[n[':@']['@_id']]=['1','true'].includes(state?.[':@']?.['@_done']);}
  }
  const unsafeBody=/<(?:\w+:)?(?:sdt|object|drawing|fldChar|fldSimple|del|moveFrom|moveTo)\b/.test(strFromU8(entries['word/document.xml']));
  const pictureEvidence=pictures.map(({id,...picture})=>{
    const target=rels[id]?.['@_Target'];
    const path=target&&rels[id]?.['@_TargetMode']!=='External'?new URL(target,'https://package.invalid/word/document.xml').pathname.slice(1):null;
    const digest=path&&entries[path]?createHash('sha256').update(entries[path]).digest('hex'):undefined;
    return {...picture,path,digest};
  });
  const tracked=includeTrackedText?trackedSnapshot(body,entries['word/settings.xml']?parse('word/settings.xml'):[]):undefined;
  return {unsafeBody,all,direct,anchors,...(tracked?{tracked}:{}),links:links.map(l=>({text:l.text,address:rels[l.id]?.['@_Target']})),media,review:commentEvidence(bytes),commentStates,...(includeCommentParents?{commentParents}:{}),...(includeLinkPositions||includeMeeting?{linkPositions}:{}),...(includeMeeting?{meetingParagraphs}:{}),...(includePictures?{pictures:pictureEvidence}:{})};
}
const revisionKinds=new Set(['ins','del','moveFrom','moveTo','moveFromRangeStart','moveFromRangeEnd','moveToRangeStart','moveToRangeEnd','pPrChange','rPrChange','sectPrChange','tblPrChange','tblGridChange','trPrChange','tcPrChange','numberingChange','cellIns','cellDel','cellMerge']);
function trackedSnapshot(body,settings) {
  const tracking=settings.find(x=>x.settings)?.settings.find(x=>x.trackRevisions);
  const enabled=Boolean(tracking)&&!['0','false','off'].includes(tracking?.[':@']?.['@_val']);
  const all=[],direct=[];
  const project=(nodes,original)=>nodes.map(node=>{
    if(original?(node.ins||node.moveTo):(node.del||node.moveFrom))return '';
    if(node.t||node.delText)return (node.t??node.delText).map(x=>x['#text']??'').join('');
    if(node.tab)return '\t';
    if(node.br)return node[':@']?.['@_type']==='page'?'':'\n';
    return Object.entries(node).filter(([,value])=>Array.isArray(value)).map(([,value])=>project(value,original)).join('');
  }).join('');
  const revisions=(nodes,found=[])=>{
    for(const n of nodes)for(const [kind,children] of Object.entries(n)){
      if(!Array.isArray(children))continue;
      if(revisionKinds.has(kind))found.push({
        kind,author:n[':@']?.['@_author'],date:n[':@']?.['@_date'],
        text:normalized(project(children,kind==='del'||kind==='moveFrom')),
        ...(!['ins','del'].includes(kind)?{details:children}:{}),
      });
      revisions(children,found);
    }
    return found;
  };
  function walk(nodes,top=false){
    for(const n of nodes){
      if(n.p){
        const row={index:all.length,current:normalized(project(n.p,false)),original:normalized(project(n.p,true)),revisions:revisions(n.p)};
        all.push(row);if(top)direct.push(row);
      }
      for(const value of Object.values(n))if(Array.isArray(value))walk(value);
    }
  }
  walk(body,true);
  return {enabled,all,direct,revisionCount:revisions(body).length};
}

export function validateTrackedTargets(snapshot,spec,mode) {
  if(spec.trackChanges===undefined)return;
  const tracked=snapshot.tracked;
  if(tracked?.enabled!==spec.trackChanges)fail('saved_tracking_mode_mismatch','The saved Track Changes setting differs from the requested mode.');
  if(tracked.revisionCount!==tracked.all.reduce((sum,row)=>sum+row.revisions.length,0))fail('unsupported_revision_structure','Revisions outside ordinary paragraphs are unsupported.');
  for(const edit of spec.paragraphs) {
    const row=tracked[mode][edit.index];
    if(!row||row.current!==normalized(edit.before)||row.revisions.length)fail('tracked_target_changed','Select a matching paragraph without pending revisions.');
  }
}

function trackedIssues(before,after,spec,mode){
  if(before.tracked?.enabled!==spec.trackChanges||after.tracked?.enabled!==spec.trackChanges)return ['saved tracking setting differs'];
  const prior=before.tracked.all,current=after.tracked.all;
  if(prior.length!==current.length)return ['tracked paragraph count differs'];
  const targets=new Map(spec.paragraphs.map(edit=>[before.tracked[mode][edit.index].index,edit]));
  let added=0;
  for(const [index,row] of prior.entries()){
    const next=current[index],edit=targets.get(index);
    if(!edit){
      if(JSON.stringify(row)!==JSON.stringify(next))return ['untouched paragraph review evidence differs'];
      continue;
    }
    const expected=normalized(edit.after);
    const revisionMatches=spec.trackChanges
      ? next.original===row.current&&next.revisions.length&&next.revisions.every(r=>['ins','del'].includes(r.kind)&&r.author&&r.date)
      : next.original===expected&&!next.revisions.length;
    if(row.revisions.length||next.current!==expected||!revisionMatches)
      return ['tracked replacement evidence differs at paragraph '+index];
    added+=next.revisions.length;
  }
  return after.tracked.revisionCount===before.tracked.revisionCount+added?[]:['unexpected revisions outside target paragraphs'];
}

export function validatePictureTargets(snapshot,spec,mode) {
  for(const {index,inlinePicture} of spec.paragraphs.filter(edit=>edit.inlinePicture)){
    const found=snapshot.pictures.filter(picture=>picture.position[mode]===index);
    if(inlinePicture.insertBefore){
      if(found.length||snapshot.pictures.some(picture=>picture.alt===inlinePicture.alt))fail('stale_picture','The anchor or diagram already contains a picture.');
    }else if(found.length!==1||found[0].alt!==inlinePicture.beforeAlt||!found[0].digest)fail('stale_picture','The saved inline picture differs from the selected image.');
  }
}
export function paragraphMode(snapshot,live,trackChanges=false,meeting=false) {
  for(const mode of ['direct','all']){
    const saved=trackChanges?snapshot.tracked[mode].map(row=>row.current):snapshot[mode];
    if(JSON.stringify(saved)===JSON.stringify(live.map(normalized)))return mode;
  }
  if(meeting){
    const same=globalThis.AgentHandsMeeting.same;
    for(const mode of ['direct','all'])if(same(snapshot[mode],live))return mode;
  }
  fail('cloud_baseline_mismatch','Word and the downloaded document have different paragraph sequences.');
}
export function validateListTargets(snapshot,spec,mode) {
  if(!spec.bulletLists)return;
  for(const row of [...spec.bulletLists,...(spec.remove??[])]) {
    const saved=snapshot.meetingParagraphs.find(p=>p.position[mode]===row.index);
    if(!saved||saved.position.direct===null||snapshot[mode][row.index]!==normalized(row.before))
      fail('stale_list_target','The saved top-level paragraph differs from the requested anchor.');
    if(spec.remove?.includes(row)&&(!saved.plainRemoval||(row.bullet===true?!saved.bullet:Boolean(saved.list))))
      fail('unsafe_list_removal','Removal requires ordinary text with the specified list state and no links, review marks or embedded content.');
  }
}

function expectedListRows(text,spec) {
  const before=new Map(),after=new Map();
  for(const list of spec.bulletLists)(list.position==='Before'?before:after).set(list.index,list.items);
  const removed=new Set((spec.remove??[]).map(row=>row.index));
  return text.flatMap((value,i)=>[
    ...(before.get(i)??[]).map(item=>({text:normalized(item),inserted:true})),
    ...(removed.has(i)?[]:[{text:value,original:i}]),
    ...(after.get(i)??[]).map(item=>({text:normalized(item),inserted:true})),
  ]);
}

export function verifyParagraphs(before,after,spec,mode) {
  if(spec.meeting)return verifyMeeting(before,after,spec.meeting,mode);
  let expected=spec.trackChanges!==undefined?before.tracked[mode].map(row=>row.current):[...before[mode]];
  for(const x of spec.paragraphs)if(x.after!==undefined)expected[x.index]=normalized(x.after);
  expected.push(...spec.append.map(x=>normalized(x.text)));
  const listRows=spec.bulletLists&&expectedListRows(expected,spec);
  if(listRows)expected=listRows.map(row=>row.text);
  if(spec.replaceBody)expected=spec.replaceBody.map(x=>normalized(x.text));
  const pictureInsertion=spec.paragraphs.find(x=>x.inlinePicture?.insertBefore);
  if(pictureInsertion)expected.splice(pictureInsertion.index,0,'');
  const expectedReview=structuredClone(before.review);expectedReview.insertions=expectedReview.insertions.filter(x=>!(spec.acceptInsertions||[]).some(t=>t.id===x['@_id']));
  const issues=spec.trackChanges!==undefined?trackedIssues(before,after,spec,mode):[];
  let observed=spec.trackChanges!==undefined?after.tracked[mode].map(row=>row.current):after[mode];
  // Word retains the terminal paragraph mark when deleting the last paragraph.
  if(listRows&&spec.remove?.some(row=>row.index===before[mode].length-1)&&
     observed.length===expected.length+1&&observed.at(-1)==='')observed=observed.slice(0,-1);
  if(spec.replaceBody){expected=expected.filter(x=>x.trim());observed=observed.filter(x=>x.trim());}
  if(JSON.stringify(expected)!==JSON.stringify(observed))issues.push('paragraph text differs');
  if(spec.replaceBody?.some(row=>row.listLevel!==undefined)){
    const saved=after.meetingParagraphs?.filter(p=>p.position[mode]!==null&&after[mode][p.position[mode]]?.trim())??[];
    const rows=spec.replaceBody.filter(row=>row.text.trim());
    const level=p=>Number(p?.list?.find(entry=>entry.ilvl)?.[':@']?.['@_val']??0);
    const matches=rows.length===saved.length&&rows.every((row,i)=>{
      const p=saved[i];
      if(row.listLevel===undefined)return !p.list;
      return level(p)===row.listLevel && p.numberFormat===(row.listLevel===0?'decimal':'bullet');
    });
    if(!matches)issues.push('numbered steps or nested bullets differ');
  }
  if(listRows)listRows.forEach((row,index)=>{
    const saved=after.meetingParagraphs.find(p=>p.position[mode]===index);
    if(!row.inserted){
      const prior=before.meetingParagraphs?.find(p=>p.position[mode]===row.original);
      if(prior&&(!saved||prior.bullet!==saved.bullet||prior.style!==saved.style||prior.directFont!==saved.directFont))
        issues.push('existing paragraph formatting changed at paragraph '+index);
    }
    if(row.inserted&&(!saved?.bullet||saved.directFont||![undefined,'Normal','ListParagraph'].includes(saved.style)))
      issues.push('native default-style bullet missing at paragraph '+index);
  });
  let savedReview=after.review;
  const savedStates={...after.commentStates};
  const savedParents={...after.commentParents};
  if(spec.replyComment){
    const raw=after.review.comments?.comments?.comment;
    const comments=Array.isArray(raw)?raw:raw?[raw]:[];
    const added=comments.filter(comment=>!Object.hasOwn(before.commentStates,comment['@_id']));
    const reply=added[0];
    if(added.length!==1||savedParents[reply['@_id']]!==spec.replyComment.id||
      normalized(insertionText(reply))!==normalized(spec.replyComment.text))issues.push('comment reply differs');
    else {
      const existing=comments.filter(comment=>comment!==reply);
      const beforeWasArray=Array.isArray(before.review.comments?.comments?.comment);
      savedReview={...after.review,comments:{...after.review.comments,comments:{...after.review.comments.comments,comment:beforeWasArray?existing:existing[0]}}};
      delete savedStates[reply['@_id']];
      delete savedParents[reply['@_id']];
    }
    if(JSON.stringify(savedParents)!==JSON.stringify(before.commentParents))issues.push('existing comment thread relationships changed');
  }
  const commentsPreserved=spec.trackChanges!==undefined
    ? sameReviewEvidence({...expectedReview,insertions:[]},{...after.review,insertions:[]})
    : sameReviewEvidence(expectedReview,savedReview);
  if(!commentsPreserved)issues.push('comment or tracked insertion changed');
  const expectedComments={...before.commentStates};for(const c of spec.resolveComments||[])expectedComments[c.id]=true;
  if(JSON.stringify(expectedComments)!==JSON.stringify(savedStates))issues.push('comment resolution differs');
  if(JSON.stringify(before.anchors)!==JSON.stringify(after.anchors))issues.push('comment anchors changed');
  for(const edit of spec.paragraphs.filter(x=>x.spacing)){
    const prior=before.meetingParagraphs?.find(row=>row.position[mode]===edit.index);
    const saved=after.meetingParagraphs?.find(row=>row.position[mode]===edit.index);
    if(!prior||!saved||prior.style!==saved.style||JSON.stringify(prior.list)!==JSON.stringify(saved.list)||
       Number(saved.spacing?.['@_before'])!==edit.spacing.spaceBefore*20||
       Number(saved.spacing?.['@_after'])!==edit.spacing.spaceAfter*20)issues.push('paragraph spacing or list style differs at '+edit.index);
  }
  const pictureEdits=spec.paragraphs.filter(edit=>edit.inlinePicture);
  if(pictureEdits.length){
    const targeted=picture=>pictureEdits.some(edit=>edit.index===picture.position[mode]);
    const untargeted=snapshot=>snapshot.pictures.filter(picture=>!targeted(picture)).map(({path,...picture})=>picture);
    const prior=pictureInsertion ? before.pictures.map(({path,...picture})=>({
      ...picture,position:Object.fromEntries(Object.entries(picture.position).map(([key,value])=>[key,
        value!==null&&value>=(key===mode?pictureInsertion.index:before.meetingParagraphs.find(p=>p.position[mode]===pictureInsertion.index)?.position[key])?value+1:value]))
    })) : untargeted(before);
    if(JSON.stringify(prior)!==JSON.stringify(untargeted(after)))issues.push('another inline picture changed');
    for(const {index,inlinePicture} of pictureEdits){
      const images=after.pictures.filter(picture=>picture.position[mode]===index);
      const digest=createHash('sha256').update(Buffer.from(inlinePicture.png,'base64')).digest('hex');
      if(images.length!==1||images[0].alt!==inlinePicture.alt||images[0].digest!==digest)issues.push('inline picture differs at paragraph '+index);
    }
    for(const edit of spec.paragraphs.filter(x=>x.after!==undefined)){
      const bullet=snapshot=>snapshot.meetingParagraphs.find(row=>row.position[mode]===edit.index)?.bullet;
      if(bullet(before)!==bullet(after))issues.push('list format changed at paragraph '+edit.index);
    }
  }else if(JSON.stringify(before.media)!==JSON.stringify(after.media))issues.push('embedded media changed');
  const links=(spec.replaceBody?[]:before.links).map(l=>({...l,address:spec.links.find(x=>x.before===l.address)?.after??l.address}));
  const remainingLinks=[...after.links];
  const positions=[...(after.linkPositions??[])];
  for(const {index,inlineLink} of spec.paragraphs.filter(x=>x.inlineLink)){
    const matches=remainingLinks.flatMap((link,i)=>positions[i]?.[mode]===index&&link.text===inlineLink.text&&link.address===inlineLink.address?[i]:[]);
    if(matches.length!==1){issues.push('inline hyperlink differs at paragraph '+index);continue;}
    remainingLinks.splice(matches[0],1);
    positions.splice(matches[0],1);
  }
  if(JSON.stringify(links)!==JSON.stringify(remainingLinks))issues.push('hyperlink text or destination differs');
  return {status:issues.length?'saved_paragraphs_unverified':'saved_paragraphs_verified',issues,commentsPreserved,resolvedComments:issues.length?undefined:(spec.resolveComments||[]).length,visualAcceptanceRequired:true,replayAllowed:false};
}

function verifyMeeting(before,after,spec,mode) {
  const meeting=globalThis.AgentHandsMeeting;
  const {anchor,tail,start}=meeting.locate(spec,before[mode]);
  const expected=spec.dividerOnly?null:meeting.layout(spec), actual=after[mode], issues=[];
  const first=actual.indexOf(spec.title), following=actual.indexOf(spec.anchor);
  const desired=spec.dividerOnly?before[mode]:[...before[mode].slice(0,start),...expected.text,...before[mode].slice(anchor,tail)];
  if(!meeting.same(actual,desired))issues.push('meeting order or paragraph text differs');
  const section=after.meetingParagraphs.filter(row=>row.position[mode]!=null&&row.position[mode]>=first&&row.position[mode]<following);
  for(const text of expected?[...expected.agenda.map(row=>row.text),...spec.additional]:[]){
    const matching=section.find(row=>actual[row.position[mode]]===text);
    if(!matching?.bullet)issues.push('native bullet missing for '+text);
  }
  if(spec.divider && !section.some(row=>row.divider && !actual.slice(row.position[mode]+1,following).some(text=>text.trim())))issues.push('meeting divider missing');
  if(spec.diagram && section.filter(row=>row.images.includes(spec.diagram.alt)).length!==1)issues.push('diagram or alternative text missing');
  const inside=(positions,i,start,end)=>positions[i]?.[mode]!=null&&positions[i][mode]>=start&&positions[i][mode]<end;
  if(spec.dividerOnly){
    if(JSON.stringify(before.links)!==JSON.stringify(after.links))issues.push('hyperlinks changed');
  }else{
    const installed=after.links.filter((_,i)=>inside(after.linkPositions,i,first,following));
    if(JSON.stringify(installed)!==JSON.stringify(expected.agenda.flatMap(row=>row.links)))issues.push('meeting links differ');
    const prior=before.links.filter((_,i)=>!inside(before.linkPositions,i,spec.replace?start:tail,spec.replace?anchor:Infinity));
    const preserved=after.links.filter((_,i)=>!inside(after.linkPositions,i,first,following));
    if(JSON.stringify(prior)!==JSON.stringify(preserved))issues.push('other links changed');
  }
  if(!sameReviewEvidence(before.review,after.review)||JSON.stringify(before.anchors)!==JSON.stringify(after.anchors)||JSON.stringify(before.commentStates)!==JSON.stringify(after.commentStates))issues.push('review evidence changed');
  if(Object.entries(before.media).some(([path,digest])=>after.media[path]!==digest))issues.push('existing media changed');
  return {status:issues.length?'saved_paragraphs_unverified':'saved_paragraphs_verified',issues,commentsPreserved:!issues.includes('review evidence changed'),visualAcceptanceRequired:true,replayAllowed:false};
}
