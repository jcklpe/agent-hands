import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import '../addin/paragraphs.js';
import {zipSync,strToU8} from 'fflate';
import {paragraphMode,paragraphSnapshot,validateTrackedTargets,verifyParagraphs} from '../scripts/paragraph-core.mjs';
const {validate,run}=globalThis.AgentHandsParagraphs;
const spec={paragraphs:[{index:0,before:'Original answer',after:'Updated answer'}],links:[],append:[]};
test('bounded paragraph input rejects duplicate targets, executable fields and unsafe links',()=>{for(const s of [{...spec,script:'execute'},{...spec,paragraphs:[...spec.paragraphs,...spec.paragraphs]},{...spec,links:[{before:'https://example.test/a',after:'https://different.test/a'}]}])assert.throws(()=>validate(s));});
test('an inline link must save in its selected paragraph without changing existing links',()=>{
  const oldLink={text:'Existing guide',address:'https://example.test/guide'};
  const inlineLink={text:'Sandbox',address:'https://example.test/course'};
  const edit={paragraphs:[{index:1,before:'Sandbox agenda',inlineLink}],links:[],append:[]};
  const before={direct:['Existing guide','Sandbox agenda'],anchors:[],media:{},review:{insertions:[]},commentStates:{},links:[oldLink]};
  const after={...before,links:[oldLink,inlineLink],linkPositions:[{direct:0},{direct:1}]};
  assert.equal(verifyParagraphs(before,after,validate(edit),'direct').status,'saved_paragraphs_verified');
  assert.equal(verifyParagraphs(before,{...after,linkPositions:[{direct:0},{direct:0}]},edit,'direct').status,'saved_paragraphs_unverified');
  assert.throws(()=>validate({...edit,paragraphs:[{...edit.paragraphs[0],inlineLink:{...inlineLink,address:'javascript:alert(1)'}}]}));
});
test('meeting readback requires newest-first placement, native lists, links, and diagram evidence',()=>{
  const meeting={
    anchor:'Friday 11/13',title:'Friday 12/4',retire:['Friday 12/4','Previous agenda'],
    agenda:[{parts:[{label:'Sandbox',address:'https://example.test/course'},'- Walk through the demo.']}],
    additional:['Both audiences use the same flyer.'],
    diagram:{alt:'Shared flyer splits into role-specific paths.'},
  };
  const before={direct:['At a Glance','Friday 11/13','Friday 12/4','Previous agenda'],anchors:[],media:{},review:{insertions:[]},commentStates:{},links:[],linkPositions:[]};
  const direct=['At a Glance','Friday 12/4','Agenda','Sandbox - Walk through the demo.','Additional Information','Both audiences use the same flyer.','','Notes','Follow ups','Friday 11/13'];
  const after={...before,direct,links:[{text:'Sandbox',address:'https://example.test/course'}],linkPositions:[{direct:3}],
    meetingParagraphs:direct.map((_,i)=>({position:{direct:i},bullet:[3,5].includes(i),images:i===6?[meeting.diagram.alt]:[]}))};
  assert.equal(verifyParagraphs(before,after,{meeting},'direct').status,'saved_paragraphs_verified');
  after.meetingParagraphs[5].bullet=false;
  assert.match(verifyParagraphs(before,after,{meeting},'direct').issues.join(' '),/native bullet missing/);
  assert.throws(()=>globalThis.AgentHandsMeeting.locate(meeting,['At a Glance','Friday 12/4','Previous agenda','Friday 11/13']));
});
test('meeting divider must save on its own paragraph before the next dated heading',()=>{
  const agenda=[{parts:['Review the first module']}], additional=['Draft agenda'];
  const section=['Friday 12/18','Agenda',agenda[0].parts[0],'Additional Information',additional[0],'Notes','','Follow ups',''];
  const edit=validate({paragraphs:[],links:[],append:[],meeting:{
    anchor:'Friday 12/11',title:section[0],replace:section,divider:true,dividerOnly:true,
  }});
  const before={direct:[...section,'Friday 12/11'],anchors:[],media:{},review:{insertions:[]},commentStates:{},links:[],linkPositions:[]};
  const direct=[...section,' ','Friday 12/11'];
  const after={...before,direct,meetingParagraphs:direct.map((_,i)=>({position:{direct:i},bullet:[2,4].includes(i),divider:i===section.length}))};
  assert.equal(verifyParagraphs(before,after,edit,'direct').status,'saved_paragraphs_verified');
  after.meetingParagraphs[section.length].divider=false;
  assert.ok(verifyParagraphs(before,after,edit,'direct').issues.includes('meeting divider missing'));
});
test('picture readback binds the replacement bytes and alt text to the selected paragraph',()=>{
  const png='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a0ioAAAAASUVORK5CYII=';
  const spec={paragraphs:[{index:0,before:'',inlinePicture:{beforeAlt:'Old chart',alt:'New chart',png,width:440,height:176}}],links:[],append:[]};
  const before={direct:[''],anchors:[],review:{insertions:[]},commentStates:{},links:[],
    pictures:[{position:{direct:0},alt:'Old chart',path:'media/old.png',digest:'old'}]};
  const digest=createHash('sha256').update(Buffer.from(png,'base64')).digest('hex');
  const after={...before,pictures:[{position:{direct:0},alt:'New chart',path:'media/new.png',digest}]};
  assert.equal(verifyParagraphs(before,after,validate(spec),'direct').status,'saved_paragraphs_verified');
  assert.match(verifyParagraphs(before,{...after,pictures:[{...after.pictures[0],digest:'other'}]},spec,'direct').issues.join(' '),/inline picture differs/);
});
test('picture insertion verifies its own paragraph immediately before the anchor',()=>{
  const png='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a0ioAAAAASUVORK5CYII=';
  const spec=validate({paragraphs:[{index:1,before:'Notes',inlinePicture:{insertBefore:true,alt:'Workflow diagram',png,width:440,height:176}}],links:[],append:[]});
  const before={direct:['Additional Information','Notes'],anchors:[],review:{insertions:[]},commentStates:{},links:[],pictures:[]};
  const digest=createHash('sha256').update(Buffer.from(png,'base64')).digest('hex');
  const picture={position:{direct:1},alt:'Workflow diagram',digest};
  const after={...before,direct:['Additional Information','','Notes'],pictures:[picture]};
  assert.equal(verifyParagraphs(before,after,spec,'direct').status,'saved_paragraphs_verified');
  assert.match(verifyParagraphs(before,{...after,pictures:[{...picture,position:{direct:2}}]},spec,'direct').issues.join(' '),/inline picture differs/);
});
for(const cause of ['tracking','stale','revision'])test('paragraph refuses '+cause+' before mutation',async()=>{let saved=false;const p={text:cause==='stale'?'Different answer':'Original answer',getComments:()=>({items:[],load(){}}),getRange:()=>({getTrackedChanges:()=>({items:cause==='revision'?[{}]:[],load(){}})})};const c={document:{body:{paragraphs:{items:[p],load(){}}},changeTrackingMode:cause==='tracking'?'TrackAll':'Off',load(){},save(){saved=true;}},async sync(){}};const result=await run(c,{action:'paragraphs-apply',before:['Original answer'],spec},{},async()=>{});assert.equal(result.status,'refused_before_mutation');assert.equal(saved,false);});
test('manual-break range is expanded and verified before replacement',async()=>{let changed;const before='Keep first\vsecond tail',after='Keep corrected tail',span={text:'first\vsecon',load(){},insertText:t=>{changed=t;}};const p={text:before,font:{},getComments:()=>({items:[{id:'1'}],load(){}}),getRange:()=>({getTrackedChanges:()=>({items:[],load(){}}),search:term=>({items:[{text:term,expandTo:()=>span}],load(){}})})};const c={document:{body:{paragraphs:{items:[p],load(){}}},changeTrackingMode:'Off',load(){},save(){}},async sync(){}};const result=await run(c,{action:'paragraphs-apply',before:[before],spec:{paragraphs:[{index:0,before,after}],links:[],append:[]}},{},async()=>{});assert.equal(result.status,'paragraphs_save_returned');assert.equal(changed,'correcte');});

