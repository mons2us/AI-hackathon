/* FormProof 툴형 화면 (?ui=pro): index.html 의 기능은 그대로 쓰고 배치 · 표시만 바꿈.
   - 단계별 배치 (body.st-input · st-spec · st-design · st-opt · st-done)
   - 설계 사양 단계: AI 가 읽은 요구 → 물리 조건 (설계 사양 행의 인용 · 근거 그대로)
   - 최적화: 진행 띠 · 분포 창(응력 · 온도) 크게 · 과정 그래프 크게, 흔들림 창은 숨김(물리 AI 가 예측하지 않음)
   - 결과: 결과 띠 + 초기 ↔ 최적 비교(같은 색 척도) 기본, 계산 기록(실제로 일어난 단계 · 측정값만), 상태 표시줄 */
(function(){
if(new URLSearchParams(location.search).get('ui')!=='pro')return;
const B=document.body;B.classList.add('pro');
const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
const strip=h=>String(h||'').replace(/<[^>]+>/g,'');

// ---------- 화면 요소 추가
$('#steps').insertAdjacentHTML('beforeend','<span class="step"><i>5</i>제작 파일</span>');
$('header.top .brand').insertAdjacentHTML('afterend','<span class="hproj" id="hProj"></span>');
$('header.top .brand-r').insertAdjacentHTML('beforebegin','<button class="hbtn" id="hLeft" hidden>입력 · 설계 사양</button>');
$('.wrap').insertAdjacentHTML('beforeend','<footer class="sbar"><span class="sdot" id="sbDot"></span><span id="sbMsg">준비됨</span><span class="sr" id="sbR">단위 mm</span></footer>');
$('#vMain').insertAdjacentHTML('beforeend','<div class="pban" id="optBan" hidden></div><div class="resbar" id="resBar" hidden></div><div class="reqmap" id="reqMap" hidden></div>');
$('#optimize').insertAdjacentHTML('beforebegin','<div class="plog" id="plog" hidden><div class="plh">계산 기록</div><div id="plogB"></div></div>');
SMALL.forEach(s=>$(s).insertAdjacentHTML('beforeend','<span class="ftag"></span>'));
$('.grid>section').insertAdjacentHTML('afterbegin','<div class="rail" id="rail" title="입력 · 설계 사양 펼치기"><span class="ri"><i>✓</i>1 입력</span><span class="ri"><i>✓</i>2 설계 사양</span><span class="rx">›</span></div>');
$('#rail').onclick=()=>$('#hLeft').onclick();
$('#hLeft').onclick=()=>{B.classList.toggle('showleft');$('#hLeft').classList.toggle('on',B.classList.contains('showleft'));relayout();};
['#optBan','#resBar','#reqMap'].forEach(s=>$(s).addEventListener('pointerdown',e=>e.stopPropagation()));

// ---------- 단계별 배치
const STAGES=['input','spec','design','opt','done'];
function relayout(){const f=()=>{if(window.V3&&V3.box)fitSmall();if(typeof spark==='function')spark();};requestAnimationFrame(f);setTimeout(f,280);setTimeout(f,560);}
function stage(s){
  STAGES.forEach(x=>B.classList.remove('st-'+x));B.classList.add('st-'+s);
  $('#reqMap').hidden=!(s==='spec'&&S.spec);
  $('#hLeft').hidden=!['design','opt','done'].includes(s);
  if(!['design','opt','done'].includes(s)){B.classList.remove('showleft');$('#hLeft').classList.remove('on');}
  if(s!=='opt')$('#optBan').hidden=true;
  if(s!=='done')$('#resBar').hidden=true;
  relayout();
}
const _setStep=window.setStep;
window.setStep=function(n){if(n===3&&S._done)n=4;_setStep(n);stage(STAGES[n]);};

// ---------- 상태 표시줄 (머리줄 단계 설명과 같은 내용)
const _guide=window.guide;
window.guide=function(a,b){_guide(a,b);$('#sbMsg').innerHTML=`<b>${a}</b>${b}`;};
function busy(on){$('#sbDot').classList.toggle('run',!!on);}

// ---------- 분포 창 꼬리표 (AI 예측 · 정밀 계산 · 초기 설계)
const _setPhase=window.setPhase;
window.setPhase=function(a,b){_setPhase(a,b);
  $$('.vp .ftag').forEach(e=>{e.textContent=b==='초기 설계'?'정밀 시뮬레이션':b;e.className='ftag'+(b==='AI 예측'?'':' fem');});};

// ---------- 계산 기록: 실제로 일어난 단계와 측정값만
function plog(html,run){const b=$('#plogB');$('#plog').hidden=false;
  if(b.lastElementChild&&b.lastElementChild.classList.contains('run'))b.lastElementChild.remove();
  b.insertAdjacentHTML('beforeend',`<div class="${run?'run':''}"><i>${run?'▶':'✓'}</i><span>${html}</span></div>`);const pl=$('#plog');requestAnimationFrame(()=>pl.scrollTop=pl.scrollHeight);}
function plogReset(){$('#plogB').innerHTML='';$('#plog').hidden=true;}

// ---------- 설계 사양: AI 가 읽은 요구 → 물리 조건
const _showSpec=window.showSpec;
window.showSpec=function(data,animate){
  _showSpec(data,animate);
  const rows=data.rows||[],G=[];
  rows.forEach(r=>{let g=G.find(x=>x.group===r.group);if(!g){g={group:r.group,rows:[],quote:null,from:r.from||[],basis:r.basis,source:r.source};G.push(g);}g.rows.push(r);if(!g.quote&&r.quote)g.quote=r.quote;});
  const val=r=>r.text!=null&&r.value==null?esc(r.text):`${esc(r.item)} ${OPS[r.op]||''} ${r.value} ${esc(r.unit)}`;
  $('#reqMap').innerHTML=`<div class="mh">AI가 읽은 요구 → 물리 조건</div><div class="ms">항목 ${rows.length}개 · 근거가 <em class="k4" style="font-style:normal;font-weight:700;border-radius:999px;padding:1px 8px;background:var(--red-s);color:var(--red)">확인 필요</em>인 값은 왼쪽 표에서 고쳐 쓸 수 있습니다</div>`+
    G.map((g,i)=>`<div class="mr${animate?' in':''}" style="animation-delay:${animate?60*i:0}ms"><span class="qt"><q>${esc(g.quote&&g.quote!=='?'?g.quote:(g.quote==='?'?'스케치의 ‘?’':g.group))}</q><small>${g.from.map(esc).join(' · ')}</small></span><span class="ar">→</span>
      <b>${g.rows.map(val).join(' · ')}<span class="src">${esc(g.source)}</span></b><em class="k${BASIS[g.basis]??3}">${BASIS_TXT[g.basis]||esc(g.basis)}</em></div>`).join('');
  if(animate){plogReset();plog(`설계 사양 · 항목 <b>${rows.length}개</b> · 항목마다 근거 표시`);}
  if(!S.rep)stage('spec');
};
const _confirm=$('#bConfirm').onclick;
$('#bConfirm').onclick=()=>{_confirm();if(S.spec&&S.spec.confirmed)plog('설계 사양 확정');};

// ---------- 초기 설계
const _run=window.run;
window.run=async function(){busy(true);guide('3 초기 설계','3D 형상을 만들고 정밀 시뮬레이션으로 판정하는 중');await _run();busy(false);};
$('#go').onclick=()=>window.run();
const _render=window.render;
window.render=function(rep){
  S._done=false;$('#resBar').hidden=true;
  const r=_render(rep);
  $('#hProj').innerHTML=`<b>${esc($('#tplTag').textContent)}</b>`;
  const rows=(S.rows||[]).filter(m=>!m.ref),nf=rows.filter(m=>!m.ok).length;
  plog(`초기 설계 · 정밀 시뮬레이션 판정 · ${nf?`<b>미충족 ${nf}개</b>`:'<b>모두 충족</b>'}${typeof rep.seconds==='number'?` · ${rep.seconds.toFixed(1)} s`:''}`);
  return r;
};

// ---------- 물리 최적화
const _opt=$('#optimize').onclick;
$('#optimize').onclick=async()=>{
  if(!S.rep||!S.sel||!S.sel.size||S.opt)return;
  S._done=false;S._refNote=null;S._aiLogged=false;$('#resBar').hidden=true;
  plog(`물리 최적화 시작 · 고른 기준 <b>${S.sel.size}개</b>`);busy(true);
  ban('<span class="big">준비 중</span><span class="t">물리 기반 최적화</span>');
  await _opt();busy(false);
};
function ban(h){const b=$('#optBan');b.innerHTML=h;b.hidden=false;}
const _applyFrame=window.applyFrame;
window.applyFrame=function(f){
  const r=_applyFrame(f);
  if(f.stage!=='pick'&&f.stage!=='refine'){
    const rp=f.stage==='ai';
    const pr=S.rows.filter(m=>m.key&&!m.ref&&m.src==='AI 예측'),ok=pr.filter(m=>m.ok).length;
    if(S._m0==null||f.it===0)S._m0=f.mass_g;
    ban(`<span class="big">${f.it}${rp?'':' / '+f.iters}</span><span class="t">AI 탐색 중 · 형상 AI × 물리 AI${rp?'<em>(계산 기록 재생)</em>':''}<small>AI 예측 기준 ${pr.length}개 중 <b>${ok}개 충족</b> · 무게 ${fmt(S._m0)} → <b>${fmt(f.mass_g)}&nbsp;g</b></small><small class="gl"><i></i>노란 반투명 = 처음 형상</small></span>`);
    plog(`AI 탐색 <b>${f.it}회</b>${rp?' <em>(계산 기록 재생)</em>':''}`,true);
  }
  return r;
};
const _applyRefine=window.applyRefine;
window.applyRefine=function(f){
  const O=S.opt;
  const rp=!!(O&&O.replay);
  if(O&&!S._aiLogged){S._aiLogged=true;plog(`AI 탐색 <b>${O.aiMax||'–'}회</b> 완료${rp?' <em>(계산 기록 재생)</em>':''}`);}
  const r=_applyRefine(f);
  if(f.note&&f.note!==S._refNote){S._refNote=f.note;plog(esc(f.note),f.stage==='refine'&&S.rep.template.id!=='P01');}   // 템플릿 정밀 최적화 반복은 한 줄로 갱신
  ban(`<span class="big">${f.stage==='pick'?'후보':'정밀'}</span><span class="t">${f.stage==='pick'?'AI 후보 정밀 계산 → 선택':'정밀 최적화 중'}${rp?'<em>(계산 기록 재생)</em>':''}<small>${esc(f.note||'')}${f.mass_g==null?'':' · 무게 '+fmt(f.mass_g)+' g'}</small></span>`);
  // 흔들림 창: 물리 AI 가 예측하지 않음 → 이 단계에서는 숨김 (검증에서 정밀 계산 분포로 채움)
  return r;
};
const _finish=window.finishOpt;
window.finishOpt=async function(r){
  const g=r.gate||{};S._done=true;
  ban('<span class="big">검증</span><span class="t">최종 형상 정밀 시뮬레이션 판정</span>');
  await _finish(r);
  const O=S.optLast||{},rows=(S.rows||[]).filter(m=>!m.ref),ok=rows.filter(m=>m.ok).length,n=rows.length;
  plog(`최종 검증 · 정밀 시뮬레이션 <b>${ok}/${n}</b> 충족 · ${fmt(g.mass_g)} g`);
  const dw=g.drawing;
  if(dw&&dw.mass_g)plog(`A3 제작 도면 ${dw.cached?'(같은 형상 · 저장된 도면)':`생성 <b>${dw.seconds} s</b>`} · 출력용 몸체 ${fmt(dw.mass_g)} g`);
  const hy=g.hybrid||{};
  if(hy.refine)hy.refine.forEach((x,i)=>plog(`정밀 최적화 ${i+1} · 탐색 ${x.start_it}회째 후보 ${fmt(x.start_mass)} g → <b>${fmt(x.mass)} g</b> (정밀 계산 ${x.steps}회)`));
  if(dw&&dw.kind)plog(`최적 설계 ${esc(dw.kind)} · STL`);
  const cp=g.compare;   // 같은 문제 · 같은 기준을 치수 최적화로 푼 결과 (학습 때 계산해 둔 비교)
  if(cp&&cp.same_interface){const a=cp.same_interface,b=cp.all;
    plog(`비교 · 치수 최적화 (클램프 그대로, ${a.vars.map(v=>esc(v.label)).join(' · ')}) <b>${fmt(a.mass)} g</b>${a.pass_?'':' (미충족)'}`
      +(b&&!b.note?` · 클램프 폭까지 바꾸면 <b>${fmt(b.mass)} g</b>${b.pass_?'':' (미충족)'} <em>(형상 AI 는 클램프를 고정 부품으로 둠)</em>`:''));}
  const m0=O.m0,m1=g.mass_g,d=m0?((m1-m0)/m0*100):null,rb=$('#resBar');
  rb.className='resbar'+(ok===n?'':' bad');
  rb.innerHTML=`<span class="big">${ok} / ${n}</span><span class="t">${ok===n?'목표 모두 충족':'미충족 '+(n-ok)+'개'} · 무게 <s>${fmt(m0)}</s> → <em>${fmt(m1)} g${d!=null?` (${d<0?'−':'+'}${Math.abs(d).toFixed(1)} %)`:''}</em></span><span class="tg">정밀 시뮬레이션 검증</span>`;
  rb.hidden=false;$('#optBan').hidden=true;busy(false);
  if(V3.cmp&&!V3.cmp.on)cmpToggle(true);
  stage('done');
};
// 치수 최적화 (TV 스탠드 · AI 글래스 · 템플릿 거치대): 후보마다 정밀 계산 — 같은 배너 · 기록 · 결과 막대
const _applyDim=window.applyDimFrame;
window.applyDimFrame=function(f){
  const r=_applyDim(f);
  const rows=S.rows.filter(m=>m.key&&!m.ref),ok=rows.filter(m=>m.ok).length,O=S.opt||{};
  const ph=f.phase==='init'?'출발점 (초기 설계)':f.phase==='sens'?'① 민감도 · 치수 하나씩 바꿔 정밀 계산':'② 개선 단계 · 선형계획 → 정밀 계산';
  ban(`<span class="big">${f.it} / ${f.iters}</span><span class="t">치수 최적화 · ${ph}${f.replay?'<em>(계산 기록 재생)</em>':''}<small>정밀 계산 기준 ${rows.length}개 중 <b>${ok}개 충족</b> · 무게 ${massTxt(O.m0)} → <b>${massTxt(f.mass_g)}</b></small><small class="gl"><i></i>노란 반투명 = 처음 형상</small></span>`);
  plog(`정밀 계산 <b>${f.it}회</b> · ${esc(f.note||'')}${f.replay?' <em>(계산 기록 재생)</em>':''}`,true);
  return r;
};
const _finDim=window.finishDim;
window.finishDim=async function(r){
  const d=r.dim;S._done=true;
  await _finDim(r);
  const rows=(S.rows||[]).filter(m=>!m.ref),ok=rows.filter(m=>m.ok).length,n=rows.length;
  plog(`최적 설계 · 정밀 계산 ${d.evals}회 중 ${d.best_eval}회째 후보 · <b>${ok}/${n}</b> 충족 · ${massTxt(d.mass)}${d.cached?' <em>(계산 기록 재생)</em>':''}`);
  const m0=d.mass0,m1=d.mass,pc=m0?((m1-m0)/m0*100):null,rb=$('#resBar');
  rb.className='resbar'+(ok===n?'':' bad');
  rb.innerHTML=`<span class="big">${ok} / ${n}</span><span class="t">${ok===n?'목표 모두 충족':'미충족 '+(n-ok)+'개'} · 무게 <s>${massTxt(m0)}</s> → <em>${massTxt(m1)}${pc!=null?` (${pc<0?'−':'+'}${Math.abs(pc).toFixed(1)} %)`:''}</em></span><span class="tg">후보마다 정밀 시뮬레이션</span>`;
  rb.hidden=false;$('#optBan').hidden=true;busy(false);
  stage('done');
};
const _vd=$('#vDraw').onclick;$('#vDraw').onclick=()=>{_vd();B.classList.toggle('drawing',!!V3.drawing);};
// 시연 모드(?video): [도면] 을 누르면 결선 영상처럼 A3 도면을 화면 가득 보여 줌 — 클릭 · Esc 로 닫으면 원래 화면(도면은 3D 창에 그대로)
if(new URLSearchParams(location.search).has('video')){
  const lb=document.createElement('div');lb.id='drawLB';
  lb.style.cssText='position:fixed;inset:0;z-index:9000;background:rgba(8,12,22,.92);display:none;align-items:center;justify-content:center;cursor:zoom-out';
  lb.innerHTML='<img style="max-width:96vw;max-height:94vh;background:#fff;box-shadow:0 8px 40px rgba(0,0,0,.6);border-radius:4px" alt="제작 도면">';
  document.body.appendChild(lb);const close=()=>{lb.style.display='none';};lb.onclick=close;
  addEventListener('keydown',e=>{if(e.key==='Escape')close();});
  const _vd2=$('#vDraw').onclick;$('#vDraw').onclick=()=>{_vd2();const src=$('#imgDraw').getAttribute('src');
    if(V3.drawing&&src){lb.querySelector('img').src=src;lb.style.display='flex';}};
}
const _cmp=window.cmpToggle;
window.cmpToggle=function(on){_cmp(on);B.classList.toggle('cmpon',!!(V3.cmp&&V3.cmp.on));relayout();};

// ---------- 3D: 어두운 화면에 맞춰 자전거 · 전체 보기 색
if(window.V3&&V3.bike){
  const lift=o=>o.traverse(m=>{if(m.isMesh&&m.material&&m.material.color){const c=m.material.color;if(c.r+c.g+c.b<0.45){m.material=m.material.clone();m.material.color.setHex(0x5f6b7c);}}});
  lift(V3.bike);
}
window.NAV_BG=0x1b2433;window.NAV_INK='#cbd5e1';
stage('input');guide('1 입력','만들 제품과 조건을 문장, 스케치, 사진, 문서, CAD 파일로 넣습니다');
})();

