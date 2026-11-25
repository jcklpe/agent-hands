import fs from 'node:fs';
import path from 'node:path';
import {parseArgs} from 'node:util';
import {aliasName, identifier, powerpointAccount, requireMacOS, lockAccount, writeJSON, readJSON, operationFiles, makePlan, verifyPlan, previewShapes, markDispatch, fail, sleep} from './core.mjs';
import {initialize, openBrowser, browserIdentity} from '../../use-word-documents/scripts/browser.mjs';
import {startBridge, manifest} from './bridge.mjs';
import {manifest as wordManifest} from '../../use-word-documents/scripts/bridge.mjs';
import {cloudTarget, requireWrite, downloadShapes, downloadStartup, cloudResult} from './cloud.mjs';
import {prepareAddin} from './bootstrap.mjs';
import {KIND, verifyChangePlan} from './changes.mjs';
import {applyChanges, inspectOutput, previewChanges, renderSlide, savedDeck, verifyPlanned} from './change-run.mjs';

const emit = value => process.stdout.write(JSON.stringify(value, null, 2) + '\n');
const help = setup => setup ? `powerpoint-browser init ALIAS --port PORT
powerpoint-browser login ALIAS --drive DRIVE --item ITEM
powerpoint-browser prepare ALIAS --drive DRIVE --item ITEM --execute
powerpoint-browser configure ALIAS --drive DRIVE --item ITEM --execute
The browser belongs only to Agent Hands. Login/configure are visible one-time setup.
Prepare installs/opens the add-in and saves startup headlessly for one authorized document.
Configure requires authorized add-in installation and saves automatic startup for the exact document.
` : `powerpoint inspect ALIAS --drive DRIVE --item ITEM
powerpoint render ALIAS --drive DRIVE --item ITEM --slide SLIDE_ID --out FILE.png
powerpoint preview ALIAS --drive DRIVE --item ITEM --changes FILE.json
powerpoint read ALIAS --drive DRIVE --item ITEM
powerpoint preview ALIAS --drive DRIVE --item ITEM --slide SLIDE_ID --shape SHAPE_ID --find TEXT --replace TEXT
powerpoint apply ALIAS --plan ID --hash SHA256 --execute
powerpoint status ALIAS --plan ID
powerpoint verify ALIAS --plan ID
Inspect/render/read/preview/apply run headlessly in the tool-owned browser. Verify only downloads the cloud file.
Apply requires the exact preview hash and files.write_enabled. No whole-file upload or mutation retries.
`;
function parse(argv, setup) {
  const parsed = parseArgs({args: argv, allowPositionals: true, strict: true, options: {
    slide: {type:'string'}, shape: {type:'string'}, drive: {type: 'string'}, item: {type: 'string'}, find: {type: 'string'}, replace: {type: 'string'}, plan: {type: 'string'}, hash: {type: 'string'}, port: {type: 'string'}, changes: {type: 'string'}, out: {type: 'string'}, execute: {type: 'boolean'}, help: {type: 'boolean'}
  }});
  if (!parsed.positionals.length || parsed.values.help || parsed.positionals[0] === 'help') return null;
  const [command, alias, ...extra] = parsed.positionals;
  const allowed = setup ? {init: ['port'], login: ['drive', 'item'], prepare: ['drive', 'item', 'execute'], configure: ['drive', 'item', 'execute']} : {inspect: ['drive', 'item'], render: ['drive', 'item', 'slide', 'out'], read: ['drive', 'item'], preview: ['drive', 'item', 'slide', 'shape', 'find', 'replace', 'changes'], apply: ['plan', 'hash', 'execute'], status: ['plan'], verify: ['plan']};
  if (!allowed[command] || extra.length || Object.keys(parsed.values).some(key => !allowed[command].includes(key))) fail('invalid_arguments', 'Unsupported command or option; use --help.');
  if (parsed.values.changes !== undefined && ['slide', 'shape', 'find', 'replace'].some(key => parsed.values[key] !== undefined)) fail('invalid_arguments', 'Use --changes alone, or --slide, --shape, --find and --replace.');
  return {command, alias: aliasName(alias), options: parsed.values};
}
export async function main(argv, setup = false) {
  let unlock, bridge, browser;
  let dispatchFile, activePlan, setupStarted = false;
  const cleanup = async () => {
    // Closing this context only stops the tool-owned browser. Never enumerate, signal or restore normal Chrome windows.
    if (browser) { const owned = browser; await owned.context.close(); browser = null; }
    if (bridge) { const ownBridge = bridge; bridge = null; await ownBridge.close(); }
    if (unlock) { const release = unlock; unlock = null; release(); }
  };
  let signalHandling = false;
  const signal = () => { if (!signalHandling) { signalHandling = true; void cleanup().finally(() => process.exit(130)); } };
  process.once('SIGINT', signal); process.once('SIGTERM', signal);
  try {
    const args = parse(argv, setup);
    if (!args) { process.stdout.write(help(setup)); return; }
    const {command, alias, options} = args;
    if (['apply', 'configure', 'prepare'].includes(command) && !options.execute) fail('execute_required', 'This write requires --execute and authorization for the selected document.');
    requireMacOS();
    if (command === 'init') {
      const shared = await initialize(alias, Number(options.port));
      fs.writeFileSync(path.join(shared.dir,'manifest.xml'),wordManifest(shared),{mode:0o600,flag:'wx'});
      const account = powerpointAccount(alias);
      fs.writeFileSync(path.join(account.pptDir, 'manifest.xml'), manifest(account), {mode: 0o600, flag: 'wx'});
      emit({status: 'initialized', alias, manifest: path.join(account.pptDir, 'manifest.xml'), authentication: 'not_checked'});
      return;
    }
    const account = powerpointAccount(alias);
    unlock = lockAccount(account);
    let target, profile, plan, files;
    if (['status', 'apply', 'verify'].includes(command)) {
      files = operationFiles(account, options.plan);
      plan = readJSON(files.plan);
      if (plan.id !== options.plan) fail('preview_mismatch', 'The operation identity does not match its stored filename.');
      (plan.kind === KIND ? verifyChangePlan : verifyPlan)(plan, command === 'apply' ? options.hash : plan.hash);
      if (plan.target.alias !== alias) fail('account_mismatch', 'Preview belongs to a different account alias.');
      if (command === 'status') {
        emit(fs.existsSync(files.journal) ? readJSON(files.journal) : {status: 'not_dispatched', operation: plan.id}); return;
      }
      if (command === 'apply' && !options.execute) fail('execute_required', 'Apply requires --execute and the exact preview hash.');
      if (command === 'apply' && fs.existsSync(files.journal)) fail('already_dispatched', 'A dispatch record already exists. Use verify; this operation will not be sent again.');
      ({target, profile} = await cloudTarget(alias, identifier(plan.target.drive), identifier(plan.target.item)));
      if (target.origin !== plan.target.origin || target.guid !== plan.target.guid || target.pathname !== plan.target.pathname || target.canonicalPath !== plan.target.canonicalPath) fail('target_mismatch', 'The target identity changed after preview. Make a new preview.');
      if (command === 'verify' && plan.kind === KIND) {
        const checked = await verifyPlanned(account, target, plan, files.journal);
        emit(checked); if (checked.status !== 'cloud_changes_verified') process.exitCode = 1;
        return;
      }
      if (command === 'verify') {
        const state = cloudResult(await downloadShapes(account, target), plan.edit);
        emit({status: state, operation: plan.id, dispatch: fs.existsSync(files.journal) ? readJSON(files.journal).status : 'not_dispatched', replayAllowed: false});
        if (state !== 'cloud_text_verified') process.exitCode = 1;
        return;
      }
    } else ({target, profile} = await cloudTarget(alias, identifier(options.drive), identifier(options.item)));
    if (['apply', 'configure', 'prepare'].includes(command)) {
      if (!options.execute) fail('execute_required', 'Startup configuration requires --execute after add-in installation is authorized.');
      await requireWrite(alias);
    }
    if (command !== 'login') bridge = await startBridge(account, target);
    if (command === 'configure') setupStarted = true;
    if (command === 'configure') fs.writeFileSync(path.join(account.pptDir,'manifest.xml'),manifest(account),{mode:0o600});
    if (command === 'configure') emit({status: 'setup_instructions', manifest: path.join(account.pptDir, 'manifest.xml'), instructions: 'In the separate Agent Hands window, sign in normally, then upload this manifest through PowerPoint Add-ins and open Agent Hands → Open PowerPoint tools. The command will enable automatic startup for this document and close only its own browser.'});
    browser = await openBrowser(account, target, !['login', 'configure'].includes(command), bridge);
    await browserIdentity(browser.context, target, profile, ['login', 'configure'].includes(command));
    if (command === 'login') { emit({status: 'browser_account_verified', alias}); return; }
    let preparation;
    if (command === 'prepare') { setupStarted = true; preparation = await prepareAddin(browser, bridge, account, target, await downloadStartup(account, target)); }
    const readiness = await bridge.waitReady(command === 'configure' ? 600_000 : 90_000);
    await browserIdentity(browser.context, target, profile);
    if (['prepare','configure'].includes(command)) {
      if (readiness.automaticStartup && await downloadStartup(account, target)) {
        emit({status: 'document_prepared', preparation, cloudStartupVerified: true, startupChanged: false, contentEditSent: false});
        return;
      }
      const result = await bridge.command('enable-startup');
      if (result.status !== 'startup_saved') { emit(result); process.exitCode = 1; return; }
      let persisted = false;
      for (let attempt = 0; attempt < 6; attempt++) {
        if (await downloadStartup(account, target)) { persisted = true; break; }
        await sleep(2000);
      }
      emit({status: persisted ? 'document_prepared' : 'startup_cloud_unverified', preparation, cloudStartupVerified: persisted, startupChanged: true, contentEditSent: false});
      if (!persisted) process.exitCode = 1;
      return;
    }
    if (command === 'inspect') { emit(await inspectOutput(bridge, account, target)); return; }
    if (command === 'render') { emit(await renderSlide(bridge, options.slide, options.out)); return; }
    if (command === 'preview' && options.changes !== undefined) { emit(await previewChanges(bridge, account, target, options.changes)); return; }
    if (command === 'apply' && plan.kind === KIND) {
      dispatchFile = files.journal; activePlan = plan;
      const final = await applyChanges({bridge, plan, files, saved: () => savedDeck(account, target), confirmIdentity: () => browserIdentity(browser.context, target, profile)});
      emit(final); if (final.status !== 'cloud_changes_verified') process.exitCode = 1;
      return;
    }
    const read = await bridge.command('read');
    if (read.status !== 'read_ok' || !Array.isArray(read.shapes)) fail(read.code || 'read_failed', 'PowerPoint did not return the bounded presentation read.');
    if (command === 'read') { emit({status: 'read_ok', target: {drive: target.drive, item: target.item, name: target.name}, shapes: read.shapes}); return; }
    if (command === 'preview') {
      const edit = previewShapes(read.shapes, options.slide, options.shape, options.find, options.replace);
      const cloud = await downloadShapes(account, target);
      if (cloudResult(cloud, edit) !== 'original_text_observed') fail('cloud_baseline_mismatch', 'The selected shape does not match cloud readback or contains unsupported fields/links. Wait for synchronization, then preview again.');
      plan = makePlan(target, edit);
      writeJSON(operationFiles(account, plan.id).plan, plan, true);
      emit({status: 'preview', operation: plan.id, hash: plan.hash, name: target.name, slideId:edit.slideId, shapeId:edit.shapeId, shapeName:edit.name, before: edit.before, after: edit.after, limitations: 'A same-shape edit after the final precondition check can still race with Office.js. Different shapes may change independently.'}); return;
    }
    const current = previewShapes(read.shapes, plan.edit.slideId, plan.edit.shapeId, plan.edit.find, plan.edit.replacement);
    if (current.before !== plan.edit.before || current.after !== plan.edit.after || current.name !== plan.edit.name || current.type !== plan.edit.type) fail('stale_preview', 'The selected shape changed. No edit was sent; make a new preview.');
    if (cloudResult(await downloadShapes(account, target), plan.edit) !== 'original_text_observed') fail('cloud_baseline_mismatch', 'The cloud target changed after preview. No edit was sent.');
    await browserIdentity(browser.context, target, profile);
    dispatchFile = files.journal; activePlan = plan;
    const result = await bridge.command('replace', {edit: plan.edit}, () => markDispatch(files.journal, plan));
    writeJSON(files.journal, {operation: plan.id, hash: plan.hash, status: result.status, code: result.code, time: new Date().toISOString()});
    let verification = 'cloud_unverified';
    if (result.status !== 'refused_before_mutation') {
      // Reads may be repeated after a save. The mutation is never repeated, even after a transport failure.
      for (let attempt = 0; attempt < 6; attempt++) {
        verification = cloudResult(await downloadShapes(account, target), plan.edit);
        if (verification === 'cloud_text_verified') break;
        await sleep(2000);
      }
    }
    const final = {operation: plan.id, hash: plan.hash, status: verification === 'cloud_text_verified' ? verification : result.status === 'refused_before_mutation' ? result.status : 'uncertain_after_dispatch', sessionStatus: result.status, verification, replayAllowed: false, time: new Date().toISOString()};
    writeJSON(files.journal, final); emit(final);
    if (final.status !== 'cloud_text_verified') process.exitCode = 1;
  } catch (error) {
    const dispatched = dispatchFile && fs.existsSync(dispatchFile);
    emit({status: dispatched ? 'uncertain_after_dispatch' : error.code || 'failed', detail: dispatched ? 'The operation has a dispatch record. Use verify to check cloud content; do not replay the edit.' : safeMessage(error), ...(activePlan ? {operation: activePlan.id} : {}), ...(setupStarted ? {setupMayHaveChangedDocument: true, contentEditSent: false} : {})});
    process.exitCode = 1;
  } finally {
    try { await cleanup(); } catch { emit({status:'cleanup_incomplete', detail:'The owned session may still be active. Preserve its profile lock and reconcile its processes before any further operation.'}); process.exitCode=1; }
    process.removeListener('SIGINT', signal); process.removeListener('SIGTERM', signal);
  }
}
function safeMessage(error) {
  if (error.code === 'authentication_required') return 'The owned Office browser needs normal sign-in/MFA. Use powerpoint-browser login for this account and target; normal Chrome stays untouched.';
  // Playwright errors can contain authenticated URLs. Only return our explicitly bounded application messages.
  return /^[a-z][a-z_]+$/.test(error.code || '') ? error.message : 'The command failed. Check local dependencies, browser availability and private setup; no automatic mutation retry occurred.';
}