test('resolution verifies exact author and content, preserves other threads, and never deletes',async()=>{
 let saved=0;const comments=[{id:'native-guid',authorName:'Reviewer',content:'Keep this source.\r',resolved:false},{id:'other',authorName:'Other',content:'Unrelated',resolved:false}];
 const context={document:{body:{paragraphs:{items:[],load(){}},getComments:()=>({items:comments,load(){}})},changeTrackingMode:'Off',load(){},save(){saved++;}},async sync(){}};
 const approved={paragraphs:[],links:[],append:[],resolveComments:[{id:'package-id',authorName:'Wrong reviewer',content:'Keep this source.'}]};
 let result=await run(context,{action:'paragraphs-apply',before:[],spec:approved},{},async()=>{});assert.equal(result.status,'refused_before_mutation');assert.equal(saved,0);
 approved.resolveComments[0].authorName='Reviewer';result=await run(context,{action:'paragraphs-apply',before:[],spec:approved},{},async()=>{});assert.equal(result.status,'paragraphs_save_returned');assert.equal(comments[0].resolved,true);assert.equal(comments[1].resolved,false);assert.equal(saved,1);
});

test('accepts only the exact added revision and refuses mismatched authors',async()=>{
 let accepted=0;const change={type:'Added',author:'Reviewer',date:new Date('2026-01-01T12:00:00Z'),text:'Approved.',accept(){accepted++;}};
 const ctx={document:{body:{paragraphs:{items:[],load(){}},getTrackedChanges:()=>({items:[change],load(){}})},changeTrackingMode:'Off',load(){},save(){}},async sync(){}};
 const spec={paragraphs:[],links:[],append:[],acceptInsertions:[{id:'1',author:'Other',date:'2026-01-01T12:00:00Z',text:'Approved.'}]};
 assert.equal((await run(ctx,{action:'paragraphs-apply',before:[],spec},{},async()=>{})).status,'refused_before_mutation');assert.equal(accepted,0);
 spec.acceptInsertions[0].author='Reviewer';assert.equal((await run(ctx,{action:'paragraphs-apply',before:[],spec},{},async()=>{})).status,'paragraphs_save_returned');assert.equal(accepted,1);
});

