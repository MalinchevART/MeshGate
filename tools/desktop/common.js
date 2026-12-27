const $=s=>document.querySelector(s);let L=(navigator.language||'').startsWith('bg')?'bg':'en';
const T=k=>(D[k]?D[k][L==='bg'?0:1]:null)??k;
const post=async(n,b)=>{const r=await fetch(n,{method:'POST',body:JSON.stringify(b||{})});const j=await r.json();if(!r.ok)throw new Error(j.error);return j};
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const mark={ok:'✓',fail:'✕',missing:'!',warn:'!',wait:'·',run:''};
const row=(st,name,why,note)=>`<div class="row"><span class="i ${st}">${mark[st]??''}</span><strong>${esc(name)}</strong><small>${esc(why)}</small><em>${esc(note)}</em></div>`;
function err(e){const m=String(e);if(D['e.'+m])return T('e.'+m);const k=m.match(/^(?:check:)?([a-z-]+)/)?.[1];return (D['e.'+k]?T('e.'+k):T('e.other'))+'\n'+m}
function lang(l){L=l;document.documentElement.lang=l;document.querySelectorAll('[data-t]').forEach(e=>{e.innerHTML=T(e.dataset.t)});document.querySelectorAll('.lang button').forEach(b=>{b.className=b.dataset.l===l?'on':''});draw()}
document.querySelectorAll('.lang button').forEach(b=>b.onclick=()=>lang(b.dataset.l));
setInterval(()=>fetch('job').catch(()=>{}),20000);
