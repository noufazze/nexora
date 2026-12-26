const assert=require("node:assert/strict"),vm=require("node:vm"),fs=require("node:fs");
const source=fs.readFileSync("web/app.js","utf8").replace(/^boot\(\)\.catch\(err=>message\(err\.message,true\)\);[ \t]*$/m,"");
const nodes=new Map(),scheduled=new Map();let timerId=0;
function node(text=""){return {textContent:text,innerHTML:"",scrollHeight:600,scrollTop:500,clientHeight:100,style:{},dataset:{},hidden:false,classList:{toggle(){}}};}
for(const k of ["#content","#notice","[data-live-panel]","[data-live-console]","[data-live-status]","[data-live-connection]","[data-live-players]","[data-live-cpu]","[data-live-ram]","[data-live-cpu-bar]","[data-live-external]"])nodes.set(k,node());
let requests=[],response={id:"id1",state:"online",metrics:{players:2,max_players:10,cpu:4.5,ram_gb:1.4}},logs=[{message:"hello"}],reject=false,defer=null;
const context=vm.createContext({
 document:{hidden:false,querySelector:s=>nodes.get(s)||null,addEventListener(){}},
 setTimeout:fn=>{scheduled.set(++timerId,fn);return timerId;},clearTimeout:id=>scheduled.delete(id),
 AbortController,Date,console,fetch:async(url,opts)=>{
  requests.push(url);
  if(defer)await defer;
  if(reject)throw Error("offline");
  return {ok:true,text:async()=>JSON.stringify(url.endsWith("/console")?logs:response)};
 }
});
vm.runInContext(source,context);
const run=code=>vm.runInContext(code,context);
(async()=>{
 run('view="detail"; selected="id1"; tab="console"; generation=1; beginLive(1)');
 await run("pollLive(live)");
 assert.equal(nodes.get("[data-live-players]").textContent,"2 / 10");
 assert.equal(nodes.get("[data-live-cpu]").textContent,"4.5%");
 assert.equal(nodes.get("[data-live-console]").textContent,"hello");
 assert.equal(nodes.get("[data-live-connection]").textContent,"● В реальном времени");
 assert.equal(nodes.get("[data-live-console]").scrollTop,600);
 const c=nodes.get("[data-live-console]");c.scrollTop=120;logs=[{message:"hello"},{message:"new"}];
 await run("pollLive(live)");
 assert.equal(c.textContent,"hello\nnew");assert.equal(c.scrollTop,120);
 assert.equal(requests.filter(x=>!x.endsWith("/console")).length,1);
 reject=true;await run("pollLive(live)");assert.match(nodes.get("[data-live-connection]").textContent,/Переподключение/);
 reject=false;await run("pollLive(live)");assert.match(nodes.get("[data-live-connection]").textContent,/реальном времени/);
 let release;defer=new Promise(r=>release=r);logs=[{message:"stale"}];
 const inflight=run("pollLive(live)");run('stopLive();generation++;view="profile"');release();await inflight;
 assert.equal(c.textContent,"hello\nnew");assert.equal(run("live"),null);
 assert.equal(scheduled.size,0);
 console.log("Live frontend: metrics, console, scroll, retries, navigation OK");
})().catch(e=>{console.error(e);process.exitCode=1;});
