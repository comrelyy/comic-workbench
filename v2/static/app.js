/* AI 工作台 v2 前端：原生 JS，接 /api/*。 */
'use strict';
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pref = {get(k,d){ try{ const v=localStorage.getItem('wb_'+k); return v===null?d:JSON.parse(v);}catch(e){return d;} },
              set(k,v){ try{ localStorage.setItem('wb_'+k, JSON.stringify(v)); }catch(e){} }};

async function api(path, body, method){
  const opt = body===undefined && method!=='POST' ? {} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body||{})};
  const r = await fetch(path, opt);
  let d = {};
  try{ d = await r.json(); }catch(e){}
  if(!r.ok || d.error){ throw new Error(d.error || ('HTTP '+r.status)); }
  return d;
}
async function act(fn, okMsg){ try{ const r = await fn(); if(okMsg) toast(okMsg); return r; }catch(e){ toast('✗ '+e.message, 5000); throw e; } }
function toast(t, ms){ const el=$('toast'); el.textContent=t; el.classList.add('show'); clearTimeout(toast.t); toast.t=setTimeout(()=>el.classList.remove('show'), ms||2800); }
function modal(html){ $('dlg').innerHTML=html; $('modal').classList.add('show'); }
function closeModal(){ $('modal').classList.remove('show'); }
$('modal').addEventListener('click', e=>{ if(e.target.id==='modal') closeModal(); });
const debounce = (f, ms) => { let t; return (...a)=>{ clearTimeout(t); t=setTimeout(()=>f(...a), ms); }; };
const fileB64 = f => new Promise((res,rej)=>{ const r=new FileReader(); r.onload=()=>res(r.result); r.onerror=rej; r.readAsDataURL(f); });
const fmtSec = s => { s=Math.max(0,Math.round(s||0)); return s<60? s+' 秒' : s<3600? Math.floor(s/60)+' 分 '+String(s%60).padStart(2,'0')+' 秒' : Math.floor(s/3600)+' 小时 '+Math.floor(s%3600/60)+' 分'; };
const pad2 = v => v ? String(v).padStart(2,'0') : '';

const S = {state:null, works:[], work:null, chap:null, chars:[], byId:{}, jobs:[], jobMap:{}, prevStatus:null, ep:null, epNo:null, styles:[]};
const W = () => S.works.find(w=>w.id===S.work);
const chapName = id => ((W()||{}).chapters||[]).find(c=>c.id===id)?.name || id;
const workChars = () => S.chars.filter(c=>c.project===S.work);
const outfitOf = (c, oid) => (c.outfits||[]).find(o=>String(o.id)===String(oid)) || (c.outfits||[])[0] || {id:'',zh:'（未设置服装）',line:''};
const outfitShort = o => /^\d+$/.test(String(o.id)) ? o.id+' 号' : (o.zh||'').split('（')[0];
const outfitLabel = o => (/^\d+$/.test(String(o.id)) ? o.id+' 号 · ' : '') + (o.zh||'');
const REF_OPTS = [['auto','跟随角色设置'],['face','脸部截图'],['bust','形象卡半身（整张）'],['front','形象卡全身（整张）'],['profile','形象卡侧脸（整张）'],['mother','母图（整张）'],['none','不用参考图']];

/* ================================================================ 导航 */
function switchTab(name){
  document.querySelectorAll('nav button[data-tab]').forEach(b=>b.classList.toggle('active', b.dataset.tab===name));
  document.querySelectorAll('.tab').forEach(t=>t.classList.toggle('active', t.id==='tab-'+name));
  pref.set('tab', name); window.scrollTo(0,0);
  ({gen:refreshPreview, story:loadEps, library:renderLib, tasks:renderTasks, files:()=>loadFilesSub(), settings:loadSettings}[name]||(()=>{}))();
}
function setSeg(group, sub){
  document.querySelectorAll(`[data-seg="${group}"] button`).forEach(b=>b.classList.toggle('on', b.dataset.sub===sub));
  document.querySelectorAll(`#tab-${group} > .sub`).forEach(s=>s.classList.toggle('on', s.id===group+'-'+sub));
  pref.set('seg_'+group, sub);
  if(group==='files') loadFilesSub();
  if(group==='gen' && sub==='free') refreshFree();
  if(group==='gen' && sub==='batch') parseBatch();
}
document.querySelectorAll('nav button[data-tab]').forEach(b=>b.onclick=()=>switchTab(b.dataset.tab));
document.querySelectorAll('[data-seg] button').forEach(b=>b.onclick=()=>setSeg(b.parentElement.dataset.seg, b.dataset.sub));
const curSeg = g => pref.get('seg_'+g, document.querySelector(`[data-seg="${g}"] button`).dataset.sub);

/* ================================================================ 顶栏：作品 / 服务 / 同步 */
function fillWork(){
  $('workSel').innerHTML = S.works.map(w=>`<option value="${esc(w.id)}" ${w.id===S.work?'selected':''}>${esc(w.name)}</option>`).join('') + '<option value="__new">＋ 新建作品…</option>';
  const chs = (W()||{}).chapters||[];
  $('chapSel').innerHTML = chs.map(c=>`<option value="${esc(c.id)}" ${c.id===S.chap?'selected':''}>${esc(c.name)}</option>`).join('') + '<option value="__new">＋ 新建篇章…</option>';
}
$('workSel').onchange = e => { if(e.target.value==='__new'){ fillWork(); return newWork(); } S.work=e.target.value; const chs=W().chapters; S.chap=(chs[chs.length-1]||{}).id||null; onContext(); };
$('chapSel').onchange = e => { if(e.target.value==='__new'){ fillWork(); return newChapter(); } S.chap=e.target.value; onContext(); };
async function onContext(){
  pref.set('work', S.work); pref.set('chap', S.chap); S.ep=null; S.epNo=null;
  fillWork(); await loadChars();
  cast = []; const f = workChars()[0]; if(f) cast=[{cid:f.id, outfit:String((f.outfits[0]||{}).id||''), ref:'auto'}];
  renderCast(); refreshPreview(); fillGallerySelects();
  const t = pref.get('tab','gen'); switchTab(t);
}
async function loadWorks(){ S.works = (await api('/api/works')).works; }
async function loadChars(){ S.chars = (await api('/api/characters')).characters; S.byId = Object.fromEntries(S.chars.map(c=>[c.id,c])); }

const SVC_TXT = {on:'在线', off:'未运行', starting:'启动中…', ext:'外部运行中', stopping:'停止中…', error:'出错'};
function renderSvc(){
  const st = S.state; if(!st) return;
  for(const k of ['comfy','ollama']){
    const s = st.services[k], el=$('svc-'+k), name = k==='comfy'?'ComfyUI':'分镜模型';
    const dot = s.state==='on'?'on':s.state==='ext'?'ext':s.state==='off'?'off':s.state==='error'?'off':'busy';
    let extra = '';
    if(k==='comfy' && s.online){ const n = S.jobs.filter(j=>j.machine===st.machine && ['queued','running'].includes(j.status) && j.kind!=='storyboard').length; if(n) extra=' · '+n+' 个任务'; }
    if(k==='ollama' && s.online) extra = ' · '+esc(s.model)+(s.installed===false?' <span class="badge r">未下载</span>':'');
    if(k==='ollama' && s.pull && s.pull.active) extra += ' · 下载 '+s.pull.pct+'%';
    const btn = (s.state==='off'||s.state==='error') ? `<button class="go" data-svc="${k}" data-a="start">启动</button>`
      : s.online ? `<button data-svc="${k}" data-a="stop" ${s.can_stop?'':'disabled title="不是工作台启动的；在本机设置里配置停止命令"'}>停止</button>` : `<button disabled>…</button>`;
    el.innerHTML = `<span class="dot ${dot}"></span><span class="nm">${name}</span><span class="stt">${SVC_TXT[s.state]||s.state}${extra}</span>${btn}<button class="gear" title="日志" data-svc="${k}" data-a="log">▤</button><button class="gear" title="启停命令和服务地址" data-svc="${k}" data-a="set">⚙</button>`;
    if(s.error && s.state==='error') el.title = s.error;
  }
  $('machineName').textContent = st.machine;
  if(st.memory){ const [u,t]=st.memory; $('memPill').innerHTML=`内存 <b>${u}</b> / ${t} GB`; $('memPill').className='badge '+(u/t>.93?'r':u/t>.8?'y':'k'); $('memPill').title = u/t>.8?'内存偏紧：两个服务同时开时出图可能变慢':''; }
  const sy = st.sync;
  $('syncBadge').textContent = !sy.ok ? '未设置' : sy.pending ? sy.pending+' 项待同步' : '已同步';
  $('syncBadge').className = 'badge '+(!sy.ok?'k':sy.pending?'y':'g');
}
document.querySelector('.svcs').addEventListener('click', async e=>{
  const b = e.target.closest('button[data-svc]'); if(!b) return;
  const k=b.dataset.svc, a=b.dataset.a;
  if(a==='log'){ const r=await api(`/api/service/${k}/log`); return modal(`<h2>${k==='comfy'?'ComfyUI':'分镜模型'} · 最近日志</h2><div class="term">${esc(r.log)}</div>`); }
  if(a==='set'){ switchTab('settings'); return setTimeout(()=>goSet(k==='comfy'?'s-comfy':'s-ollama'), 200); }
  if(a==='stop'){
    const busy = k==='comfy' ? S.jobs.filter(j=>j.machine===S.state.machine && ['queued','running'].includes(j.status) && j.kind!=='storyboard').length : 0;
    if(busy && !confirm(`还有 ${busy} 个任务没完成。停止后排队中的任务会保留，下次启动接着跑。仍然停止？`)) return;
  }
  await act(()=>api(`/api/service/${k}/${a}`, {}), a==='start'?'正在启动…':'已发送停止');
  pollState();
});
function needSvc(k, then){
  const s = S.state.services[k];
  if(s.online) return then();
  const name = k==='comfy'?'ComfyUI':'分镜模型';
  modal(`<h2>${name} 没在运行</h2><p>要现在启动 ${name} 吗？启动后会自动继续。</p><div class="row" style="justify-content:flex-end"><button class="alt" onclick="closeModal()">取消</button><button class="act" id="mGo">一键启动并继续</button></div>`);
  $('mGo').onclick = async ()=>{ closeModal(); await act(()=>api(`/api/service/${k}/start`, {}), '正在启动 '+name+'…');
    const t0=Date.now(); const w=setInterval(async()=>{ await pollState(); if(S.state.services[k].online){ clearInterval(w); then(); } else if(Date.now()-t0>180000 || S.state.services[k].state==='error'){ clearInterval(w); toast('✗ '+name+' 没能启动，看日志', 5000);} }, 2000); };
}
$('syncBtn').onclick = async ()=>{
  const sy = S.state.sync;
  if(!sy.ok || !sy.remote){ switchTab('settings'); setTimeout(()=>goSet('s-sync'),200); return toast(sy.ok?'先填 GitHub 远程仓库地址':sy.error, 4000); }
  modal(`<h2>同步到 GitHub</h2><div class="term" id="term">同步中… <span class="spin"></span></div><div class="hint">提交 library/（角色库、形象卡、选用图、分镜、文件库）、jobs/、workflows/、templates/。草图不进仓库。</div>`);
  try{ const r = await api('/api/sync', {}); $('term').textContent = r.log; }catch(e){ $('term').textContent = '✗ '+e.message; }
  pollState();
};

/* ================================================================ 轮询 + 完成提醒 */
async function pollState(){ try{ S.state = await api('/api/state'); renderSvc(); }catch(e){} }
async function pollJobs(){
  try{
    const r = await api('/api/jobs?limit=400');
    S.jobs = r.jobs; S.jobMap = Object.fromEntries(r.jobs.map(j=>[j.id,j])); S.queueInfo = r;
    const prev = S.prevStatus; const now = {}; const fin = [];
    for(const j of r.jobs){ now[j.id]=j.status; if(prev && prev[j.id] && prev[j.id]!==j.status && ['success','error','lost'].includes(j.status) && j.machine===S.state?.machine) fin.push(j); }
    S.prevStatus = now;
    $('taskCnt').textContent = r.jobs.filter(j=>['queued','running'].includes(j.status) && j.machine===S.state?.machine).length;
    if(fin.length) onFinished(fin);
    if($('tab-tasks').classList.contains('active')) renderTasks();
  }catch(e){}
}
function onFinished(list){
  const ok = list.filter(j=>j.status==='success'), bad = list.filter(j=>j.status!=='success');
  const n = S.state.notify || {};
  const left = S.jobs.filter(j=>['queued','running'].includes(j.status) && j.machine===S.state.machine).length;
  let msg = ok.length ? `${ok.length} 张出好了` + (ok[0].label?`（${ok[0].label}）`:'') : '';
  if(bad.length) msg += (msg?'；':'') + `${bad.length} 个失败：${bad[0].error||''}`;
  toast('🔔 '+msg, 4000);
  if(!(n.batch_only && left>0) && (!n.only_hidden || document.hidden)){
    try{ if(n.system && window.Notification && Notification.permission==='granted') new Notification('AI 工作台', {body: msg}); }catch(e){}
    if(n.sound) beep();
  }
  if(document.hidden) document.title = '（新）AI 工作台';
  if($('tab-story').classList.contains('active') && S.epNo) loadEp(S.epNo, true);
  if($('tab-library').classList.contains('active') && $('libCard').style.display!=='none') renderCard();
  if($('tab-files').classList.contains('active')) loadFilesSub();
  if(list.some(j=>j.kind==='storyboard')) loadEps();
}
document.addEventListener('visibilitychange', ()=>{ if(!document.hidden) document.title='AI 工作台'; });
function beep(){ try{ const a=new (window.AudioContext||window.webkitAudioContext)(), o=a.createOscillator(), g=a.createGain(); o.connect(g); g.connect(a.destination); o.frequency.value=880; g.gain.value=.08; o.start(); setTimeout(()=>{o.stop();a.close();},180);}catch(e){} }

