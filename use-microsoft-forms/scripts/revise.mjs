#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import {execFile} from 'node:child_process';
import {parseArgs,promisify} from 'node:util';
import {pathToFileURL} from 'node:url';
import {ROOT,loadAccount,lockAccount,aliasName,readJSON,writeJSON,noSymlinks} from '../../use-word-documents/scripts/core.mjs';
import {launchOwnedBrowser} from '../../use-word-documents/scripts/browser.mjs';
import {requireWrite} from '../../use-word-documents/scripts/cloud.mjs';
import {paths,preview,readPlan,validateTarget} from './plans.mjs';
import {digest,fail,validateSpec} from './schema.mjs';
import * as editor from './editor.mjs';

export function revisionSteps(beforeInput, afterInput) {
 const before=validateSpec(beforeInput), after=validateSpec(afterInput);
 if(before.title!==after.title||after.questions.length<before.questions.length)fail('unsupported_revision','Keep the existing form title and all existing questions.');
 const edits=[];
 for(const [index,previous] of before.questions.entries()){
  const question=after.questions[index];
  if(previous.id!==question.id||previous.type!==question.type||!!previous.multiple!==!!question.multiple)
   fail('unsupported_revision','Keep existing question IDs, order, types and single/multiple choice modes.');
  if(previous.options?.some((option,i)=>option!==question.options[i]))
   fail('unsupported_revision','Keep existing choice values in order. New options may be appended.');
  if((previous.branches||previous.next)&&!(question.branches||question.next))
   fail('unsupported_revision','Specify revised destinations explicitly for previously branched questions.');
  const {branches:oldBranches,next:oldNext,...oldFields}=previous;
  const {branches,next,...fields}=question;
  if(digest(oldFields)!==digest(fields))edits.push(index);
 }
 const appended=after.questions.slice(before.questions.length);
 if(!edits.length&&!appended.length&&digest(before)===digest(after))fail('no_changes','The form specifications are identical.');
 return {edits,appended};
}

const exec=promisify(execFile);
const emit=value=>console.log(JSON.stringify(value));
const help='forms revise-preview ALIAS --url URL --before FILE --spec FILE\nforms revise-apply ALIAS --plan ID --hash SHA256 --execute --allow-form-write';

