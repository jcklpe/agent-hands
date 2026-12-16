#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import {execFile} from 'node:child_process';
import {parseArgs,promisify} from 'node:util';
import {ROOT,loadAccount,lockAccount,aliasName,readJSON,writeJSON,noSymlinks} from '../../use-word-documents/scripts/core.mjs';
import {launchOwnedBrowser} from '../../use-word-documents/scripts/browser.mjs';
import {requireWrite} from '../../use-word-documents/scripts/cloud.mjs';
import {paths,validateTarget} from './plans.mjs';
import {digest,fail} from './schema.mjs';
import {randomUUID} from 'node:crypto';
import * as editor from './editor.mjs';

const exec=promisify(execFile);
const emit=value=>console.log(JSON.stringify(value));
let context,release;
try {
  const {positionals:[command,alias,...extra],values}=parseArgs({allowPositionals:true,options:{
    url:{type:'string'},title:{type:'string'},'append-file':{type:'string'},'before-file':{type:'string'},'replace-file':{type:'string'},plan:{type:'string'},hash:{type:'string'},
    execute:{type:'boolean'},'allow-form-write':{type:'boolean'}
  }});
  const allowed={preview:['url','title','append-file','before-file','replace-file'],apply:['plan','hash','execute','allow-form-write'],verify:['plan','hash']};
  if(extra.length||!allowed[command]||Object.keys(values).some(key=>!allowed[command].includes(key)))
    fail('invalid_arguments','Use description preview ALIAS --url URL --title TITLE --append-file FILE or description apply ALIAS --plan ID --hash HASH --execute --allow-form-write.');
  const account=loadAccount(aliasName(alias));
  release=lockAccount(account);
  let plan, target, addition, expectedBefore;
  if(command==='preview'){
    target=values.url;
    validateTarget(target);
    const append=values['append-file'], replacement=values['replace-file'], beforeFile=values['before-file'];
    if(!values.title?.trim()||!(append&&!replacement&&!beforeFile||!append&&replacement&&beforeFile))
      fail('invalid_arguments','Provide the exact title and either --append-file or both --before-file and --replace-file.');
    const readText=file=>{
      noSymlinks(file);
      if(fs.statSync(file).size>16000)fail('input_too_large','Description text exceeds the input bound.');
      return fs.readFileSync(file,'utf8').replace(/\r?\n$/,'');
    };
    if(beforeFile)expectedBefore=readText(beforeFile);
    addition=readText(append??replacement).trim();
    if(!addition||/[\x00-\x08\x0b-\x1f]/.test(addition))fail('invalid_description','Provide nonempty plain text.');
  }else{
    if(command==='apply'&&(!values.execute||!values['allow-form-write']))fail('execute_required','Apply requires --execute and --allow-form-write.');
    const files=paths(account,values.plan);
    noSymlinks(files.plan);
    plan=readJSON(files.plan);
    const {hash,...body}=plan;
    if(plan.kind!=='forms-description-v1'||plan.alias!==alias||hash!==values.hash||hash!==digest(body))
      fail('preview_mismatch','Description preview does not match.');
    if(fs.existsSync(files.journal)===(command==='apply'))fail(command==='apply'?'already_dispatched':'not_dispatched','Verification requires a dispatch receipt. Apply requires a fresh plan.');
    target=plan.target;
    validateTarget(target);
  }
  const profile=JSON.parse((await exec('bash',[path.join(ROOT,'setup-microsoft-services/scripts/authorize'),'profile',alias,'--json'],{timeout:120000})).stdout);
  if(!profile.id||plan&&plan.accountId!==profile.id)fail('account_mismatch','Selected Microsoft account differs.');
  context=await launchOwnedBrowser(account,true);
  const page=await context.newPage();
  for(const other of context.pages())if(other!==page)await other.close();
  const read=async()=>{
    await page.goto(target,{waitUntil:'domcontentloaded',timeout:60000});
    try{
      await editor.checkIdentity(page,profile);
    }catch(error){
      const host=new URL(page.url()).hostname;
      if(host==='login.microsoftonline.com'||host==='login.live.com')
        fail('authentication_required','The owned Forms session needs Microsoft sign-in.');
      if(error.name==='TimeoutError')
        fail('editor_unavailable','The account control did not load in the owned Forms editor at '+host+'.');
      throw error;
    }
    if(new URL(page.url()).searchParams.get('id')!==new URL(target).searchParams.get('id'))
      fail('target_mismatch','Forms opened a different target.');
    return editor.readForm(page);
  };
  const before=await read();
  if(before.introduction.acceptResponses!==false||!before.questions.length)
    fail('invalid_target','Only existing closed drafts with readable questions can be amended.');
  if(command==='preview'){
    if(before.introduction.title!==values.title)fail('title_mismatch','Existing title differs.');
    if(expectedBefore!==undefined&&before.introduction.description!==expectedBefore)
      fail('stale_description','Existing description differs from the supplied exact text.');
    if(expectedBefore===undefined&&editor.normalized(before.introduction.description).includes(editor.normalized(addition)))
      fail('already_present','This guidance is already in the introduction.');
    // Forms can remove line breaks from pasted content on save. Use explicit spaces between sentences.
    const description=editor.normalized(expectedBefore===undefined?[before.introduction.description,addition].filter(Boolean).join(' '):addition);
    if(description.length>1700)fail('description_too_long','The resulting description exceeds the supported character limit.');
    const body={kind:'forms-description-v1',id:randomUUID(),alias,accountId:profile.id,target,before,description};
    const hash=digest(body);
    writeJSON(paths(account,body.id).plan,{...body,hash},true);
    emit({status:'description_preview',operation:body.id,hash,title:before.introduction.title,before:before.introduction.description,after:description});
  }else if(command==='verify'){
    const actual=editor.normalized(before.introduction.description);
    const expected=editor.normalized(plan.description);
    if(actual!==expected){
      emit({status:'description_unverified',saved:before.introduction.description});
      fail('description_unverified','Saved description differs from the preview.');
    }
    if(digest(before.questions)!==digest(plan.before.questions)||before.introduction.title!==plan.before.introduction.title)
      fail('form_changed','Description matches, but the title or question details differ.');
    emit({status:'description_verified',operation:plan.id,title:before.introduction.title,questionCount:before.questions.length,acceptResponses:false});
  }else{
    if(digest(before)!==digest(plan.before))fail('stale_preview','The form changed since preview.');
    await requireWrite(alias);
    const journal=paths(account,plan.id).journal;
    writeJSON(journal,{operation:plan.id,status:'uncertain_after_dispatch'},true);
    await editor.completeDescription(page,plan.description);
    const after=await read();
    const expected={...before,introduction:{...before.introduction,description:plan.description}};
    const normalize=form=>({...form,introduction:{...form.introduction,description:editor.normalized(form.introduction.description)}});
    if(digest(normalize(after))!==digest(normalize(expected)))fail('description_unverified','Saved form differs from the preview.');
    const result={operation:plan.id,status:'description_verified',title:after.introduction.title,questionCount:after.questions.length,acceptResponses:false};
    writeJSON(journal,result);
    emit(result);
  }
}catch(error){
  emit({status:error.code||'failed',detail:String(error.message).replace(/https?:\/\/[^\s]+/g,'[url]').slice(0,500)});
  process.exitCode=1;
}finally{
  try{if(context)await context.close();}finally{release?.();}
}