/* ================================================================ 出图 · 角色出图 */
let cast = [], poseFile = null;
function renderCast(){
  const chars = workChars();
  if(!chars.length){ $('castList').innerHTML = '<div class="hint">这个作品还没有角色，去「角色库」导入或新建。</div>'; return; }
  $('castList').innerHTML = cast.map((r,i)=>{
    const c = S.byId[r.cid]; if(!c) return '';
    const oc = (c.outfit_cards||{})[r.outfit]||{};
    const st = c.std_url ? `<span class="badge g">标准脸 ✓</span>` : `<span class="badge">还没定标准脸</span>`;
    return `<div class="cast">
      ${(c.std_url||c.mother_url)?`<img src="${c.std_url||c.mother_url}" style="object-position:50% 10%" data-zoom="cast">`:`<div class="noimg">无图</div>`}
      <div class="sels">
        <select data-i="${i}" data-f="cid">${chars.map(x=>`<option value="${x.id}" ${x.id===r.cid?'selected':''}>${esc(x.name)}</option>`).join('')}</select>
        <select data-i="${i}" data-f="outfit">${c.outfits.map(o=>`<option value="${esc(o.id)}" ${String(o.id)===String(r.outfit)?'selected':''}>${esc(outfitLabel(o))}${o.adult_only?' ·性感':''}</option>`).join('')}</select>
        <select data-i="${i}" data-f="ref">${REF_OPTS.map(o=>`<option value="${o[0]}" ${o[0]===r.ref?'selected':''}>参考：${o[1]}</option>`).join('')}</select>
      </div>
      <button class="alt sm" data-rm="${i}" ${cast.length<2?'disabled':''}>移除</button>
      <div class="subl"><span class="imgn">image ${i+1}</span>${st} <a href="#" data-card="${i}" style="color:var(--accent);margin-left:6px">去形象卡 →</a></div></div>`;
  }).join('');
}
$('castList').addEventListener('change', e=>{
  const s = e.target.closest('select[data-i]'); if(!s) return;
  const r = cast[+s.dataset.i]; r[s.dataset.f] = s.value;
  if(s.dataset.f==='cid'){ r.outfit = String((S.byId[s.value].outfits[0]||{}).id||''); }
  renderCast(); refreshPreview();
});
$('castList').addEventListener('click', e=>{
  const rm = e.target.closest('[data-rm]'); if(rm){ cast.splice(+rm.dataset.rm,1); renderCast(); refreshPreview(); }
  const cd = e.target.closest('[data-card]'); if(cd){ e.preventDefault(); const r=cast[+cd.dataset.card]; openCard(r.cid, r.outfit); }
});
$('addCast').onclick = ()=>{ const used=new Set(cast.map(r=>r.cid)); const c=workChars().find(x=>!used.has(x.id))||workChars()[0]; if(!c) return; cast.push({cid:c.id, outfit:String((c.outfits[0]||{}).id||''), ref:'auto'}); renderCast(); refreshPreview(); };
$('poseFile').onchange = e=>{ poseFile = e.target.files[0]||null; refreshPreview(); };
$('comp').oninput = debounce(()=>refreshPreview(), 400);
$('trBtn').onclick = ()=>translateTo('compZh','comp', refreshPreview);
function translateTo(src, dst, after){
  const zh = $(src).value.trim(); if(!zh) return toast('先写中文描述');
  needSvc('ollama', async ()=>{ $(dst).value='翻译中…'; try{ const r = await api('/api/translate', {zh}); $(dst).value = r.en; after&&after(); }catch(e){ $(dst).value=''; toast('✗ '+e.message, 5000); } });
}
function sizeOf(sel){ const v=$(sel).value; if(!v) return {}; const [w,h]=v.split('x').map(Number); return {width:w, height:h}; }
const roleBody = () => ({work:S.work, chap:S.chap, cast, en:$('comp').value, zh:$('compZh').value, pose:!!poseFile, ep:pad2($('ep').value), shot_no:pad2($('shotNo').value), shot:S.fromShot||'', n:+$('nimg').value, seed:+$('seedIn').value||null, tier:$('tierSel').value, ...sizeOf('size')});
$('tierSel').onchange = ()=>refreshPreview();
$('seedHint').onclick = e=>{ const a=e.target.closest('[data-useseed]'); if(!a) return; e.preventDefault(); $('seedIn').value = a.dataset.useseed; toast('第 1 张用这个种子，第 2 张起依次 +1'); };
const refreshPreview = debounce(async ()=>{
  if(!S.work || !cast.length){ $('promptOut').textContent=''; return; }
  try{
    const r = await api('/api/preview/role', roleBody());
    $('wfBadge').textContent = `档位：${r.tier_label||r.tier}（${r.tier_src}）`; $('wfBadge').title = r.capability.workflow||'';
    $('checks').innerHTML = r.checks.map(([k,m])=>`<div class="${k==='warn'?'warn':k==='ok'?'ok':'block'}">${k==='block'?'⛔ ':k==='ok'?'✓ ':''}${esc(m)}</div>`).join('');
    const thumbs = r.ref_notes.filter(n=>n.image).map((n,i)=>`<div class="ref"><img src="${r.ref_urls[i]}" data-zoom="ref" data-title="image ${n.image} · ${esc(n.name)} · ${esc(n.source)}"><span class="imgn">image ${n.image}</span>${esc(n.name)}<br>${esc(n.source)}</div>`);
    r.ref_notes.filter(n=>!n.image).forEach(n=>thumbs.push(`<div class="ref"><div class="ph">无</div>${esc(n.name)}<br>${esc(n.source)}</div>`));
    if(poseFile) thumbs.push(`<div class="ref"><img src="${URL.createObjectURL(poseFile)}"><span class="imgn">image ${r.refs.length+1}</span>姿势/场景</div>`);
    $('refThumbs').innerHTML = thumbs.join('');
    $('seedHint').innerHTML = (r.seed_hints||[]).map(h=>`<div class="hint" style="margin:2px 0">${esc(h.name)} 上次选中的图：种子 <code>${h.seed}</code>（${esc(tierShort(h.tier))}） <a href="#" data-useseed="${h.seed}" style="color:var(--accent)">用这个种子</a></div>`).join('');
    $('promptOut').textContent = r.positive; $('negOut').textContent = r.negative;
    $('submitBtn').disabled = r.blocked; $('submitBtn').textContent = r.blocked ? '有规则未通过' : '提交出图';
  }catch(e){ $('checks').innerHTML = `<div class="block">${esc(e.message)}</div>`; }
}, 250);
$('submitBtn').onclick = ()=>needSvc('comfy', async ()=>{
  const b = roleBody();
  if(!b.en.trim()) return toast('先写英文构图（可以从中文翻译）');
  if(poseFile){ b.pose_b64 = await fileB64(poseFile); b.pose_name = poseFile.name; }
  const r = await act(()=>api('/api/generate/role', b));
  toast(`已排队 ${r.jobs.length} 张，完成会提醒你`); pollJobs();
});

/* ================================================================ 档位 */
async function loadTiers(){
  const r = await api('/api/tiers'); S.tiers = r.tiers; S.defTier = r.default;
  const opts = follow => `<option value="">${follow}</option>` + S.tiers.map(t=>`<option value="${esc(t.key)}">${esc(t.label)}${t.exists?'':'（模板缺失）'}</option>`).join('');
  ['tierSel','freeTier','batchTier'].forEach(id=>{ const v=$(id).value; $(id).innerHTML = opts('跟随本话 / 篇章默认'); $(id).value=v; });
  const cv = $('cardTier').value; $('cardTier').innerHTML = opts('作品默认（'+tierLabel(S.defTier)+'）'); $('cardTier').value = cv;
}
const tierLabel = k => (S.tiers||[]).find(t=>t.key===k)?.label || k || '';
const tierAvg = k => (S.tiers||[]).find(t=>t.key===(k||S.defTier))?.avg || S.queueInfo?.avg || 400;
const tierShort = k => (tierLabel(k)||'').split('（')[0];

/* ================================================================ 出图 · 自由提示词 / 批量 */
async function loadStyles(){ S.styles = (await api('/api/styles')).styles; $('freeStyle').innerHTML = '<option value="project">作品画风</option>' + S.styles.map(s=>`<option value="${s.key}">${esc(s.name)}</option>`).join('') + '<option value="none">不加画风（我自己写全了）</option>'; }
const freeBody = () => ({work:S.work, chap:S.chap, text:$('freeText').value, style:$('freeStyle').value, negative:$('freeNeg').value, n:+$('freeN').value, tier:$('freeTier').value, ...sizeOf('freeSize')});
const refreshFree = debounce(async ()=>{
  try{ const r = await api('/api/preview/free', freeBody());
    $('freeOut').textContent = r.positive; $('freeChecks').innerHTML = `<div class="info">档位：${esc(tierLabel(r.tier))}（${esc(r.tier_src)}）</div>` + (r.capability.ok && !r.capability.negative ? `<div class="warn">${esc(r.capability.negative_why)}，已追加正面化负面句</div>`:''); }catch(e){}
}, 300);
['freeText','freeStyle','freeNeg'].forEach(id=>$(id).addEventListener('input', refreshFree)); $('freeTier').onchange = refreshFree;
$('freeGo').onclick = ()=>needSvc('comfy', async ()=>{ if(!$('freeText').value.trim()) return toast('先写画面描述'); const r = await act(()=>api('/api/generate/free', freeBody())); toast(`已排队 ${r.jobs.length} 张`); pollJobs(); });
const parseBatch = debounce(async ()=>{
  if(!S.work) return;
  const r = await api('/api/batch/parse', {work:S.work, text:$('batchText').value});
  $('batchPrev').innerHTML = r.items.map((it,i)=> it.free ? `<div><span class="n">${i+1}</span><span><span class="badge k">自由</span> ${esc(it.text.slice(0,90))}</span></div>`
    : `<div><span class="n">${i+1}</span><span>${it.cast.map(c=>`<span class="badge">${esc(c.name)} ${esc(c.outfit)}</span>`).join(' ')} ${it.blocked?'<span class="badge r">同框规则拦截，会跳过</span>':''}${it.unknown.length?`<span class="badge r">不认识：${esc(it.unknown.join('、'))}</span>`:''}<br>${esc(it.text.slice(0,100))}</span></div>`).join('');
  const n = r.items.length * +$('batchN').value;
  $('batchSum').textContent = `${r.items.length} 行 · ${n} 张 · 约 ${fmtSec(n*tierAvg($('batchTier').value))}`;
}, 400);
$('batchText').addEventListener('input', parseBatch); $('batchN').onchange = parseBatch; $('batchTier').onchange = parseBatch;
$('batchGo').onclick = ()=>needSvc('comfy', async ()=>{ const r = await act(()=>api('/api/batch/run', {work:S.work, chap:S.chap, ep:pad2($('batchEp').value), text:$('batchText').value, n:+$('batchN').value, tier:$('batchTier').value})); toast(`已排队 ${r.jobs.length} 张${r.skipped?`，跳过 ${r.skipped} 行`:''}`); pollJobs(); });
$('batchFromEp').onclick = ()=>{
  if(!S.ep) return toast('先在「分镜」里打开一话');
  $('batchText').value = S.ep.shots.map(s=>`${s.who.map(cid=>'@'+S.byId[cid].name+'#'+(s.ov[cid]||S.ep.outfits[cid]||S.byId[cid].outfits[0].id)).join(' ')}${s.who.length?' | ':''}${s.en||s.cz||s.zh}`).join('\n');
  $('batchEp').value = S.ep.no; parseBatch();
};

