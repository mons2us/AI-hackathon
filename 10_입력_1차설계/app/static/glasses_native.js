/* AI 글래스 (입력 특허 US 12,265,226) — 메인 GUI 부품 그대로:
   3D 설계 창 (머리 · 내부 · 확대 · 도면 · 초기 비교), 물리 시뮬레이션 창 3개 (전체 온도 · 머리 쪽 면 확대 · 내부 부품과 구리 시트),
   최적화 과정 (① AI 탐색 ② 최적화 ③ 정밀 계산), 성능 칸, 결과 파일. 계산은 서버 formproof_input/glasses_layout (/api/layout_run). */
(()=>{
const G={on:false};window.G_GLS=G;
const T_LO=25,T_HI=50;
const u8=s=>{const b=atob(s),u=new Uint8Array(b.length);for(let i=0;i<b.length;i++)u[i]=b.charCodeAt(i);return u;};
const f32=s=>new Float32Array(u8(s).buffer),u32=s=>new Uint32Array(u8(s).buffer);
const TB=[[48,18,59],[70,98,215],[54,170,249],[26,228,182],[114,254,94],[200,239,52],[250,186,57],[246,107,25],[202,42,4],[122,4,3]];
function turbo(t){const x=Math.min(1,Math.max(0,t))*9,i=Math.min(8,Math.floor(x)),f=x-i;return TB[i].map((a,k)=>Math.pow((a+(TB[i+1][k]-a)*f)/255,2.2));}
const tN=T=>(T-T_LO)/(T_HI-T_LO);
function geo(m){const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.BufferAttribute(f32(m.v),3));g.setIndex(new THREE.BufferAttribute(u32(m.f),1));g.computeVertexNormals();return g;}
function adjOf(g){const n=g.attributes.position.count,ix=g.index.array,deg=new Uint32Array(n+1);
  for(let i=0;i<ix.length;i+=3)for(let k=0;k<3;k++)deg[ix[i+k]+1]+=2;
  for(let i=0;i<n;i++)deg[i+1]+=deg[i];const nb=new Uint32Array(deg[n]),fill=deg.slice(0,n);
  for(let i=0;i<ix.length;i+=3){const a=ix[i],b=ix[i+1],c=ix[i+2];nb[fill[a]++]=b;nb[fill[a]++]=c;nb[fill[b]++]=a;nb[fill[b]++]=c;nb[fill[c]++]=a;nb[fill[c]++]=b;}
  return {off:deg,nb};}
function smooth(v,adj,passes){let a=v,b=new Float32Array(v.length);for(let p=0;p<passes;p++){for(let i=0;i<a.length;i++){let s=a[i],c=1;for(let j=adj.off[i];j<adj.off[i+1];j++){s+=a[adj.nb[j]];c++;}b[i]=s/c;}[a,b]=[b,a];}return a;}
const fmt1=v=>typeof v==='number'?v.toFixed(1):'–';

/* ---------- 재질 */
const M_={};
function mats(){
  if(M_.frame)return M_;
  M_.frame=new THREE.MeshStandardMaterial({color:0x2b3038,roughness:0.42,metalness:0.25});        // 메인: 하우징 (어두운 회색)
  M_.temp=new THREE.MeshStandardMaterial({vertexColors:true,roughness:0.6,metalness:0});          // 분포 창: 온도 색
  M_.ghost=new THREE.MeshStandardMaterial({color:0x8a94a3,roughness:0.6,transparent:true,opacity:0.13,depthWrite:false});
  M_.tempT=new THREE.MeshStandardMaterial({vertexColors:true,roughness:0.6,metalness:0,transparent:true,opacity:0.55,depthWrite:false});   // 분포 창 ③: 반투명 온도 하우징 (안의 시트 · 부품이 보이게)
  M_.gray=new THREE.MeshStandardMaterial({color:0xc3c8cf,roughness:0.6});
  M_.head=new THREE.MeshStandardMaterial({color:0xd8c3a8,roughness:0.78});
  M_.lens=new THREE.MeshStandardMaterial({color:0xa9c8e8,transparent:true,opacity:0.32,roughness:0.1,depthWrite:false});
  M_.yellow=new THREE.MeshBasicMaterial({color:0xffc04d,transparent:true,opacity:0.28,depthWrite:false,polygonOffset:true,polygonOffsetFactor:2,polygonOffsetUnits:2});
  // 구리 시트: 꼭짓점마다 시트 밀도(rho, 이웃과 평균) → 조각 셰이더에서 0.5 등고선으로 자름 → 경계가 매끈한 곡선
  M_.cu=new THREE.MeshStandardMaterial({color:0xd9822b,roughness:0.3,metalness:0.75,emissive:0x2a1200,side:THREE.DoubleSide,polygonOffset:true,polygonOffsetFactor:-1});
  M_.cu.onBeforeCompile=sh=>{
    sh.vertexShader='attribute float rho;\nvarying float vRho;\n'+sh.vertexShader.replace('#include <begin_vertex>','#include <begin_vertex>\nvRho=rho;');
    sh.fragmentShader='varying float vRho;\n'+sh.fragmentShader.replace('void main() {','void main() {\nif(vRho<0.5)discard;');};
  M_.cu.customProgramCacheKey=()=>'gls-cu';
  M_.cuT=M_.cu.clone();M_.cuT.transparent=true;M_.cuT.opacity=0.5;M_.cuT.depthWrite=false;M_.cuT.onBeforeCompile=M_.cu.onBeforeCompile;M_.cuT.customProgramCacheKey=()=>'gls-cuT';
  return M_;
}
const partMat={};
function pmat(key,color){return partMat[key]||(partMat[key]=new THREE.MeshStandardMaterial({color,roughness:0.45,metalness:key.startsWith('hinge')||key==='cell60'?0.45:0.1}));}
const tmat={};function tempMat(T){const k=Math.round(T*4);if(!tmat[k]){const c=turbo(tN(T));tmat[k]=new THREE.MeshStandardMaterial({color:new THREE.Color(c[0],c[1],c[2]),roughness:0.5});}return tmat[k];}
// 부품 → 그 부품 온도 (프레임 rec 값, 부품 안 최고). 값이 없는 부품은 회색
const PT_T={cpu:'cpu',board:'board',cell60:'batt',proj:'proj'};

/* ---------- 장면 (형상마다): 하우징 메시 · 온도 칸 연결 · 고정 부품 · 시트 */
function addScene(e){
  const g=geo(e.frame),n=g.attributes.position.count;
  g.setAttribute('color',new THREE.BufferAttribute(new Float32Array(n*3).fill(0.6),3));
  const sg=geo(e.sheet);sg.setAttribute('rho',new THREE.BufferAttribute(new Float32Array(sg.attributes.position.count),1));
  const sc={geo:g,vi:u32(e.frame_vi),fadj:adjOf(g),sheet:sg,svi:new Int32Array(u8(e.sheet_vi).buffer),sadj:adjOf(sg),statics:[],shape:e.shape,swap:e.swap,h:e.h,dense:!!e.sheet_dense};
  for(const p of e.parts){const wg=p.name.startsWith('wg');if(wg)continue;
    const m=new THREE.Mesh(geo(p),pmat(p.name,p.color));m.userData={key:p.name,ko:p.ko,color:p.color};sc.statics.push(m);}
  G.SC.push(sc);return sc;
}
// 상태(장면 하나 + 프레임 하나)를 메시에 적용: 온도 꼭짓점 색, 시트 rho, 움직이는 부품
function paintTemp(sc,g,T){
  const col=g.attributes.color.array,n=sc.vi.length;let tv=new Float32Array(n);
  if(T){for(let i=0;i<n;i++)tv[i]=T[sc.vi[i]]/255;tv=smooth(tv,sc.fadj,3);}
  for(let i=0;i<n;i++){const c=T?turbo(tv[i]):[0.55,0.58,0.62];col[3*i]=c[0];col[3*i+1]=c[1];col[3*i+2]=c[2];}
  g.attributes.color.needsUpdate=true;return T?tv:null;
}
// 그림에 칠한 값(다듬은 뒤)으로 왼쪽 다리 면의 최고 온도 — 창의 숫자가 그 창의 색과 같게
// out = 바깥 옆면 (법선이 바깥 −x), in = 얼굴 쪽 면 (법선이 머리 +x). 왼쪽 다리 앞 하우징 · 목 (x < −45, 12 < y < 88 = 창에 보이는 구간)
function faceMax(g,tv){
  if(!tv)return {out:null,in:null};
  const P=g.attributes.position.array,N=g.attributes.normal.array;let o=-1,i=-1;
  for(let k=0;k<tv.length;k++){if(P[3*k]>=-45||P[3*k+1]<=12||P[3*k+1]>=88)continue;const nx=N[3*k];if(nx<-0.6&&tv[k]>o)o=tv[k];else if(nx>0.6&&tv[k]>i)i=tv[k];}
  const C=v=>v<0?null:T_LO+(T_HI-T_LO)*v;return {out:C(o),in:C(i)};
}
function paintRho(sc,sg,r){
  const a=sg.attributes.rho.array,n=a.length;let v=new Float32Array(n);
  if(r)for(let i=0;i<n;i++)v[i]=sc.svi[i]>=0?r[sc.svi[i]]/255:0;
  v=smooth(v,sc.sadj,sc.dense?10:4);a.set(v);sg.attributes.rho.needsUpdate=true;
}
function movingMeshes(list){return (list||[]).map(p=>{const m=new THREE.Mesh(geo(p),pmat(p.name,p.color));m.userData={key:p.name,ko:p.ko,color:p.color};return m;});}

/* 화면에 놓는 묶음: 머리 · 렌즈 · 하우징(V3.mount) · 고정/움직이는 부품 · 시트 · (비교용) 스냅샷 */
function buildGroup(){
  const {scene}=V3;mats();
  G.grp=new THREE.Group();scene.add(G.grp);
  G.head=new THREE.Mesh(geo(G.A.head),M_.head);G.head.receiveShadow=true;G.grp.add(G.head);
  G.lens=new THREE.Mesh(geo(G.A.lens),M_.lens);G.lens.renderOrder=3;G.grp.add(G.lens);
  G.SC=[];const sc0=addScene({frame:G.A.frame,frame_vi:G.A.frame_vi,parts:G.A.parts,sheet:G.A.sheet,sheet_vi:G.A.sheet_vi,shape:{len:1,h:1,w:1,gap:0,pod:1},swap:false,h:1});
  G.pGrp=new THREE.Group();G.grp.add(G.pGrp);                              // 고정 부품 + 움직이는 부품
  G.sheet=new THREE.Mesh(sc0.sheet,M_.cu);G.sheet.renderOrder=1;G.grp.add(G.sheet);
  if(V3.mount){scene.remove(V3.mount);V3.mount.geometry.dispose();}
  V3.mount=new THREE.Mesh(sc0.geo,M_.frame);V3.mount.castShadow=true;V3.mount.renderOrder=2;scene.add(V3.mount);
  G.cur=null;G.moving=[];setScene(0);
  G.ghostGeo=sc0.geo;
}
function setScene(k){
  if(G.cur===k)return;G.cur=k;const sc=G.SC[k];
  V3.mount.geometry=sc.geo;G.sheet.geometry=sc.sheet;
  while(G.pGrp.children.length)G.pGrp.remove(G.pGrp.children[0]);
  sc.statics.forEach(m=>G.pGrp.add(m));G.moving.forEach(m=>G.pGrp.add(m));
}
function setMoving(list){
  if(!list)return;G.moving.forEach(m=>{G.pGrp.remove(m);m.geometry.dispose();});
  G.moving=movingMeshes(list);G.moving.forEach(m=>G.pGrp.add(m));
}
// 프레임 하나 보여 주기 (온도 · 시트 · 부품 · 부품 온도)
function show(fr){
  setScene(fr.sc||0);const sc=G.SC[fr.sc||0];
  paintRho(sc,sc.sheet,fr.rho?u8(fr.rho):null);if(fr.T||!G.hasT)G.fmax=faceMax(sc.geo,paintTemp(sc,sc.geo,fr.T?u8(fr.T):null));
  if(fr.parts)setMoving(fr.parts);else if(fr._parts&&!G.moving.length)setMoving(fr._parts);
  G.rec=fr.rec;G.frNow=fr;heatMain();
}
// (선택) 큰 3D 창 온도 히트맵 — 기본 끔, 주소 끝 &glsheat=1 일 때만. 기본: 큰 창 = 형상 · 부품 · 구리 시트 변화, 히트맵 = 오른쪽 작은 창 3개.
// 하우징 = 그 프레임의 3D 열계산 온도(꼭짓점 색, 분포 창과 같은 색 · 25–50 °C), 부품 = 그 부품 온도, 구리 시트 = 구리색(설계 변수).
// '내부' 켬: 하우징 반투명(히트맵) + 부품 · 시트 보임 / 끔: 바깥 겉면 온도.
const HEAT=new URLSearchParams(location.search).get('glsheat')==='1';   // 큰 창 히트맵은 기본 끔 (큰 창 = 형상 변화, 히트맵 = 오른쪽 작은 창) · 켜기 &glsheat=1
function heatMain(){
  if(!G.on||!M_.frame)return;const on=HEAT&&!!G.hasT;
  if(M_.frame.vertexColors!==on){M_.frame.vertexColors=on;M_.frame.color.set(on?0xffffff:0x2b3038);M_.frame.metalness=on?0:0.25;M_.frame.roughness=on?0.6:0.42;M_.frame.needsUpdate=true;}
  const op=G.xray?(on?0.42:0.2):1;M_.frame.transparent=op<1;M_.frame.opacity=op;M_.frame.depthWrite=op>=1;
  const r=G.rec||{};
  if(G.pGrp)G.pGrp.children.forEach(m=>{const k=PT_T[m.userData.key];if(!m.userData.base)m.userData.base=m.material;
    m.material=on&&k&&r[k]!=null?tempMat(r[k]):m.userData.base;});
  let lg=document.getElementById('gHeatLeg');
  if(!lg){lg=document.createElement('div');lg.id='gHeatLeg';lg.className='leg';
    lg.style.cssText='position:absolute;left:16px;bottom:40px;width:320px;right:auto;z-index:4;pointer-events:none;background:rgba(10,16,28,.55);padding:6px 10px;border-radius:8px';
    $('#vMain').appendChild(lg);const st=document.createElement('style');st.textContent='body.drawing #gHeatLeg{display:none!important}';document.head.appendChild(st);}
  lg.hidden=!on||!!V3.drawing||!!(V3.cmp&&V3.cmp.on);
  if(on)lg.innerHTML=`<div class="ends"><span>${T_LO} °C</span><span>온도 · 머리 쪽 <b>${fmt1(r.skin)} °C</b> · 최고 <b>${fmt1(r.tmax??r.cpu)} °C</b></span><span>${T_HI} °C</span></div><div class="bar"></div>`;
}
G.heatMain=heatMain;
// 비교용 스냅샷: 형상 · 온도 · 시트 · 부품을 따로 복사해 둠 (분포 창을 그릴 때 바꿔 끼움)
function snapshot(fr){
  const sc=G.SC[fr.sc||0],g=sc.geo.clone(),sg=sc.sheet.clone();
  const fm=faceMax(g,paintTemp(sc,g,fr.T?u8(fr.T):null));paintRho(sc,sg,fr.rho?u8(fr.rho):null);
  return {geo:g,sheet:sg,statics:sc.statics,moving:movingMeshes(fr.parts||fr._parts),rec:fr.rec,fmax:fm};
}

/* ---------- 카메라 */
let camIn=null;
function innerCam(el,top,out){   // out: 같은 다리를 바깥(−x)에서          // 머리 쪽(안쪽)에서 왼쪽 다리 앞 하우징 (프로세서 · 배터리 · 기판)을 봄 — 창 비율에 맞춰 하우징이 꽉 차게
  if(!camIn){camIn=new THREE.PerspectiveCamera(30,1.4,30,2000);camIn.up.set(0,0,1);}
  const yc=40,d=120,as=el?Math.max(el.clientWidth,1)/Math.max(el.clientHeight,1):1.4;
  const fh=2*Math.atan(48/(d*as))*180/Math.PI,fv=2*Math.atan(22/d)*180/Math.PI,e=top?0.62:0.26;   // top: 위쪽 안에서 내려다봄 (내부 부품)
  // 메인 창을 돌리거나 확대하면 같은 만큼 돌고 확대 (기준 = 지금 보기 버튼의 처음 시점)
  const tg=new THREE.Vector3(-72,yc,1),sp=v=>new THREE.Spherical().setFromCartesianCoords(v.x,v.z,v.y);
  const sb=sp(new THREE.Vector3((out?-1:1)*Math.sqrt(1-e*e),0,e));let k=1;
  const f=V3.fit&&V3.fit[V3.kind||'full'];
  if(f){const s0=sp(f.pos.clone().sub(f.target)),s1=sp(V3.cam.position.clone().sub(V3.ctl.target));
    sb.theta+=s1.theta-s0.theta;sb.phi=Math.min(Math.PI-0.05,Math.max(0.05,sb.phi+s1.phi-s0.phi));k=Math.min(2.5,Math.max(0.35,s1.radius/s0.radius));}
  const v=new THREE.Vector3().setFromSpherical(sb);
  camIn.fov=Math.max(fh,fv);camIn.position.set(tg.x+v.x*d*k,tg.y+v.z*d*k,tg.z+v.y*d*k);camIn.lookAt(tg);camIn.updateProjectionMatrix();return camIn;
}
function fitView(){
  const box=new THREE.Box3().setFromObject(V3.mount);V3.box=box;V3.mc=box.getCenter(new THREE.Vector3());
  const all=box.clone(),c=all.getCenter(new THREE.Vector3()),r=all.getSize(new THREE.Vector3()).length();
  const k=1/Math.tan(12.5*Math.PI/180)*0.55;
  const tc=new THREE.Vector3(-70,40,4);
  V3.fit={full:{pos:c.clone().addScaledVector(new THREE.Vector3(-0.75,-1,0.5).normalize(),r*k*0.95),target:c},
          close:{pos:tc.clone().add(new THREE.Vector3(-150,-95,85)),target:tc}};
}

/* ---------- 분포 창 3개 (renderAll 이 부름) */
const SMALL_T=['바깥 옆면 온도 (왼쪽 다리 · 바깥에서, 좌우 맞춤)','얼굴 쪽 면 온도 (왼쪽 다리 · 머리 쪽에서)','내부 온도 · 부품 · 구리 시트 (왼쪽 다리)'];
function vis(o,v){if(o)o.visible=v;}
// 바깥에서 본 창은 좌우를 뒤집어 그림 → 세 창 모두 안경 앞쪽이 왼쪽, 다리 뒤쪽이 오른쪽 (머리 쪽 · 내부 창과 같은 방향)
function drawMirror(el,cam){
  const {R,scene}=V3,r=rectIn(el);if(r.w<2||r.h<2)return false;
  const y=r.H-r.y-r.h;R.setViewport(r.x,y,r.w,r.h);R.setScissor(r.x,y,r.w,r.h);
  cam.aspect=r.w/r.h;cam.updateProjectionMatrix();cam.projectionMatrix.elements[0]*=-1;cam.projectionMatrixInverse.copy(cam.projectionMatrix).invert();
  const m=V3.mount.material,sd=m.side;m.side=THREE.DoubleSide;m.needsUpdate=true;R.render(scene,cam);m.side=sd;m.needsUpdate=true;
  cam.updateProjectionMatrix();return true;
}
function drawSmall(cam2){
  const st=G.cmpState||null;
  const save=[G.head.visible,G.lens.visible,G.pGrp.visible,G.sheet.visible];
  const mat0=V3.mount.material;
  // ① 전체 온도: 하우징만, 메인과 같은 방향
  vis(G.head,false);vis(G.lens,false);vis(G.pGrp,false);vis(G.sheet,false);
  V3.mount.material=G.hasT?M_.temp:M_.gray;drawMirror($('#vS0'),innerCam($('#vS0'),false,true));
  // ② 머리 쪽 면 (확대): 안쪽에서 왼쪽 다리
  drawInto($('#vS1'),innerCam($('#vS1')));
  // ③ 내부: 하우징 = 반투명 온도 히트맵(프레임마다 바뀜), 부품은 그 부품 온도 색, 구리 시트 = 구리색(설계 변수) — 히트맵 위에서 시트 · 부품이 바뀌는 것이 보이게 (2026-12-07)
  V3.mount.material=G.hasT?M_.tempT:M_.ghost;vis(G.pGrp,true);vis(G.sheet,true);G.sheet.material=M_.cuT;
  const r=G.rec||{},sw=[];
  G.pGrp.children.forEach(m=>{const k=PT_T[m.userData.key];sw.push([m,m.material]);m.material=k&&r[k]!=null&&G.hasT?tempMat(r[k]):M_.gray;});
  drawInto($('#vS2'),innerCam($('#vS2'),true));
  sw.forEach(([m,mt])=>m.material=mt);G.sheet.material=M_.cu;
  V3.mount.material=mat0;[G.head.visible,G.lens.visible,G.pGrp.visible,G.sheet.visible]=save;
}
function legends(){
  heatMain();
  const r=G.rec||{};
  const fm=G.fmax||{};                             // ① · ② 숫자 = 그 창에 칠한 색의 최고 (보이는 면), ③ = 프로세서 (부품 색)
  const L=[['out',fm.out],['in',fm.in],['tmax',r.tmax??r.cpu]];
  ['#vS0','#vS1','#vS2'].forEach((sel,i)=>{const el=$(sel);el.hidden=false;el.querySelector('.lab').textContent=SMALL_T[i];
    const lg=el.querySelector('.leg');if(!G.hasT){lg.hidden=true;return;}lg.hidden=false;
    const lab=i===1?'이 면 최고':i===2?'프로세서':'이 면 최고';
    lg.innerHTML=`<div class="ends"><span>${T_LO} °C</span><span>${lab} <b>${fmt1(L[i][1])} °C</b></span><span>${T_HI} °C</span></div><div class="bar"></div>`;});
}

/* ---------- 메인 창 버튼: 머리 · 내부 (자전거 · 폰 버튼 자리) */
const ORIG={};
function setXray(on){G.xray=on;$('#vPhone').classList.toggle('on',on);
  M_.frame.transparent=on;M_.frame.opacity=on?0.2:1;M_.frame.depthWrite=!on;M_.frame.needsUpdate=true;G.pGrp.visible=G.sheet.visible=on;heatMain();}
function hookButtons(){
  ['#vBike','#vPhone','#vCmp'].forEach(s=>{ORIG[s]={click:$(s).onclick,text:$(s).textContent};});
  $('#vBike').textContent='머리';$('#vPhone').textContent='내부';$('#vBike').hidden=$('#vPhone').hidden=false;
  $('#vBike').classList.remove('on');   // 큰 창은 글래스만 (머리는 오른쪽 아래 전체 보기에)
  $('#vBike').onclick=()=>{const on=!$('#vBike').classList.contains('on');$('#vBike').classList.toggle('on',on);G.head.visible=on;V3.navB=null;};
  $('#vPhone').onclick=()=>setXray(!G.xray);
  $('#vCmp').onclick=()=>{if(V3.drawing)$('#vDraw').onclick();cmpToggle(!(V3.cmp&&V3.cmp.on));};
}
function unhookButtons(){Object.entries(ORIG).forEach(([s,o])=>{$(s).onclick=o.click;$(s).textContent=o.text;});}

/* ---------- 들어가기 · 나가기 */
async function enter(){
  if(!G.A){$('#stage').innerHTML='<b>특허 도면 형상 불러오는 중</b>';G.A=await (await fetch('/api/layout_assets')).json();}
  if(G.on)exitScene();
  G.on=true;layOffFrame();document.body.classList.add('gls');
  clearProductScene();V3.bike.visible=V3.handlebar.visible=false;V3.ground.visible=false;
  if(V3.cmp){cmpToggle(false);V3.cmp=null;}$('#vCmp').hidden=true;
  G.prevBase=V3.baseMat;buildGroup();V3.baseMat=M_.frame;V3.smallDraw=drawSmall;V3.navShow=[G.head];
  hookButtons();setXray(false);G.head.visible=false;G.hasT=false;G.rec=null;
  fitView();view('full');legends();
  $('#vMain .vt').hidden=false;$('#empty').style.display='none';
  $('#tplTag').className='tag blue';$('#tplTag').textContent='AI 글래스 · 특허 US 12,265,226';
}
function exitScene(){
  if(!G.on)return;G.on=false;document.body.classList.remove('gls');
  if(V3.cmp&&V3.cmp.on)cmpToggle(false);V3.cmp=null;
  if(G.grp){V3.scene.remove(G.grp);}
  if(V3.mount){V3.scene.remove(V3.mount);V3.mount=null;}
  if(V3.ghost){V3.scene.remove(V3.ghost);V3.ghost=null;}
  V3.smallDraw=null;V3.navShow=null;V3.baseMat=G.prevBase;unhookButtons();
  ['#gAI','#gHeatLeg'].forEach(s=>{const e=$(s);if(e)e.remove();});
  if(M_.frame){M_.frame.vertexColors=false;M_.frame.color.set(0x2b3038);M_.frame.metalness=0.25;M_.frame.roughness=0.42;M_.frame.needsUpdate=true;}
  ['#vS0','#vS1','#vS2'].forEach(s=>{const el=$(s);el.querySelector('.lab').textContent='';el.querySelector('.leg').hidden=true;});
}
function layOffFrame(){const v=$('#views');v.classList.remove('lay');}
G.exit=exitScene;G._ic=innerCam;

/* ---------- 성능 칸 */
function rowsFrom(r,src,base,params,massv,bal,bal0){
  const lim=base||r,mm=G.massMax;
  const R=[
    {key:'skin',label:'머리 쪽 면 최고 온도 (최소화 목표)',value:+r.skin.toFixed(1),unit:'°C',op:'<=',limit:+lim.skin.toFixed(1),source:'특허 310 목적: 착용자 불편 방지 — 특허 구조 값보다 낮게'},
    {key:'tmax',label:'기기 최고 온도 · 프로세서 (최소화 목표)',value:+(r.tmax??r.cpu).toFixed(1),unit:'°C',op:'<=',limit:+(lim.tmax??lim.cpu).toFixed(1),source:'특허 310 목적: 부품 국부 과열 방지 — 특허 구조 값보다 낮게'},
    {key:'side',label:'바깥 옆면 최고 온도 (손에 닿는 다리 겉면)',value:r.side_out!=null?+r.side_out.toFixed(1):null,unit:'°C',op:'<=',limit:params.t_side??null,source:'설계 사양: 특허 구조 수준(약 37 °C)보다 뜨거워지지 않게 (가정) — 머리 쪽 열을 바깥으로 떠넘기지 않도록'},
    {key:'batt',label:'배터리 60 온도',value:+r.batt.toFixed(1),unit:'°C',op:'<=',limit:params.t_batt,source:'설계 사양: 리튬 폴리머 사용 온도 (가정)'},
    {key:'mass',label:'무게 (특허 + 한도)',value:massv,unit:'g',op:'<=',limit:mm,source:`설계 사양: 특허 ${G.massPat} g + ${params.mass_add} g`},
    ...(bal?[{key:'nose',label:'무게 배분 — 코받침 하중',value:bal.nose,unit:'g',op:'<=',limit:(bal0||bal).nose,ref:true,
      tag:bal0&&Math.abs(bal.nose-bal0.nose)>=0.05?`${bal.nose>bal0.nose?'+':''}${(bal.nose-bal0.nose).toFixed(1)} g`:'기준',
      sub:`코 ${bal.nose_pct}% · 귀 왼쪽 ${bal.ear_l} g · 오른쪽 ${bal.ear_r} g${bal0?` (특허 ${bal0.nose_pct}% · ${bal0.ear_l} · ${bal0.ear_r} g)`:''} — 정역학 계산, 착용감 측정 아님`,
      source:'무게 중심에서 계산한 코받침 · 양쪽 귀 하중 (받침 위치: 코받침 패드 · 마네킹 귀 맨 위, 가정) — 낮을수록 코가 편함'}]:[])];
  // 머리 쪽 면 · 기기 최고 = 최소화 목표 (합격선 없음): 특허 구조와 비교만 표시. 판정(충족 개수)은 배터리 · 무게만
  return R.filter(m=>m.value!=null&&m.limit!=null).map(m=>{const obj=m.key==='skin'||m.key==='tmax',d=m.value-m.limit;
    return Object.assign(m,{name:m.key,ok:m.value<=m.limit+1e-9,ref:obj||!!m.ref,src},obj?{tag:Math.abs(d)<0.05?'기준':d<0?`${d.toFixed(1)} °C`:`+${d.toFixed(1)} °C`,
      sub:`특허 구조 ${m.limit} °C 대비 · 낮을수록 좋음`,source:m.source+(m.key==='skin'?' · 참고: IEC 62368-1 몸에 닿는 기기(8 h 이상) 접촉 온도 한도 43~48 °C (재질별)':'')}:{});});
}
function putRows(rows,keepV0){
  if(keepV0&&S.rows){const v0={};S.rows.forEach(m=>v0[m.key]=m.v0);rows.forEach(m=>{if(v0[m.key]!=null)m.v0=v0[m.key];});S.rows=rows;drawMetrics();}
  else{showMetrics(rows,true);S.sel=new Set(rows.map((m,i)=>m.key==='skin'||m.key==='tmax'?i:-1).filter(i=>i>=0));drawMetrics();updateOpt();}
  const nf=S.rows.filter(m=>!m.ok&&!m.ref).length;
  $('#perfTag').className='tag '+(nf?'amber':'green');$('#perfTag').textContent=nf?`미충족 ${nf}개`:'목표 모두 충족';
}

/* ---------- 툴형 화면(?ui=pro) 배너 · 계산 기록 · 결과 띠 (pro.js 와 같은 요소) */
const isPro=()=>document.body.classList.contains('pro');
function ban(h){const b=$('#optBan');if(!b)return;b.innerHTML=h;b.hidden=false;}
function plog(html,run){const b=$('#plogB');if(!b)return;$('#plog').hidden=false;
  if(b.lastElementChild&&b.lastElementChild.classList.contains('run'))b.lastElementChild.remove();
  b.insertAdjacentHTML('beforeend',`<div class="${run?'run':''}"><i>${run?'▶':'✓'}</i><span>${html}</span></div>`);const pl=$('#plog');requestAnimationFrame(()=>pl.scrollTop=pl.scrollHeight);}

/* ---------- 계산 받기 (initial · 최적화 공통) */
async function stream(mode,on){
  const r=await (await fetch('/api/layout_run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({mode,params:G.params})})).json();
  if(r.error)throw new Error(r.error);
  G.job=r.job;if(typeof VC!=='undefined'&&VC.spd>1)fetch('/api/job_speed',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({job:r.job,speed:VC.spd})}).catch(()=>{});
  let since=0;
  while(true){
    const j=await (await fetch(`/api/job?id=${r.job}&since=${since}`)).json();
    if(j.error)throw new Error(j.error);
    for(const e of j.frames||[]){since++;await on(e);}
    if(j.done&&j.result){G.job=null;return Object.assign({mode:r.mode},j.result);}
    await new Promise(z=>setTimeout(z,(j.frames||[]).length?40:250));
  }
}
function frameIn(e){
  if(e.kind==='scene'){addScene(e);G.recvSc=G.SC.length-1;if(e.start){(G.scByStart||(G.scByStart={}))[e.start]=G.recvSc;G.nSt=Math.max(G.nSt||0,e.start);}return null;}
  if(e.kind==='sheet'){                       // 조밀한 시트 곡면으로 바꿈 (② 제조 CAD 시작 때)
    const k=e.fine?G.recvSc:(G.scByStart||{})[e.start];const sc=G.SC[k];if(!sc)return null;
    const sg=geo(e.sheet);sg.setAttribute('rho',new THREE.BufferAttribute(new Float32Array(sg.attributes.position.count),1));
    sc.sheet=sg;sc.svi=new Int32Array(u8(e.sheet_vi).buffer);sc.sadj=adjOf(sg);sc.dense=true;if(G.cur===k)G.sheet.geometry=sg;return null;}
  if(e.kind!=='frame')return null;
  e.sc=e.use_start&&G.scByStart&&G.scByStart[e.use_start]!=null?G.scByStart[e.use_start]:G.recvSc;e._parts=e.parts||G.lastParts;if(e.parts)G.lastParts=e.parts;
  if(e.tag==='none')G.F.none=e;if(e.tag==='patent')G.F.patent=e;if(e.tag==='final')G.F.final=e;if(e.tag==='final_cad')G.F.cad=e;
  return e;
}

/* ---------- ③ 초기 설계 (특허 구조 그대로 3D 열계산 · 실제 계산) */
G.initial=async function(params){
  G.params=params||{};
  S.busy=true;updateActs();$('#busy').classList.add('on');$('#stage').innerHTML='<b>초기 설계를 만드는 중</b>';$('#stageHist').innerHTML='';
  try{
    await enter();
    G.F={};G.lastParts=null;G.recvSc=0;
    setPhase('초기 설계','정밀 계산');$('#pTitle').textContent='초기 설계 성능';
    const res=await stream('initial',async e=>{
      if(e.kind==='stage'){$('#stage').innerHTML=`<b>초기 설계를 만드는 중</b><br><small>${esc(e.note)}</small>`;return;}
      const fr=frameIn(e);if(!fr)return;
      if(fr.tag==='none'||fr.tag==='patent'){$('#busy').classList.remove('on');G.hasT=true;show(fr);legends();}
      if(fr.tag==='patent_sweep')$('#stage').innerHTML=`<b>특허 구조 판정</b><br><small>${esc(fr.rec.label)} · 머리 쪽 ${fmt1(fr.rec.skin)} °C</small>`;
      guide('3 초기 설계',fr.tag==='patent_sweep'?`특허 310 구리 시트 범위 ${fr.rec.i}/27 — ${fr.rec.label}`:'특허 도면 비율 3D 형상 · 부품 배치로 열계산 (1 mm 격자)');
    });
    const R0=res.result,p=Object.assign({},R0.patent);
    G.res0=R0;G.hasMemo=!!res.has_memo;G.pr=R0.params;
    G.massPat=p.mass!=null?p.mass:71.1;G.massMax=+(G.massPat+R0.params.mass_add).toFixed(1);
    if(G.F.patent)show(G.F.patent);
    putRows(rowsFrom(p,'정밀 계산',null,R0.params,G.massPat,R0.balance,null));
    $('#kMass').textContent=`${G.massPat} g`;
    setPhase('초기 설계 · 특허 구조','정밀 계산');legends();
    G.ghostGeo=G.SC[0].geo;
    $$('#files a[data-f]').forEach(a=>{a.classList.add('off');a.removeAttribute('href');});$('#fOpt').hidden=true;$('#optInfo').hidden=true;
    setStep(2);guide('3 초기 설계 완료',`특허 구조 그대로: 머리 쪽 면 ${fmt1(p.skin)} °C · 기기 최고 ${fmt1(p.tmax)} °C · 배터리 ${fmt1(p.batt)} °C (계산 ${R0.elapsed_s} 초) — 오른쪽 '물리 기반 최적화 실행'`);
    setXray(true);S._done=false;
    plog(`초기 설계 · 특허 구조 3D 열계산 · 머리 쪽 <b>${fmt1(p.skin)} °C</b> · 기기 최고 ${fmt1(p.tmax)} °C · ${R0.elapsed_s} s`);
    if($('#hProj'))$('#hProj').innerHTML='<b>AI 글래스 · 특허 US 12,265,226</b>';
  }catch(err){toast(err.message);}
  finally{$('#busy').classList.remove('on');S.busy=false;updateActs();}
};

/* ---------- ④ 물리 기반 최적화: ① AI 탐색 (능동 학습 · 파레토) → ② 최적화 (출발점 3 개 adjoint) → ③ 정밀 계산 (0.5 mm) */
const H=[];          // 그래프 점 {x, skin, tmax, st}
function aiPanel(){let el=$('#gAI');if(!el){el=document.createElement('div');el.id='gAI';el.className='candp';$('#vMain').appendChild(el);}return el;}
G.optimize=async function(){
  if(S.opt||!G.res0)return;
  S.opt=S.optLast={gls:true,hist:[]};updateOpt();updateActs();H.length=0;G.alN=16;G.front=null;G.lastMass=null;G.scByStart={};G.nSt=0;G.stage=1;G.aiRounds=[];G.alSc=null;if(G.patLine){V3.scene.remove(G.patLine);G.patLine=null;}G.nAdj=0;G.nC=0;G.nC2=0;
  const box=$('#optInfo');box.hidden=false;box.classList.remove('ok','bad');$('#optRp').hidden=true;$('#optBar').style.width='0';
  $('#stp1').textContent='① AI 탐색';$('#stpR').hidden=false;$('#stpR').textContent='② 제조 CAD';$('#stp2').textContent='③ 정밀 검증';optStage(1);
  $('#optPhase').hidden=false;$('#optPhase').textContent='① AI 탐색 ·';$('#optText').textContent='준비 중';
  setPhase('AI가 찾는 중','AI 예측');$('#pTitle').textContent='최적화 중 성능';setStep(3);
  document.body.classList.add('opting');
  if(V3.cmp){cmpToggle(false);V3.cmp=null;}$('#vCmp').hidden=true;
  setXray(true);view('close');
  S._done=false;if($('#resBar'))$('#resBar').hidden=true;
  ban('<span class="big">①</span><span class="t">물리 AI 탐색 준비<small>형상 · 부품 배치 학습 데이터</small></span>');
  guide('4 물리 최적화','물리 AI 가 형상 · 부품 배치를 예측하며 탐색하고, 고른 출발점에서 미분(adjoint)으로 구리 시트 · 부품 위치를 다듬습니다');
  const P0=G.res0.patent;let nFr=0,total=16+75+60+19+1;
  try{
    const res=await stream('replay',async e=>{
      if(e.kind==='stage'){$('#optText').textContent=e.note;
        if(e.stage==='opt'){if(G.patLine){V3.scene.remove(G.patLine);G.patLine.material.dispose();G.patLine=null;setXray(true);}$('#optPhase').textContent='① AI 탐색 · 미분 ·';setPhase('미분으로 구리 · 부품 위치 찾는 중','3D 열계산 (1 mm)');const el=$('#gAI');if(el)el.hidden=true;}
        if(e.stage==='cad'){G.stage=2;optStage(1.5);$('#optPhase').textContent='② 제조 CAD ·';setPhase('제조 CAD: 둥근 직사각형 치수 탐색','3D 열계산 (1 mm)');plog('② 제조 CAD — 벽면별 둥근 직사각형, 1 mm 로 넓게',true);}
        if(e.stage==='cad_fine'){$('#optPhase').textContent='② 제조 CAD · 정밀 ·';setPhase('제조 CAD: 정밀 계산 + 미분으로 치수 다듬기','정밀 계산 (0.5 mm · 약 50만 칸)');plog('② 제조 CAD — 0.5 mm 정밀 계산 + 미분(adjoint)으로 치수',true);}
        if(e.stage==='verify'){G.stage=3;optStage(2);$('#optPhase').textContent='③ 정밀 검증 ·';setPhase('정밀 검증','정밀 계산 (0.5 mm)');}
        if(e.stage==='mfg'){plog(e.note,true);}
        return;}
      if(e.kind==='ai_data'){$('#optText').textContent=e.src;aiPanel().innerHTML=`<b>① 물리 AI 학습 데이터</b><small>${esc(e.src)}</small>`;return;}
      if(e.kind==='ai_model'){const t=e.test;G.aiTest=t;aiPanel().innerHTML=`<b>① 물리 AI 학습 (${e.models}개 · ${e.seconds} 초)</b><small>처음 보는 ${t.n_test}개로 검증: 머리 쪽 평균 오차 ${t.mae[0].toFixed(2)} °C · 기기 최고 ${t.mae[3].toFixed(2)} °C</small>`;return;}
      if(e.kind==='al_start'){const b=e.front.reduce((a,p)=>p[0]+0.5*p[1]<a[0]+0.5*a[1]?p:a,e.front[0]);H.push({x:0,skin:b[0],tmax:b[1],st:1});G.spark();return;}
      if(e.kind==='al_round'){G.aiRounds.push(e);nFr++;
        const best=e.picks.filter(p=>p.ok).reduce((a,p)=>!a||p.real.skin+0.5*p.real.tmax<a.real.skin+0.5*a.real.tmax?p:a,null);
        const prev=H[H.length-1];H.push({x:e.round,skin:best?Math.min(prev.skin,best.real.skin):prev.skin,tmax:best?Math.min(prev.tmax,best.real.tmax):prev.tmax,st:1});
        aiPanel().innerHTML=`<b>① 물리 AI 능동 학습 · 라운드 ${e.round}/${G.alN}</b><small>학습 데이터 ${e.n_data}개 · 형상 · 배치 20만 후보 예측 ${e.ai_s} 초 → 유망한 4개만 실제 3D 열계산</small>`+
          `<div class="cg" style="grid-template-columns:repeat(4,1fr)">${e.picks.map(p=>`<span class="c${p.ok?' ok':''}"><i>예측 ${p.pred.skin.toFixed(1)} → 실제 ${p.real.skin.toFixed(1)} °C</i><em>${p.ok?'조건 충족':'조건 밖'}</em></span>`).join('')}</div>`+
          `<small>파레토 넓이 ${e.hv.toFixed(1)}${e.hv_after!=null?' → '+e.hv_after.toFixed(1):''} (머리 쪽 · 기기 최고 함께 낮은 쪽)</small>`;
        aiPanel().hidden=false;plog(`물리 AI 라운드 <b>${e.round}/${G.alN}</b> · 유망 후보 4 개 실제 계산`,true);
        ban(`<span class="big">${e.round} / ${G.alN}</span><span class="t">① 물리 AI 능동 학습<small>20만 후보 예측 → 4 개 실제 3D 열계산 · 학습 데이터 ${e.n_data}개</small></span>`);
        $('#optText').textContent=`물리 AI 라운드 ${e.round}/${G.alN} · 실제 계산으로 확인`;$('#optBar').style.width=`${100*nFr/total}%`;
        $('#roIt').textContent=`${nFr}/${total}`;G.spark();return;}
      if(e.kind==='al_shape'&&typeof VC!=='undefined'&&VC.spd>=40)return;   // [결과로]: 후보 형상은 건너뜀
      if(e.kind==='al_shape'){                         // 이번 라운드 가장 좋은 후보: 그 형상 · 온도 · 부품 배치 · 실제 계산값
        const sc0=G.SC[0],g=geo(e.frame),n=g.attributes.position.count;
        g.setAttribute('color',new THREE.BufferAttribute(new Float32Array(n*3).fill(0.6),3));
        const sc={geo:g,vi:u32(e.frame_vi),fadj:adjOf(g),sheet:sc0.sheet,svi:sc0.svi,sadj:sc0.sadj,statics:[],shape:e.shape,swap:e.swap,h:1,dense:false};
        for(const p of e.parts){if(p.name.startsWith('wg'))continue;const m=new THREE.Mesh(geo(p),pmat(p.name,p.color));m.userData={key:p.name,ko:p.ko,color:p.color};sc.statics.push(m);}
        if(G.alSc==null){setXray(false);                // 후보 형상이 잘 보이게: 하우징 불투명(온도 색) + 특허 형상 윤곽(주황 선)
          G.patLine=new THREE.Mesh(G.ghostGeo,new THREE.MeshBasicMaterial({color:0xffb020,transparent:true,opacity:0.2,depthTest:false,depthWrite:false}));   // 특허 형상을 주황 반투명으로 겹침 (후보가 커진 만큼 회색이 바깥으로 보임)
          G.patLine.position.copy(V3.mount.position);G.patLine.quaternion.copy(V3.mount.quaternion);G.patLine.scale.copy(V3.mount.scale);G.patLine.renderOrder=4;V3.scene.add(G.patLine);}
        const old=G.alSc!=null?G.SC[G.alSc]:null;G.SC.push(sc);G.alSc=G.SC.length-1;
        show({sc:G.alSc,T:e.T,parts:e.mparts,rec:e.rec});legends();
        if(old&&old!==sc0){old.geo.dispose();old.statics.forEach(m=>m.geometry.dispose());}
        const r=e.rec,sh=e.shape;G.lastMass=+(+r.mass).toFixed(1);
        putRows(rowsFrom(Object.assign({side_out:null},r),'3D 열계산 (1 mm) · 라운드 후보',P0,G.pr,G.lastMass),true);
        $('#kMass').textContent=`${G.lastMass} g`;$('#roM').textContent=`${G.lastMass} g`;
        ban(`<span class="big">${e.round} / ${G.alN}</span><span class="t">① 물리 AI · 라운드 ${e.round} 가장 좋은 후보 (실제 3D 열계산)<small>하우징 길이 ${(68*sh.len).toFixed(0)} · 높이 ${(20*sh.h).toFixed(1)} · 머리 간격 ${sh.gap>=0?'+':''}${sh.gap.toFixed(1)} mm · 머리 쪽 <b>${fmt1(r.skin)} °C</b> · 기기 최고 ${fmt1(r.tmax)} °C · ${G.lastMass} g · <span style="color:#ffb020">주황 = 특허 형상</span></small></span>`);
        plog(`라운드 ${e.round} 후보: 길이 ${(68*sh.len).toFixed(0)} · 높이 ${(20*sh.h).toFixed(1)} mm → 머리 쪽 <b>${fmt1(r.skin)} °C</b>`,true);
        return;}
      if(e.kind==='scene'&&G.front){const f=G.front.reduce((a,q)=>{const d=Math.abs(q.x.len-e.shape.len)+Math.abs(q.x.gap-e.shape.gap)/10+Math.abs(q.x.h-e.shape.h);return !a||d<a[0]?[d,q]:a;},null);if(f&&f[0]<0.02)G.lastMass=+f[1].mass.toFixed(1);}
      if(e.kind==='pareto'){G.front=e.front;$('#optText').textContent=`파레토 위 출발점 3 개 선택 (목표값 최소 · 머리 쪽 최소 · 기기 최고 최소)`;return;}
      if(e.kind==='start_done'){plog(`출발점 ${e.start} 미분 최적화 · 머리 쪽 <b>${fmt1(e.skin)} °C</b> · 기기 최고 ${fmt1(e.tmax)} °C`);$('#optText').textContent=`출발점 ${e.start} 끝: 머리 쪽 ${fmt1(e.skin)} °C · 기기 최고 ${fmt1(e.tmax)} °C`;return;}
      const fr=frameIn(e);if(!fr)return;
      if(fr.tag==='opt'||fr.tag==='cad'||fr.tag==='cad_fine'||fr.tag==='final_cad'){
        nFr++;const skip=typeof VC!=='undefined'&&VC.spd>=40&&fr.tag!=='final_cad';if(!skip){show(fr);legends();}const r=fr.rec;   // [결과로]: 중간 장면은 그리지 않음
        const hx=fr.tag==='opt'?(G.alN||8)+(++G.nAdj):fr.tag==='cad'?(++G.nC):fr.tag==='cad_fine'?(G.nC2++):0;H.push({x:hx,tag:fr.tag,skin:r.skin,tmax:r.tmax??r.cpu,side:r.side_out,st:fr.tag==='opt'?2:fr.tag==='final_cad'?4:3,start:r.start});
        const src=fr.tag==='opt'||fr.tag==='cad'?'3D 열계산 (1 mm)':'정밀 계산 (0.5 mm)';
        if(r.outer==null&&G.lastOuter!=null)r.outer=G.lastOuter;
        putRows(rowsFrom(Object.assign({side_out:null},r),src,P0,G.pr,r.mass!=null&&r.mass>5?r.mass:(G.lastMass||G.massPat)),true);
        if(r.mass>5)G.lastMass=r.mass;
        $('#kMass').textContent=`${G.lastMass||G.massPat} g`;
        $('#optBar').style.width=`${100*Math.min(nFr,total)/total}%`;$('#roIt').textContent=`${Math.min(nFr,total)}/${total}`;
        $('#roM').textContent=`${G.lastMass||G.massPat} g`;
        const sh=S.rows.filter(x=>!x.ref);$('#roOk').textContent=`${sh.filter(x=>x.ok).length}/${sh.length}`;
        ban(fr.tag==='opt'?`<span class="big">${r.it} / ${r.iters}</span><span class="t">① AI 탐색 · 미분 · 출발점 ${r.start||''} / 3<small>구리 시트 모양 · 부품 위치 (adjoint) · 머리 쪽 <b>${fmt1(r.skin)} °C</b> · 기기 최고 ${fmt1(r.tmax)} °C</small></span>`
          :fr.tag==='cad'?`<span class="big">CAD</span><span class="t">② 제조 CAD · 1 mm 3D 열계산 ${r.it}회<small>벽면별 둥근 직사각형 (앞뒤 · 위아래 끝, R 2 mm) · 머리 쪽 <b>${fmt1(r.skin)} °C</b> · 기기 최고 ${fmt1(r.tmax)} °C · 두께 ${r.t_um} µm</small></span>`
          :fr.tag==='cad_fine'?`<span class="big">${r.it} / ${r.iters}</span><span class="t">② 제조 CAD · 0.5 mm 정밀 계산 + 미분<small>둥근 직사각형 치수 · 머리 쪽 <b>${fmt1(r.skin)} °C</b> · 기기 최고 ${fmt1(r.tmax)} °C · 두께 ${r.t_um} µm</small></span>`
          :fr.tag==='final_cad'?`<span class="big">검증</span><span class="t">③ 정밀 검증 · 0.5 mm<small>${esc(r.label)} · 머리 쪽 <b>${fmt1(r.skin)} °C</b> · 기기 최고 ${fmt1(r.tmax)} °C</small></span>`
          :`<span class="big">정밀</span><span class="t">③ 0.5 mm 격자 (약 50만 칸) 다듬기${fr.tag==='fine'?' '+r.it+' / '+r.iters:''}<small>머리 쪽 <b>${fmt1(r.skin)} °C</b> · 기기 최고 ${fmt1(r.tmax)} °C</small></span>`);
        if(fr.tag==='opt')$('#optText').textContent=`출발점 ${r.start||''} · 반복 ${r.it}/${r.iters} — 머리 쪽 ${fmt1(r.skin)} · 기기 최고 ${fmt1(r.tmax)} °C · 구리 ${r.t_um} µm`;
        if(fr.tag==='cad')$('#optText').textContent=`제조 CAD (1 mm) · 3D 열계산 ${r.it}회 — 머리 쪽 ${fmt1(r.skin)} · 기기 최고 ${fmt1(r.tmax)} °C · 두께 ${r.t_um} µm`;
        if(fr.tag==='cad_fine')$('#optText').textContent=`제조 CAD 정밀 (0.5 mm) ${r.it}/${r.iters} — 머리 쪽 ${fmt1(r.skin)} · 기기 최고 ${fmt1(r.tmax)} °C · 두께 ${r.t_um} µm`;
        G.spark();
      }
    });
    if(res.mode==='replay'){$('#optRp').hidden=false;$('#optRp').textContent='저장된 계산 재생';}
    await finish(res);
  }catch(err){toast(err.message);$('#optInfo').hidden=true;}
  finally{S.opt=null;updateOpt();updateActs();document.body.classList.remove('opting');}
};
async function finish(res){
  const R0=res.result,fi=R0.fine,p=fi.patent,op=R0.opt,o=R0.cad?Object.assign({},fi.opt,R0.cad):fi.opt;
  const FF=G.F.cad||G.F.final;
  G.R=R0;G.stage=4;optStage(3);$('#optPhase').textContent='';
  if(FF){show(FF);G.rec=Object.assign({},FF.rec,o);FF.rec=G.rec;}if(G.F.patent)G.F.patent.rec=Object.assign({},G.F.patent.rec,p);legends();
  const B=R0.balance||{};const rows=rowsFrom(o,'정밀 계산 (0.5 mm)',p,R0.params,op.mass,B.opt,B.patent);
  // 처음 값(v0) = 같은 0.5 mm 정밀 계산의 특허 구조
  const rp=rowsFrom(p,'',p,R0.params,R0.patent.mass,B.patent,B.patent);rows.forEach(m=>{const q=rp.find(x=>x.key===m.key);if(q)m.v0=q.value;});
  S.rows=rows;drawMetrics();
  const nf=rows.filter(m=>!m.ok&&!m.ref).length;$('#perfTag').className='tag '+(nf?'amber':'green');$('#perfTag').textContent=nf?`미충족 ${nf}개`:'목표 모두 충족';
  $('#kMass').textContent=`${op.mass} g`;$('#pTitle').textContent='최적 설계 성능';setPhase('최적 설계','정밀 계산 (0.5 mm)');
  $('#optInfo').classList.add(nf?'bad':'ok');
  $('#optText').textContent=`머리 쪽 면 ${fmt1(p.skin)} → ${fmt1(o.skin)} °C · 기기 최고 ${fmt1(p.tmax)} → ${fmt1(o.tmax)} °C (같은 구리 ${R0.cu_g} g · 0.5 mm 정밀 계산)`+(res.mode==='replay'?` · 저장된 계산 재생 (원래 ${Math.round(R0.elapsed_s)} 초)`:'');
  $('#optBar').style.width='100%';$('#roIt').textContent='끝';$('#roM').textContent=`${op.mass} g`;
  const sh=rows.filter(x=>!x.ref);$('#roOk').textContent=`${sh.filter(x=>x.ok).length}/${sh.length}`;
  G.spark();
  const el=$('#gAI');if(el)el.hidden=true;
  if(V3.ghost){V3.scene.remove(V3.ghost);V3.ghost=null;}
  // 초기 비교 (특허 ↔ 최적, 같은 색 척도)
  if(G.F.patent&&FF){G.snapA=snapshot(G.F.patent);G.snapB=snapshot(FF);
    V3.cmp={on:false,toggle:cmpGls,draw:cmpDraw,mA:R0.patent.mass,mB:op.mass};$('#vCmp').hidden=false;}
  if(R0.cad){const c=R0.cad;
    if(c.coarse)plog(`② 제조 CAD (1 mm): 출발점 2 개 · 3D 열계산 ${c.coarse.evals}회 · 같은 값으로 수렴 → 0.5 mm 판정 머리 쪽 ${fmt1(c.coarse.fine_check.skin)} · 기기 최고 ${fmt1(c.coarse.fine_check.tmax)} °C`);
    if(c.fine)plog(`② 제조 CAD (0.5 mm 미분 ${c.fine.iters}회): 머리 쪽 ${fmt1(c.fine.verify.skin)} · 기기 최고 ${fmt1(c.fine.verify.tmax)} °C · 두께 ${c.fine.verify.t_um} µm`+(c.fine.used?'':' <em>— 두께 하한(12 µm) 밖이라 1 mm 결과를 씀</em>'));
    plog(`③ 정밀 검증: 둥근 직사각형 <b>${c.faces.length}장</b> (R ${c.r_c} mm) · 머리 쪽 <b>${fmt1(c.skin)} °C</b> · 기기 최고 ${fmt1(c.tmax)} °C`);}
  S._done=true;setStep(3);
  plog(`정밀 계산 (0.5 mm) · 머리 쪽 <b>${fmt1(p.skin)} → ${fmt1(o.skin)} °C</b> · 기기 최고 ${fmt1(p.tmax)} → ${fmt1(o.tmax)} °C`+(res.mode==='replay'?' <em>(저장된 계산 재생)</em>':''));
  const rb=$('#resBar');if(rb){rb.className='resbar';rb.innerHTML=`<span class="big">−${(p.skin-o.skin).toFixed(1)} °C</span><span class="t">머리 쪽 면 <s>${fmt1(p.skin)}</s> → <em>${fmt1(o.skin)} °C</em> · 기기 최고 <s>${fmt1(p.tmax)}</s> → <em>${fmt1(o.tmax)} °C</em> · 무게 ${R0.patent.mass} → ${op.mass} g</span><span class="tg">0.5 mm 정밀 계산</span>`;rb.hidden=false;}
  if($('#optBan'))$('#optBan').hidden=true;
  if(isPro()&&V3.cmp&&!V3.cmp.on)cmpToggle(true);
  guide('4 물리 최적화 완료',`특허 구조 대비 머리 쪽 면 ${(p.skin-o.skin).toFixed(1)} °C · 기기 최고 ${(p.tmax-o.tmax).toFixed(1)} °C 낮음 — 같은 구리 ${R0.cu_g} g, 무게 ${R0.patent.mass} → ${op.mass} g. '초기 비교' · '도면'으로 확인`);
  // 결과 파일: 비교 도면 (PNG · PDF), 3D 파일 (STL)
  try{const r=await fetch('/api/layout_files',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({params:G.params})});const j=await r.json();
    if(!r.ok)throw new Error(j.error||r.statusText);const F=j.files;
    const set=(f,u,t,title)=>{const a=$(`#files a[data-f="${f}"]`);if(a&&u){a.href=u+'?dl=1';a.classList.remove('off');if(t)a.textContent=t;if(title)a.title=title;}};
    set('design_1st.step',F.asm,'3D 모델','최적 조립 STL (하우징 + 부품) — STEP 아님');set('design_1st_drawing.pdf',F.pdf,'도면','특허 ↔ 최적 비교 도면 PDF (A3)');set('design_1st.stl',F.stl,'3D 프린트','최적 하우징 STL');
    $('#imgDraw').src=F.png;const ad=$('#files a[data-f="design_1st_drawing.pdf"]');if(ad)ad.dataset.png=F.png;
    const a=$('#fOpt');a.hidden=!F.dxf;a.textContent='구리 시트 DXF';a.title='구리 시트 CAD (벽면별 펼친 그림)';if(F.dxf)a.href=F.dxf+'?dl=1';
  }catch(e){toast(e.message);}
}

/* ---------- 초기 비교: 2 칸 (특허 · 최적) × 3 줄 (겉면 온도 · 머리 쪽 면 · 내부), 같은 색 척도 */
const CMP_G=[['out','바깥 옆면 온도 (왼쪽 다리 · 바깥에서, 좌우 맞춤)'],['in','얼굴 쪽 면 온도 (왼쪽 다리 · 머리 쪽에서)'],['part','내부 부품 · 구리 시트 (왼쪽 다리 · 위 안쪽에서)']];
function cmpGls(on){
  const C=V3.cmp;C.on=on;$('#vCmp').classList.toggle('on',on);
  const ov=$('#cmpOv');ov.hidden=!on;$('#ovl3d').hidden=on;
  if(on){const a=G.snapA,b=G.snapB,tx=(S,k)=>{const r=S.rec,fm=S.fmax||{};return k==='part'?`프로세서 <b>${fmt1(r.tmax??r.cpu)} °C</b>`:`이 면 최고 <b>${fmt1(fm[k])} °C</b>`;};
    const cell=(k,t,w)=>`<div class="cc" data-k="${k}" data-w="${w}"><span class="lab">${t}</span><div class="leg"><div class="ends"><span>${T_LO} °C</span><span>${tx(w==='a'?a:b,k)}</span><span>${T_HI} °C</span></div><div class="bar"></div></div></div>`;
    ov.innerHTML=`<div class="ch">특허 구조 (초기 설계)<small>${C.mA} g</small></div><div class="ch b">최적 설계<small>${C.mB} g</small></div>`+CMP_G.map(([k,t])=>cell(k,t,'a')+cell(k,t,'b')).join('');
    guide('특허 구조 ↔ 최적 설계','같은 카메라 · 같은 색 척도 (25 ~ 50 °C) · 세 줄 모두 왼쪽 다리. 창 숫자 = 그 창에 보이는 면의 최고 (색과 같은 값) · 오른쪽 성능 표 = 0.5 mm 정밀 계산 지표');
  }else guide('4 물리 최적화 완료','초기 비교를 끄면 최적 설계 화면');
  heatMain();
}
function cmpDraw(){
  const cam=V3.cam,camC=V3.camC||(V3.camC=new THREE.PerspectiveCamera(25,1,1,40000));
  const save=[G.head.visible,G.lens.visible,G.pGrp.visible,G.sheet.visible],geo0=V3.mount.geometry,mat0=V3.mount.material,sg0=G.sheet.geometry,kids=[...G.pGrp.children];
  if(V3.ghost)V3.ghost.visible=false;
  vis(G.head,false);vis(G.lens,false);
  const box=new THREE.Box3();[G.snapA.geo,G.snapB.geo].forEach(g=>{g.computeBoundingBox();box.union(g.boundingBox);});const mc=box.getCenter(new THREE.Vector3());
  $$('#cmpOv .cc').forEach(el=>{const s=el.dataset.w==='a'?G.snapA:G.snapB,k=el.dataset.k;
    V3.mount.geometry=s.geo;G.sheet.geometry=s.sheet;
    while(G.pGrp.children.length)G.pGrp.remove(G.pGrp.children[0]);
    const ps=[...s.statics,...s.moving];ps.forEach(m=>G.pGrp.add(m));
    let c;
    if(k==='out'){V3.mount.material=M_.temp;vis(G.pGrp,false);vis(G.sheet,false);drawMirror(el,innerCam(el,false,true));c=null;}
    else if(k==='in'){V3.mount.material=M_.temp;vis(G.pGrp,false);vis(G.sheet,false);c=innerCam(el);}
    else{V3.mount.material=M_.ghost;vis(G.pGrp,true);vis(G.sheet,true);G.sheet.material=M_.cuT;const r=s.rec;
      ps.forEach(m=>{m.userData.m0=m.material;const kk=PT_T[m.userData.key];m.material=kk&&r[kk]!=null?tempMat(r[kk]):M_.gray;});c=innerCam(el,true);}
    if(c)drawInto(el,c);G.sheet.material=M_.cu;
    ps.forEach(m=>{if(m.userData.m0){m.material=m.userData.m0;delete m.userData.m0;}});
  });
  V3.mount.geometry=geo0;V3.mount.material=mat0;G.sheet.geometry=sg0;
  while(G.pGrp.children.length)G.pGrp.remove(G.pGrp.children[0]);kids.forEach(m=>G.pGrp.add(m));
  [G.head.visible,G.lens.visible,G.pGrp.visible,G.sheet.visible]=save;
}

/* ---------- 최적화 과정 그래프: x = ① AI 라운드 (8) | ② 미분 반복 (출발점 3 개) | ③ 0.5 mm 다듬기, y = 온도 (°C) */
G.spark=function(){
  const c=$('#optSpark');if(!c||!c.clientWidth)return true;const dpr=window.devicePixelRatio||1,W=c.clientWidth,Hh=c.clientHeight;
  if(c.width!==Math.round(W*dpr)||c.height!==Math.round(Hh*dpr)){c.width=Math.round(W*dpr);c.height=Math.round(Hh*dpr);}
  const g=c.getContext('2d');g.setTransform(dpr,0,0,dpr,0,0);g.clearRect(0,0,W,Hh);
  const L=30,Rr=8,T=16,B=16,pw=W-L-Rr,ph=Hh-T-B,FS=Hh>230?12:10.5;
  const nA=G.alN||8,nO=25*(G.stage>=2?(G.nSt||3):Math.max(G.nSt||0,3)),nC=43,N=nA+nO+nC+3,xA=L+pw*nA/N,xO=L+pw*(nA+nO)/N,xC=L+pw*(nA+nO+nC)/N,xF=L+pw*(nA+nO+24)/N;
  const X=x=>L+pw*Math.min(x,N)/N;
  const o2=nA+nO,PX=h=>h.tag==='cad'?o2+24*h.x/Math.max(24,G.nC||0):h.tag==='cad_fine'?o2+24+18*h.x/Math.max(18,G.nC2||0):h.tag==='final_cad'?o2+43.5:h.x;
  const P0=G.res0?G.res0.patent:null;
  let lo=36,hi=46;H.forEach(h=>{lo=Math.min(lo,h.skin-0.5,h.side!=null?h.side-0.5:99);hi=Math.max(hi,h.tmax+0.5);});if(P0){hi=Math.max(hi,P0.tmax+0.8);}
  lo=Math.floor(lo);hi=Math.ceil(hi);const Y=v=>T+ph*(1-(v-lo)/(hi-lo));
  g.font=FS+'px "Malgun Gothic","Noto Sans KR",sans-serif';g.textBaseline='middle';
  g.fillStyle='rgba(77,141,255,.08)';g.fillRect(L,T,xO-L,ph);g.fillStyle=G.stage>=2?'rgba(195,139,255,.12)':'rgba(255,255,255,.02)';g.fillRect(xO,T,xC-xO,ph);g.fillStyle=G.stage>=3?'rgba(31,191,138,.16)':'rgba(255,255,255,.02)';g.fillRect(xC,T,L+pw-xC,ph);
  g.strokeStyle='#1c2740';g.lineWidth=1;g.fillStyle='#7f8aa3';g.textAlign='right';
  const st=hi-lo>8?2:1;for(let v=lo;v<=hi;v+=st){const y=Math.round(Y(v))+.5;g.beginPath();g.moveTo(L,y);g.lineTo(L+pw,y);g.stroke();g.fillText(v,L-4,y);}
  g.strokeStyle='#33405c';g.strokeRect(L+.5,T+.5,pw,ph);
  [xO,xC].forEach(x=>{g.strokeStyle='#3b4a6b';g.beginPath();g.moveTo(Math.round(x)+.5,T);g.lineTo(Math.round(x)+.5,T+ph);g.stroke();});
  for(const x of [xA,...Array.from({length:Math.max(0,nO/25-1)},(_,i)=>X(nA+25*(i+1))),xF]){g.setLineDash([2,3]);g.strokeStyle='#2c3a55';g.beginPath();g.moveTo(Math.round(x)+.5,T);g.lineTo(Math.round(x)+.5,T+ph);g.stroke();g.setLineDash([]);}
  const nw=W<420;g.textAlign='center';g.fillStyle='#8fb4ff';g.fillText(nw?'① AI 탐색':`① AI 탐색 — 물리 AI | 미분 (출발점 ${G.nSt||3}개)`,(L+xO)/2,T+ph+9);g.fillStyle=G.stage>=2?'#c38bff':'#7f8aa3';g.fillText(nw?'② CAD':'② 제조 CAD — 1 mm | 0.5 mm',(xO+xC)/2,T+ph+9);g.fillStyle=G.stage>=3?'#5fd3a6':'#7f8aa3';g.fillText('③',(xC+L+pw)/2,T+ph+9);
  if(P0){g.setLineDash([5,4]);g.strokeStyle='rgba(255,192,77,.85)';[['skin',P0.skin],['tmax',P0.tmax],...(P0.side_out!=null?[['side',P0.side_out]]:[])].forEach(([k,v])=>{g.beginPath();g.moveTo(L,Y(v));g.lineTo(L+pw,Y(v));g.stroke();});g.setLineDash([]);
    g.textAlign='left';g.fillStyle='#ffc04d';g.fillText(`특허 ${P0.tmax.toFixed(1)}`,L+3,Y(P0.tmax)-8);g.fillText(`특허 ${P0.skin.toFixed(1)}`,L+3,Y(P0.skin)-8);}
  const line=(k,col)=>{let last=null;g.strokeStyle=col;g.lineWidth=2;g.beginPath();
    H.forEach((h,i)=>{if(h[k]==null){last=null;return;}const x=X(PX(h)),y=Y(h[k]);if(!last||h.start!==last.start&&h.st===2&&last.st===2)g.moveTo(x,y);else g.lineTo(x,y);last=h;});g.stroke();
    const q=H[H.length-1];if(q&&q[k]!=null){g.fillStyle=col;g.beginPath();g.arc(X(PX(q)),Y(q[k]),3,0,7);g.fill();
      g.font='700 '+(FS+1)+'px "Malgun Gothic","Noto Sans KR",sans-serif';g.textAlign='right';g.fillText(`${q[k].toFixed(1)} °C`,Math.max(L+60,X(PX(q))-6),Y(q[k])+(k==='tmax'?-12:12));g.font=FS+'px "Malgun Gothic","Noto Sans KR",sans-serif';}};
  line('tmax','#ff6b78');line('skin','#2bd197');if(H.some(h=>h.side!=null))line('side','#6fb7ff');
  const fi=G.R&&G.R.fine;if(fi){g.fillStyle='#5fd3a6';g.textAlign='center';g.font='700 12px "Malgun Gothic","Noto Sans KR",sans-serif';const ob=G.R.cad||fi.opt;g.textAlign='right';g.fillText(`−${(fi.patent.skin-ob.skin).toFixed(1)} °C`,L+pw-4,T+12);}
  const lg=$('#optLg');if(lg)lg.innerHTML='<span><i style="background:#2bd197"></i>머리 쪽 면 최고</span><span><i style="background:#ff6b78"></i>기기 최고 (프로세서)</span><span><i style="background:#6fb7ff"></i>바깥 옆면</span><span><i style="background:#ffc04d"></i>특허 구조</span>';
  return true;
};

/* ---------- 메인 화면에 연결 */
window.addEventListener('resize',()=>{if(G.on)G.spark();});
})();