test('whole-body replacement refuses review evidence and escapes literal text',async()=>{
 let html;const body={paragraphs:{items:[{text:'Old'}],load(){}},getComments:()=>({items:[{id:'keep'}],load(){}}),getTrackedChanges:()=>({items:[],load(){}}),insertOoxml(x){html=x;}};
 const ctx={document:{body,changeTrackingMode:'Off',load(){},save(){}},async sync(){}};const spec={paragraphs:[],links:[],append:[],replaceBody:[{text:'A < B & C',format:{style:'Heading1',size:11},runs:[{text:'A < B & C',bold:true}]}]};
 assert.equal((await run(ctx,{action:'paragraphs-apply',before:['Old'],spec},{},async()=>{})).status,'refused_before_mutation');assert.equal(html,undefined);
 body.getComments=()=>({items:[],load(){}});assert.equal((await run(ctx,{action:'paragraphs-apply',before:['Old'],spec},{},async()=>{})).status,'paragraphs_save_returned');assert.ok(html.includes('A &lt; B &amp; C'));assert.ok(!html.includes('A < B'));assert.match(html,/<w:pStyle w:val="Heading1"\/>/);assert.match(html,/<w:b\/>/);
});

test('tracked replacement uses Word’s current view and keeps tracking enabled', async()=>{
  const trackedSpec={...spec,trackChanges:true};
  let replaced,saved=false;
  const collection=items=>({items,load(){}});
  const range={text:'Original',load(){},insertText(text,location){replaced={text,location};}};
  const p={
    text:'Original answer with markup',
    getReviewedText(version){assert.equal(version,'Current');return {value:'Original answer'};},
    getComments:()=>collection([]),
    getRange:()=>({getTrackedChanges:()=>collection([]),search:()=>collection([range])}),
  };
  const ctx={document:{body:{paragraphs:collection([p])},changeTrackingMode:'TrackAll',load(){},save(){saved=true;}},async sync(){}};
  const job={action:'paragraphs-apply',spec:trackedSpec,before:['Original answer'],trackingMode:'TrackAll'};
  assert.equal((await run(ctx,job,{},async()=>{})).status,'paragraphs_save_returned');
  assert.deepEqual(replaced,{text:'Updated',location:'Replace'});
  assert.equal(ctx.document.changeTrackingMode,'TrackAll');
  assert.equal(saved,true);
  saved=false;
  assert.equal((await run(ctx,job,{},async()=>{ctx.document.changeTrackingMode='TrackMineOnly';})).code,'tracking_mode_changed');
  assert.equal(saved,false);
  ctx.document.changeTrackingMode='TrackAll';
  p.getRange=()=>({getTrackedChanges:()=>collection([{}])});
  assert.equal((await run(ctx,job,{},async()=>{})).code,'revision_in_changed_paragraph');
  assert.equal(saved,false);
});


