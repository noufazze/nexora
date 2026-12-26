const $=s=>document.querySelector(s);
const content=$("#content"), notice=$("#notice");
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const money=n=>Number(n).toLocaleString("ru-RU")+" ₽";
const date=s=>new Date(s).toLocaleDateString("ru-RU");
let view="dashboard",selected=null,tab="overview",catalog=null,user=null,config={},ticket=null,checkout=null,authMode="login";
let generation=0,powerBusy=false;
let capacity=null,capacityTimer=null,capacityController=null;
function stopCapacity(){clearTimeout(capacityTimer);capacityController?.abort();capacityController=null;capacity=null;}
function planAvailable(id){return capacity?.plans?.[id]===true;}
function paintCapacity(){
 const f=$('#create');if(!f||view!=="catalog")return;
 const text=!user?'Войдите, чтобы проверить доступность тарифов.':!capacity?'Проверяем ресурсы…':capacity.error?'Не удалось проверить ресурсы. Повторим автоматически.':'Доступность тарифов обновляется каждые 30 секунд.';
 $('#capacity-status').textContent=text;
 for(const el of document.querySelectorAll('[data-plan]')){
  const ok=planAvailable(el.dataset.plan),b=el.querySelector('button');
  el.classList.toggle('capacity-unavailable',!!user&&!ok);
  b.disabled=!!user&&!ok;b.textContent=!user||ok?'Выбрать тариф':!capacity||capacity.error?'Проверка ресурсов':'Нет свободных ресурсов';
 }
 for(const opt of f.elements.plan_id.options)opt.disabled=!!user&&!planAvailable(opt.value);
 if(user&&!planAvailable(f.elements.plan_id.value)){
  const first=Array.from(f.elements.plan_id.options).find(o=>!o.disabled);if(first)f.elements.plan_id.value=first.value;
 }
 syncCatalog();
}
async function refreshCapacity(g){
 if(g!==generation||view!=="catalog"||!user||document.hidden||capacityController)return;
 const controller=new AbortController();capacityController=controller;
 const timeout=setTimeout(()=>controller.abort(),10000);
 try{const result=await api('/capacity','GET',undefined,controller.signal);if(g===generation&&view==='catalog'&&capacityController===controller)capacity=result;}
 catch(e){if(g===generation&&view==='catalog'&&capacityController===controller)capacity={error:true};}
 finally{clearTimeout(timeout);if(capacityController===controller){capacityController=null;if(g===generation&&view==='catalog'){paintCapacity();capacityTimer=setTimeout(()=>refreshCapacity(g),30000);}}}
}