/* ================================================================ 分镜 · 镜头工作台 */
async function loadEps(){
  if(!S.work || !S.chap){ $('epList').innerHTML='<div class="hint">先选作品和篇章</div>'; return; }
  const r = await api(`/api/storyboards?work=${enc(S.work)}&chap=${enc(S.chap)}`);
  $('epList').innerHTML = r.eps.map(e=>`<div class="fitem ${e.no===S.epNo?'on':''}" data-ep="${e.no}"><span>第 ${e.no} 话 · ${esc(e.title||'')}</span><span class="badge ${e.picked===e.shots&&e.shots?'g':'y'}">${e.picked}/${e.shots}</span></div>`).join('') || '<div class="hint">还没有分镜</div>';
  if(!$('storyNo').value) $('storyNo').value = pad2((r.eps.length?+r.eps[r.eps.length-1].no+1:1));
  if(!S.epNo && r.eps.length) loadEp(r.eps[r.eps.length-1].no);
  else if(S.epNo) loadEp(S.epNo, true);
  loadStorySources();
}
const enc = encodeURIComponent;
$('epList').addEventListener('click', e=>{ const it=e.target.closest('[data-ep]'); if(it) loadEp(it.dataset.ep); });
$('newEpBtn').onclick = async ()=>{ const no = prompt('第几话？', $('storyNo').value||'01'); if(!no) return; const t = prompt('标题（可空）','')||''; await act(()=>api(`/api/storyboards/${enc(S.work)}/${enc(S.chap)}/${pad2(no)}`, {title:t, shots:[]})); S.epNo=pad2(no); loadEps(); };
let editing = null, draft = null;
async function loadEp(no, keepEdit){
  S.epNo = no; if(!keepEdit) editing = null;
  try{ S.ep = await api(`/api/storyboards/${enc(S.work)}/${enc(S.chap)}/${no}`); }catch(e){ S.ep=null; return; }
  document.querySelectorAll('#epList [data-ep]').forEach(x=>x.classList.toggle('on', x.dataset.ep===no));
  renderEp();
}
function shotState(s){
  const cs = s.cand_jobs||[];
  if(s.pick) return ['g','✓ 已选用'];
  if(cs.some(j=>['queued','running'].includes(j.status))) return ['y', cs.some(j=>j.status==='running')?'出图中…':'排队中'];
  const n = cs.filter(j=>j.status==='success' && j.pick==='none').length;
  if(n) return ['b', `待挑选 ${n} 张`];
  return ['k','未出图'];
}
function renderEp(){
  const e = S.ep; if(!e){ $('epCard').innerHTML='<div class="empty">左边选一话</div>'; return; }
  const done = e.shots.filter(s=>s.pick).length;
  const who = Object.keys(e.cast_status||{});
  $('epCard').innerHTML = `<h2>${esc(chapName(S.chap))} · 第 ${e.no} 话 · <input type="text" id="epTitle" value="${esc(e.title||'')}" style="width:220px;padding:3px 8px;font-size:15px;font-weight:600"> <span class="badge ${done===e.shots.length&&done?'g':'y'}">${e.shots.length} 镜 · ${done} 镜已选用</span>
      <span class="hint" style="margin:0">档位</span><select data-eptier="1" style="width:auto;padding:3px 6px;font-size:13px"><option value="">跟随篇章（${esc(tierShort(e.tier_inherit?.[0]))}）</option>${(S.tiers||[]).map(t=>`<option value="${esc(t.key)}" ${t.key===e.tier?'selected':''}>${esc(t.label)}</option>`).join('')}</select>
      <span style="margin-left:auto;display:flex;gap:6px"><button class="act" style="padding:5px 14px;font-size:13px" id="shootAll">未完成的镜头全部出图</button><button class="alt sm" id="toBatch">转批量 →</button></span></h2>
    <div class="epbar"><b style="font-size:13px">本话服装</b> <span class="hint" style="margin:0">这一话所有镜头默认穿这套，单个镜头可以在「编辑」里改</span>
      ${who.map(cid=>{ const c=S.byId[cid]; if(!c) return ''; const st=e.cast_status[cid]; const oid = e.outfits[cid]||st.outfit;
        return `<div class="r"><span style="width:60px;font-weight:600">${esc(c.name)}</span>
          <select data-epout="${cid}">${c.outfits.map(o=>`<option value="${esc(o.id)}" ${String(o.id)===String(oid)?'selected':''}>${esc(outfitLabel(o))}</option>`).join('')}</select>
          ${c.std_url?`<span class="badge g">标准脸 ✓</span>`:`<span class="badge">还没定标准脸</span><span class="hint" style="margin:0">挑到满意的图后，在图的详情里「设为标准脸」</span>`}<a href="#" class="hint" style="margin:0;color:var(--accent)" data-open="${cid}" data-o="${esc(oid)}">形象卡</a></div>`; }).join('') || '<div class="hint">镜头里还没有角色</div>'}
    </div>
    <div id="shotList">${e.shots.map((s,i)=> i===editing ? shotEditor(s,i) : shotCard(s,i)).join('')}</div>
    <button class="alt" id="addShot">＋ 在末尾加一镜</button>`;
}
function shotCard(s,i){
  const [cls,txt] = shotState(s);
  const who = s.who.map(cid=>{ const c=S.byId[cid]; if(!c) return ''; const o=outfitOf(c, s.ov[cid]||S.ep.outfits[cid]||S.ep.cast_status[cid]?.outfit); return `<span class="badge">${esc(c.name)} · ${esc(outfitShort(o))}${s.ov[cid]?'<span class="ov">（单独设置）</span>':''}</span>`; }).join('');
  const cands = (s.cand_jobs||[]).filter(j=>j.status!=='cancelled').map(j=> j.status==='success' && j.img ? `<div class="cand ${j.pick}" data-cmp="${i}" data-j="${j.id}"><img src="${j.img}">${j.pick==='pick'?'<span class="badge g mk">选用</span>':''}</div>`
    : ['queued','running'].includes(j.status) ? `<div class="cand ph ${j.status==='running'?'run':''}">${j.status==='running'?'生成中…':'排队中'}</div>` : `<div class="cand ph" title="${esc(j.why||'')}">✗ ${esc(j.error||'失败')}</div>`).join('');
  const busy = (s.cand_jobs||[]).some(j=>['queued','running'].includes(j.status));
  return `<div class="shot ${cls==='g'?'done':''}" data-shot="${i}">
    <div class="no">${i+1}</div>
    <div><div class="st"><span class="badge ${cls}">${txt}</span></div>
      <div class="scene">${esc(s.zh)}</div>${s.dlg?`<div class="dlgl">${esc(s.dlg)}</div>`:''}
      <div class="who">${who||'<span class="hint" style="margin:0">没有角色（空镜）</span>'}</div>
      ${cands?`<div class="cands">${cands}</div>`:''}</div>
    <div class="acts"><button class="${(s.cand_jobs||[]).length?'alt':'act'} sm" data-shoot="${s.id}" ${busy?'disabled':''} style="padding:4px 10px;font-size:12px">${(s.cand_jobs||[]).length?'再出 2 张':'出图（2 张）'}</button>
      <button class="alt sm" data-edit="${i}">编辑</button><button class="alt sm" data-adv="${i}" title="去出图页做更细的调整（换参考格、加姿势图等）">高级出图 →</button></div></div>`;
}
function shotEditor(s,i){
  const rows = draft.who.map((cid,j)=>{ const c=S.byId[cid]; const cur=draft.ov[cid]; const epo=outfitOf(c, S.ep.outfits[cid]||S.ep.cast_status[cid]?.outfit||c.outfits[0].id);
    return `<div class="row" style="gap:6px;align-items:center;margin-bottom:6px">
      <select data-dw="${j}" style="width:auto;padding:4px 8px;font-size:13px">${workChars().map(x=>`<option value="${x.id}" ${x.id===cid?'selected':''}>${esc(x.name)}</option>`).join('')}</select>
      <select data-dov="${cid}" style="flex:1;min-width:200px;padding:4px 8px;font-size:13px"><option value="">跟随本话（${esc(outfitShort(epo))}）</option>${c.outfits.map(o=>`<option value="${esc(o.id)}" ${String(cur)===String(o.id)?'selected':''}>这一镜单独穿：${esc(outfitLabel(o))}</option>`).join('')}</select>
      <button class="alt sm" data-drm="${j}">移除</button></div>`; }).join('');
  return `<div class="shot" style="border-color:var(--accent);grid-template-columns:42px 1fr">
    <div class="no">${i+1}</div><div>
      <label>画面（中文）</label><input type="text" id="ed-zh" value="${esc(draft.zh)}">
      <label style="margin-top:8px">对白 / 旁白（多句用 ／ 分隔）</label><input type="text" id="ed-dlg" value="${esc(draft.dlg)}">
      <label style="margin-top:8px">中文构图（谁在哪、做什么、机位）</label><textarea id="ed-cz" style="min-height:52px">${esc(draft.cz)}</textarea>
      <div class="row" style="margin:6px 0;gap:8px;align-items:center"><button class="alt sm" id="edTr">↓ 译成英文构图</button><span class="hint" style="margin:0">出图用的是下面的英文</span></div>
      <textarea id="ed-en" class="mono-in" style="min-height:52px">${esc(draft.en)}</textarea>
      <label style="margin-top:8px">出场角色和服装</label>${rows}
      <button class="alt sm" id="edAddWho">＋ 加角色</button>
      <div class="row" style="margin-top:12px;gap:6px;justify-content:space-between">
        <span style="display:flex;gap:6px;flex-wrap:wrap"><button class="alt sm" data-mv="-1" ${i?'':'disabled'}>↑ 上移</button><button class="alt sm" data-mv="1" ${i<S.ep.shots.length-1?'':'disabled'}>↓ 下移</button><button class="alt sm" id="edIns">在后面插一镜</button><button class="alt sm" id="edDel" style="color:var(--red)">删除这一镜</button></span>
        <span style="display:flex;gap:6px"><button class="alt sm" id="edCancel">取消</button><button class="act" style="padding:5px 16px;font-size:13px" id="edSave">保存</button></span>
      </div></div></div>`;
}
function syncDraft(){ if(editing===null) return; ['zh','dlg','cz','en'].forEach(k=>{ const el=$('ed-'+k); if(el) draft[k]=el.value; }); }
function editShot(i){ editing=i; const s=S.ep.shots[i]; draft={zh:s.zh, dlg:s.dlg, cz:s.cz||'', en:s.en||'', who:[...s.who], ov:{...s.ov}}; renderEp(); }
const shotsPayload = () => S.ep.shots.map(s=>({id:s.id, zh:s.zh, dlg:s.dlg, cz:s.cz, en:s.en, who:s.who, ov:s.ov}));
async function saveEp(extra){ S.ep = await api(`/api/storyboards/${enc(S.work)}/${enc(S.chap)}/${S.ep.no}`, Object.assign({shots:shotsPayload(), outfits:S.ep.outfits, title:($('epTitle')||{}).value ?? S.ep.title}, extra||{})); renderEp(); }
$('epCard').addEventListener('change', async e=>{
  const t = e.target;
  if(t.dataset.epout){ S.ep.outfits[t.dataset.epout] = t.value; await act(()=>saveEp()); return; }
  if(t.dataset.eptier){ await act(()=>saveEp({tier:t.value}), '本话档位：'+(t.value?tierLabel(t.value):'跟随篇章')); return; }
  if(t.id==='epTitle'){ await act(()=>saveEp(), '已保存标题'); return; }
  if(t.dataset.dw!==undefined){ syncDraft(); draft.who[+t.dataset.dw]=t.value; renderEp(); }
  if(t.dataset.dov!==undefined){ if(t.value) draft.ov[t.dataset.dov]=t.value; else delete draft.ov[t.dataset.dov]; }
});
$('epCard').addEventListener('click', async e=>{
  const b = e.target.closest('button, a, .cand'); if(!b) return;
  const i = editing;
  if(b.id==='shootAll') return needSvc('comfy', async ()=>{ const r=await act(()=>api(`/api/storyboards/${enc(S.work)}/${enc(S.chap)}/${S.ep.no}/shoot`, {shots:'todo', n:2})); toast(r.shots?`已排队 ${r.shots} 镜，每镜 2 张，约 ${fmtSec(r.jobs.length*tierAvg(S.ep.tier||S.ep.tier_inherit?.[0]))}（${tierShort(S.ep.tier||S.ep.tier_inherit?.[0])}）。完成会提醒你`:'没有需要出图的镜头了（待挑选的先去挑）', 4000); if(r.errors.length) toast('✗ '+r.errors[0], 5000); pollJobs(); loadEp(S.epNo,true); });
  if(b.id==='toBatch'){ switchTab('gen'); setSeg('gen','batch'); return $('batchFromEp').click(); }
  if(b.id==='addShot'){ S.ep.shots.push({id:'', zh:'（新镜头）', dlg:'', cz:'', en:'', who:[], ov:{}}); await saveEp(); return editShot(S.ep.shots.length-1); }
  if(b.dataset.shoot) return needSvc('comfy', async ()=>{ await act(()=>api(`/api/storyboards/${enc(S.work)}/${enc(S.chap)}/${S.ep.no}/shoot`, {shots:[b.dataset.shoot], n:2}), '已排队 2 张'); pollJobs(); loadEp(S.epNo,true); });
  if(b.dataset.edit!==undefined) return editShot(+b.dataset.edit);
  if(b.dataset.adv!==undefined) return useShot(+b.dataset.adv);
  if(b.dataset.key) return needSvc('comfy', async ()=>{ await act(()=>api(`/api/cards/${b.dataset.key}/${enc(b.dataset.o)}/generate`, {work:S.work, panels:'key', tier:S.ep.tier||''}), '关键 2 格已排队'); pollJobs(); });
  if(b.dataset.open){ e.preventDefault(); return openCard(b.dataset.open, b.dataset.o); }
  if(b.classList.contains('cand') && b.dataset.j) return openCmpShot(+b.dataset.cmp, b.dataset.j);
  if(b.id==='edTr'){ syncDraft(); return translateTo('ed-cz','ed-en', syncDraft); }
  if(b.id==='edAddWho'){ syncDraft(); const c=workChars().find(x=>!draft.who.includes(x.id)); if(c){ draft.who.push(c.id); renderEp(); } return; }
  if(b.dataset.drm!==undefined){ syncDraft(); draft.who.splice(+b.dataset.drm,1); return renderEp(); }
  if(b.id==='edCancel'){ editing=null; return renderEp(); }
  if(b.id==='edSave'){ syncDraft(); Object.assign(S.ep.shots[i], draft); editing=null; await act(()=>saveEp(), '第 '+(i+1)+' 镜已保存'); return; }
  if(b.dataset.mv){ syncDraft(); Object.assign(S.ep.shots[i], draft); const d=+b.dataset.mv; const [x]=S.ep.shots.splice(i,1); S.ep.shots.splice(i+d,0,x); editing=i+d; await saveEp(); return; }
  if(b.id==='edIns'){ syncDraft(); Object.assign(S.ep.shots[i], draft); S.ep.shots.splice(i+1,0,{id:'', zh:'（新镜头）', dlg:'', cz:'', en:'', who:[], ov:{}}); editing=null; await saveEp(); return editShot(i+1); }
  if(b.id==='edDel'){ if(!confirm('删除第 '+(i+1)+' 镜？')) return; S.ep.shots.splice(i,1); editing=null; return act(()=>saveEp(), '已删除'); }
});
function useShot(i){
  const s = S.ep.shots[i];
  cast = s.who.map(cid=>({cid, outfit:String(s.ov[cid]||S.ep.outfits[cid]||S.ep.cast_status[cid]?.outfit||''), ref:'auto'}));
  $('compZh').value = s.cz||s.zh||''; $('comp').value = s.en||''; $('ep').value = S.ep.no; $('shotNo').value = pad2(i+1);
  S.fromShot = s.id; $('fromShot').innerHTML = `<span class="badge b">来自分镜 第 ${S.ep.no} 话 · 第 ${i+1} 镜</span> <a href="#" id="unShot" class="hint" style="margin:0">解除</a>`;
  $('unShot').onclick = e=>{ e.preventDefault(); S.fromShot=''; $('fromShot').innerHTML=''; };
  renderCast(); switchTab('gen'); setSeg('gen','role');
}
async function loadStorySources(){
  try{ const t = await api('/api/files?work='+enc(S.work));
    const fs = []; t.dirs.forEach(d=>d.files.forEach(f=>fs.push([f.path, d.label+' / '+f.name])));
    $('storySrc').innerHTML = '<option value="">粘贴在下面</option>' + fs.map(([p,l])=>`<option value="${esc(p)}">${esc(l)}</option>`).join('');
    $('storyTpl').innerHTML = t.templates.filter(f=>f.name.startsWith('storyboard')).map(f=>`<option>${esc(f.name)}</option>`).join('');
  }catch(e){}
}
$('storyBtn').onclick = ()=>needSvc('ollama', async ()=>{
  const b = {work:S.work, chap:S.chap, no:pad2($('storyNo').value||'01'), text:$('storyText').value, file:$('storySrc').value, template:$('storyTpl').value||'storyboard-webtoon.txt'};
  if(!b.text.trim() && !b.file) return toast('先粘贴原文或选一个文件');
  await act(()=>api('/api/storyboards/generate', b), '分镜生成中，完成会提醒你（在「任务」里能看进度）'); pollJobs();
});