test('tracked DOCX readback proves the new edit and preserves another author’s insertion and deletion',()=>{
  const runText=text=>'<w:r><w:t>'+text+'</w:t></w:r>';
  const wrap=(tag,id,author,content)=>`<w:${tag} w:id="${id}" w:author="${author}" w:date="2026-01-01T00:00:00Z">${content}</w:${tag}>`;
  const deleted=text=>'<w:r><w:delText>'+text+'</w:delText></w:r>';
  const prior=wrap('del',1,'Reviewer',deleted('Old'))+wrap('ins',2,'Reviewer',runText('New'))+runText(' note');
  const snapshot=(first,second,tracking=true)=>paragraphSnapshot(zipSync({
    'word/document.xml':strToU8('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p>'+first+'</w:p><w:p>'+second+'</w:p></w:body></w:document>'),
    'word/settings.xml':strToU8('<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:trackRevisions w:val="'+(tracking?'1':'0')+'"/></w:settings>'),
  }),false,false,false,true);
  const trackedSpec=validate({...spec,trackChanges:true});
  const before=snapshot(runText('Original answer'),prior);
  assert.equal(paragraphMode(before,['Original answer','New note'],true),'direct');
  validateTrackedTargets(before,trackedSpec,'direct');
  assert.throws(()=>validateTrackedTargets(before,{...trackedSpec,paragraphs:[{index:1,before:'New note',after:'Other'}]},'direct'),/without pending revisions/);
  const revised=wrap('del',3,'Editor',deleted('Original'))+wrap('ins',4,'Editor',runText('Updated'))+runText(' answer');
  assert.equal(verifyParagraphs(before,snapshot(revised,prior),trackedSpec,'direct').status,'saved_paragraphs_verified');
  for(const result of [snapshot(runText('Updated answer'),prior),snapshot(revised,runText('New note')),snapshot(revised,prior,false)]){
    assert.equal(verifyParagraphs(before,result,trackedSpec,'direct').status,'saved_paragraphs_unverified');
  }
  const untracked={...trackedSpec,trackChanges:false};
  const trackingOff=snapshot(runText('Original answer'),prior,false);
  validateTrackedTargets(trackingOff,untracked,'direct');
  assert.equal(verifyParagraphs(trackingOff,snapshot(runText('Updated answer'),prior,false),untracked,'direct').status,'saved_paragraphs_verified');
  assert.equal(verifyParagraphs(trackingOff,snapshot(revised,prior,false),untracked,'direct').status,'saved_paragraphs_unverified');
  assert.throws(()=>validate({...trackedSpec,append:[{text:'Another paragraph'}]}));
});

