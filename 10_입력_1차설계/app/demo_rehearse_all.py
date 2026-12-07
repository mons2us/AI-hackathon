"""모든 입력 예시 실시간 데모 리허설 (2026-12-03) — 서버를 켠 상태에서 예시마다
초기 설계 → 성능 항목 고르기 (폰 거치대: 영상과 같은 4개, 나머지: 모두) → 물리 기반 최적화 → 끝까지 기다림 → 도면, 화면을 PNG 로 저장.
예시: sk0 · sk1 · sk2 (스케치 1 폰 거치대 · 2 TV 스탠드 · 3 AI 글래스), photo (AI 글래스 사진), file0–file6 (DXF · STEP · STL · docx · pdf · pptx · 특허 PDF)
필요: pip install playwright && python -m playwright install chromium
사용: python app/demo_rehearse_all.py [그림 폴더] [예시 이름 ...]   (이 환경: TV 실시간 약 30 초, 거치대 약 20–50 초, 글래스는 기록 재생)"""
import json, sys, time, os
from playwright.sync_api import sync_playwright
OUT = sys.argv[1] if len(sys.argv) > 1 else 'rehearse'; os.makedirs(OUT, exist_ok=True)
CASES = [('sk0', 'example', '0'), ('sk1', 'example', '1'), ('sk2', 'example', '2'), ('photo', 'photoEx', None)] + [(f'file{i}', 'fileEx', i) for i in range(7)]
only = sys.argv[2:] or None
with sync_playwright() as p:
    b = p.chromium.launch()
    for name, sel, val in CASES:
        if only and name not in only: continue
        pg = b.new_page(viewport={'width': 1600, 'height': 950}); errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
        pg.goto('http://localhost:8765/?ui=pro&optfast&tab=demo'); pg.wait_for_timeout(2500); t0 = time.time(); r = dict(case=name)
        try:
            if sel == 'example': pg.select_option('#example', val)
            elif sel == 'photoEx':
                pg.click('#mImage'); o = pg.eval_on_selector_all('#photoEx option', 'o=>o.map(x=>x.value).filter(Boolean)'); pg.select_option('#photoEx', o[0])
            else:
                pg.click('#mFile'); o = pg.eval_on_selector_all('#fileEx option', 'o=>o.map(x=>x.value).filter(Boolean)'); r['input'] = o[val].split('/')[-1]; pg.select_option('#fileEx', o[val])
                pg.wait_for_selector('#flist .fitem:not(.busy)', timeout=120000)
            pg.wait_for_timeout(1500); pg.click('#bSpec'); pg.wait_for_timeout(4000); pg.click('#bConfirm'); pg.wait_for_timeout(800)
            pg.click('#go'); pg.wait_for_selector('button.metric', timeout=300000); pg.wait_for_timeout(3000)
            r['tpl'] = pg.locator('#tplTag').inner_text()
            ms = pg.locator('button.metric'); n = ms.count()
            if name == 'sk0' or 'P01' in r['tpl'] or '일체형' in r['tpl']:
                for lab in ['떨림 주파수', '폰 온도 상승', '화면 누를 때 휨', '흔들림']: pg.locator('button.metric', has_text=lab).first.click(); pg.wait_for_timeout(200)
            else:
                for i in range(n): ms.nth(i).click(); pg.wait_for_timeout(150)
            r['init_tag'] = pg.locator('#perfTag').inner_text(); pg.click('#optimize'); tm = time.time()
            for i in range(200):
                pg.wait_for_timeout(3000)
                if i == 3: pg.screenshot(path=f'{OUT}/{name}_mid.png')
                if pg.locator('#optText').inner_text().startswith('무게') or pg.locator('#optInfo').is_hidden(): break
            r['opt_s'] = round(time.time() - tm); r['opt_text'] = pg.locator('#optText').inner_text(); r['tag'] = pg.locator('#perfTag').inner_text()
            r['dimP'] = pg.locator('#dimP').inner_text()[:300] if pg.locator('#dimP').count() else ''
            r['toast'] = pg.locator('#toast').inner_text()[:200] if pg.locator('#toast').is_visible() else ''
            pg.screenshot(path=f'{OUT}/{name}_opt.png')
            r['files'] = pg.eval_on_selector_all('#files a', 'as=>as.map(a=>(a.textContent+" "+(a.getAttribute("href")||"").split("/").pop()))')
            pg.click('#vDraw'); pg.wait_for_timeout(3000); pg.screenshot(path=f'{OUT}/{name}_draw.png')
        except Exception as e: r['error'] = str(e)[:300]
        r['sec'] = round(time.time() - t0); r['pageerrors'] = errs[:3]
        print(json.dumps(r, ensure_ascii=False), flush=True); pg.close()
    b.close()