/* ================================================================ 对比选图 / 大图 */
let cmpCtx = null, cmpFocus = 0;
function openCmpShot(i, jid){
  const s = S.ep.shots[i]; const list = (s.cand_jobs||[]).filter(j=>j.status==='success' && j.img);
  cmpCtx = {title:`第 ${S.ep.no} 话 · 第 ${i+1} 镜`, sub:s.zh, list, after:()=>loadEp(S.epNo,true)};
  cmpFocus = Math.max(0, list.findIndex(j=>j.id===jid)); renderCmp(); $('cmp').classList.add('show');
}
function openCmpJobs(list, focusId, title, sub, after){ cmpCtx={title, sub, list, after}; cmpFocus=Math.max(0,list.findIndex(j=>j.id===focusId)); renderCmp(); $('cmp').classList.add('show'); }
function renderCmp(){
  $('cmpTitle').textContent = cmpCtx.title; $('cmpSub').textContent = cmpCtx.sub||'';
  $('cmpImgs').innerHTML = cmpCtx.list.map((j,k)=>`<div class="cimg ${k===cmpFocus?'focus':''} ${j.pick}" data-k="${k}"><img src="${j.img}"><div class="lbl">候选 ${k+1} · ${esc(j.id)}${j.pick==='pick'?' · 已选用':j.pick==='rej'?' · 已淘汰':''}</div>
    <div class="bt"><button class="${j.pick==='pick'?'on':''}" data-a="pick">1 选用</button><button data-a="rej">X 淘汰</button><button data-a="tweak">E 基于这张改</button><button data-a="info">详情</button></div></div>`).join('');
}
$('cmpImgs').addEventListener('click', e=>{ const c=e.target.closest('.cimg'); if(!c) return; cmpFocus=+c.dataset.k; const b=e.target.closest('button'); if(b) cmpDo(b.dataset.a); else renderCmp(); });
async function cmpDo(a){
  const j = cmpCtx.list[cmpFocus];
  if(a==='tweak'){ closeCmp(); return tweakFrom(j); }
  if(a==='info'){ closeCmp(); return jobDetail(j.id); }
  const st = j.pick===a ? 'none' : a;
  const r = await act(()=>api(`/api/jobs/${j.id}/pick`, {st}));
  if(st==='pick') cmpCtx.list.forEach(x=>{ if(x!==j && x.pick==='pick' && x.shot && x.shot===j.shot) x.pick='none'; });
  j.pick = r.pick; renderCmp(); cmpCtx.after&&cmpCtx.after(); pollState();
}
function closeCmp(){ $('cmp').classList.remove('show'); }
$('cmpClose').onclick = closeCmp;
let lbCtx = null;
function openLb(items, i){ lbCtx={items, i}; renderLb(); $('lb').classList.add('show'); }
function renderLb(){ const it=lbCtx.items[lbCtx.i]; $('lbImg').src=it.img; $('lbTitle').textContent=it.title||''; $('lbSub').textContent=(lbCtx.items.length>1?`${lbCtx.i+1} / ${lbCtx.items.length}　`:'')+(it.sub||''); $('lbPrev').disabled=lbCtx.i===0; $('lbNext').disabled=lbCtx.i===lbCtx.items.length-1; $('lbActs').innerHTML=(it.acts||[]).map((a,k)=>`<button data-k="${k}">${a[0]}</button>`).join(''); }
function lbGo(d){ lbCtx.i=Math.max(0,Math.min(lbCtx.items.length-1,lbCtx.i+d)); renderLb(); }
function closeLb(){ $('lb').classList.remove('show'); }
$('lbPrev').onclick=()=>lbGo(-1); $('lbNext').onclick=()=>lbGo(1); $('lbClose').onclick=closeLb;
$('lbActs').addEventListener('click', e=>{ const b=e.target.closest('button'); if(b) lbCtx.items[lbCtx.i].acts[+b.dataset.k][1](); });
document.addEventListener('keydown', e=>{
  if($('lb').classList.contains('show')){ if(e.key==='Escape') closeLb(); else if(e.key==='ArrowRight') lbGo(1); else if(e.key==='ArrowLeft') lbGo(-1); else return; e.preventDefault(); return; }
  if(!$('cmp').classList.contains('show')) return;
  if(e.target.tagName==='INPUT'||e.target.tagName==='TEXTAREA') return;
  if(e.key==='Escape') closeCmp();
  else if(e.key==='ArrowRight'){ cmpFocus=Math.min(cmpCtx.list.length-1,cmpFocus+1); renderCmp(); }
  else if(e.key==='ArrowLeft'){ cmpFocus=Math.max(0,cmpFocus-1); renderCmp(); }
  else if(e.key==='1'||e.key==='Enter') cmpDo('pick');
  else if(e.key==='x'||e.key==='X') cmpDo('rej');
  else if(e.key==='e'||e.key==='E') cmpDo('tweak');
  else return;
  e.preventDefault();
});
document.addEventListener('click', e=>{
  const im = e.target.closest && e.target.closest('img[data-zoom]'); if(!im) return;
  const group = [...document.querySelectorAll(`img[data-zoom="${im.dataset.zoom}"]`)].filter(x=>x.offsetParent!==null);
  openLb(group.map(x=>({img:x.src, title:x.dataset.title||''})), Math.max(0, group.indexOf(im)));
});
function tweakFrom(j){
  modal(`<h2>基于这张改 · ${esc(j.id)}</h2><div class="two"><img src="${j.img}" data-zoom="tw"><div>
    <label style="display:flex;gap:6px;align-items:center;color:var(--ink);font-size:13px;margin:0"><input type="checkbox" id="twLock" checked> 锁定种子 <code>${j.seed}</code>（构图和人物位置尽量不变）</label>
    <label style="margin-top:12px">想改什么（中文，一句话）</label><textarea id="twZh" style="min-height:60px" placeholder="例如：让她笑得更明显一点，镜头再近一点"></textarea>
    <div class="row" style="margin:6px 0;gap:8px;align-items:center"><button class="alt sm" id="twTr">↓ 译成英文</button></div>
    <textarea id="twEn" class="mono-in" style="min-height:52px" placeholder="追加到原英文构图末尾"></textarea>
    <div class="hint">其他不变：角色、服装、参考图、画幅、负面词。</div>
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button class="alt" onclick="closeModal()">取消</button><button class="act" id="twGo">出 2 张</button></div></div></div>`);
  $('twTr').onclick = ()=>translateTo('twZh','twEn');
  $('twGo').onclick = ()=>needSvc('comfy', async ()=>{ await act(()=>api(`/api/jobs/${j.id}/tweak`, {en:$('twEn').value, n:2, lock_seed:$('twLock').checked}), '已排队 2 张'); closeModal(); pollJobs(); if(S.epNo) loadEp(S.epNo,true); });
}
async function jobDetail(id){
  const j = S.jobMap[id] || (await api('/api/jobs?limit=1000')).jobs.find(x=>x.id===id); if(!j) return;
  const chars = workChars();
  modal(`<h2>${esc(j.id)} · ${esc(j.label||'')}</h2><div class="two">${j.img?`<img src="${j.img}" data-zoom="detail">`:'<div class="ph">无图</div>'}<div class="kv">
    <div><b>机器</b>${esc(j.machine)}</div><div><b>归档</b><input type="text" id="jdEp" value="${esc(j.ep||'')}" style="width:56px;padding:2px 6px"> 话 <input type="text" id="jdShot" value="${esc(j.shot_no||'')}" style="width:56px;padding:2px 6px"> 镜 <button class="alt sm" id="jdArc">保存</button></div>
    <div><b>种子</b>${j.seed}</div><div><b>尺寸</b>${j.width}×${j.height}</div>
    <div><b>参考图</b>${(j.ref_notes||[]).filter(n=>n.image).map(n=>`image ${n.image} = ${esc(n.name)}（${esc(n.source)}）`).join('；')||'无'}</div>
    <details><summary class="hint" style="cursor:pointer">提示词 / 负面词</summary><div class="promptbox">${esc(j.positive||'')}</div><div class="promptbox" style="margin-top:6px">${esc(j.negative||'')}</div></details>
    <div class="row" style="margin-top:12px;gap:6px"><button class="act" data-p="pick">选用</button><button class="alt" data-p="rej">淘汰</button><button class="alt" data-p="none">撤销</button></div>
    <div class="row" style="margin-top:8px;gap:6px"><button class="alt sm" id="jdTweak">基于这张改</button><button class="alt sm" id="jdRetry">同设置再出一张</button></div>
    <div class="row" style="margin-top:8px;gap:6px;align-items:center"><select id="jdChar" style="width:auto;padding:3px 6px;font-size:12px">${chars.map(c=>`<option value="${c.id}">${esc(c.name)}</option>`).join('')}</select>
      <button class="alt sm" id="jdMother">设为母图</button><button class="alt sm" id="jdStd">设为标准脸</button><button class="alt sm" id="jdFace">设为脸部参考</button></div>
  </div></div>`);
  $('dlg').querySelectorAll('[data-p]').forEach(b=>b.onclick=async()=>{ await act(()=>api(`/api/jobs/${j.id}/pick`, {st:b.dataset.p}), b.dataset.p==='pick'?'已选用，下次同步会上传':'已更新'); closeModal(); pollJobs(); loadFilesSub(); });
  $('jdArc').onclick = async()=>{ await act(()=>api(`/api/jobs/${j.id}/archive`, {ep:$('jdEp').value, shot_no:$('jdShot').value}), '已保存'); pollJobs(); };
  $('jdTweak').onclick = ()=>tweakFrom(j);
  $('jdRetry').onclick = ()=>needSvc('comfy', async()=>{ await act(()=>api(`/api/jobs/${j.id}/retry`, {}), '已排队'); closeModal(); pollJobs(); });
  $('jdMother').onclick = async()=>{ await act(()=>api(`/api/characters/${$('jdChar').value}/refs`, {job:j.id, role:'mother'}), '已设为母图'); loadChars(); };
  $('jdStd').onclick = async()=>{ await act(()=>api(`/api/characters/${$('jdChar').value}/refs`, {job:j.id, role:'std'}), '已设为标准脸'); loadChars(); };
  $('jdFace').onclick = async()=>{ await act(()=>api(`/api/characters/${$('jdChar').value}/refs`, {job:j.id, role:'face'}), '已设为脸部参考图'); loadChars(); };
}