test('spacing-only edit preserves a native bullet and verifies the saved paragraph properties',async()=>{
 const edited={paragraphs:[{index:0,before:'Bullet',spacing:{spaceBefore:6,spaceAfter:0}}],links:[],append:[]};
 const p={text:'Bullet',styleBuiltIn:'ListBullet',font:{name:'Calibri'}};
 const context={document:{body:{paragraphs:{items:[p],load(){}}},changeTrackingMode:'Off',load(){},save(){}},async sync(){}};
 assert.equal((await run(context,{action:'paragraphs-apply',before:['Bullet'],spec:edited},{},async()=>{})).status,'paragraphs_save_returned');
 assert.deepEqual(p,{text:'Bullet',styleBuiltIn:'ListBullet',font:{name:'Calibri'},spaceBefore:6,spaceAfter:0});
 const row={position:{direct:0},style:'ListBullet'};
 const before={direct:['Bullet'],anchors:[],media:{},review:{insertions:[]},commentStates:{},links:[],meetingParagraphs:[row]};
 const after={...before,meetingParagraphs:[{...row,spacing:{'@_before':'120','@_after':'0'}}]};
 assert.equal(verifyParagraphs(before,after,edited,'direct').status,'saved_paragraphs_verified');
 after.meetingParagraphs[0].style='Normal';
 assert.equal(verifyParagraphs(before,after,edited,'direct').status,'saved_paragraphs_unverified');
});

test('section lists preserve human paragraphs and require native bullets with default fonts',()=>{
  const edit=validate({paragraphs:[],links:[],append:[],bulletLists:[
    {index:2,before:'Actions',position:'Before',items:['New note']},
    {index:2,before:'Actions',position:'After',items:['First action','Second action']},
  ],remove:[{index:3,before:'Old draft'}]});
  const before={direct:['Notes','Human note','Actions','Old draft'],anchors:[],media:{},review:{insertions:[]},commentStates:{},links:[]};
  const direct=['Notes','Human note','New note','Actions','First action','Second action'];
  const after={...before,direct,meetingParagraphs:direct.map((_,i)=>({position:{direct:i},bullet:[2,4,5].includes(i)}))};
  assert.equal(verifyParagraphs(before,after,edit,'direct').status,'saved_paragraphs_verified');
  assert.equal(verifyParagraphs(before,{...after,direct:[...direct,'']},edit,'direct').status,'saved_paragraphs_verified');
  after.meetingParagraphs[2].directFont=true;
  assert.match(verifyParagraphs(before,after,edit,'direct').issues.join(' '),/default-style bullet/);
  assert.throws(()=>validate({...edit,remove:[{index:2,before:'Actions'}]}),/invalid_bullet_list_edit/);
});

