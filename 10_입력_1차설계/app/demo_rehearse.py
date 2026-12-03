"""실시간 데모 자동 리허설 (2026-12-03) — 서버를 켠 상태에서 README "실시간 데모" 순서를 브라우저로 끝까지 자동으로 눌러 봄.
1 → 설계 사양 · 확정 · 초기 설계 → 미충족 4개 → 물리 기반 최적화 → 도면, 단계별 화면을 PNG 로 저장.
한 번 돌려 두면 본 시연에서 도면이 바로 나옴. 필요: pip install playwright && python -m playwright install chromium
사용: python app/demo_rehearse.py [그림 저장 폴더]   (이 환경에서 약 2분: 최적화 끝 80.1 g · 5/5 충족, 화면 오류 없음)"""
import time, sys
from playwright.sync_api import sync_playwright
OUT = sys.argv[1] if len(sys.argv) > 1 else '.'
t0 = time.time(); log = lambda s: print(f'[{time.time()-t0:6.1f}s] {s}', flush=True)
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={'width': 1600, 'height': 950})
    errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
    pg.goto('http://localhost:8765/?ui=pro&video&tab=demo'); pg.wait_for_timeout(3000)
    pg.keyboard.press('1'); log('1 입력'); pg.wait_for_timeout(16000)
    pg.click('#bSpec'); pg.wait_for_timeout(1500); pg.click('#bConfirm'); pg.wait_for_timeout(800)
    pg.click('#go'); log('초기 설계'); pg.wait_for_selector('button.metric', timeout=120000); pg.wait_for_timeout(4000)
    pg.screenshot(path=f'{OUT}/s1_initial.png')
    for lab in ['떨림 주파수', '폰 온도 상승', '화면 누를 때 휨', '흔들림']:
        el = pg.locator('button.metric', has_text=lab).first; el.click(); pg.wait_for_timeout(300); log('선택 ' + lab)
    pg.click('#optimize'); log('최적화 실행')
    for i in range(60):
        pg.wait_for_timeout(5000); t = pg.locator('#perfTag').inner_text()
        if '모두 충족' in t or (i > 6 and '미충족' in t and pg.locator('#optText').inner_text().startswith('무게')): break
    log('최적화 끝: ' + pg.locator('#optText').inner_text() + ' / ' + pg.locator('#perfTag').inner_text())
    pg.screenshot(path=f'{OUT}/s2_opt.png')
    pg.click('#vDraw'); log('도면'); pg.wait_for_timeout(25000); pg.screenshot(path=f'{OUT}/s3_draw.png')
    log('페이지 오류: ' + str(errs[:5])); b.close()