/* ================================================================ 角色库 */
let curChar = null;
function renderLib(){
  if(!S.work){ $('libHead').innerHTML='还没有作品'; $('charList').innerHTML=''; $('charDetail').innerHTML=''; return; }
  const w = W(), mine = workChars(), un = S.chars.filter(c=>!c.project);
  const item = c => `<div class="citem ${c.id===curChar?'on':''} ${c.project?'':'un'}" data-c="${c.id}">${c.mother_url?`<img src="${c.mother_url}">`:'<div class="noimg">待定</div>'}<div><div class="n">${esc(c.name)}</div><div class="s">${c.outfits.length} 套服装 · ${c.mother_url?'有母图':'无母图'}</div></div></div>`;
  $('libHead').innerHTML = `<b>${esc(w.name)}</b> <span class="hint">· ${w.chapters.length} 个篇章（${esc(w.chapters.map(c=>c.name).join('、'))}）共用 · ${mine.length} 个角色</span>`;
  $('charList').innerHTML = `<div class="cgrp" style="margin-top:0"><span>${esc(w.name)} · ${mine.length} 人</span><a href="#" id="newChar" style="color:var(--accent)">＋ 角色</a></div>` + mine.map(item).join('')
    + (un.length?`<div class="cgrp"><span>未归属角色 · ${un.length}</span></div>`+un.map(item).join(''):'');
  if(!S.byId[curChar] || (S.byId[curChar].project && S.byId[curChar].project!==S.work)) curChar = (mine[0]||un[0]||{}).id;
  renderCharDetail();
}
$('charList').addEventListener('click', e=>{ const it=e.target.closest('[data-c]'); if(it){ curChar=it.dataset.c; renderLib(); } if(e.target.id==='newChar'){ e.preventDefault(); newChar(); } });
function renderCharDetail(){
  const c = S.byId[curChar]; if(!c){ $('charDetail').innerHTML='<div class="card"><div class="hint">这个作品还没有角色，点「从文档导入」或「＋ 角色」。</div></div>'; return; }
  const ROLE = {mother:'★ 母图', std:'★ 标准脸', face:'脸部截图', ref:'参考', void:'作废'};
  const refs = c.refs.map(r=>`<div class="r ${r.role==='mother'?'m':''}"><img src="/img/lib/${esc(r.file)}" data-zoom="refs" data-title="${esc(c.name)} · ${ROLE[r.role]||r.role}"><div>${ROLE[r.role]||r.role}</div>
     <select data-ref="${esc(r.file)}" style="padding:1px 2px;font-size:10px"><option value="">改为…</option><option value="mother">母图</option><option value="std">标准脸</option><option value="face">脸部截图</option><option value="ref">参考</option><option value="void">作废</option></select></div>`).join('');
  const rows = c.outfits.map(o=>{ const oc=(c.outfit_cards||{})[o.id]||{};
    const used = ((c.usage||{}).outfits||{})[String(o.id)]||[];
    return `<tr><td>${esc(/^\d+$/.test(o.id)?o.id:'—')}</td><td>${esc(o.zh)}${used.length?` <span class="badge b" title="${esc(used.join('、'))}">${esc(used.length>2?used.slice(0,2).join('、')+' 等 '+used.length+' 话':used.join('、'))}用到</span>`:''}<div class="ol mono">${esc((o.line||'').slice(0,140))}${(o.line||'').length>140?'…':''}</div>${(o.variants||[]).map(v=>`<div class="ol">变体：${esc(v.name)}</div>`).join('')}</td>
      <td style="white-space:nowrap"><label style="display:flex;gap:4px;align-items:center;margin:0;color:var(--ink);font-size:12px"><input type="checkbox" data-adult="${esc(o.id)}" ${o.adult_only?'checked':''}> 性感</label>${o.child_banned?'<span class="badge r">孩子同框禁用</span>':''}</td>
      <td>${o.neg_required.length?`<span class="badge r" title="${esc(o.neg_required.join(', '))}">必加 ${o.neg_required.length}</span> `:''}${o.neg_suggested.length?`<span class="badge y" title="${esc(o.neg_suggested.join(', '))}">建议 ${o.neg_suggested.length}</span>`:''}</td>
      <td style="white-space:nowrap">${oc.key?'<span class="badge g">关键格 ✓</span>':oc.done?`<span class="badge y">${oc.done}/8</span>`:'<span class="badge">未生成</span>'} <button class="alt sm" data-oc="${esc(o.id)}">形象卡</button></td></tr>`; }).join('');
  $('charDetail').innerHTML = `<div class="card">
      <h2>${esc(c.name)} <span class="hint" style="margin:0">id: ${esc(c.id)}</span>${c.project?'':`<span style="margin-left:auto"><button class="act" style="padding:5px 14px;font-size:13px" id="assignBtn">移入「${esc(W().name)}」</button></span>`}</h2>
      ${c.project?'':'<div class="info" style="margin:-4px 0 12px">这个角色还不属于任何作品，移入后才能在出图里选到。</div>'}
      ${c.project?`<div class="hint" style="margin:-4px 0 10px">出场篇章：${(c.usage?.chapters||[]).length?esc(c.usage.chapters.join('、')):'分镜里还没有出现'}</div>`:''}
      <div class="two"><div>
          ${c.mother_url?`<img src="${c.mother_url}" data-zoom="mother" data-title="${esc(c.name)} · 母图">`:'<div class="ref"><div class="ph" style="width:100%;height:260px">还没有母图</div></div>'}
          <div class="row" style="margin-top:8px;gap:6px"><button class="alt sm" id="upRef">上传参考图</button><button class="alt sm" id="pickOut">从 ComfyUI 输出选</button>${c.mother_url?'<button class="alt sm" id="faceCrop">从母图截取脸部…</button>':''}<input type="file" id="refFile" accept="image/*" style="display:none"></div>
          <div class="reflist">${refs||'<span class="hint">还没有参考图</span>'}</div>
          ${(c.void_refs||[]).length?`<div class="hint">文档里标了作废：${esc(c.void_refs.join('、'))}</div>`:''}
        </div><div>
          <div class="row"><div class="field"><label>英文名（提示词里用）</label><input type="text" id="cEn" value="${esc(c.en_name||'')}"></div>
            <div class="field"><label>母图里穿的是哪套服装</label><select id="cMO"><option value="">不确定</option>${c.outfits.map(o=>`<option value="${esc(o.id)}" ${String(c.mother_outfit)===String(o.id)?'selected':''}>${esc(outfitLabel(o))}</option>`).join('')}</select></div></div>
          <div class="field" style="margin-top:8px"><label>出图时默认带不带参考图</label><select id="cRM"><option value="none" ${c.ref_mode!=='face'?'selected':''}>不带参考图（推荐，按身份段文字画）</option><option value="face" ${c.ref_mode==='face'?'selected':''}>带脸部截图</option></select></div>
          <div class="hint">实测：带脸部截图会把发型带偏（短发变长发），偶尔不听场景；不带参考图更快，文字写明的特征最可靠，但每张脸会有差异——选中满意的图后，工作台会记下种子供下次参考。</div>
          <div class="hint">「母图里穿的是哪套服装」用来判断画别的服装时，母图的衣服会不会串过来（会的话提示词里会加"忽略参考图的衣服"）。</div>
          <label style="margin-top:8px">身份段（逐字复用，所有出图都原样拼进去）</label><textarea class="identity" id="cId">${esc(c.identity||'')}</textarea>
          <label style="margin-top:8px">分镜里的称呼（逗号分隔，用来自动识别出场角色）</label><input type="text" id="cAl" value="${esc((c.aliases||[]).join(', '))}">
          ${c.rules.length?`<div class="block">规则：${esc(c.rules.map(r=>r.text).join('；'))}</div>`:''}
          <details style="margin-top:8px"><summary class="hint" style="cursor:pointer">文档里的中文备注</summary><div class="promptbox" style="margin-top:6px">${esc(c.notes||'')}</div></details>
          <div class="row" style="justify-content:flex-end;margin-top:10px"><button class="act" id="cSave" style="padding:6px 18px">保存</button></div>
        </div></div></div>
    <div class="card"><h2>衣橱 <span class="badge">${c.outfits.length} 套</span> <button class="alt sm" style="margin-left:auto" id="addOutfit">＋ 新增服装</button></h2>
      <table><tr><th>#</th><th>服装</th><th>标记</th><th>附加负面词</th><th>形象卡</th></tr>${rows}</table>
      <div class="hint">"性感"标记用于孩子同框规则：孩子在画面里时，所有人只能穿没勾"性感"的服装。</div></div>`;
}
$('charDetail').addEventListener('click', async e=>{
  const c = S.byId[curChar]; const t = e.target;
  if(t.id==='assignBtn'){ await act(()=>api(`/api/characters/${c.id}`, {project:S.work}), '已移入'); await loadChars(); return renderLib(); }
  if(t.id==='upRef') return $('refFile').click();
  if(t.id==='pickOut') return pickFromOutputs(c.id);
  if(t.id==='faceCrop') return faceCropDialog(c);
  if(t.id==='cSave'){ await act(()=>api(`/api/characters/${c.id}`, {en_name:$('cEn').value, mother_outfit:$('cMO').value, ref_mode:$('cRM').value, identity:$('cId').value, aliases:$('cAl').value.split(/[,，]/).map(x=>x.trim()).filter(Boolean)}), '已保存'); await loadChars(); return renderLib(); }
  if(t.dataset.oc!==undefined) return openCard(c.id, t.dataset.oc);
  if(t.id==='addOutfit') return editOutfit(c);
});
$('charDetail').addEventListener('change', async e=>{
  const c = S.byId[curChar]; const t = e.target;
  if(t.id==='refFile' && t.files[0]){ const f=t.files[0]; const role = c.refs.some(r=>r.role==='mother') ? 'ref' : 'mother';
    await act(()=>fileB64(f).then(d=>api(`/api/characters/${c.id}/refs`, {name:f.name, data:d, role})), role==='mother'?'已设为母图':'已上传'); await loadChars(); return renderLib(); }
  if(t.dataset.ref && t.value){ await act(()=>api(`/api/characters/${c.id}/refrole`, {file:t.dataset.ref, role:t.value}), '已更新'); await loadChars(); return renderLib(); }
  if(t.dataset.adult!==undefined){ const o=c.outfits.find(x=>String(x.id)===t.dataset.adult); o.adult_only=t.checked; await act(()=>api(`/api/characters/${c.id}`, {outfits:c.outfits}), '已更新'); await loadChars(); }
});
function editOutfit(c){
  modal(`<h2>新增服装 · ${esc(c.name)}</h2><div class="row"><div class="field sm"><label>编号</label><input type="text" id="noId" placeholder="例如 32"></div><div class="field"><label>中文说明</label><input type="text" id="noZh"></div></div>
    <label style="margin-top:8px">Outfit 行（英文）</label><textarea id="noLine" class="mono-in">Outfit: </textarea>
    <label style="display:flex;gap:6px;margin-top:8px;color:var(--ink);font-size:13px"><input type="checkbox" id="noAdult" checked> 性感服装（孩子同框时不能穿）</label>
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button class="alt" onclick="closeModal()">取消</button><button class="act" id="noGo">添加</button></div>`);
  $('noGo').onclick = async()=>{ const id=$('noId').value.trim()||('x'+Date.now()%10000); if(c.outfits.some(o=>String(o.id)===id)) return toast('编号重复');
    c.outfits.push({id, zh:$('noZh').value, line:$('noLine').value, adult_only:$('noAdult').checked, neg_required:[], neg_suggested:[], variants:[], note:''});
    await act(()=>api(`/api/characters/${c.id}`, {outfits:c.outfits}), '已添加'); closeModal(); await loadChars(); renderLib(); };
}
function faceCropDialog(c){
  modal(`<h2>从母图截取脸部 · ${esc(c.name)}</h2>
    <div class="hint" style="margin-top:0">在图上拖一个框，框住头和头发（不要带到衣服）。整张母图当参考图时，模型会把母图的衣服、姿势、背景一起照搬过来；只给脸部能减轻这个问题。</div>
    <div id="fcWrap" style="position:relative;display:inline-block;margin-top:10px;user-select:none;cursor:crosshair"><img id="fcImg" src="${c.mother_url}" style="max-height:62vh;display:block" draggable="false"><div id="fcBox" style="position:absolute;border:2px solid var(--accent);background:rgba(200,118,60,.15)"></div></div>
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button class="alt" onclick="closeModal()">取消</button><button class="act" id="fcGo">保存为脸部参考图</button></div>`);
  let box = [0.18, 0.0, 0.44, 0.27], drag = null;
  const img = $('fcImg'), el = $('fcBox');
  const draw = () => { el.style.left=box[0]*100+'%'; el.style.top=box[1]*100+'%'; el.style.width=box[2]*100+'%'; el.style.height=box[3]*100+'%'; };
  const pos = e => { const r = img.getBoundingClientRect(); return [Math.min(1,Math.max(0,(e.clientX-r.left)/r.width)), Math.min(1,Math.max(0,(e.clientY-r.top)/r.height))]; };
  $('fcWrap').onmousedown = e => { drag = pos(e); e.preventDefault(); };
  window.onmousemove = e => { if(!drag) return; const [x,y] = pos(e); box = [Math.min(drag[0],x), Math.min(drag[1],y), Math.abs(x-drag[0]), Math.abs(y-drag[1])]; draw(); };
  window.onmouseup = () => { drag = null; };
  draw();
  $('fcGo').onclick = async()=>{ if(box[2]<0.03||box[3]<0.03) return toast('框太小了'); await act(()=>api(`/api/characters/${c.id}/facecrop`, {box}), '已保存为脸部参考图'); window.onmousemove=null; closeModal(); await loadChars(); renderLib(); };
}
async function pickFromOutputs(cid){
  modal(`<h2>从 ComfyUI 输出选图 · ${esc(S.byId[cid].name)}</h2><div class="row"><div class="field"><input type="text" id="poQ" placeholder="按文件名筛选，例如 xr40"></div>
    <select id="poRole" style="width:auto"><option value="mother">设为母图</option><option value="std">设为标准脸</option><option value="face">设为脸部参考图</option><option value="ref">普通参考图</option></select></div><div class="outgrid" id="poGrid" style="margin-top:10px"></div>`);
  const load = async()=>{ const r=await api('/api/outputs?q='+enc($('poQ').value)); $('poGrid').innerHTML = r.items.map(i=>`<div data-o="${esc(i.name)}"><img src="${i.url}" loading="lazy">${esc(i.name)}</div>`).join('') || '<div class="hint">没有图</div>'; };
  $('poQ').oninput = debounce(load, 300); load();
  $('poGrid').onclick = async e=>{ const d=e.target.closest('[data-o]'); if(!d) return; await act(()=>api(`/api/characters/${cid}/refs`, {out:d.dataset.o, role:$('poRole').value}), '已添加'); closeModal(); await loadChars(); renderLib(); };
}
async function newChar(){
  const name = prompt('角色中文名'); if(!name) return;
  await act(()=>api('/api/characters', {name, work:S.work}), '已新建'); await loadChars(); curChar = S.chars.find(c=>c.name===name)?.id; renderLib();
}
async function newWork(){
  modal(`<h2>新建作品</h2><div class="row"><div class="field"><label>作品名</label><input type="text" id="nwName"></div><div class="field"><label>第一个篇章</label><input type="text" id="nwChap"></div></div>
    <div class="row" style="margin-top:10px"><div class="field"><label>画风</label><select id="nwCopy"><option value="">空白，稍后填</option>${S.works.map(w=>`<option value="${w.id}">复制「${esc(w.name)}」的画风行和负面词</option>`).join('')}</select></div></div>
    <div class="hint">作品下的所有篇章共用同一个角色库和画风。</div>
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button class="alt" onclick="closeModal()">取消</button><button class="act" id="nwGo">创建</button></div>`);
  $('nwGo').onclick = async()=>{ const w = await act(()=>api('/api/works', {name:$('nwName').value, first_chapter:$('nwChap').value, copy_from:$('nwCopy').value||null}), '已创建'); closeModal(); await loadWorks(); S.work=w.id; S.chap=(w.chapters[0]||{}).id; onContext(); };
}
async function newChapter(){ const name = prompt('篇章名'); if(!name) return; const w = await act(()=>api(`/api/works/${enc(S.work)}/chapters`, {name}), '已新建篇章'); await loadWorks(); S.chap = w.chapters[w.chapters.length-1].id; onContext(); }
$('newWorkBtn').onclick = newWork;
$('workSetBtn').onclick = ()=>{ const w=W(); if(!w) return;
  modal(`<h2>作品设置 · ${esc(w.name)}</h2><label>画风行（每张图第一句）</label><textarea id="wsStyle">${esc(w.style_line||'')}</textarea>
    <label style="margin-top:8px">通用负面词</label><textarea id="wsNeg">${esc(w.negative||'')}</textarea>
    <label style="margin-top:8px">正面化负面句（工作流负面词不生效时追加）</label><textarea id="wsPos" style="min-height:50px">${esc(w.positive_negative_sentence||'')}</textarea>
    <div class="row" style="margin-top:8px"><div class="field sm"><label>默认宽</label><input type="text" id="wsW" value="${w.default_size[0]}"></div><div class="field sm"><label>默认高</label><input type="text" id="wsH" value="${w.default_size[1]}"></div>
      <div class="field"><label>作品默认档位</label><select id="wsTier"><option value="">本机默认（${esc(tierShort(S.defTier))}）</option>${S.tiers.map(t=>`<option value="${esc(t.key)}" ${t.key===w.default_tier?'selected':''}>${esc(t.label)}</option>`).join('')}</select></div></div>
    <h3>各篇章的默认档位 <span class="hint" style="margin:0">每一话还可以在「分镜」里单独覆盖</span></h3>
    ${w.chapters.map(c=>`<div class="row" style="align-items:center;margin-bottom:6px"><span style="width:180px">${esc(c.name)}</span><select data-chtier="${esc(c.id)}" style="flex:1"><option value="">跟随作品默认</option>${S.tiers.map(t=>`<option value="${esc(t.key)}" ${t.key===c.tier?'selected':''}>${esc(t.label)}</option>`).join('')}</select></div>`).join('')}
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button class="alt" onclick="closeModal()">取消</button><button class="act" id="wsGo">保存</button></div>`);
  $('wsGo').onclick = async()=>{ await act(()=>api(`/api/works/${enc(w.id)}`, {style_line:$('wsStyle').value, negative:$('wsNeg').value, positive_negative_sentence:$('wsPos').value, default_size:[+$('wsW').value, +$('wsH').value], default_tier:$('wsTier').value}));
    for(const sel of $('dlg').querySelectorAll('[data-chtier]')) await api(`/api/works/${enc(w.id)}/chapters/${enc(sel.dataset.chtier)}`, {tier:sel.value});
    toast('已保存'); closeModal(); await loadWorks(); refreshPreview(); if(S.epNo) loadEp(S.epNo, true); };
};
$('importBtn').onclick = ()=>importDialog();
async function importDialog(src){
  modal(`<h2>从角色文档导入 · 预览</h2><div class="row"><div class="field"><label>文档目录（含 characters.md / wardrobe.md / style.md）</label><input type="text" id="imSrc" value="${esc(src||'~/Documents/comic/rent-five-hundred/source')}"></div><button class="alt" id="imLoad">读取</button></div><div id="imBody" style="margin-top:10px"><span class="spin"></span></div>`);
  const load = async()=>{
    try{ const pv = await api(`/api/import/preview?work=${enc(S.work)}&src=${enc($('imSrc').value)}`);
      $('imBody').innerHTML = `<table><tr><th>角色</th><th>身份段</th><th>服装（勾 = 性感）</th><th>状态</th></tr>${pv.characters.map(r=>`<tr><td>${esc(r.name)}<div class="ol">${esc(r.en_name)}</div></td><td>${r.identity?r.identity.length+' 字':'<span class="badge r">缺</span>'}</td>
        <td style="font-size:12px">${r.outfits.map(o=>`<label style="display:inline-flex;gap:3px;margin:0 8px 2px 0;color:var(--ink);font-size:12px"><input type="checkbox" data-ad="${r.id}:${esc(o.id)}" ${o.adult_only?'checked':''}>${esc(/^\d+$/.test(o.id)?o.id:o.zh)}</label>`).join('')}</td><td>${esc(r.change)}</td></tr>`).join('')}</table>
        <div class="warn">"性感 / 日常"是按文档备注推断的（例如柳玉 30 号写着"日常装"）。请逐项确认：这个标记决定孩子同框时能不能穿。</div>
        <div class="hint">你在工作台里改过的身份段 / 服装不会被覆盖。</div>
        <div class="row" style="justify-content:flex-end;margin-top:12px"><button class="alt" onclick="closeModal()">取消</button><button class="act" id="imGo">确认导入</button></div>`;
      $('imGo').onclick = async()=>{ const ov={}; $('imBody').querySelectorAll('[data-ad]').forEach(x=>ov[x.dataset.ad]=x.checked);
        const r = await act(()=>api('/api/import/apply', {work:S.work, src:$('imSrc').value, adult_overrides:ov}), '已导入'); const kept=r.report.filter(x=>x.kept.length);
        if(kept.length) toast('这些字段你改过，没有覆盖：'+kept.map(x=>x.name+'（'+x.kept.join('、')+'）').join('；'), 6000);
        closeModal(); await loadChars(); renderLib(); renderCast(); };
    }catch(e){ $('imBody').innerHTML = `<div class="block">${esc(e.message)}</div>`; }
  };
  $('imLoad').onclick = load; load();
}