// ---------- 맨 위 가운데 탭: [영상] 결선 데모 영상 v35 · [실시간 데모] 지금 화면 (2026-12-03)
// 처음엔 영상 탭(재생은 직접 누름). 주소에 &tab=demo 이면 실시간 데모로 바로 (리허설 · 녹화 도구용). 영상: 음성판 / 자막판 전환.
(function(){
  const QS=new URLSearchParams(location.search),hd=document.querySelector('header.top');if(!hd)return;
  const VIDS={voice:{src:'/static/video/v35_voice.mp4'},sub:{src:'/static/video/v35_sub.mp4'}};
  const st=document.createElement('style');st.textContent=`
.mtabs~.hbtn{margin-left:0!important}
.mtabs{margin:0 auto;flex:none;display:flex;gap:4px;padding:4px;background:rgba(255,255,255,.06);border:1px solid var(--line,#2a3446);border-radius:12px;z-index:5}
.mtabs button{font:inherit;font-size:15px;font-weight:700;color:var(--ink2,#9aa4b5);background:none;border:0;border-radius:9px;padding:7px 22px;cursor:pointer}
.mtabs button.on{background:#2f6bff;color:#fff}
#vidView{position:fixed;left:0;right:0;bottom:0;z-index:8000;background:var(--bg,#0b1220);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;padding:18px}
#vidView[hidden]{display:none}
#vidView video{max-width:calc(100vw - 48px);max-height:calc(100% - 64px);aspect-ratio:16/9;background:#000;border-radius:10px;box-shadow:0 10px 40px rgba(0,0,0,.5)}
#vidView .vv{display:flex;gap:6px;align-items:center;color:var(--ink2,#9aa4b5);font-size:14px}
#vidView .vv button{font:inherit;font-size:14px;font-weight:700;color:var(--ink2,#9aa4b5);background:rgba(255,255,255,.06);border:1px solid var(--line,#2a3446);border-radius:8px;padding:6px 16px;cursor:pointer}
#vidView .vv button.on{background:#2f6bff;border-color:#2f6bff;color:#fff}`;
  document.head.appendChild(st);
  const tabs=document.createElement('div');tabs.className='mtabs';tabs.innerHTML='<button data-t="video">영상</button><button data-t="demo">실시간 데모</button>';
  {const sp=hd.querySelector('#steps');sp&&sp.nextSibling?hd.insertBefore(tabs,sp.nextSibling):hd.appendChild(tabs);}   // 단계 표시와 오른쪽 사이 빈 곳 가운데 (겹치지 않게)
  const vv=document.createElement('div');vv.id='vidView';
  vv.innerHTML='<video id="demoVid" controls preload="metadata" playsinline></video><div class="vv">결선 데모 영상 v35 · 72초 &nbsp;<button data-v="voice">음성</button><button data-v="sub">자막</button></div>';
  document.body.appendChild(vv);const vid=vv.querySelector('video');let cur=null;
  const pos=()=>{const r=hd.getBoundingClientRect();vv.style.top=Math.round(r.bottom)+'px';};
  const setVer=k=>{if(cur===k)return;const t=vid.currentTime||0,play=!vid.paused;cur=k;vid.src=VIDS[k].src;
    vid.addEventListener('loadedmetadata',()=>{if(t)vid.currentTime=Math.min(t,vid.duration||t);if(play)vid.play().catch(()=>{});},{once:true});
    vv.querySelectorAll('[data-v]').forEach(b=>b.classList.toggle('on',b.dataset.v===k));};
  const show=t=>{const v=t==='video';vv.hidden=!v;if(!v)vid.pause();else pos();
    tabs.querySelectorAll('button').forEach(b=>b.classList.toggle('on',b.dataset.t===t));
    if(!v)window.dispatchEvent(new Event('resize'));};
  tabs.onclick=e=>{const b=e.target.closest('button');if(b)show(b.dataset.t);};
  vv.querySelectorAll('[data-v]').forEach(b=>b.onclick=()=>setVer(b.dataset.v));
  // 영상 탭에서는 데모 단축키(1 · 2 · 3)가 뒤에서 데모를 시작하지 않게 막고, 스페이스 = 재생/일시정지
  window.addEventListener('keydown',e=>{if(vv.hidden)return;
    if(/^[123]$/.test(e.key)){e.stopImmediatePropagation();e.preventDefault();}
    else if(e.key===' '&&document.activeElement!==vid){e.preventDefault();vid.paused?vid.play():vid.pause();}},true);
  window.addEventListener('resize',pos);
  setVer('voice');show(QS.get('tab')==='demo'?'demo':'video');
  window.FP_TAB=show;
})();