test('a reply must save under its selected thread while retaining existing review evidence',()=>{
  const spec=validate({paragraphs:[],links:[],append:[],replyComment:{
    id:'1',authorName:'Reviewer',content:'Check this.',text:'Checked against the source.',
  }});
  const makeSnapshot=(replyParent,replyText=spec.replyComment.text)=>{
    const parent='<w:comment w:id="1" w:author="Reviewer"><w:p w14:paraId="00000001"><w:r><w:t>Check this.</w:t></w:r></w:p></w:comment>';
    const reply=replyParent?'<w:comment w:id="2" w:author="Editor"><w:p w14:paraId="00000002"><w:r><w:t>'+replyText+'</w:t></w:r></w:p></w:comment>':'';
    const extended=replyParent?'<w15:commentEx w15:paraId="00000002" w15:paraIdParent="'+replyParent+'"/>':'';
    return paragraphSnapshot(zipSync({
      'word/document.xml':strToU8('<w:document xmlns:w="urn:w"><w:body><w:p><w:r><w:t>Unchanged</w:t></w:r></w:p></w:body></w:document>'),
      'word/comments.xml':strToU8('<w:comments xmlns:w="urn:w" xmlns:w14="urn:w14">'+parent+reply+'</w:comments>'),
      'word/commentsExtended.xml':strToU8('<w15:commentsEx xmlns:w15="urn:w15">'+extended+'</w15:commentsEx>'),
    }),false,false,false,false,false,true);
  };
  const before=makeSnapshot();
  assert.equal(verifyParagraphs(before,makeSnapshot('00000001'),spec,'direct').status,'saved_paragraphs_verified');
  assert.match(verifyParagraphs(before,makeSnapshot('00000003'),spec,'direct').issues.join(' '),/comment reply differs/);
  assert.match(verifyParagraphs(before,makeSnapshot('00000001','Different'),spec,'direct').issues.join(' '),/comment reply differs/);
  assert.throws(()=>validate({...spec,resolveComments:[]}),/mixed_comment_reply/);
});

test('a new meeting is inserted without a trailing copy or a diagram',()=>{
  const first={label:'Topic first',address:'https://example.test/topic'};
  const second={label:'Audience first',address:'https://example.test/audience'};
  const edit=validate({paragraphs:[],links:[],append:[],meeting:{
    anchor:'Last meeting',title:'Next meeting',
    agenda:[{parts:[first,'and',second]}],additional:['Confirm access.'],
  }});
  const before={direct:['Overview','Last meeting','Prior notes'],anchors:[],media:{},review:{insertions:[]},commentStates:{},links:[],linkPositions:[]};
  const after={...before,
    direct:['Overview','Next meeting','Agenda','Topic first and Audience first','Additional Information','Confirm access.','Notes','Follow ups','Last meeting','Prior notes'],
    meetingParagraphs:[{position:{direct:3},bullet:true},{position:{direct:5},bullet:true}],
    links:[first,second].map(({label,address})=>({text:label,address})),
    linkPositions:[{direct:3},{direct:3}],
  };
  assert.equal(verifyParagraphs(before,after,edit,'direct').status,'saved_paragraphs_verified');
  assert.equal(verifyParagraphs(before,{...after,direct:after.direct.slice(0,-1)},edit,'direct').status,'saved_paragraphs_unverified');
  assert.throws(()=>globalThis.AgentHandsMeeting.locate(edit.meeting,after.direct),/meeting_anchors_changed/);
});

test('body replacement verifies native numbered steps and nested bullets',()=>{
  const rows=[
    {text:'Open the form.',format:{style:'Normal'},listLevel:0},
    {text:'If asked, sign in.',format:{style:'Normal'},listLevel:1},
  ];
  const spec=validate({paragraphs:[],links:[],append:[],replaceBody:rows});
  assert.throws(()=>validate({...spec,replaceBody:rows.slice(1)}),/invalid_nested_list/);
  const before={direct:['Old'],anchors:[],links:[],media:{},review:{insertions:[]},commentStates:{}};
  const after={...before,direct:rows.map(row=>row.text),meetingParagraphs:[
    {position:{direct:0},list:[{ilvl:[],':@':{'@_val':'0'}}],numberFormat:'decimal'},
    {position:{direct:1},list:[{ilvl:[],':@':{'@_val':'1'}}],numberFormat:'bullet'},
  ]};
  assert.equal(verifyParagraphs(before,after,spec,'direct').status,'saved_paragraphs_verified');
  after.meetingParagraphs[1].list=[];
  assert.match(verifyParagraphs(before,after,spec,'direct').issues.join(' '),/nested bullets differ/);
});