/* ---------------- 形象卡 ---------------- */
let cc=null, co=null;
function openCard(cid, oid){ cc=cid; co=String(oid); $('libMain').style.display='none'; $('libCard').style.display='block'; switchTab('library'); fillCardSelects(); renderCard(); }
function closeCard(){ $('libCard').style.display='none'; $('libMain').style.display='block'; loadChars().then(renderLib); }
$('cardBack').onclick = closeCard;
function fillCardSelects(){
  $('cardChar').innerHTML = workChars().map(c=>`<option value="${c.id}" ${c.id===cc?'selected':''}>${esc(c.name)}</option>`).join('');
  $('cardOutfit').innerHTML = (S.byId[cc]?.outfits||[]).map(o=>`<option value="${esc(o.id)}" ${String(o.id)===co?'selected':''}>${esc(outfitLabel(o))}</option>`).join('');
}
$('cardChar').onchange = e=>{ cc=e.target.value; co=String(S.byId[cc].outfits[0]?.id||''); fillCardSelects(); renderCard(); };
$('cardOutfit').onchange = e=>{ co=e.target.value; renderCard(); };
let cardData = null;
const CELL = {front:'full', side:'full', back:'full', tq:'full', bust:'big', smile:'sm c5', profile:'sm c6', detail:'sm c7'};
async function renderCard(){
  if(!cc) return;
  const c = S.byId[cc];
  cardData = await api(`/api/cards/${cc}/${enc(co)}`);
  const n = cardData.panels.filter(p=>p.file).length;
  $('cardCrumb').textContent = `${c.name} / ${outfitShort(outfitOf(c,co))} 形象卡`;
  $('cardBar').style.width = (n/cardData.panels.length*100)+'%';
  $('cardProg').textContent = `${n} / ${cardData.panels.length} 格` + (cardData.panels.some(p=>p.running)?' · 生成中':'');
  const hasFace = c.refs.some(r=>r.role==='face');
  const useRef = c.ref_mode==='face', canGen = !useRef || c.mother_url || hasFace;
  $('cardMother').innerHTML = !useRef ? `不带参考图，按 <b>${esc(c.name)}</b> 的身份段和服装描述画（角色库里可改成带脸部截图）`
    : !canGen ? '<span style="color:var(--red)">设成了带脸部截图，但还没有母图，先在角色库指定</span>'
    : hasFace ? `每格用 <b>${esc(c.name)}</b> 的脸部参考图锁脸，衣服和姿势按这一格的提示词画`
    : `<span style="color:#9a6a12">还没有脸部参考图，会用整张母图当参考——模型会照搬母图的衣服、姿势和背景。先在角色库「从母图截取脸部」。</span>`;
  $('cardKey').disabled = !canGen || cardData.key_panels.every(k=>cardData.panels.find(p=>p.id===k).file);
  $('cardGen').disabled = !canGen || n===cardData.panels.length;
  $('cardLayout').disabled = !n;
  $('sheet').innerHTML = cardData.panels.map(p=>`<div class="cell ${CELL[p.id]} ${p.file?'':p.running?'run':'miss'}" data-p="${p.id}">${p.file?`<img src="/img/lib/${esc(p.file)}?t=${Date.now()%100000}">`:p.running?'生成中…':'缺'}${p.key?'<span class="key">★ 关键</span>':''}<span class="lb">${p.label}</span>${p.file?'<span class="st">✓</span>':p.running?'<span class="st">⏳</span>':''}</div>`).join('');
}
$('sheet').addEventListener('click', e=>{ const d=e.target.closest('[data-p]'); if(d) cellMenu(d.dataset.p); });
function cellMenu(pid){
  const p = cardData.panels.find(x=>x.id===pid);
  const hist = p.history.filter(h=>h.status==='success');
  modal(`<h2>${esc(S.byId[cc].name)} · ${esc(outfitShort(outfitOf(S.byId[cc],co)))} · ${p.label}</h2>
    <div class="hint" style="margin-top:0">这一格的提示词 = 画风行 + 本格构图（灰底）+ "… in the reference image — same face, same hair" + 身份段 + Outfit 行；参考图 = 脸部参考图或母图。</div>
    <h3>这一格出过的图（点一张换上）</h3>
    <div class="refs">${hist.map(h=>`<div class="ref" data-h="${h.id}" style="cursor:pointer"><img src="/img/job/${h.id}/0">${h.id===p.job?'✓ 当前使用':esc(h.id)}</div>`).join('')||'<span class="hint">还没有</span>'}</div>
    ${p.history.some(h=>['queued','running'].includes(h.status))?'<div class="hint"><span class="spin"></span> 有一张在排队 / 生成中</div>':''}
    <div class="row" style="justify-content:flex-end;margin-top:14px"><button class="act" id="cmGo">${p.file?'再出一张':'出这一格'}</button></div>`);
  $('dlg').querySelectorAll('[data-h]').forEach(x=>x.onclick=async()=>{ await act(()=>api(`/api/cards/${cc}/${enc(co)}/panel`, {job:x.dataset.h, pid}), '已换上'); closeModal(); renderCard(); });
  $('cmGo').onclick = ()=>needSvc('comfy', async()=>{ await act(()=>api(`/api/cards/${cc}/${enc(co)}/generate`, {work:S.work, panels:[pid], skip_running:false, tier:$('cardTier').value}), '已排队'); closeModal(); pollJobs(); renderCard(); });
}
$('cardKey').onclick = ()=>needSvc('comfy', async()=>{ const r=await act(()=>api(`/api/cards/${cc}/${enc(co)}/generate`, {work:S.work, panels:'key', tier:$('cardTier').value})); toast(`已排队 ${r.jobs.length} 格，约 ${fmtSec(r.jobs.length*tierAvg($('cardTier').value))}`); pollJobs(); renderCard(); });
$('cardGen').onclick = ()=>needSvc('comfy', async()=>{ const r=await act(()=>api(`/api/cards/${cc}/${enc(co)}/generate`, {work:S.work, panels:'missing', tier:$('cardTier').value})); toast(`已排队 ${r.jobs.length} 格，约 ${fmtSec(r.jobs.length*tierAvg($('cardTier').value))}，可以关掉页面，回来接着跑`, 4000); pollJobs(); renderCard(); });
$('cardLayout').onclick = async()=>{ const r = await act(()=>api(`/api/cards/${cc}/${enc(co)}/layout`, {})); openLb([{img:'/img/lib/'+r.file+'?t='+Date.now(), title:'形象卡拼版', sub:r.missing.length?'缺 '+r.missing.length+' 格（灰色占位）':r.file}],0); };

/* ================================================================ 任务 */
let tf='all';
document.querySelectorAll('[data-tf]').forEach(c=>c.onclick=()=>{ tf=c.dataset.tf; document.querySelectorAll('[data-tf]').forEach(x=>x.classList.toggle('sel',x===c)); renderTasks(); });
const TST = {running:'<span class="badge y">生成中</span>', queued:'<span class="badge">排队中</span>', success:'<span class="badge g">完成</span>', error:'<span class="badge r">失败</span>', lost:'<span class="badge r">已丢失</span>', cancelled:'<span class="badge k">已取消</span>'};
function renderTasks(){
  const qi = S.queueInfo||{}; const me = S.state?.machine;
  $('taskBasis').textContent = `等待时间按${qi.basis?'最近 '+qi.basis+' 张实测':'默认值'}估算（约 ${fmtSec(qi.avg)} / 张）`;
  $('pauseBtn').textContent = qi.paused ? '继续队列' : '暂停队列';
  const f = j => tf==='all' || (tf==='active'&&['running','queued'].includes(j.status)) || (tf==='done'&&j.status==='success') || (tf==='bad'&&['error','lost','cancelled'].includes(j.status));
  const rows = S.jobs.filter(j=>(!j.work||j.work===S.work)).filter(f).slice(0,200);
  $('taskBody').innerHTML = rows.map(j=>{
    const t = j.status==='running' ? (j.kind==='storyboard' ? (j.progress||'生成中') : '还需约 '+fmtSec(j.eta)) : j.status==='queued' ? '约 '+fmtSec(j.eta) : ['error','lost'].includes(j.status) ? '' : j.completed&&j.started ? fmtSec(j.completed-j.started) : '';
    const why = ['error','lost'].includes(j.status) ? `<b style="color:var(--red)">${esc(j.error||'')}</b><br>${esc(j.why||'')}` : esc(t);
    const mine = j.machine===me;
    let ops = '';
    if(mine && ['running','queued'].includes(j.status)) ops = (j.status==='queued'?`<button class="alt sm" data-a="front" data-j="${j.id}" title="提到最前">↑</button> `:'')+`<button class="alt sm" data-a="cancel" data-j="${j.id}">取消</button>`;
    else if(mine && ['error','lost','cancelled'].includes(j.status) && j.kind!=='storyboard') ops = (j.fix==='stop_ollama'?`<button class="act" style="padding:3px 10px;font-size:12px" data-a="fix" data-j="${j.id}">停掉分镜模型并重试</button> `:'')+`<button class="alt sm" data-a="retry" data-j="${j.id}">重试</button>`;
    else if(j.status==='success' && j.kind==='storyboard') ops = `<button class="alt sm" data-a="openep" data-j="${j.id}">打开</button>`;
    else if(j.status==='success' && j.img) ops = `<button class="alt sm" data-a="view" data-j="${j.id}">看图</button>`;
    return `<tr class="${j.status==='running'?'run':''}"><td>${j.img?`<img class="thumb" src="${j.img}" data-zoom="task" data-title="${esc(j.id)}">`:'<div class="thumb"></div>'}</td>
      <td style="white-space:nowrap"><b>${esc(j.id)}</b><div class="hint" style="margin:0">${({image:'角色出图',free:'自由提示词',card:'形象卡格',storyboard:'分镜'})[j.kind]||j.kind}${j.tier?' · '+esc(tierShort(j.tier)):''}</div></td>
      <td><div class="txt" title="${esc(j.label||'')}">${esc(j.label||'')}${j.ep?` · 第 ${esc(j.ep)} 话${j.shot_no?' 第 '+esc(j.shot_no)+' 镜':''}`:''}</div></td>
      <td>${mine?esc(j.machine):`<span class="badge b">${esc(j.machine)}</span>`}</td><td>${TST[j.status]||j.status}</td><td class="hint" style="margin:0">${why}</td><td style="white-space:nowrap">${ops}</td></tr>`;
  }).join('') || '<tr><td colspan="7"><div class="empty">没有任务</div></td></tr>';
}
$('taskBody').addEventListener('click', async e=>{
  const b = e.target.closest('button[data-a]'); if(!b) return; const id=b.dataset.j, a=b.dataset.a;
  if(a==='view') return jobDetail(id);
  if(a==='openep'){ const j=S.jobMap[id]; S.chap=j.chap; S.epNo=j.ep; fillWork(); return switchTab('story'); }
  if(a==='fix'){ await act(()=>api('/api/fix/stop_ollama', {job:id}), '已停掉分镜模型，任务重新排队'); return pollJobs(); }
  await act(()=>api(`/api/jobs/${id}/${a}`, {}), {cancel:'已取消', front:'已提前', retry:'已重新排队'}[a]); pollJobs();
});
$('pauseBtn').onclick = async()=>{ await api('/api/queue/'+(S.queueInfo?.paused?'resume':'pause'), {}); await pollJobs(); renderTasks(); };
$('clearBtn').onclick = async()=>{ if(confirm('清空所有排队中的任务？')){ await api('/api/queue/clear', {}); pollJobs(); } };
$('retryAllBtn').onclick = async()=>{ await act(()=>api('/api/queue/retry-failed', {}), '已重新排队'); pollJobs(); };

