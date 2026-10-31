const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('vstudio/static/index.html','utf8');
const source=fs.readFileSync('vstudio/static/app.js','utf8');
const nodes=new Map(), events={};
const context={console,Date,Math,AbortSignal,URL,confirm:()=>true,alert:()=>{throw Error('Unexpected alert')},
 setTimeout:()=>1,setInterval:()=>1,clearInterval(){},clearTimeout(){},requestAnimationFrame(){},
 localStorage:{getItem:()=>null,setItem(){},removeItem(){}},
 window:{addEventListener(){},focus(){}},
 fetch:async()=>({ok:true,status:200,json:async()=>[]})};
for(const match of html.matchAll(/<[^>]+\bid="([^"]+)"[^>]*>/g)){
 const classes=new Set((match[0].match(/class="([^"]*)"/)?.[1]||'').split(/\s+/));
 const node={id:match[1],value:'',disabled:false,innerText:'',textContent:'',dataset:{},style:{},src:'',writes:0,
  focus(){context.document.activeElement=this},scrollTo(){},scrollIntoView(){},pause(){},
  addEventListener(){},setAttribute(){},getClientRects:()=>[{}],contains(el){return el===this},
  querySelector:()=>null,querySelectorAll:()=>[],
  classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),contains:x=>classes.has(x),toggle(x,on){if(on)classes.add(x);else classes.delete(x)}}};
 Object.defineProperty(node,'innerHTML',{get(){return this.html||''},set(v){this.html=v;this.writes++}});
 nodes.set(node.id,node);
}
context.document={title:'V Studio',activeElement:null,visibilityState:'visible',
 getElementById(id){assert(nodes.has(id),`Missing HTML element: ${id}`);return nodes.get(id)},
 addEventListener(name,fn){(events[name]??=[]).push(fn)}};
vm.createContext(context);
vm.runInContext(source.replace(/^checkAuth\(true\);/m,''),context);
const run=code=>vm.runInContext(code,context);
const task={task_id:'one',status:'QUEUED',prompt:'test',created_at:1,aspect_ratio:'16:9',duration_seconds:4};
context.task=task;
run('currentUser={username:"alice"}; allTasksCache=[task];');
// Real submit-success rendering must never reference deleted page IDs.
run('showTaskCard(task)');
assert.equal(nodes.get('unified-task-card').classList.contains('hidden'),false);
run('dismissTaskCard()');
// The model panel distinguishes free card memory from this model's allocation.
run('engineStatus={state:"BUSY",gpu:{available:true,free_mb:"69023"},model_memory:{available:true,model_mib:23918,task_peak_mib:25000},memory_plan:{mode:"auto",resident_layers:32,total_layers:50,reserve_mib:16384}};renderModelPanel()');
assert.match(nodes.get('panel-gpu-memory').innerText,/整卡剩余 67\.4 GiB/);
assert.match(nodes.get('panel-gpu-memory').innerText,/模型占用 23\.4 GiB/);
assert.match(nodes.get('panel-gpu-memory').innerText,/采样峰值 24\.4 GiB/);
assert.match(nodes.get('panel-memory-plan').innerText,/32\/50/);
run('engineStatus={state:"IDLE",gpu:{available:false},model_memory:{available:false}};renderModelPanel()');
assert.equal(nodes.get('panel-gpu-memory').innerText,'GPU 状态不可用');
(async()=>{
 context.fetch=async()=>({ok:true,status:200,json:async()=>[task]});
 await run('pollTasks()');
 assert.equal(nodes.get('unified-task-card').classList.contains('hidden'),true);
 // Same data must retain the existing players and DOM.
 context.completed=[{...task,status:'COMPLETED'}];
 run('renderRecentWorks(completed);renderHistoryPage(completed)');
 const recent=nodes.get('recent-works-grid').writes,history=nodes.get('history-page-grid').writes;
 run('renderRecentWorks(completed);renderHistoryPage(completed)');
 assert.equal(nodes.get('recent-works-grid').writes,recent);
 assert.equal(nodes.get('history-page-grid').writes,history);
 // A second auth request must not clear a password being typed.
 run('openLoginModal()');nodes.get('login-password').value='typing';run('openLoginModal()');
 assert.equal(nodes.get('login-password').value,'typing');
 let submits=0;context.recordSubmit=()=>submits++;
 run('submitCreation=recordSubmit');
 const event={ctrlKey:true,key:'Enter',target:{id:'login-password'},preventDefault(){}};
 for(const fn of events.keydown)fn(event);
 assert.equal(submits,0);
 run('closeLoginModal()');event.target.id='input-prompt';
 for(const fn of events.keydown)fn(event);
 assert.equal(submits,1);
 // Overlapping polls must not issue duplicate requests.
 let release,calls=0;
 context.fetch=()=>{calls++;return new Promise(resolve=>release=resolve)};
 const first=run('pollTasks()');await run('pollTasks()');assert.equal(calls,1);
 // Logout while request is in flight must discard stale private data.
 run('currentUser=null;allTasksCache=[]');
 release({ok:true,status:200,json:async()=>[task]});await first;
 assert.equal(run('allTasksCache.length'),0);
 console.log('Submission DOM, dismissal, player retention, login, shortcuts and poll race checks passed');
})().catch(e=>{console.error(e);process.exitCode=1});
