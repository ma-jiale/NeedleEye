// Small DOM/fetch harness for the upload -> task contract; no GPU or server needed.
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const source = fs.readFileSync('vstudio/static/app.js', 'utf8');
const nodes = new Map();
function node(id) {
  if (!nodes.has(id)) {
    const classes = new Set();
    nodes.set(id, {value:'',textContent:'',disabled:false,focus(){},scrollTo(){},classList:{
      add(x){classes.add(x)},remove(x){classes.delete(x)},
      toggle(x,on){if(on)classes.add(x);else classes.delete(x)},contains(x){return classes.has(x)}
    }});
  }
  return nodes.get(id);
}
let requests = [], failUpload = false, count = 0;
const context = vm.createContext({console,document:{getElementById:node},
  URL:{createObjectURL:()=>`blob:${++count}`,revokeObjectURL(){}},
  localStorage:{setItem(){}},window:{scrollTo(){}},
  alert(message){throw Error(message)},confirm:()=>true,
  showTaskCard(){},pollTasks:async()=>{},pollEngineStatus:async()=>{},maybeShowNotifyOptin(){},
  switchNav(){},closeDetailModal(){},updateAuthUI(){},openLoginModal(){},
  fetch:async(url,options)=>{
    requests.push({url,options});
    if(url==='api/images') return {ok:!failUpload,status:failUpload?400:200,json:async()=>failUpload?{detail:'invalid image'}:{image_id:String(requests.length).padStart(32,'0')}};
    return {ok:true,status:200,json:async()=>({task_id:'example'})};
  }
});
const header = source.slice(0, source.indexOf('// ==================== 1.'));
const media = source.slice(source.indexOf('function triggerPickImage('),source.indexOf('// ==================== 6.'));
const reuse = source.slice(source.indexOf('function recreateFromTask('),source.indexOf('// ==================== 7.'));
vm.runInContext(header+media+reuse,context);
const run = code => vm.runInContext(code,context);
(async()=>{
  run("currentUser={username:'alice'}");
  node('input-prompt').value='A bird moves';node('param-aspect-ratio').value='16:9';
  const select=type=>run(`onImageSelected({target:{files:[{type:'image/png',size:100}]}},'${type}')`);
  select('first');select('last');
  await run('submitCreation()');
  assert.deepEqual(requests.map(r=>r.url),['api/images','api/images','api/tasks']);
  let payload=JSON.parse(requests[2].options.body);
  assert(payload.first_frame_id && payload.last_frame_id);
  requests=[];await run('submitCreation()');assert.equal(requests.length,1); // IDs reused
  run("removeImage('first')");assert.equal(run('validateMediaState()'),false);
  assert.equal(node('btn-add-initial-image').classList.contains('hidden'),false); // can repair missing first
  select('first');requests=[];failUpload=true;await run('submitCreation()');
  assert.deepEqual(requests.map(r=>r.url),['api/images']); // never silently text-only
  assert.equal(node('media-upload-status').textContent,'invalid image');
  run("removeImage('last');removeImage('first')");requests=[];failUpload=false;
  await run('submitCreation()');payload=JSON.parse(requests[0].options.body);
  assert.equal(payload.first_frame_id,null);assert.equal(payload.last_frame_id,null);
  run("allTasksCache=[{task_id:'old',prompt:'restore',first_frame_id:'abc',last_frame_id:'def'}];recreateFromTask('old')");
  assert.equal(run('firstFrameDataUrl'),'api/images/abc');
  assert.equal(run('lastFrameDataUrl'),'api/images/def');
  console.log('UI upload, reuse, missing-first, failed-upload, text-only and history restoration passed');
})().catch(e=>{console.error(e);process.exitCode=1});