/* ================================================================ 文件库 */
function loadFilesSub(){ const s=curSeg('files'); ({imgs:loadGallery, picks:loadPicks, text:loadFiles, outs:loadOutputs})[s](); }
let gf='';
document.querySelectorAll('[data-gf]').forEach(c=>c.onclick=()=>{ gf=c.dataset.gf; document.querySelectorAll('[data-gf]').forEach(x=>x.classList.toggle('sel',x===c)); loadGallery(); });
function fillGallerySelects(){
  $('gChar').innerHTML = '<option value="">所有角色</option>'+workChars().map(c=>`<option value="${c.id}">${esc(c.name)}</option>`).join('');
  $('gChap').innerHTML = ((W()||{}).chapters||[]).map(c=>`<option value="${c.id}" ${c.id===S.chap?'selected':''}>篇章：${esc(c.name)}</option>`).join('')+'<option value="">整部作品</option>';
}
['gChar','gChap','gMachine'].forEach(id=>$(id).onchange=loadGallery);
let galItems = [];
$('gEp').oninput = debounce(()=>loadGallery(), 300);
async function loadGallery(){
  if(!S.work) return;
  const ms = new Set(S.jobs.map(j=>j.machine)); $('gMachine').innerHTML = '<option value="">两台机器</option>'+[...ms].map(m=>`<option ${m===$('gMachine').value?'selected':''}>${esc(m)}</option>`).join('');
  const r = await api(`/api/gallery?work=${enc(S.work)}&chap=${enc($('gChap').value)}&char=${enc($('gChar').value)}&st=${gf}&machine=${enc($('gMachine').value)}&ep=${enc(pad2($('gEp').value))}`);
  galItems = r.items;
  $('gal').innerHTML = r.items.map(j=>`<div class="gi ${j.pick==='rej'?'rej':''}" data-j="${j.id}">${j.img&&j.has_file?`<img src="${j.img}" loading="lazy">`:'<div style="height:230px;display:flex;align-items:center;justify-content:center;background:#eee4d6;color:var(--muted);font-size:12px">图在另一台电脑</div>'}
    <span class="pk">${j.pick==='pick'?'<span class="badge g">选用</span>':j.pick==='rej'?'<span class="badge r">淘汰</span>':''}</span>
    <span class="qk"><button data-q="pick">✓</button><button data-q="rej">✕</button></span>
    <div class="meta"><a href="#" data-d="1" style="float:right;color:var(--accent)">详情</a><b style="color:var(--ink)">${esc(j.label||'')}</b><br>${j.ep?'第 '+esc(j.ep)+' 话'+(j.shot_no?' · 第 '+esc(j.shot_no)+' 镜':''):'未归档'} · ${esc(j.id)}${j.machine!==S.state.machine?' <span class="badge b">'+esc(j.machine)+'</span>':''}</div></div>`).join('') || '<div class="empty">这里还没有图</div>';
}
$('gal').addEventListener('click', async e=>{
  const g = e.target.closest('[data-j]'); if(!g) return; const j = galItems.find(x=>x.id===g.dataset.j);
  const q = e.target.closest('[data-q]');
  if(q){ e.stopPropagation(); await act(()=>api(`/api/jobs/${j.id}/pick`, {st: j.pick===q.dataset.q?'none':q.dataset.q})); return loadGallery(); }
  if(e.target.closest('[data-d]')){ e.preventDefault(); return jobDetail(j.id); }
  const same = galItems.filter(x=>x.has_file && (j.shot ? x.shot===j.shot : (j.ep && x.ep===j.ep && x.shot_no===j.shot_no && j.shot_no)));
  openCmpJobs(same.length?same:[j], j.id, j.ep?`第 ${j.ep} 话 · 第 ${j.shot_no||'?'} 镜`:'未归档', `${(same.length||1)} 张候选`, loadGallery);
});
async function loadPicks(){
  if(!S.work) return;
  const t = await api('/api/picks?work='+enc(S.work));
  const jb = t.jobs;
  const cell = (jid, label, gotoArgs) => { const j = jb[jid]; return `<div class="pc">${j&&j.img?`<img src="${j.img}" data-pk="${jid}">`:`<div class="ph" ${gotoArgs?`data-goto='${JSON.stringify(gotoArgs)}'`:''} title="去分镜出这一镜">缺<br>${gotoArgs?'去出图 →':''}</div>`}${esc(label)}</div>`; };
  S.pickOrder = [];
  $('pickTree').innerHTML = t.chapters.map(ch=>`<h2 style="margin-top:6px">${esc(ch.name)} ${ch.chap===S.chap?'<span class="badge b">当前篇章</span>':''}</h2>` + (ch.eps.map(ep=>{
      const have = ep.shots.filter(s=>s.pick).length;
      const cells = ep.shots.map(s=>{ if(s.pick) S.pickOrder.push(s.pick); return cell(s.pick, '第 '+pad2(s.i)+' 镜', {chap:ch.chap, ep:ep.no, i:s.i-1}); }).join('') + ep.extra.map(jid=>{ S.pickOrder.push(jid); return cell(jid, jb[jid]?.shot_no?'第 '+jb[jid].shot_no+' 镜':jid); }).join('');
      return `<div class="ep"><h3>第 ${esc(ep.no)} 话 ${esc(ep.title||'')} ${ep.shots.length?`<span class="badge ${have===ep.shots.length?'g':'y'}">${have}/${ep.shots.length} 镜有图</span>`:''}</h3><div class="strip">${cells||'<span class="hint">还没有</span>'}</div></div>`;
    }).join('') || '<div class="hint" style="margin-bottom:16px">还没有分镜或选用的图</div>')).join('')
    + (t.unsorted.length?`<h2>未归档</h2><div class="strip">${t.unsorted.map(jid=>{ S.pickOrder.push(jid); return cell(jid, jid); }).join('')}</div>`:'');
  S.pickJobs = jb;
}
$('pickTree').addEventListener('click', e=>{
  const im = e.target.closest('[data-pk]');
  if(im){ const order = S.pickOrder.filter(x=>S.pickJobs[x]?.img);
    return openLb(order.map(jid=>{ const j=S.pickJobs[jid]; return {img:j.img, title:`${chapName(j.chap)} · 第 ${j.ep||'?'} 话 · 第 ${j.shot_no||'?'} 镜`, sub:`${j.label||''} · ${j.id}`,
      acts:[...(j.shot?[['在分镜里打开这一镜', ()=>{ closeLb(); gotoShot(j.chap, j.ep, j.shot); }]]:[]), ['基于这张改', ()=>{ closeLb(); tweakFrom(j); }],
            ['取消选用', async()=>{ await act(()=>api(`/api/jobs/${j.id}/pick`, {st:'none'}), '已取消选用'); closeLb(); loadPicks(); }]]}; }), order.indexOf(im.dataset.pk)); }
  const g = e.target.closest('[data-goto]');
  if(g){ const a = JSON.parse(g.dataset.goto); gotoShot(a.chap, a.ep, null, a.i); }
});
async function gotoShot(chap, ep, sid, idx){
  S.chap = chap; fillWork(); S.epNo = ep; switchTab('story'); await loadEp(ep);
  const i = sid ? S.ep.shots.findIndex(s=>s.id===sid) : idx;
  setTimeout(()=>{ const el = document.querySelector(`#shotList [data-shot="${i}"]`); if(el){ el.scrollIntoView({behavior:'smooth', block:'center'}); el.classList.add('flash'); setTimeout(()=>el.classList.remove('flash'),1400); } }, 100);
}
let fileTree = null, curFile = null;
async function loadFiles(){
  if(!S.work) return;
  fileTree = await api('/api/files?work='+enc(S.work));
  const row = (f, cls) => `<div class="fitem ${cls||''} ${f.path===curFile?'on':''}" data-f="${esc(f.path)}"><span>${esc(f.name)}</span><span class="m">${f.time}</span></div>`;
  $('fileList').innerHTML = `<div class="ftop"><span>📁 ${esc(W().name)}</span><a href="#" id="mkDir" style="color:var(--accent);font-weight:400;font-size:12px">＋ 文件夹</a></div>`
    + fileTree.dirs.map(d=>`<div class="fdir">${d.chapter?'📂':'🗂'} ${esc(d.label)} ${d.dir===S.chap?'<span class="badge b cur">当前篇章</span>':''}</div>` + (d.files.map(f=>row(f,'in')).join('') || '<div class="hint" style="margin:0 0 0 24px">（空）</div>')).join('')
    + `<div class="fgrp" style="margin-top:16px">未归属文件 · ${fileTree.unassigned.length}</div>` + fileTree.unassigned.map(f=>row(f,'un')).join('')
    + `<div class="fgrp" style="margin-top:16px">公共模板（所有作品通用）</div>` + fileTree.templates.map(f=>row(f)).join('');
  const all = fileTree.dirs.flatMap(d=>d.files).concat(fileTree.unassigned, fileTree.templates);
  if(!all.some(f=>f.path===curFile)) curFile = (all[0]||{}).path;
  if(curFile) showFile(curFile);
}
$('fileList').addEventListener('click', async e=>{
  const f = e.target.closest('[data-f]'); if(f){ curFile=f.dataset.f; document.querySelectorAll('#fileList .fitem').forEach(x=>x.classList.toggle('on', x.dataset.f===curFile)); return showFile(curFile); }
  if(e.target.id==='mkDir'){ e.preventDefault(); const d=prompt('文件夹名'); if(d){ await act(()=>api('/api/files/mkdir', {work:S.work, dir:d})); loadFiles(); } }
});
async function showFile(p){
  let r; try{ r = await api('/api/files/read?path='+enc(p)); }catch(e){ r = {content:'✗ '+e.message, binary:true}; }
  const name = p.split('/').pop(), unassigned = p.includes('/_unassigned/'), tpl = p.startsWith('templates/'), text = !r.binary;
  $('fName').innerHTML = `${esc(name)} <span class="hint" style="margin:0">${esc(p)}</span>`;
  $('fBody').textContent = r.content || r.error || '';
  const acts = [];
  if(text && !tpl) acts.push(['用来生成分镜','story']);
  if(/characters\.md$|wardrobe\.md$|style\.md$/.test(name)) acts.push(['导入角色库','import']);
  if(/storyboard.*\.md$/.test(name) && !tpl) acts.push(['填入批量','batch']);
  if(text) acts.push(['编辑','edit']);
  if(unassigned) acts.push(['移入当前作品…','move']);
  if(!tpl) acts.push(['删除','del']);
  $('fActs').innerHTML = acts.map(([l,a])=>`<button class="alt sm" data-fa="${a}">${l}</button>`).join('');
}
$('fActs').addEventListener('click', async e=>{
  const a = e.target.dataset.fa; if(!a) return; const p = curFile;
  if(a==='story'){ switchTab('story'); await loadStorySources(); $('storySrc').value = p; return; }
  if(a==='import') return importDialog('~/Documents/comic/工作台/'+p.split('/').slice(0,-1).join('/'));
  if(a==='batch'){ switchTab('gen'); setSeg('gen','batch'); $('batchText').value = $('fBody').textContent.split('\n').filter(l=>/^\d+ /.test(l)).map(l=>l.replace(/^\d+ /,'')).join('\n'); return parseBatch(); }
  if(a==='edit'){ $('fBody').outerHTML = `<textarea id="fEdit" class="mono-in" style="min-height:480px">${esc($('fBody').textContent)}</textarea><div class="row" style="justify-content:flex-end;margin-top:8px"><button class="act" id="fSave">保存</button></div>`; $('fSave').onclick = async()=>{ await act(()=>api('/api/files/write', {path:p, content:$('fEdit').value}), '已保存'); $('fEdit').nextElementSibling.remove(); $('fEdit').outerHTML='<div class="promptbox" id="fBody" style="max-height:520px"></div>'; showFile(p); }; return; }
  if(a==='move'){ modal(`<h2>移入「${esc(W().name)}」</h2><label>放到哪个文件夹</label><select id="mvDir">${fileTree.dirs.map(d=>`<option value="${esc(d.dir)}" ${d.dir===S.chap?'selected':''}>${esc(d.label)}</option>`).join('')}</select><div class="row" style="justify-content:flex-end;margin-top:12px"><button class="alt" onclick="closeModal()">取消</button><button class="act" id="mvGo">移入</button></div>`);
    $('mvGo').onclick = async()=>{ const r = await act(()=>api('/api/files/move', {path:p, work:S.work, dir:$('mvDir').value}), '已移入'); curFile=r.path; closeModal(); loadFiles(); }; return; }
  if(a==='del' && confirm('删除 '+p+'？')){ await act(()=>api('/api/files/delete', {path:p}), '已删除'); curFile=null; loadFiles(); }
});
$('upBtn').onclick = ()=>$('upFile').click();
$('upFile').onchange = async e=>{ for(const f of e.target.files){ await act(()=>fileB64(f).then(d=>api('/api/files/upload', {work:S.work, dir:S.chap, name:f.name, data:d}))); } toast('已上传到 '+chapName(S.chap)); e.target.value=''; loadFiles(); };
$('browseBtn').onclick = ()=>browseDir('');
async function browseDir(p){
  const r = await api('/api/browse?p='+enc(p));
  if(r.error) return toast('✗ '+r.error);
  if(r.roots){ return modal(`<h2>浏览本机目录</h2>${r.roots.map(x=>`<div class="fitem" data-bp="${esc(x)}"><span>📁 ${esc(x)}</span></div>`).join('')||'<div class="hint">本机设置里还没有可浏览的目录</div>'}`), bindBrowse(); }
  modal(`<h2>${esc(r.path)}</h2><div class="row" style="gap:6px;margin-bottom:8px"><button class="alt sm" data-bp="${esc(r.parent)}">↑ 上一级</button><button class="alt sm" data-bp="">回到根目录</button>
    <select id="bpDir" style="width:auto;margin-left:auto;padding:3px 6px;font-size:12px">${(fileTree?.dirs||[]).map(d=>`<option value="${esc(d.dir)}" ${d.dir===S.chap?'selected':''}>复制到：${esc(d.label)}</option>`).join('')}</select></div>
    <div style="max-height:60vh;overflow:auto">${r.items.map(i=> i.dir?`<div class="fitem" data-bp="${esc(i.path)}"><span>📁 ${esc(i.name)}</span></div>`:`<div class="fitem"><span>${esc(i.name)}</span><span class="m"><button class="alt sm" data-cp="${esc(i.path)}">复制进作品</button></span></div>`).join('')}</div>`);
  bindBrowse();
}
function bindBrowse(){ $('dlg').onclick = async e=>{ const b=e.target.closest('[data-bp]'); if(b) return browseDir(b.dataset.bp); const c=e.target.closest('[data-cp]'); if(c){ await act(()=>api('/api/browse/copy', {path:c.dataset.cp, work:S.work, dir:($('bpDir')||{}).value||S.chap}), '已复制'); } }; }
async function loadOutputs(){
  const r = await api('/api/outputs?q='+enc($('outQ').value)); $('outDir').textContent = r.dir;
  $('outGrid').innerHTML = r.items.map(i=>`<div data-o="${esc(i.name)}"><img src="${i.url}" loading="lazy">${esc(i.name)}</div>`).join('') || '<div class="empty">没有图</div>';
}
$('outQ').oninput = debounce(loadOutputs, 300);
$('outGrid').onclick = e=>{ const d=e.target.closest('[data-o]'); if(!d) return;
  modal(`<h2>${esc(d.dataset.o)}</h2><div class="two"><img src="/img/out/${esc(d.dataset.o)}" data-zoom="out"><div><label>设为哪个角色的</label><select id="oChar">${S.chars.map(c=>`<option value="${c.id}">${esc(c.name)}${c.project?'':'（未归属）'}</option>`).join('')}</select>
    <div class="row" style="gap:6px;margin-top:10px"><button class="act" data-r="mother">母图</button><button class="alt" data-r="std">标准脸</button><button class="alt" data-r="face">脸部参考图</button><button class="alt" data-r="ref">普通参考图</button></div></div></div>`);
  $('dlg').querySelectorAll('[data-r]').forEach(b=>b.onclick=async()=>{ await act(()=>api(`/api/characters/${$('oChar').value}/refs`, {out:d.dataset.o, role:b.dataset.r}), '已添加'); closeModal(); await loadChars(); });
};

/* ================================================================ 本机设置 */
let CFG = null, WFS = [];
function goSet(id){ const el=$(id); if(!el) return; el.scrollIntoView({behavior:'smooth', block:'start'}); el.classList.add('hl'); setTimeout(()=>el.classList.remove('hl'),1200); }
document.querySelector('.setnav').addEventListener('click', e=>{ const a=e.target.closest('[data-go]'); if(a) goSet(a.dataset.go); });
$('wizLink').onclick = ()=>openWizard(0);
const F = (label, path, opts={}) => { const v = path.split('.').reduce((o,k)=>o?.[k], CFG) ?? '';
  const inp = opts.area ? `<textarea class="mono-in" data-cfg="${path}" style="min-height:${opts.h||52}px">${esc(Array.isArray(v)?v.join('\n'):v)}</textarea>`
    : opts.select ? `<select data-cfg="${path}" class="mono-in">${opts.select.map(o=>`<option value="${esc(o[0])}" ${String(v)===String(o[0])?'selected':''}>${esc(o[1])}</option>`).join('')}</select>`
    : opts.check ? `<label style="display:flex;gap:6px;color:var(--ink);font-size:13px;margin:8px 0 0"><input type="checkbox" data-cfg="${path}" ${v?'checked':''}> ${esc(opts.check)}</label>`
    : `<input type="text" class="${opts.mono===false?'':'mono-in'}" data-cfg="${path}" value="${esc(v)}" style="${opts.w?'max-width:'+opts.w+'px':''}">`;
  return `<div class="kvrow"><label>${label}</label><div>${inp}${opts.hint?`<div class="hint">${opts.hint}</div>`:''}</div></div>`; };