export async function runRevision(args) {
 let context,release;
 try{
  const {positionals:[command,alias,...extra],values}=parseArgs({args,allowPositionals:true,options:{
   url:{type:'string'},before:{type:'string'},spec:{type:'string'},plan:{type:'string'},hash:{type:'string'},
   execute:{type:'boolean'},'allow-form-write':{type:'boolean'},help:{type:'boolean'}
  }});
  if(values.help||!command){console.log(help);return;}
  const allowed={'revise-preview':['url','before','spec'],'revise-apply':['plan','hash','execute','allow-form-write']};
  if(extra.length||!allowed[command]||Object.keys(values).some(key=>!allowed[command].includes(key)))
   fail('invalid_arguments',help);
  const applying=command==='revise-apply';
  if(applying&&(!values.execute||!values['allow-form-write']))fail('execute_required','Apply requires --execute and --allow-form-write.');
  const account=loadAccount(aliasName(alias));
  release=lockAccount(account);
  const plan=applying?readPlan(account,values.plan,values.hash):null;
  if(plan?.change?.action!=='revise-form'&&applying)fail('invalid_plan','Use a populated-form revision preview.');
  const target=plan?.target??values.url;
  validateTarget(target);
  if(!target)fail('target_required','Use the exact existing design URL.');
  const loadSpec=file=>{
   if(!file)fail('invalid_arguments',help);
   noSymlinks(file);
   if(fs.statSync(file).size>1024*1024)fail('input_too_large','Form specification exceeds 1 MiB.');
   return validateSpec(readJSON(file));
  };
  const before=plan?.change.before??loadSpec(values.before);
  const after=plan?.spec??loadSpec(values.spec);
  const steps=revisionSteps(before,after);
  if(applying&&fs.existsSync(paths(account,plan.id).journal))fail('already_dispatched','Inspect the form with forms verify. Do not replay this revision.');
  const profile=JSON.parse((await exec('bash',[path.join(ROOT,'setup-microsoft-services/scripts/authorize'),'profile',alias,'--json'],{timeout:120000})).stdout);
  if(!profile.id||applying&&profile.id!==plan.accountId)fail('account_mismatch','The selected Microsoft account differs from the preview.');
  if(applying)await requireWrite(alias);
  context=await launchOwnedBrowser(account,true);
  const page=await context.newPage();
  for(const other of context.pages())if(other!==page)await other.close();
  const reopen=async spec=>{
   await page.goto(target,{waitUntil:'domcontentloaded',timeout:60000});
   try{await editor.checkIdentity(page,profile);}catch(error){
    const host=new URL(page.url()).hostname;
    if(['login.microsoftonline.com','login.live.com'].includes(host))fail('authentication_required','The owned Forms session needs Microsoft sign-in.');
    if(error.name==='TimeoutError')fail('editor_unavailable','The Forms account control did not load. The CLI could not verify the signed-in identity.');
    throw error;
   }
   validateTarget(page.url());
   if(new URL(page.url()).searchParams.get('id')!==new URL(target).searchParams.get('id'))fail('target_mismatch','Forms opened a different target.');
   return editor.verifyForm(page,spec);
  };
  await reopen(before);
  if(!applying){
   const {hash:initialHash,...body}=preview(account,profile,after,target);
   body.change={action:'revise-form',before};
   const hash=digest(body);
   writeJSON(paths(account,body.id).plan,{...body,hash});
   emit({status:'revision_preview',operation:body.id,hash,target,before,after});
   return;
  }
  const journal=paths(account,plan.id).journal;
  const state={operation:plan.id,target,hash:plan.hash,status:'uncertain_after_dispatch',steps:[]};
  writeJSON(journal,state,true);
  const mutate=async(name,action)=>{
   const step={name,status:'dispatched'};
   state.steps.push(step);writeJSON(journal,state);
   await action();
   step.status='returned';writeJSON(journal,state);
  };
  for(const index of steps.edits){
   const previous=before.questions[index],question=after.questions[index];
   await mutate('edit '+question.id,async()=>{
    const cards=page.locator('[data-automation-id="questionWrapper"], [data-automation-id="questionDesignerCard"]');
    if(await cards.count()!==before.questions.length)fail('question_count_mismatch','The existing question count changed.');
    const card=cards.nth(index);
    if(await card.getAttribute('data-automation-id')==='questionWrapper')await card.press('Enter');
    await editor.configureQuestion(page,question,previous);
   });
  }
  for(const question of steps.appended)await mutate('append '+question.id,async()=>{
   const last=page.locator('[data-automation-id="questionWrapper"], [data-automation-id="questionDesignerCard"]').last();
   if(await last.getAttribute('data-automation-id')==='questionWrapper')await last.press('Enter');
   await editor.beginQuestion(page,question);
   await editor.configureQuestion(page,question);
  });
  if(editor.normalized(before.description)!==editor.normalized(after.description))
   await mutate('description',()=>editor.completeDescription(page,editor.normalized(after.description)));
  if(after.questions.some(question=>question.branches||question.next))
   await mutate('branching',()=>editor.setBranching(page,after.questions));
  const result=await reopen(after);
  state.status=result.status;state.verification=result;writeJSON(journal,state);
  emit({...result,operation:plan.id});
 }catch(error){
  emit({status:error.code||'failed',detail:String(error.message).replace(/https?:\/\/[^\s]+/g,'[url]').slice(0,500)});
  process.exitCode=1;
 }finally{
  try{if(context)await context.close();}finally{release?.();}
 }
}

if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href)await runRevision(process.argv.slice(2));