let pteroDir="/",pteroFile=null,fileSort="name",fileBusy=false,restoreBusy=new Set();
function sortFiles(rows){return [...rows].sort((a,b)=>Number(a.is_file)-Number(b.is_file)||(fileSort==="size"?a.size-b.size:fileSort==="date"?String(b.modified_at||"").localeCompare(String(a.modified_at||"")):fileSort==="type"?a.name.split('.').pop().localeCompare(b.name.split('.').pop()):0)||a.name.localeCompare(b.name,'ru',{numeric:true}));}
function paintEditor(){const t=$("#code-input"),h=$("#code-highlight"),n=$("#line-numbers");if(!t||!h||!n)return;const re=/("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|#[^\n]*|\b(?:true|false|null)\b|\b\d+(?:\.\d+)?\b|^[ \t]*[\w.-]+(?=[ \t]*[:=]))/gm;let out="",last=0;for(const m of t.value.matchAll(re)){out+=esc(t.value.slice(last,m.index));out+='<span class="token">'+esc(m[0])+'</span>';last=m.index+m[0].length;}h.innerHTML=out+esc(t.value.slice(last))+"\n";n.textContent=t.value.split("\n").map((_,i)=>i+1).join("\n")+"\n";h.scrollTop=n.scrollTop=t.scrollTop;h.scrollLeft=t.scrollLeft;}
document.addEventListener("input",e=>{if(e.target.id==="code-input")paintEditor();});
document.addEventListener("scroll",e=>{if(e.target.id==="code-input")paintEditor();},true);
document.addEventListener("change",e=>{if(e.target.id==="file-sort"){fileSort=e.target.value;render().catch(x=>message(x.message,true));}});

// The active screen gets one sequential polling loop; no form or panel is re-rendered.
let live=null;
const LIVE_CONSOLE_MS=1000,LIVE_METRICS_MS=2000,LIVE_LIST_MS=3000;
const liveValue=(v,suffix="")=>v==null?"—":String(v)+suffix;
function stopLive(){
 if(!live)return;
 clearTimeout(live.timer);clearTimeout(live.reconnect);live.controller?.abort();live.socket?.close();live=null;
}
function beginLive(g){
 if(g!==generation||document.hidden)return;
 const panel=$("[data-live-panel]"),list=$("[data-live-list]");
 if(!panel&&!list)return;
 stopLive();
 const ctx={g,view,server:selected,tab,kind:panel?"detail":"list",timer:null,controller:null,nextMetrics:0,busy:false};
 live=ctx;
 if(ctx.kind==="detail"&&$(".server-hero"))connectLive(ctx);else scheduleLive(ctx,0);
}
function connectLive(ctx){
 if(!liveCurrent(ctx)||document.hidden||ctx.socket)return;
 const socket=new WebSocket((location.protocol==="https:"?"wss://":"ws://")+location.host+"/api/live/"+encodeURIComponent(ctx.server)+"?console="+(ctx.tab==="console"?1:0));ctx.socket=socket;
 socket.onopen=()=>{if(!liveCurrent(ctx))return;clearTimeout(ctx.timer);ctx.controller?.abort();};
 socket.onmessage=e=>{if(!liveCurrent(ctx))return;ctx.attempt=0;const d=JSON.parse(e.data);updateLiveServer(d.server);if(d.logs)updateLiveConsole(d.logs);connectionState("● В реальном времени",true);};
 socket.onclose=()=>{if(liveCurrent(ctx)&&ctx.socket===socket){ctx.socket=null;connectionState("● Переподключение…",false);scheduleLive(ctx,0);ctx.attempt=(ctx.attempt||0)+1;ctx.reconnect=setTimeout(()=>connectLive(ctx),Math.min(30000,1000*2**Math.min(ctx.attempt,5)));}};
}
function scheduleLive(ctx,delay){
 if(live!==ctx||document.hidden)return;
 clearTimeout(ctx.timer);ctx.timer=setTimeout(()=>pollLive(ctx),delay);
}
function liveCurrent(ctx){
 return live===ctx&&ctx.g===generation&&ctx.view===view&&(ctx.kind!=="detail"||(ctx.server===selected&&ctx.tab===tab));
}
function connectionState(text,connected){
 const el=$("[data-live-connection]");
 if(el){el.textContent=text;el.classList.toggle("disconnected",!connected);}
}
function setLiveText(selector,text){const el=$(selector);if(el&&el.textContent!==text)el.textContent=text;}
function updateLiveServer(s){
 const m=s.metrics;
 const state=$("[data-live-status]");
 if(state)state.innerHTML=status(s.state);
 setLiveText("[data-live-players]",m.players==null?"—":liveValue(m.players)+" / "+liveValue(m.max_players));
 setLiveText("[data-live-cpu]",liveValue(m.cpu,"%"));
 setLiveText("[data-live-ram]",liveValue(m.ram_gb," ГБ"));
 setLiveText("[data-live-disk]",liveValue(m.disk_gb," ГБ"));
 setLiveText("[data-live-network]",m.network_rx==null?"—":liveValue(Math.round(m.network_rx/1024)," КБ")+" / "+liveValue(Math.round(m.network_tx/1024)," КБ"));
 setLiveText("[data-live-error]",s.error||"");
 const bar=$("[data-live-cpu-bar]");if(bar){bar.style.width=Math.max(0,Math.min(s.provider==="pterodactyl"&&s.plan.cpu>0?(m.cpu??0)/s.plan.cpu*100:m.cpu??0,100))+"%";}
 const warning=$("[data-live-external]");if(warning)warning.hidden=s.state!=="external";
}
function ansiHtml(text){
 const colors={30:"#777",31:"#ff8585",32:"#70dca0",33:"#f2ce75",34:"#85aaff",35:"#dba0ff",36:"#78dce8",37:"#ddd",90:"#999",91:"#ff8585",92:"#70dca0",93:"#f2ce75"};
 let color="",bold=false,out="",last=0;const re=/\x1b\[([0-9;]*)m/g;let m;
 const chunk=t=>'<span style="'+(color?'color:'+color+';':'')+(bold?'font-weight:bold':'')+'">'+esc(t.replace(/\x1b\[[0-?]*[ -/]*[@-~]/g,""))+'</span>';
 while((m=re.exec(text))){out+=chunk(text.slice(last,m.index));for(const n of m[1].split(';').map(Number)){if(n===0){color="";bold=false;}else if(n===1)bold=true;else if(n===22)bold=false;else if(n===39)color="";else if(colors[n])color=colors[n];}last=re.lastIndex;}return out+chunk(text.slice(last));
}
function updateLiveConsole(logs){
 const c=$("[data-live-console]");if(!c)return;
 const text=logs.map(l=>l.message).join("\n")||"Пока нет событий. Запустите сервер из Nexora.";
 if(c.dataset.raw===text)return;
 const follow=c.scrollHeight-c.scrollTop-c.clientHeight<40;
 const top=c.scrollTop;
 c.dataset.raw=text;if(text.includes("\x1b"))c.innerHTML=ansiHtml(text);else c.textContent=text;c.scrollTop=follow?c.scrollHeight:top;
}
function updateLiveList(rows){
 for(const s of rows){
  const node=document.querySelector('[data-live-card="'+s.id+'"] [data-live-card-status]');
  if(node)node.innerHTML=status(s.state);
 }
 setLiveText("[data-live-count]",String(rows.length));
 setLiveText("[data-live-online]",String(rows.filter(s=>s.state==="online").length));
}
async function pollLive(ctx){
 if(!liveCurrent(ctx)||ctx.busy||document.hidden||ctx.socket)return;
 ctx.busy=true;ctx.controller=new AbortController();
 const timer=setTimeout(()=>ctx.controller?.abort(),15000);
 try{
  if(ctx.kind==="list"){
   const rows=await api("/servers","GET",undefined,ctx.controller.signal);
   if(liveCurrent(ctx))updateLiveList(rows);
  }else{
   const now=Date.now(),base="/servers/"+ctx.server;
   const tasks=[];
   if(now>=ctx.nextMetrics){
    tasks.push(api(base,"GET",undefined,ctx.controller.signal).then(s=>{if(liveCurrent(ctx)){updateLiveServer(s);if(s.state==="unavailable")throw Error("Nexora unavailable");ctx.nextMetrics=Date.now()+LIVE_METRICS_MS;}}));
   }
   if(ctx.tab==="console")tasks.push(api(base+"/console","GET",undefined,ctx.controller.signal).then(logs=>{if(liveCurrent(ctx))updateLiveConsole(logs);}));
   const results=await Promise.allSettled(tasks);
   if(results.some(r=>r.status==="rejected"))throw Error("live request failed");
  }
  if(liveCurrent(ctx))connectionState("● В реальном времени",true);
 }catch(e){if(liveCurrent(ctx))connectionState("● Переподключение…",false);}
 finally{
  clearTimeout(timer);ctx.busy=false;ctx.controller=null;
  if(liveCurrent(ctx)&&!ctx.socket)scheduleLive(ctx,ctx.kind==="list"?LIVE_LIST_MS:ctx.tab==="console"?LIVE_CONSOLE_MS:LIVE_METRICS_MS);
 }
}
document.addEventListener("visibilitychange",()=>{
 if(document.hidden){stopLive();stopCapacity();}
 else {beginLive(generation);if(view==="catalog"){paintCapacity();refreshCapacity(generation);}}
});
async function api(path,method="GET",body,signal){
 const r=await fetch("/api"+path,{method,signal,cache:"no-store",headers:{"Content-Type":"application/json"},...(body===undefined?{}:{body:JSON.stringify(body)})});
 const raw=await r.text();let data;try{data=JSON.parse(raw)}catch{throw Error("Ошибка ответа Nexora (HTTP "+r.status+")");}if(!r.ok){const e=Error(typeof data.detail==="string"?data.detail:JSON.stringify(data.detail));e.status=r.status;throw e;}return data;
}
function message(s,error=false){notice.textContent=s;notice.className=error?"error":""}
function btn(label,act,id="",cls=""){return '<button class="'+cls+'" data-act="'+act+'" data-id="'+esc(id)+'">'+label+'</button>'}
function status(s){return '<span class="status '+esc(s)+'">● '+({unavailable:"API недоступен",suspended:"Приостановлен",installing:"Устанавливается",install_failed:"Ошибка установки",unknown:"Неизвестно",starting:"Запускается",stopping:"Останавливается",restarting:"Перезапускается",external:"Порт занят",online:"В сети",offline:"Выключен",expired:"Истёк",pending:"Ожидает",simulated:"Исполнен",cancelled:"Отменён"}[s]||esc(s))+'</span>'}
function metric(label,v,p){return '<div class="panel metric"><small>'+label+'</small><strong>'+v+'</strong>'+(p===undefined?"":'<div class="bar"><i style="width:'+Math.max(0,Math.min(p,100))+'%"></i></div>')+'</div>'}
function cards(servers){return servers.length?'<div class="list">'+servers.map(s=>'<div class="panel server-card-grid" data-live-card="'+esc(s.id)+'"><div><h3>'+esc(s.name)+'</h3><small>'+esc(s.version)+' · '+(s.simulation===false?(s.provider==='pterodactyl'?'Nexora · подключённый':'Локальный сервер · без аренды'):s.plan.ram+' ГБ · виртуальный · до '+date(s.expires_at))+'</small></div><span data-live-card-status>'+status(s.state)+'</span>'+btn("Открыть","server",s.id)+'</div>').join("")+'</div>':'<p class="empty">Серверов пока нет. Создайте первый в каталоге.</p>'}
const coreInfo={Paper:"Оптимизация и плагины",Vanilla:"Оригинальный Minecraft",Purpur:"Расширенные настройки Paper",Spigot:"Классические плагины",Fabric:"Лёгкий загрузчик модов",Forge:"Модификации Forge",NeoForge:"Современные модификации"};
function javaFor(v){const [a,b=0,c=0]=v.split('.').map(Number);return a>=26?25:b>20||(b===20&&c>=5)?21:b>=18?17:b>=17?16:8;}
function coreVersions(core){return catalog.versions.filter(v=>v.startsWith(core+' ')).map(v=>v.slice(core.length+1));}
function catalogPage(){
 const cores=Object.keys(coreInfo).filter(c=>coreVersions(c).length);
 const core=cores[0]||'';
 return '<h2>Minecraft Java</h2><p class="muted">Выберите тариф, ядро и версию игрового сервера.</p><p id="capacity-status" class="muted" role="status"></p><div class="grid">'+catalog.plans.map(p=>'<div class="panel plan-card" data-plan="'+esc(p.id)+'"><h3>'+esc(p.name)+'</h3><div class="price">'+money(p.price)+' <small>/ 30 дней</small></div><div class="spec">RAM<b>'+esc(p.ram)+' GB</b></div><div class="spec">CPU<b>'+esc(p.cpu)+' vCPU</b></div><div class="spec">Диск<b>'+esc(p.disk)+' GB</b></div><br>'+btn("Выбрать тариф","choose",p.id,"primary")+'</div>').join('')+'</div><div class="panel" id="order-form"><h3>Настройка сервера</h3><form id="create"><label>Название<input name="name" required maxlength="40" value="Survival"></label><label>Тариф<select name="plan_id">'+catalog.plans.map(p=>'<option value="'+esc(p.id)+'">'+esc(p.name)+' — '+money(p.price)+'</option>').join('')+'</select></label><fieldset class="core-field"><legend>Игровое ядро</legend><div class="core-grid">'+Object.entries(coreInfo).map(([c,desc])=>'<label class="core-option"><input type="radio" name="core" value="'+c+'" '+(c===core?'checked ':'')+(!cores.includes(c)?'disabled':'')+'><span><strong>'+c+'</strong><small>'+desc+'</small><small>'+(!cores.includes(c)?'Недоступно':'Доступно')+'</small></span></label>').join('')+'</div></fieldset><label>Версия Minecraft<select id="mc-version" required></select></label><input type="hidden" name="version"><div class="spec">Java (автоматически)<b id="java-summary">—</b></div><div class="spec">Ресурсы<b id="plan-summary">—</b></div><div class="checkout-total"><span>За 30 дней</span><strong id="order-price">—</strong></div><p class="muted">Промокод можно применить на следующем шаге.</p><button class="primary" type="submit">Перейти к оформлению</button></form></div>';
}
function syncCatalog(reset=false){
 const f=$('#create');if(!f)return;
 const core=f.querySelector('[name=core]:checked')?.value||'';
 const v=$('#mc-version'),old=v.value,vs=coreVersions(core);
 if(reset){v.innerHTML=vs.map(x=>'<option value="'+esc(x)+'">'+esc(x)+'</option>').join('');if(vs.includes(old))v.value=old;}
 const selection=core+' '+v.value,valid=catalog.versions.includes(selection);
 f.elements.version.value=valid?selection:'';
 $('#java-summary').textContent=valid?'Java '+javaFor(v.value):'—';
 const p=catalog.plans.find(p=>String(p.id)===f.elements.plan_id.value);
 $('#plan-summary').textContent=p?`${p.ram} ГБ RAM · ${p.cpu} vCPU · ${p.disk} ГБ SSD`:'—';
 $('#order-price').textContent=p?money(p.price):'—';
 document.querySelectorAll('[data-plan]').forEach(el=>el.classList.toggle('chosen',!!p&&el.dataset.plan===String(p.id)));
 f.querySelector('button[type=submit]').disabled=!valid||!p||!!f.dataset.submitting||(!!user&&!planAvailable(p.id));
}
document.addEventListener('change',e=>{if(e.target.closest('#create'))syncCatalog(e.target.name==='core');});

async function render(){
 stopLive();stopCapacity();
 const g=++generation;
 $("#heading").textContent=({dashboard:"Обзор",catalog:"Каталог",orders:"Заказы",servers:"Серверы",detail:"Управление сервером",support:"Поддержка",referrals:"Партнёрская программа",profile:"Аккаунт",terms:"Условия и FAQ",admin:"Администрирование",auth:"Вход в Nexora",checkout:"Оформление заказа",ticket:"Обращение",mobile:"Управление с телефона"})[view];
 document.querySelectorAll("nav button,.mobile-nav button[data-view]").forEach(b=>b.classList.toggle("active",b.dataset.view===(view==="detail"?"servers":view)));
 let html="";
 if(!user && !["terms","auth","catalog"].includes(view)){view="auth";return render();}
 $("#logout").hidden=!user;$("#mobile-nav").hidden=!user;$("#auth-nav").hidden=!!user;$("#admin-nav").hidden=user?.role!=="admin"||location.protocol==="https:";
 document.body.classList.toggle("guest",!user);
 if(view==="auth"){html=authPage();if(g===generation){content.innerHTML=html;paintEditor();content.removeAttribute("data-live-list");}return;}
 if(view==="dashboard"){
 const [stats,servers]=await Promise.all([api("/stats"),api("/servers")]);
 html='<div class="hero"><h2>Ваш игровой хостинг</h2><p>Создавайте игровые серверы и управляйте ресурсами, файлами и консолью из единой панели.</p>'+'<div class="row">'+btn("Создать сервер","nav","catalog","primary")+btn("Управлять с телефона","nav","mobile")+'</div></div><div class="grid">'+metric("Серверы",'<span data-live-count>'+stats.servers+'</span>')+metric("В сети",'<span data-live-online>'+stats.online+'</span>')+metric("Сумма заказов",money(stats.simulated_total))+'</div><h2>Последние серверы</h2>'+cards(servers.slice(0,5))+'<div class="grid"><div class="panel"><h3>Нужна помощь?</h3><p class="muted">Создайте обращение, ответ появится здесь.</p>'+btn("Поддержка","nav","support")+'</div><div class="panel"><h3>Пригласите друзей</h3><p class="muted">Персональный код и статистика приглашений.</p>'+btn("Рефералы","nav","referrals")+'</div></div>';
 }else if(view==="catalog"){
 catalog=await api("/catalog");
   html=catalogPage();
 }else if(view==="servers"){html='<div class="server-column-head"><span></span><span>Статус</span><span></span></div>'+cards(await api("/servers"));}
 else if(view==="orders"){
 const orders=await api("/orders");
 html='<div class="panel table"><table><thead><tr><th>Сервер</th><th>Сумма</th><th>Статус</th><th>Действия</th></tr></thead><tbody>'+orders.map(o=>'<tr><td>'+esc(o.name)+'</td><td>'+money(o.price)+'</td><td>'+status(o.status)+'</td><td class="row">'+(o.status==="pending"?btn("Оформить","checkout",o.id,"primary")+btn("Отменить","cancel",o.id):"—")+'</td></tr>').join("")+'</tbody></table>'+(!orders.length?'<p class="empty">Нет заказов</p>':"")+'</div>';
 }else if(view==="detail"){
 const s=await api("/servers/"+selected);
 if(s.provider==="pterodactyl"){html=await pteroPage(s);}else if(s.simulation===false){html=await localPage(s);}else{
 html='<div class="row server-breadcrumb">'+btn("← Мои серверы","nav","servers")+'<span class="muted">Minecraft / '+esc(s.name)+'</span></div><div class="server-hero"><div class="row between"><div><small>ИГРОВОЙ СЕРВЕР</small><h2>'+esc(s.name)+'</h2><p class="muted">'+esc(s.version)+' · '+esc(s.address)+' · Виртуальный сервер</p></div>'+status(s.state)+'</div><div class="row">'+btn("▶ Запуск","power","start","primary")+btn("↻ Рестарт","power","restart")+btn("■ Стоп","power","stop","danger")+'</div></div><div class="server-workspace"><div class="panel server-nav">'+[["overview","◈ Обзор"],["console","›_ Консоль"],["files","▧ Файлы"],["addons","Дополнения"],["settings","⚙ Настройки"]].map(([t,label])=>btn(label,"tab",t,tab===t?"active":"")).join("")+'</div><div class="server-content">';
 if(tab==="overview"){
 html+='<p class="muted">Виртуальные показатели — игровой процесс не запущен.</p><div class="grid">'+metric("Игроки",s.metrics.players+" / "+s.metrics.max_players)+metric("CPU",s.metrics.cpu+"%",s.metrics.cpu)+metric("RAM",s.metrics.ram_gb+" / "+s.plan.ram+" GB",s.metrics.ram_gb/s.plan.ram*100)+metric("Диск",s.metrics.disk_gb+" / "+s.plan.disk+" GB",s.metrics.disk_gb/s.plan.disk*100)+'</div><div class="panel"><h3>Информация об аренде</h3><div class="spec">Тариф<b>'+esc(s.plan.name)+'</b></div><div class="spec">Действует до<b>'+date(s.expires_at)+'</b></div><br>'+btn("Продлить","renew")+'</div>';
 }else if(tab==="console"){
 const logs=await api("/servers/"+selected+"/console");
 html+='<div class="panel"><h3>Консоль</h3><pre class="console">'+esc(logs.map(l=>l.message).join("\n"))+'</pre><form id="command" class="command"><input name="command" autocomplete="off" autocorrect="off" spellcheck="false" placeholder="Например: list" maxlength="300" required><button>Отправить</button></form><small>Команды имитируются, реального процесса нет.</small></div>';
 }else if(tab==="files"){
 const files=await api("/servers/"+selected+"/files");
 html+='<div class="panel"><h3>Файловый менеджер</h3>'+files.map(f=>'<form id="file-form" data-name="'+esc(f.name)+'"><label>'+esc(f.name)+'<textarea name="file" rows="12">'+esc(f.content)+'</textarea></label><button class="primary">Сохранить</button></form>').join("")+'</div>';
 }else{
 html+='<div class="panel"><h3>Конфигурация сервера</h3><div class="spec">Ядро и версия<b>'+esc(s.version)+'</b></div><div class="spec">Тариф<b>'+esc(s.plan.name)+'</b></div><div class="spec">CPU<b>'+s.plan.cpu+' vCPU</b></div><div class="spec">RAM<b>'+s.plan.ram+' GB</b></div><div class="spec">Виртуальный адрес<b>'+esc(s.address)+'</b></div><p class="muted">Параметры тарифа задаются при заказе. Настройки игрового мира доступны во вкладке «Файлы».</p>'+btn("Открыть файлы","tab","files")+'</div>';
 }html+="</div></div>";}
 }else{html=await extraPage();}
 if(g===generation){
  content.innerHTML=html;paintEditor();
  if(view==="dashboard"||view==="servers")content.setAttribute("data-live-list","");
  else content.removeAttribute("data-live-list");
  const c=$(".console");if(c)c.scrollTop=c.scrollHeight;
  if(view==="catalog"){syncCatalog(true);paintCapacity();refreshCapacity(g);}
   if(view==="detail"&&tab==="overview"&&$("[data-installation]"))refreshInstallation(selected,g);
  beginLive(g);
 }
}
async function pteroPage(s){
 const m=s.metrics, val=(x,suffix="")=>x==null?"—":esc(x)+suffix;
 const base="/servers/"+s.id+"/ptero";
 const tabs=[["overview","◈ Обзор"],["console","›_ Консоль"],["files","▧ Файлы"],["backups","▣ Резервные копии"],["schedules","◷ Расписания"],["addons","Дополнения"],["settings","⚙ Настройки"]];
 let html='<div class="row server-breadcrumb">'+btn("← Мои серверы","nav","servers")+'<span class="muted">Nexora / '+esc(s.name)+'</span></div><div class="server-hero" data-live-panel><div class="row between"><div><small>NEXORA · MINECRAFT</small><h2>'+esc(s.name)+'</h2><p class="muted">'+esc(s.address)+'</p></div><span data-live-status>'+status(s.state)+'</span></div><div class="row">'+btn("▶ Запуск","power","start","primary")+btn("↻ Рестарт","power","restart")+btn("■ Стоп","power","stop","danger")+btn("Обновить","refresh")+'<span class="live-connection" data-live-connection>● Подключение…</span></div><p data-live-error class="muted">'+esc(s.error||"")+'</p></div><div class="server-workspace"><div class="panel server-nav">'+tabs.map(([t,label])=>btn(label,"tab",t,tab===t?"active":"")).join("")+'</div><div class="server-content">';
 try{
 if(tab==="overview"){
 if(s.managed)html+='<div class="panel installation-panel" data-installation><h3>Подготовка сервера</h3><p class="muted" data-install-text>Проверяем состояние…</p></div><div class="panel"><h3>Аренда и соглашение</h3><p>До: '+date(s.expires_at)+'</p>'+btn("Установка и Minecraft EULA","eula")+btn("Продлить на 30 дней","renew")+btn("Удалить сервер","delete-managed","","danger")+'</div>';
 html+='<div class="grid">'+metric("CPU (100% = одно ядро)",'<span data-live-cpu>'+val(m.cpu,"%")+'</span>')+metric("RAM",'<span data-live-ram>'+val(m.ram_gb," ГБ")+'</span>')+metric("Диск",'<span data-live-disk>'+val(m.disk_gb," ГБ")+'</span>')+metric("Сеть RX / TX",'<span data-live-network>'+(m.network_rx==null?"—":val(Math.round(m.network_rx/1024)," КБ")+" / "+val(Math.round(m.network_tx/1024)," КБ"))+'</span>')+'</div><div class="panel"><h3>Лимиты контейнера</h3><div class="spec">RAM<b>'+val(s.plan.ram," ГБ")+'</b></div><div class="spec">CPU<b>'+val(s.plan.cpu,"%")+'</b></div><div class="spec">Диск<b>'+val(s.plan.disk," ГБ")+'</b></div><p class="muted">Счётчик игроков не предоставляет универсальный API Nexora. Значения 0 для CPU или пустые лимиты могут означать отсутствие лимита.</p></div>';
 }else if(tab==="console"){
 const logs=await api("/servers/"+s.id+"/console");
 html+='<div class="panel"><h3>Консоль сервера</h3><pre class="console" data-live-console>'+ansiHtml(logs.map(l=>l.message).join("\n")||"Подключение к серверу…")+'</pre><form id="command" class="command"><input name="command" autocomplete="off" autocorrect="off" spellcheck="false" required maxlength="300" placeholder="Введите команду сервера"><button>Отправить</button></form><small>Ответы поступают автоматически. При ошибке подключения обратитесь в поддержку.</small></div>';
 }else if(tab==="files"){
 const rows=await api(base+"/files?directory="+encodeURIComponent(pteroDir));
 html+='<div class="panel"><h3>Файлы</h3><form id="upload-form"><input type="file" name="upload" required><button type="submit">Загрузить файл</button></form><p class="muted">'+esc(pteroDir)+'</p><div class="row">'+(pteroDir!=="/"?btn("↑ Назад","ptero-up"):"")+btn("Новый файл","file-create")+btn("Новая папка","folder-create")+btn("Обновить","ptero-refresh")+'<select id="file-sort">'+[["name","Имя"],["size","Размер"],["type","Тип"],["date","Дата"]].map(([v,t])=>'<option value="'+v+'" '+(fileSort===v?'selected':'')+'>'+t+'</option>').join('')+'</select></div><div class="file-list">'+sortFiles(rows).map(f=>'<div class="file-entry"><div><b>'+(!f.is_file?"▧ ":"")+esc(f.name)+'</b><small>'+esc(f.is_file?f.size+' Б':'Папка')+' · '+esc(f.modified_at?new Date(f.modified_at).toLocaleString('ru-RU'):'—')+'</small></div><div class="row">'+(!f.is_symlink?((!f.is_file||((f.editable||/\.(json|yml|yaml|properties|toml|txt|log|cfg|conf|ini|xml|js|sh|md|csv)$/i.test(f.name))&&f.size<100000))?btn(f.is_file?"Редактировать":"Открыть",f.is_file?"ptero-file":"ptero-dir",f.name):"")+btn("Переименовать","file-rename",f.name)+btn("Удалить","file-delete",f.name,"danger")+(f.is_file&&/\.(zip|tar|tgz|gz|bz2|xz)$/i.test(f.name)?btn("Распаковать","file-unzip",f.name):""):"")+'</div></div>').join("")+'</div></div>';
 if(pteroFile){const f=await api(base+"/file?path="+encodeURIComponent(pteroFile));html+='<div class="panel file-editor-overlay"><h3>'+esc(f.path)+'</h3><form id="ptero-edit"><div class="code-editor"><pre id="line-numbers" aria-hidden="true"></pre><div class="code-layer"><pre id="code-highlight" aria-hidden="true"></pre><textarea id="code-input" name="content" spellcheck="false" wrap="off" maxlength="100000">'+esc(f.content)+'</textarea></div></div><div class="row">'+btn("Закрыть","ptero-close-file")+'<button type="submit" class="primary">Сохранить</button></div></form></div>';}
 }else if(tab==="backups"){
 let rows;try{rows=await api(base+"/backups");}catch(e){if(e.status!==409)throw e;return html+'<div class="panel"><h3>Восстановление выполняется</h3><p>Дождитесь завершения операции.</p>'+btn("Проверить состояние","ptero-refresh")+'</div></div></div>'; }
 if(s.managed){const policy=await api("/servers/"+s.id+"/backup-policy");html+='<div class="panel"><h3>Автоматические копии</h3><form id="backup-policy"><label><input type="checkbox" name="enabled" '+(policy.enabled?"checked":"")+'> Включить</label><label>Интервал (часов)<input type="number" name="hours" min="6" max="168" value="'+esc(policy.hours)+'"></label><button>Сохранить</button></form></div>';}
 html+='<div class="panel"><h3>Резервные копии</h3><form id="ptero-backup"><label>Название<input name="name" required maxlength="80" placeholder="Например, перед обновлением"></label><button type="submit" class="primary">Создать резервную копию</button></form><div class="file-list">'+rows.map(b=>'<div class="spec"><span>'+esc(b.name||b.uuid)+'</span><small>'+esc(b.completed_at?(b.is_successful?"Готова":"Ошибка"):"Создаётся")+'</small>'+(b.completed_at&&b.is_successful?btn("Восстановить","restore-backup",b.uuid):"")+(!b.is_locked?btn("Удалить","delete-backup",b.uuid):"")+'</div>').join("")+'</div><p class="muted">Перед восстановлением остановите сервер.</p>'+btn("Обновить список","ptero-refresh")+'</div>';
 }else if(tab==="addons"){
 html+='<div class="panel"><h3>Каталог Modrinth</h3><form id="addon-search"><input name="q" placeholder="Название дополнения"><button>Поиск</button></form><div id="addon-results"></div></div>';
 }else if(tab==="schedules"){
 const rows=await api(base+"/schedules");
 html+='<div class="panel"><h3>Расписания</h3>'+rows.map(r=>'<div class="spec"><span>'+esc(r.name)+'</span><small>'+esc(r.is_active?"Активно":"Выключено")+'</small></div>').join("")+(!rows.length?'<p class="muted">Расписаний пока нет.</p>':"")+'<p class="muted">Создание и редактирование расписаний — в Nexora.</p></div>';
 }else{
 html+='<div class="panel"><h3>Настройки Minecraft</h3><p>Ядро и версия: '+esc(s.version)+'</p>'+btn("Настроить server.properties","open-properties")+'</div>';
 }
 }catch(err){html+='<div class="panel"><h3>Раздел недоступен</h3><p class="muted">'+esc(err.message)+'</p>'+btn("Повторить","ptero-refresh")+'</div>';}
 return html+"</div></div>";
}
function pteroPath(name){return pteroDir.replace(/\/$/,"")+"/"+name;}
async function localPage(s){
 const m=s.metrics, value=(x,suffix="")=>x==null?"—":esc(x)+suffix;
 let html='<div class="row server-breadcrumb">'+btn("← Мои серверы","nav","servers")+'<span class="muted">Minecraft / Локальный сервер</span></div><div class="server-hero" data-live-panel><div class="row between"><div><small>РЕАЛЬНЫЙ ЛОКАЛЬНЫЙ СЕРВЕР</small><h2>'+esc(s.name)+'</h2><p class="muted">'+esc(s.version)+' · '+esc(s.address)+'</p></div>'+'<span data-live-status>'+status(s.state)+'</span></div><div class="row">'+btn("▶ Запуск","power","start","primary")+btn("↻ Рестарт","power","restart")+btn("■ Стоп","power","stop","danger")+btn("Обновить","refresh")+'<span class="live-connection" data-live-connection>● Подключение…</span></div></div><div class="server-workspace"><div class="panel server-nav">'+[["overview","◈ Обзор"],["console","›_ Консоль"],["files","▧ Файлы"],["addons","Дополнения"],["settings","⚙ Настройки"]].map(([t,label])=>btn(label,"tab",t,tab===t?"active":"")).join("")+'</div><div class="server-content">';
 if(tab==="overview"){
 html+='<div class="grid">'+metric("Игроки",'<span data-live-players>'+(m.players==null?"—":value(m.players)+" / "+value(m.max_players))+'</span>')+'<div class="panel metric"><small>CPU процесса</small><strong data-live-cpu>'+value(m.cpu,"%")+'</strong><div class="bar"><i data-live-cpu-bar style="width:'+Math.max(0,Math.min(m.cpu??0,100))+'%"></i></div></div>'+metric("RAM процесса",'<span data-live-ram>'+value(m.ram_gb," ГБ")+'</span>')+'</div><div class="panel"><h3>Локальная лаборатория</h3><p>Java запускается на этом компьютере с лимитом кучи 2 ГБ. Сервер доступен только на localhost. Аренда и оплата не требуются.</p>'+'<p class="muted" data-live-external '+(s.state==="external"?"":"hidden")+'>Порт уже занят. Введите stop в исходной консоли, затем запустите сервер здесь.</p>' +'</div>';
 }else if(tab==="console"){
 const logs=await api("/servers/"+s.id+"/console");
 html+='<div class="panel"><h3>Консоль Java</h3><pre class="console" data-live-console>'+esc(logs.map(l=>l.message).join("\n")||"Пока нет событий. Запустите сервер из Nexora.")+'</pre><form id="command" class="command"><input name="command" autocomplete="off" autocorrect="off" spellcheck="false" placeholder="Например: list" maxlength="300" required><button>Отправить</button></form><small>Лог обновляется автоматически. Если прокрутить вверх, текущая позиция сохранится.</small></div>';
 }else if(tab==="files"){
 const files=await api("/servers/"+s.id+"/files");
 html+='<div class="panel"><h3>Файлы Paper</h3><p class="muted">Только чтение. Настройки изменяются вручную при остановленном сервере.</p>'+files.map(f=>'<label>'+esc(f.name)+'<textarea readonly rows="16">'+esc(f.content)+'</textarea></label>').join("")+'</div>';
 }else{
 html+='<div class="panel"><h3>Конфигурация</h3><div class="spec">Ядро<b>Paper 1.21.4</b></div><div class="spec">Куча Java<b>2 ГБ</b></div><div class="spec">Адрес<b>'+esc(s.address)+'</b></div><p class="muted">Путь к серверу и Java задаются в .env на компьютере владельца. Заказы из каталога не запускают реальные процессы.</p></div>';
 }
 return html+"</div></div>";
}
async function go(v){view=v;message("");if(v==="detail"&&selected)history.replaceState(null,"","#server="+selected+"&tab="+tab);else if(v==="checkout"&&checkout)history.replaceState(null,"","#checkout="+checkout);else if(v!=="auth")history.replaceState(null,"",location.pathname+location.search);await render()}
document.addEventListener("click",async e=>{
 const b=e.target.closest("button");if(!b||b.type==="submit"&&!b.dataset.act&&!b.dataset.view)return;
 if(!b.dataset.act&&!b.dataset.view)return;
 e.preventDefault();const a=b.dataset.act,id=b.dataset.id;b.disabled=true;
 try{
 if(b.dataset.view)await go(b.dataset.view);
 else if(a==="nav")await go(id);
 else if(a==="choose"){if(user&&!planAvailable(id))throw Error("Тариф недоступен");$('[name=plan_id]').value=id;syncCatalog();$("#order-form").scrollIntoView({behavior:"smooth"});}
 else if(a==="server"){selected=id;tab="overview";pteroDir="/";pteroFile=null;await go("detail");}
 else if(a==="tab"){tab=id;pteroFile=null;await go("detail");}
 else if(a==="checkout"){checkout=id;await go("checkout");}
 else if(a==="simulate"){const promo=$("#checkout-promo input");if(promo&&promo.value.trim().toUpperCase()!==promo.dataset.applied){message("Сначала проверьте введённый промокод или очистите поле.",true);return;}const s=await api("/orders/"+id+"/simulate","POST");selected=s.id;tab="overview";await go("detail");message(s.simulation?"Виртуальный сервер создан.":"Сервер создан.");}
 else if(a==="cancel"){await api("/orders/"+id+"/cancel","POST");await render();}
 else if(a==="remove-promo"){await api("/orders/"+checkout+"/promo","PUT",{code:""});await render();message("Промокод удалён. Стоимость восстановлена.");}
 else if(a==="restore-backup"){if(!restoreBusy.has(selected)&&confirm("Восстановить файлы из копии?")){const sid=selected;restoreBusy.add(sid);try{await api("/servers/"+sid+"/backups/"+id+"/restore","POST");message("Восстановление запущено. Ожидаем завершения…");for(let i=0;i<60;i++){await new Promise(r=>setTimeout(r,2000));try{await api("/servers/"+sid+"/ptero/backups");if(selected===sid&&tab==="backups")await render();message("Список копий снова доступен. Проверьте восстановленные файлы.");break;}catch(e){if(e.status!==409)throw e;if(i===59)message("Восстановление ещё не подтверждено. Проверьте позже.");}}}finally{restoreBusy.delete(sid);}}}
 else if(a==="delete-backup"){if(confirm("Удалить резервную копию?")){await api("/servers/"+selected+"/backups/"+id,"DELETE");await render();}}
 else if(a==="addon-versions"){const sid=selected;const rows=await api("/servers/"+sid+"/addons/"+encodeURIComponent(id)+"/versions");if(selected!==sid)return;$("#addon-results").innerHTML=rows.map(x=>'<div class="spec"><div>'+esc(x.name)+'<small> '+esc(x.game_versions.join(", "))+' · '+esc(x.loaders.join(", "))+'</small></div>'+btn("Установить","addon-install",x.id)+'</div>').join("");}
 else if(a==="addon-install"){if(confirm("Установить дополнение? Сервер должен быть остановлен.")){const r=await api("/servers/"+selected+"/addons/install","POST",{version_id:id});message("Установлено: "+r.installed);}}
 else if(a==="eula"){showEula();}
 else if(a==="delete-managed"){if(confirm("Удалить сервер и все его файлы без возможности восстановления?")){await api("/servers/"+selected,"DELETE");await go("servers");}}
 else if(a==="open-properties"){tab="files";pteroDir="/";pteroFile="/server.properties";await go("detail");}
 else if(["file-create","folder-create","file-rename","file-delete","file-unzip"].includes(a)){
 if(fileBusy)return;fileBusy=true;try{const sid=selected,dir=pteroDir;let name=id,new_name="",action=({"file-create":"create-file","folder-create":"create-folder","file-rename":"rename","file-delete":"delete","file-unzip":"unzip"})[a];
 if(action.startsWith("create")){name=prompt("Имя нового объекта");if(!name)return;}
 if(action==="rename"){new_name=prompt("Новое имя",name);if(!new_name||new_name===name)return;}
 if(action==="delete"&&!confirm("Удалить "+name+" без возможности восстановления?"))return;
 if(action==="unzip"&&!confirm("Распаковать архив в текущую папку? Файлы могут быть перезаписаны."))return;
 await api("/servers/"+sid+"/ptero/file-action","POST",{directory:dir,name,new_name,action});if(selected===sid&&tab==="files"){pteroFile=null;await render();}message("Операция выполнена.");}finally{fileBusy=false;}}
 else if(a==="ptero-dir"){pteroDir=pteroPath(id);pteroFile=null;await render();}
 else if(a==="ptero-up"){pteroDir=pteroDir.split("/").slice(0,-1).join("/")||"/";pteroFile=null;await render();}
 else if(a==="ptero-file"){pteroFile=pteroPath(id);await render();}
 else if(a==="ptero-close-file"){pteroFile=null;await render();}
 else if(a==="ptero-refresh"){await render();}
 else if(a==="refresh"){if(live?.kind==="detail"){beginLive(generation);}else await render();}
 else if(a==="power"){if(powerBusy)return;powerBusy=true;const sid=selected,g=generation;const result=await api("/servers/"+sid+"/power","POST",{action:id});if(g===generation&&selected===sid){if(result.eula_required||result.installation_pending){showEula(true,id);return;}if(result.simulation===false&&live?.kind==="detail"){updateLiveServer(result);beginLive(generation);}else await render();}}
 else if(await extraAction(a,id)){}
 else if(a==="renew"){await api("/servers/"+selected+"/renew","POST",{request_id:crypto.randomUUID()});message("Срок продлён на 30 дней, без списаний");await render();}
 }catch(err){message(err.message,true)}finally{if(a==="power")setTimeout(()=>powerBusy=false,5000);b.disabled=false;if(view==="catalog"&&$("#create"))paintCapacity();}
});
document.addEventListener("submit",async e=>{
 e.preventDefault();const f=e.target;if(f.dataset.submitting)return;f.dataset.submitting="1";const d=Object.fromEntries(new FormData(f));const b=f.querySelector('button[type="submit"]')||f.querySelector("button");b.disabled=true;
 try{
 if(f.id==="create"){f.dataset.submitting="1";if(!user){await go("auth");message("Войдите, чтобы создать заказ.");return;}if(!planAvailable(d.plan_id))throw Error("Тариф недоступен");const o=await api("/orders","POST",{name:d.name,plan_id:d.plan_id,version:d.version});checkout=o.id;await go("checkout");message("Заказ создан. При желании проверьте промокод.");}
 if(f.id==="checkout-promo"){const o=await api("/orders/"+checkout+"/promo","PUT",{code:d.code});await render();message(o.promo?"Промокод "+o.promo+" применён. Скидка: "+money(o.base_price-o.price):"Промокод удалён.");}
 if(f.id==="upload-form"){const file=d.upload;if(file.size>20*1024*1024)throw Error("Лимит 20 МиБ");const r=await fetch("/api/servers/"+selected+"/upload?path="+encodeURIComponent(pteroPath(file.name)),{method:"PUT",body:file});if(!r.ok)throw Error("Загрузка не удалась: "+r.status);await render();message("Файл загружен.");}
 if(f.id==="ptero-edit"){await api("/servers/"+selected+"/ptero/file","PUT",{path:pteroFile,content:d.content});message("Файл сохранён.");}
 if(f.id==="addon-search"){const rows=await api("/servers/"+selected+"/addons?q="+encodeURIComponent(d.q));$("#addon-results").innerHTML=rows.map(x=>'<div class="spec"><div><b>'+esc(x.title)+'</b><p>'+esc(x.description)+'</p></div><small>'+esc(x.project_type)+'</small>'+btn("Версии","addon-versions",x.project_id)+'</div>').join("");}
 if(f.id==="backup-policy"){await api("/servers/"+selected+"/backup-policy","PUT",{enabled:!!d.enabled,hours:Number(d.hours)});message("Расписание сохранено.");}
 if(f.id==="ptero-backup"){await api("/servers/"+selected+"/ptero/backups","POST",d);await render();message("Создание резервной копии запрошено.");}
 if(f.id==="command"){const sid=selected,g=generation;const r=await api("/servers/"+sid+"/console","POST",d);if(g===generation&&selected===sid){if(live?.kind==="detail"&&f.isConnected){const input=f.querySelector("input");if(input.value===d.command)input.value="";scheduleLive(live,0);}else await render();message(r.message);}}
 await extraSubmit(f,d);
 if(f.id==="file-form"){await api("/servers/"+selected+"/files/"+encodeURIComponent(f.dataset.name),"PUT",{content:d.file});message("Виртуальный файл сохранён.");}
 }catch(err){message(err.message,true)}finally{delete f.dataset.submitting;b.disabled=false;if(view==="catalog"&&$("#create"))paintCapacity();}
});
function authPage(){
 const ref=new URLSearchParams(location.search).get("ref")||"";
 return '<div class="auth-layout"><div class="hero"><h2>Свой мир начинается здесь</h2><p>Единый аккаунт Nexora для сайта и Telegram. Управляйте игровыми серверами и обращениями из одного кабинета.</p></div><div class="panel"><div class="tabs">'+btn("Вход","authmode","login",authMode==="login"?"active":"")+btn("Регистрация","authmode","register",authMode==="register"?"active":"")+btn("Telegram","authmode","telegram",authMode==="telegram"?"active":"")+'</div><form id="auth-form"><input type="hidden" name="ref" value="'+esc(ref)+'">'+(authMode==="telegram"?'<p>Откройте бота и нажмите «Привязать аккаунт». Если он уже привязан, используйте команду /login. Введите Telegram ID и шестизначный код Nexora. Не вводите коды входа самого Telegram.</p><label>Telegram ID<input name="telegram_id" required inputmode="numeric" pattern="[0-9]+" placeholder="ID из сообщения бота"></label><label>Код Nexora<input name="code" required inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="one-time-code"></label>'+botLink():'<label>Email<input type="email" name="email" required></label><label>Пароль (от 10 символов)<input type="password" name="password" minlength="10" maxlength="128" required autocomplete="'+(authMode==="register"?"new-password":"current-password")+'"></label>')+'<button class="primary">'+(authMode==="register"?"Создать аккаунт":"Войти")+'</button></form></div></div>';
}
function botLink(){return /^[A-Za-z0-9_]{5,32}$/.test(config.bot_username||"")?'<p><a href="https://t.me/'+esc(config.bot_username)+'" target="_blank" rel="noopener noreferrer">Открыть бота</a></p>':'<p class="muted">Укажите BOT_USERNAME в .env, чтобы появилась ссылка на бота.</p>'}
async function boot(){
 config=await api("/config");
 if(location.pathname==="/mini"&&location.protocol==="https:"&&!window.Telegram?.WebApp){
   await new Promise(resolve=>{
     const script=document.createElement("script");script.src="https://telegram.org/js/telegram-web-app.js";
     const timer=setTimeout(resolve,5000);script.onload=script.onerror=()=>{clearTimeout(timer);resolve();};
     document.head.append(script);
   });
 }
 const tg=location.pathname==="/mini"?window.Telegram?.WebApp:null;
 let loginError="";
 if(tg){tg.ready();tg.expand();}
 if(tg?.initData){
   try{await api("/auth/miniapp","POST",{init_data:tg.initData});
      try{user=await api("/auth/me");}catch(e){if(e.status===401)throw Error("Браузер не сохранил сессию Nexora. Закройте и снова откройте Mini App.");throw e;}}
   catch(e){loginError=e.message;user=null;}
 }else{try{user=await api("/auth/me")}catch{}}
 if(location.pathname==="/mini"&&user)view="servers";
 if(loginError)message(loginError,true);
 const hash=location.hash;
 const direct=/^#server=([a-f0-9]{32})(?:&tab=(files|console|overview|settings|backups|schedules|addons))?$/.exec(hash);
 if(direct){selected=direct[1];tab=direct[2]||"overview";view=user?"detail":"auth";await render();return;}
 if(/^#checkout=[a-f0-9]{32}$/.test(hash)){checkout=hash.slice(10);view=user?"checkout":"auth";}
 else if(!user)view="auth";
 await render();
}
async function extraPage(){
 if(view==="checkout"){
 const o=await api("/orders/"+checkout);
 const pending=o.status==="pending";
 const promo=o.promo||"";
 return '<div class="checkout-grid"><div class="panel"><h2>Подтверждение заказа</h2><div class="spec">Сервер<b>'+esc(o.name)+'</b></div><div class="spec">Версия<b>'+esc(o.version)+'</b></div><div class="spec">Исходная стоимость<b>'+money(o.base_price)+'</b></div><div class="spec">Скидка<b class="discount-value">− '+money(o.base_price-o.price)+'</b></div><div class="price">'+money(o.price)+'</div>'+status(o.status)+'</div><div class="panel checkout-payment"><h3>Подтверждение</h3><p class="muted">Платежи отключены: подтверждение не списывает деньги.</p>'+(pending?'<form id="checkout-promo"><label for="checkout-code">Промокод (необязательно)</label><div class="promo-row"><input id="checkout-code" name="code" maxlength="40" placeholder="Введите промокод" autocomplete="off" value="'+esc(promo)+'" data-applied="'+esc(promo)+'"><button type="submit">Проверить</button></div></form>':'')+(promo?'<div class="promo-applied"><span>✓ Применён: '+esc(promo)+'</span>'+(pending?btn("Удалить","remove-promo"):"")+'</div>':"")+(pending?'<div class="checkout-total"><span>Итого</span><strong>'+money(o.price)+'</strong></div>'+btn("Подтвердить заказ","simulate",o.id,"primary checkout-confirm")+btn("Отменить заказ","cancel",o.id,"checkout-cancel"):"")+'</div></div>';
 }
 if(view==="mobile"){
 const linked=!!user.telegram_id;
 return '<div class="hero mobile-hero"><div class="mobile-symbol" aria-hidden="true">▯</div><div><h2>Ваши серверы всегда под рукой</h2><p>Управляйте серверами с телефона через Telegram: запускайте, останавливайте, перезапускайте и отправляйте команды в консоль.</p><div class="row">'+(linked?'<span class="status">● Telegram привязан</span>':btn("Привязать Telegram","nav","profile","primary"))+'</div>'+botLink()+'</div></div><div class="panel"><h3>Как это работает</h3><ol class="mobile-steps"><li>Откройте бота Nexora в Telegram.</li><li>Если аккаунт ещё не связан, нажмите «Привязать аккаунт» и введите ID и код в профиле сайта.</li><li>В боте выберите «Мои серверы» и нужный сервер.</li></ol><p class="muted">Сайт остаётся основным способом оформления заказа. Локальные веб-ссылки открываются только на компьютере с запущенным Nexora; команды бота работают с телефона, пока бот и сайт запущены на компьютере.</p></div>';
 }
 if(view==="profile")return '<div class="grid"><div class="panel"><h3>Ваш аккаунт</h3><p>'+esc(user.email||"Вход через Telegram")+'</p><small>Telegram: '+esc(user.telegram_id||"не привязан")+'</small></div><div class="panel"><h3>Привязка Telegram</h3><p class="muted">В боте нажмите «Привязать аккаунт» и вставьте одноразовый код сюда. Код действует 5 минут.</p>'+botLink()+(!user.telegram_id?'<form id="link"><label>Telegram ID<input name="telegram_id" required inputmode="numeric" pattern="[0-9]+" placeholder="ID из сообщения бота"></label><label>Код Nexora<input required name="code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="one-time-code"></label><button class="primary">Привязать</button></form>':'<p class="status">Аккаунт связан</p>')+'</div></div>';
 if(view==="referrals"){
 const r=await api("/referrals");
 return '<div class="hero"><h2>Приглашайте друзей</h2><p>Регистрации по вашей персональной ссылке учитываются автоматически. Вознаграждения не начисляются.</p></div><div class="grid">'+metric("Регистрации",r.registrations)+metric("Исполненные заказы",r.simulated_orders)+'</div><div class="panel"><h3>Ваша ссылка (локальная)</h3><input readonly value="'+esc(location.origin+"/?ref="+r.code)+'"><p class="muted">Код: '+esc(r.code)+'</p></div>';
 }
 if(view==="support"){
 const rows=await api("/tickets");
 return '<div class="grid"><div class="panel"><h3>Новое обращение</h3><form id="ticket-create"><label>Тема<input name="subject" required maxlength="120"></label><label>Сообщение<textarea name="body" rows="5" required maxlength="3000"></textarea></label><button class="primary">Отправить</button></form></div><div class="panel"><h3>Обращения</h3>'+rows.map(t=>'<div class="spec">'+esc(t.subject)+' '+btn(t.status==="open"?"Открыть":"Просмотреть","ticket",t.id)+'</div>').join("")+(!rows.length?'<p class="empty">Обращений нет</p>':'')+'</div></div>';
 }
 if(view==="ticket"){
 const t=await api("/tickets/"+ticket);
 return '<div class="panel"><div class="row between"><h2>'+esc(t.subject)+'</h2><small>'+esc(t.status)+'</small></div><div class="thread">'+t.replies.map(r=>'<div class="reply"><small>'+ (r.role==="admin"?"Поддержка":"Клиент")+' · '+date(r.created_at)+'</small><p>'+esc(r.body)+'</p></div>').join("")+'</div>'+(t.status==="open"?'<form id="reply"><label>Ответ<textarea name="body" required maxlength="3000"></textarea></label><button class="primary">Ответить</button></form><br>'+btn("Закрыть обращение","close-ticket",t.id):"")+'</div>';
 }
 if(view==="admin"&&location.protocol==="https:"){return "<p>Администрирование доступно локально.</p>";}
 if(view==="admin"){
 const a=await api("/admin");
 return '<div class="grid">'+metric("Пользователи (до 200)",a.users.length)+metric("Сумма заказов",money(a.total))+metric("Открытые обращения",a.tickets)+'</div><div class="grid"><div class="panel"><h3>Создать промокод</h3><form id="promo"><label>Код<input name="code" required></label><label>Скидка, %<input type="number" min="1" max="90" name="percent" required></label><label>Лимит применений<input type="number" min="1" max="10000" name="max_uses" required></label><button class="primary">Создать</button></form></div><div class="panel"><h3>Промокоды</h3>'+a.promos.map(p=>'<div class="spec">'+esc(p.code)+' · '+p.percent+'% · '+p.uses+'/'+p.max_uses+btn(p.active?"Отключить":"Включить","toggle-promo",p.code+":"+(!p.active))+'</div>').join("")+'</div></div><div class="panel table"><h3>Пользователи</h3><table><thead><tr><th>Email</th><th>Telegram ID</th><th>Роль</th></tr></thead><tbody>'+a.users.map(u=>'<tr><td>'+esc(u.email||"—")+'</td><td>'+esc(u.telegram_id||"—")+'</td><td>'+esc(u.role)+'</td></tr>').join("")+'</tbody></table></div><br><div class="panel table"><h3>Заказы</h3><table><thead><tr><th>Сервер</th><th>Сумма</th><th>Статус</th></tr></thead><tbody>'+a.orders.map(o=>'<tr><td>'+esc(o.name)+'</td><td>'+money(o.price)+'</td><td>'+status(o.status)+'</td></tr>').join("")+'</tbody></table></div>';
 }
 return '<div class="panel"><h2>О проекте</h2><p>Nexora — проект панели управления хостингом. Платежи отключены. Без подключения инфраструктуры серверы и их показатели виртуальные. Не размещайте реальные персональные данные.</p><h3>Частые вопросы</h3><details open><summary>Как создать сервер?</summary><p>Выберите тариф, создайте заказ и подтвердите заказ.</p></details><details><summary>Как связать сайт и Telegram?</summary><p>В профиле используйте одноразовый код, полученный в нашем боте. Не отправляйте пароль или коды входа Telegram.</p></details><details><summary>Как получить помощь?</summary><p>Создайте обращение в разделе поддержки, администратор сможет ответить.</p></details><details><summary>Как удалить данные?</summary><p>В локальной установке данные можно сбросить удалением базы только после остановки сервиса.</p></details><p class="muted">Проект предназначен для локальной разработки и ознакомления, не для коммерческой эксплуатации.</p></div>';
}
async function extraAction(a,id){
 if(a==="authmode"){authMode=id;await go("auth");return true;}
 if(a==="logout"){await api("/auth/logout","POST");user=null;checkout=null;selected=null;history.replaceState(null,"",location.pathname+location.search);await go("auth");return true;}
 if(a==="ticket"){ticket=id;await go("ticket");return true;}
 if(a==="close-ticket"){await api("/tickets/"+id+"/close","POST");await render();return true;}
 if(a==="toggle-promo"){const [code,active]=id.split(":");await api("/admin/promos/"+code,"POST",{active:active==="true"});await render();return true;}
 return false;
}
async function extraSubmit(f,d){
 if(f.id==="auth-form"){user=await api("/auth/"+authMode,"POST",d);await go(checkout?"checkout":selected?"detail":"dashboard")}
 if(f.id==="link"){user=await api("/auth/link","POST",d);await render();message("Telegram привязан.")}
 if(f.id==="ticket-create"){const r=await api("/tickets","POST",d);ticket=r.id;await go("ticket")}
 if(f.id==="reply"){await api("/tickets/"+ticket+"/reply","POST",d);await render()}
 if(f.id==="promo"){await api("/admin/promos","POST",{...d,percent:Number(d.percent),max_uses:Number(d.max_uses)});await render();message("Промокод создан.")}
}
document.addEventListener("click",e=>{
 const more=e.target.closest("#mobile-more");
 if(more){const open=document.body.classList.toggle("mobile-menu-open");more.setAttribute("aria-expanded",String(open));}
 else if(e.target.closest("button[data-view]")){document.body.classList.remove("mobile-menu-open");$("#mobile-more")?.setAttribute("aria-expanded","false");}
});
document.addEventListener("keydown",e=>{
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="s"&&$("#ptero-edit")){e.preventDefault();$("#ptero-edit").requestSubmit();}
});
boot().catch(err=>message(err.message,true));


function installationText(s){
 if(s.retrying)return "Ожидаем доступности файлов сервера…";
 const labels={installing:"Установка ядра и зависимостей",install_failed:"Ядро отсутствует или установка завершилась ошибкой. Проверьте сеть и повторите установку.",unavailable:"Нет связи с инфраструктурой",unknown:"Ожидаем подтверждения состояния",starting:"Сервер запускается",stopping:"Сервер останавливается",suspended:"Сервер приостановлен"};
 return labels[s.state]||(s.eula_accepted===false?"Требуется принятие Minecraft EULA":s.eula_accepted===true?(s.state==="online"?"Сервер запущен":"Установка завершена, EULA принята"):"Проверяем готовность");
}
async function refreshInstallation(sid,g){
 try{
  const s=await api("/servers/"+sid+"/installation");
  if(g!==generation||selected!==sid)return;
  setLiveText("[data-install-text]",installationText(s));
 }catch(e){if(g===generation)setLiveText("[data-install-text]",e.message);}
 if(g===generation&&selected===sid&&$("[data-installation]"))setTimeout(()=>refreshInstallation(sid,g),4000);
}
function showEula(autoStart=false,action="start"){
 const sid=selected;
 if(document.querySelector(".installation-dialog"))return;
 const dialog=document.createElement("dialog");
 dialog.className="eula-dialog installation-dialog";
 dialog.innerHTML='<small>NEXORA / INSTALLATION</small><h2>Подготовка сервера</h2><div class="install-track"><i></i></div><p data-result role="status">Проверяем состояние…</p><div data-consent hidden><p>Для запуска ознакомьтесь с <a href="https://www.minecraft.net/en-us/eula" target="_blank" rel="noopener noreferrer">Minecraft EULA</a>.</p><button type="button" class="primary" data-accept>Принимаю и запускаю</button></div><div class="row"><button type="button" data-retry hidden>Повторить запуск</button><button type="button" data-dismiss>Закрыть</button></div>';
 document.body.append(dialog);
 const r=dialog.querySelector("[data-result]"), consent=dialog.querySelector("[data-consent]"), b=dialog.querySelector("[data-accept]");
 const retry=dialog.querySelector("[data-retry]");
  let timer,busy=false,failures=0;
  let reinstallNeeded=false;
  retry.onclick=async()=>{if(busy)return;if(reinstallNeeded){if(!confirm("Повторная установка может изменить файлы сервера. Продолжить?"))return;busy=true;retry.disabled=true;try{await api("/servers/"+sid+"/reinstall","POST");r.textContent="Установка запрошена";retry.hidden=true;}catch(e){r.textContent=e.message;}finally{busy=false;retry.disabled=false;}return;}busy=true;retry.disabled=true;try{const result=await api("/servers/"+sid+"/power","POST",{action});if(result.eula_required||result.installation_pending)return;autoStart=false;dialog.close();}catch(e){r.textContent=e.message;}finally{busy=false;retry.disabled=false;}};
 dialog.addEventListener("close",()=>{clearTimeout(timer);dialog.remove();});
 dialog.querySelector("[data-dismiss]").onclick=()=>dialog.close();
 async function poll(){
  if(!dialog.open)return;
  if(busy){timer=setTimeout(poll,3000);return;}
  try{
   const s=await api("/servers/"+sid+"/installation");
   if(!dialog.open)return;
   r.textContent=installationText(s);
   reinstallNeeded=s.state==="install_failed";retry.textContent=reinstallNeeded?"Повторить установку":"Повторить запуск";
   retry.hidden=!(reinstallNeeded||(s.eula_accepted===true&&s.state==="offline"));
   if(autoStart&&s.eula_accepted===true&&["offline","online"].includes(s.state)){autoStart=false;await retry.onclick();if(!dialog.open)return;}
    consent.hidden=!(s.eula_accepted===false&&["offline","online"].includes(s.state));
   dialog.classList.toggle("install-wait",["installing","starting","unknown"].includes(s.state));
  }catch(e){retry.hidden=true;failures++;r.textContent=failures<3?"Ожидаем ответа инфраструктуры…":e.message;consent.hidden=true;}
  if(dialog.open)timer=setTimeout(poll,3000);
 }
 b.onclick=async()=>{
  if(busy)return;
  busy=true;b.disabled=true;
  try{await api("/servers/"+sid+"/eula","POST");autoStart=false;dialog.close();if(selected===sid&&view==="detail")await render();}
  catch(e){r.textContent=e.message;}
  finally{busy=false;b.disabled=false;}
 };
 dialog.showModal();poll();
}