async function loadSettings(){
  const r = await api('/api/config'); CFG = r.config; WFS = r.workflows;
  const st = S.state.services; const wfOpts = WFS.map(w=>[w,w]);
  $('setForm').innerHTML = `
    <div class="card" id="s-machine"><h2>本机</h2>${F('机器名','machine',{w:200,hint:`出图记录写到 <code>jobs/${esc(CFG.machine)}.json</code>，任务编号带前缀 <code>${esc(CFG.machine)}-</code>。建好以后不要再改。`})}${F('工作台端口','port',{w:120,hint:'改了要重启工作台'})}
      ${CFG._has_local?'':'<div class="warn">这台电脑还没有 config.local.json，现在用的是示例默认值。点下面「保存」就会生成。</div>'}</div>
    <div class="card" id="s-comfy"><h2>ComfyUI <span class="badge ${st.comfy.online?'g':'k'}">${st.comfy.online?'在线':'未运行'}</span><span style="margin-left:auto;display:flex;gap:6px"><button class="alt sm" data-test="comfy">测试连接 / 启动命令</button></span></h2>
      ${F('服务地址','comfyui.url')}${F('启动命令','comfyui.start_cmd',{area:1,hint:'改端口时记得同时改上面的服务地址。'})}${F('工作目录','comfyui.cwd')}${F('环境变量','comfyui.env',{area:1,hint:'每行一个 名字=值，可留空。'})}
      ${F('停止方式','comfyui.stop_mode',{select:[['kill','结束工作台启动的那个进程（推荐）'],['custom','运行自定义停止命令']]})}${F('自定义停止命令','comfyui.stop_cmd',{hint:'例如 pkill -f "main.py --port 8188"'})}${F('','comfyui.allow_stop_external',{check:'也允许停止「外部运行中」的 ComfyUI（你自己手动开的）'})}
      ${F('启动超时（秒）','comfyui.start_timeout',{w:100})}${F('输出目录','comfyui.output_dir',{hint:'出完的图从这里取，选用后复制进仓库。'})}
      <div class="kvrow"><label>出图档位</label><div><table><tr><th>档位</th><th>显示名</th><th>工作流模板</th><th></th></tr>
        ${Object.keys(CFG.comfyui.tiers||{}).map(k=>`<tr><td><b>${esc(k)}</b></td><td><input type="text" data-cfg="comfyui.tiers.${k}.label" value="${esc(CFG.comfyui.tiers[k].label||'')}" style="padding:4px 6px;font-size:12px"></td>
          <td><select class="mono-in" data-cfg="comfyui.tiers.${k}.workflow" style="padding:4px 6px">${wfOpts.map(o=>`<option ${o[0]===CFG.comfyui.tiers[k].workflow?'selected':''}>${esc(o[0])}</option>`).join('')}</select></td>
          <td><button class="alt sm" data-wfd="${esc(k)}">检测</button></td></tr>`).join('')}</table>
        <div class="hint" id="wfInfo">篇章 / 每一话可以选用哪一档；lora8、turbo 都是 CFG 1，负面词基本不起作用。</div></div></div>
      ${F('本机默认档位','comfyui.default_tier',{select:Object.keys(CFG.comfyui.tiers||{}).map(k=>[k, CFG.comfyui.tiers[k].label||k])})}
      <div class="kvrow"><label></label><div><div class="row" style="gap:6px"><input type="text" id="wfImport" class="mono-in" placeholder="~/ComfyUI/user/default/workflows/xxx.json" style="flex:1"><button class="alt sm" id="wfImportBtn">从 ComfyUI 导入工作流</button></div><div class="hint" id="wfInfo">模板放在仓库的 workflows/${esc(CFG.machine)}/。界面格式的工作流导入时会自动转成 API 格式（需要 ComfyUI 在线）。</div></div></div></div>
    <div class="card" id="s-ollama"><h2>分镜模型（Ollama） <span class="badge ${st.ollama.online?'g':'k'}">${st.ollama.online?'在线':'未运行'}</span><span style="margin-left:auto;display:flex;gap:6px"><button class="alt sm" data-test="ollama">测试连接 / 启动命令</button></span></h2>
      ${F('服务地址','ollama.url')}
      <div class="kvrow"><label>模型</label><div><div class="row" style="gap:8px;align-items:center"><input type="text" class="mono-in" data-cfg="ollama.model" value="${esc(CFG.ollama.model)}" style="max-width:220px"><button class="alt sm" id="pullBtn">下载模型</button>${st.ollama.installed===false?'<span class="badge r">这台电脑还没下载</span>':st.ollama.installed?'<span class="badge g">已安装</span>':''}</div>
        <div class="hint">Windows 那边如果用的是自建模型（如 qwen3-8b），两台电脑可以用不同的模型名。</div></div></div>
      ${F('启动方式','ollama.start_mode',{select:[['app','打开 Ollama 应用（装的是 Ollama.app 时推荐）'],['serve','命令行 ollama serve（由工作台管理进程）'],['custom','自定义命令']]})}${F('启动命令','ollama.start_cmd')}
      ${F('','ollama.warm',{check:'启动后预热模型'})}${F('保持在内存（分钟）','ollama.keep_alive_min',{w:100})}
      ${F('停止方式','ollama.stop_mode',{select:[['quit_app','先卸载模型，再退出 Ollama 应用'],['unload','只卸载模型，不关 Ollama（占内存很少）'],['kill','先卸载模型，再结束工作台启动的进程'],['custom','先卸载模型，再运行自定义停止命令']]})}${F('停止命令','ollama.stop_cmd')}</div>
    <div class="card" id="s-sync"><h2>GitHub 同步 <span class="badge ${S.state.sync.ok?'g':'k'}">${S.state.sync.ok?'仓库已就绪':esc(S.state.sync.error||'')}</span></h2>
      ${F('远程仓库','sync.remote',{hint:'例如 git@github.com:你的账号/workbench.git。仓库和登录凭证需要你自己在 GitHub 上建好。'})}${F('分支','sync.branch',{w:160, hint:'留空 = 用当前分支'+(S.state.sync.branch?'（现在是 '+esc(S.state.sync.branch)+'）':'')})}
      <div class="kvrow"><label></label><div><button class="alt sm" id="gitInit">初始化本地仓库并设置远程</button> <span class="hint" id="gitInfo">${S.state.sync.ok?`library/ 目前 ${S.state.sync.size_mb} MB${S.state.sync.size_mb>500?'，偏大，考虑 Git LFS':''}`:''}</span></div></div></div>
    ${S.state.system==='win'?`<div class="card" id="s-legacy"><h2>旧版任务记录</h2>
      <div class="hint">把旧工作台（Windows 版）的 <code>jobs.json</code> 并进这台电脑的记录（<code>jobs/${esc(S.state.machine)}.json</code>）。只做一次；重复导入会跳过已有的。没跑完的旧任务标为「已丢失」。</div>
      <div class="row" style="gap:6px;align-items:center"><input type="text" id="legacyPath" placeholder="例如 D:\\AI\\工作台\\jobs.json" style="flex:1"><button class="alt sm" id="legacyGo">导入</button></div></div>`:''}
    <div class="card" id="s-dirs"><h2>文件库目录</h2>${F('可浏览的本机目录','browse_dirs',{area:1,h:70,hint:'「文件库 → 浏览本机目录…」能看到的地方，每行一个。'})}</div>
    <div class="card" id="s-notify"><h2>完成提醒</h2><div class="radio">
      ${F('','notify.system',{check:'出图 / 形象卡 / 分镜完成时弹系统通知'})}<div><button class="alt sm" id="askNotify">允许浏览器通知</button></div>
      ${F('','notify.sound',{check:'同时响一声提示音'})}${F('','notify.only_hidden',{check:'只在工作台页面不在前台时提醒'})}${F('','notify.batch_only',{check:'整批任务全部完成时才提醒（而不是每张）'})}</div></div>
    <div class="row" style="justify-content:flex-end;gap:8px;position:sticky;bottom:0;background:var(--bg);padding:12px 0"><button class="act" id="cfgSave">保存</button></div>`;
}
function collectCfg(){
  const c = JSON.parse(JSON.stringify(CFG));
  $('setForm').querySelectorAll('[data-cfg]').forEach(el=>{ const ks=el.dataset.cfg.split('.'); let o=c; ks.slice(0,-1).forEach(k=>o=o[k]=o[k]||{});
    let v = el.type==='checkbox' ? el.checked : el.value;
    if(ks[ks.length-1]==='browse_dirs') v = v.split('\n').map(x=>x.trim()).filter(Boolean);
    if(['port','start_timeout','keep_alive_min'].includes(ks[ks.length-1])) v = +v;
    o[ks[ks.length-1]] = v; });
  return c;
}
$('setForm').addEventListener('click', async e=>{
  const t = e.target;
  if(t.id==='cfgSave'){ const r = await act(()=>api('/api/config', {config:collectCfg()}), '已保存到 config.local.json（只在这台电脑）'); CFG=r.config; await loadTiers(); return pollState(); }
  if(t.dataset.test){ await api('/api/config', {config:collectCfg()}); const r = await api(`/api/service/${t.dataset.test}/test`, {}); return modal(`<h2>测试</h2><div class="term">${r.online?'✓ 连接正常'+(r.version?'（版本 '+esc(r.version)+'）':''):'✗ 连不上服务地址'}\n\n${esc(r.start)}</div>`); }
  if(t.id==='pullBtn'){ await api('/api/config', {config:collectCfg()}); return act(()=>api('/api/ollama/pull', {}), '开始下载，进度显示在顶栏'); }
  if(t.dataset.wfd){ const p = $('setForm').querySelector(`[data-cfg="comfyui.tiers.${t.dataset.wfd}.workflow"]`).value; const d = await act(()=>api('/api/workflows/detect', {path:p}));
    $('wfInfo').innerHTML = `<b>${esc(t.dataset.wfd)}</b>：正面词 ✓ · 负面词 ${d.negative?'✓':'✗（'+esc(d.negative_why)+'）'} · 参考图 ${d.refs?'✓ 最多 '+d.max_refs+' 张':'✗'} · 尺寸 ${d.size?'✓':'✗'} · 种子 ${d.seed?'✓':'✗'}${d.warnings.length?' · ⚠ '+esc(d.warnings.join('；')):''}`; return; }
  if(t.id==='wfImportBtn'){ const r = await act(()=>api('/api/workflows/import', {path:$('wfImport').value}), '已导入'); await loadSettings(); $('wfInfo').textContent = '已导入 '+r.path; return; }
  if(t.id==='legacyGo'){ const r = await act(()=>api('/api/migrate/legacy_jobs', {path:$('legacyPath').value.trim()})); if(r) toast(`找到 ${r.found} 条，新增 ${r.added} 条`, 4000); return; }
  if(t.id==='gitInit'){ await api('/api/config', {config:collectCfg()}); const r = await act(()=>api('/api/sync/init', {remote:$('setForm').querySelector('[data-cfg="sync.remote"]').value})); toast(r.log||'已初始化', 4000); await pollState(); return loadSettings(); }
  if(t.id==='askNotify'){ try{ const p = await Notification.requestPermission(); toast(p==='granted'?'已允许系统通知':'浏览器没有允许通知'); }catch(err){ toast('这个浏览器不支持系统通知'); } }
});

/* ================================================================ 首次使用向导 */
async function openWizard(k){
  const st = S.state;
  const steps = ['本机设置','GitHub 仓库','导入现有文件','完成'];
  let body = '';
  if(k===0) body = `<p>检测到：<b>${st.system==='mac'?'macOS':'Windows'}</b>${st.memory?' · 内存 '+st.memory[1]+' GB':''}</p>
    <div class="${st.services.comfy.online?'ok':'warn'}">${st.services.comfy.online?'✓ 找到正在运行的 ComfyUI':'ComfyUI 没在运行；可以稍后在本机设置里填启动命令'}</div>
    <div class="${st.services.ollama.online?'ok':'warn'}">${st.services.ollama.online?'✓ 找到 Ollama'+(st.services.ollama.installed===false?'，但分镜模型 '+esc(st.services.ollama.model)+' 还没下载':''):'Ollama 没在运行'}</div>
    <label style="margin-top:10px">给这台电脑起个名字</label><input type="text" id="wzName" value="${esc(st.machine)}" style="max-width:200px">`;
  if(k===1) body = `<div class="radio"><label><input type="radio" name="wzr" value="new" checked> 这是第一台电脑：在这里新建仓库，以后推到 GitHub</label><label><input type="radio" name="wzr" value="clone"> 另一台电脑已经建好了：从 GitHub 拉取</label></div>
    <label style="margin-top:10px">远程仓库地址（可以先空着）</label><input type="text" id="wzRemote" class="mono-in" placeholder="git@github.com:你的账号/workbench.git"><div class="hint">GitHub 上的仓库和登录凭证需要你先自己建好。</div>`;
  if(k===2){ const p = await api('/api/migrate/plan'); body = `<p>在 <code>~/Documents/comic/</code> 找到这些，建议这样归位（<b>只复制，原文件不动</b>）：</p><table><tr><th>文件</th><th>放到</th></tr>${p.items.map(i=>`<tr><td style="font-size:12px">${esc(i.src.replace(/^.*\/comic\//,''))}</td><td>${esc(i.to)}</td></tr>`).join('')||'<tr><td colspan="2">没找到</td></tr>'}</table>
    <label style="display:flex;gap:6px;margin-top:10px;color:var(--ink);font-size:13px"><input type="checkbox" id="wzChars" checked> 同时从角色文档导入角色库，并把各篇章的 storyboard.md 导入成分镜</label>`; }
  if(k===3) body = `<div class="ok">✓ 都准备好了。</div><p>建议下一步：在「分镜」里打开一话，设好「本话服装」，每镜点「出图」。挑到满意的图，在详情里「设为标准脸」，以后出图时会推荐它的种子。</p>`;
  modal(`<h2>首次使用向导</h2><div class="wz-steps">${steps.map((s,i)=>`<span class="${i===k?'on':i<k?'done':''}">${i+1}. ${s}</span>`).join('')}</div>${body}<div id="wzLog"></div>
    <div class="row" style="justify-content:space-between;margin-top:16px"><button class="alt" id="wzBack">${k?'上一步':'以后再说'}</button><button class="act" id="wzNext">${k<3?'下一步':'开始使用'}</button></div>`);
  $('wzBack').onclick = ()=> k ? openWizard(k-1) : closeModal();
  $('wzNext').onclick = async ()=>{
    try{
      if(k===0){ const c = (await api('/api/config')).config; c.machine = $('wzName').value.trim()||c.machine; await api('/api/config', {config:c}); }
      if(k===1){ const mode = document.querySelector('input[name=wzr]:checked').value, remote=$('wzRemote').value.trim();
        if(remote){ const c=(await api('/api/config')).config; c.sync=Object.assign(c.sync||{}, {remote}); await api('/api/config', {config:c}); }
        const r = await api('/api/sync/init', {mode, remote}); if(r.log) $('wzLog').innerHTML = `<div class="term">${esc(r.log)}</div>`; if(r.ok===false) return; }
      if(k===2){ $('wzLog').innerHTML = '<span class="spin"></span> 导入中…'; const r = await api('/api/migrate/run', {import_chars:$('wzChars').checked}); $('wzLog').innerHTML = `<div class="term">${esc(r.log.join('\n')||'没有需要导入的')}</div>`; await loadWorks(); if(!S.work && S.works.length){ S.work=S.works[0].id; S.chap=(S.works[0].chapters.slice(-1)[0]||{}).id; } await new Promise(r=>setTimeout(r,1200)); }
      if(k===3){ closeModal(); await pollState(); return onContext(); }
      openWizard(k+1);
    }catch(e){ toast('✗ '+e.message, 5000); }
  };
}

/* ================================================================ 使用说明 */
$('helpBtn').onclick = ()=>modal(`<h2>使用说明</h2><ol style="padding-left:18px;font-size:13px">
  <li><b>第一次用</b>：「⚙ 本机设置 → 首次使用向导」，会把 ~/Documents/comic 里的文件和角色文档导进来。</li>
  <li><b>准备角色</b>：在「角色库」核对身份段和衣橱——出图默认<b>不带参考图</b>，长相全靠身份段文字。挑到满意的图后「设为标准脸」，工作台会记住它的种子供下次参考。形象卡用来人眼核对造型，不是必需的。</li>
  <li><b>写分镜</b>：在「分镜」贴原文或选文件生成；工作台按称呼识别出场角色。需要先启动分镜模型。</li>
  <li><b>出图</b>：在分镜里设好「本话服装」，每镜点「出图」，候选图直接出现在镜头卡片里；点候选图进入对比，按 1 选用。</li>
  <li><b>同步</b>：右上角「同步」把角色库、形象卡、分镜、选用图推到 GitHub，另一台电脑同步后就能看到。</li></ol>
  <h3>安装和配置</h3><div class="hint">Mac / Windows 怎么装、本机设置怎么填、Windows 怎么导入工作流，见工作台目录下的 <code>README.md</code>。</div>
  <h3>出图红线</h3><div class="block">孩子（诗诗）同框时，所有人只能穿日常服装，工作台会直接拦截。</div>`);

/* ================================================================ 启动 */
(async function init(){
  await pollState();
  await loadWorks(); await loadChars(); await loadStyles(); await loadTiers();
  S.work = pref.get('work', null); if(!S.works.find(w=>w.id===S.work)) S.work = (S.works[0]||{}).id || null;
  const chs = (W()||{}).chapters||[]; S.chap = pref.get('chap', null); if(!chs.find(c=>c.id===S.chap)) S.chap = (chs[chs.length-1]||{}).id || null;
  fillWork(); fillGallerySelects();
  const f = workChars()[0]; if(f) cast = [{cid:f.id, outfit:String((f.outfits[0]||{}).id||''), ref:'auto'}];
  renderCast(); await pollJobs();
  ['gen','files'].forEach(g=>setSeg(g, curSeg(g)));
  const [ht, hs] = location.hash.slice(1).split('/');
  if(ht && $('tab-'+ht)){ if(hs) setSeg(ht, hs); switchTab(ht); } else switchTab(pref.get('tab','gen'));
  setInterval(pollState, 4000); setInterval(pollJobs, 3000);
  if(!S.state.has_local || !S.works.length) openWizard(0);
})();
