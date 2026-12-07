"""입력 특허 프로필 — 지금은 US 12,265,226 (Vuzix AR 글래스) 하나.
PDF 가 도면 그림뿐이라(글자 없음) 문서 정보의 특허 번호로 알아보고, 미리 해석해 둔 내용(도면 비율 · 부품 부호 · 청구항 요지)을 쓴다.
이 해석은 사람이 특허 도면 · 본문을 읽고 정리한 것 (자동 판독 아님) — 화면에 그렇게 표시한다."""
import hashlib, json, re

NUMBER = '12265226'
DEFAULTS = dict(cpu_W=0.40, proj_W=0.15, cu_g=0.40, t_batt=45.0, mass_add=0.0, bal_keep=1, w_all=0.5, t_side=37.0)
PRODUCT = dict(name='Vuzix Blade (1세대)', year='2019년 1월 출시 (2018 CES 발표)',
               specs=['쿼드코어 ARM Cortex-A53 (특허 본문의 프로세서 54 와 같음)', '배터리 약 470 mAh · 무게 약 90 g', '오른쪽 눈 도파로 디스플레이 (프로젝터 1개)', '플라스틱 프레임 · 사용 시간 약 2~3 시간'],
               note='특허에 제품명은 없음. 출원 시기(2017 가출원) · 프로세서 · 다리 속 배터리 구조가 맞아 가장 가까운 제품으로 추정',
               links=[('Tom\'s Hardware 리뷰 (사양 표)', 'https://www.tomshardware.com/reviews/vuzix-blade-ar-smart-glasses-consumer,5667.html'),
                      ('VR/AR Wiki: Vuzix Blade', 'https://www.vrarwiki.com/wiki/Vuzix_Blade'),
                      ('Vuzix 제품 페이지', 'https://vuzix.com/products/blade')])

def detect(name, data):
    """파일 이름이나 PDF 문서 정보(/Title)에 특허 번호가 있으면 이 특허."""
    if NUMBER in re.sub(r'\D', '', name or ''):
        return True
    head = (data or b'')[:4096]
    return head.startswith(b'%PDF') and (b'/Title (' + NUMBER.encode()) in head

def ingest(name, data):
    from .study import PATENT
    return dict(kind='doc', flow='glasses_layout', patent=NUMBER,
                text='특허 US 12,265,226 (AR 글래스) 구조에서 머리에 닿는 면의 온도를 낮추는 부품 배치와 방열 시트를 설계해 주세요',
                image=None, preview='/static/glasses_patent/fig3.png',
                info=dict(patent=PATENT['no']),
                lines=[f"{PATENT['no']} · {PATENT['title']}", '특허 해석: 도면 FIG. 3·4·5 비율, 부품 부호 54·60·62·64·70·50·56, 청구항 1·19 (방열판 310)',
                       '→ 설계 사양 · 초기 설계 · 물리 최적화가 AI 글래스 부품 배치로 진행'],
                rows=[])

def params(edits):
    p = dict(DEFAULTS)
    for k, v in (edits or {}).items():
        if k in p:
            p[k] = float(v)
    return p

def key(p):
    return hashlib.sha1(json.dumps({k: round(p[k], 4) for k in sorted(p)}).encode()).hexdigest()[:10]

def spec_rows(edits=None):
    p = params(edits)
    E = edits or {}
    def num(g, item, idd, unit, basis, src, op='='):
        return dict(group=g, item=item, op=op, value=p[idd], unit=unit, keys=[], param=None, text=None, edit=True, id=idd,
                    quote=None, from_=None, basis=basis, source=src, edited=idd in E)
    def txt(g, item, text, basis, src, i):
        return dict(group=g, item=item, op=None, value=None, unit='', keys=[], param=None, text=text, edit=False, id=f'{g}:{i}',
                    quote=None, basis=basis, source=src)
    R = [txt('입력 특허', '특허', 'US 12,265,226 B2 · Vuzix · 2025-04-01', '문서', '특허 표지', 0),
         txt('입력 특허', '해결하려는 문제', '다리 속 프로세서 열 → 방열판 310 (청구항 1·19)', '문서', '배경 · 청구항 1·19', 1),
         txt('형상 (도면)', '앞 하우징 길이 · 너비', '69 mm · 8.5 mm', '문서', 'FIG. 3 비율', 0),
         txt('형상 (도면)', '하우징 높이 · 힌지 위치', '20 mm · 앞에서 84 mm', '문서', 'FIG. 3·4 비율', 1),
         txt('형상 (도면)', '앞 테 너비', '153 mm', '가정', '도면엔 절대 크기 없음 — 마네킹 머리에 맞춤', 2),
         txt('부품', '왼쪽 다리', '프로세서 54 · 기판 62 · 배터리 60', '문서', 'FIG. 3 · 본문', 0),
         txt('부품', '오른쪽 다리 · 뒤쪽', '프로젝터 70 · 기판 64 · 터치 72 / 배터리 50·56', '문서', 'FIG. 3 · 본문', 1),
         txt('부품', '영상', '오른쪽 눈 (프로젝터 70 하나)', '문서', '본문: 프로젝션 장치 70 은 오른쪽 다리', 2),
         num('부품', '프로세서 54 발열', 'cpu_W', 'W', '가정', '특허에 수치 없음 (쿼드코어 A53 급)'),
         num('부품', '프로젝터 70 발열', 'proj_W', 'W', '가정', '특허에 수치 없음'),
         num('방열', '구리 시트 질량 (특허 · 최적 같게)', 'cu_g', 'g', '가정', '특허 310 시트 — 두께 · 양 수치 없음'),
         txt('목표', '온도', '머리 쪽 면 최고 + 가중 × 기기 전체 최고 → 가장 낮게', '목표', '특허 310 의 목적: 부품 국부 과열 방지 + 착용자 불편 방지 (본문 10단)', 0),
         num('목표', '기기 전체 최고 온도 가중 (머리 쪽 = 1)', 'w_all', '', '가정', '머리 쪽을 가장 중요하게'),
         num('목표', '무게 늘어남 한도 (특허 대비)', 'mass_add', 'g', '가정', '형상이 커지면 무거워짐 — 부품 크기 · 배터리 용량은 그대로'),
         num('목표', '배터리 60 온도', 't_batt', '°C', '목표', '리튬 폴리머 사용 온도 (가정)', op='<='),
         num('목표', '착용 균형 (코받침 비율 · 귀 좌우 하중 차이) 특허 이하로', 'bal_keep', '', '가정', '1 = 특허보다 나빠지지 않게 (0 = 보기만)'),
         num('목표', '바깥 옆면 온도 (손에 닿는 다리 겉면)', 't_side', '°C', '가정', '특허 구조 수준 (약 37 °C) 보다 뜨거워지지 않게 — 머리 쪽 열을 바깥으로 떠넘기지 않도록', op='<='),
         txt('참고 제품', 'Vuzix Blade (1세대, 2019)', 'A53 · 470 mAh · 90 g · 오른쪽 눈', '가정', PRODUCT['note'], 0)]
    for r in R:
        r['from'] = ['문서'] if r['basis'] == '문서' else ['기본']
        r.pop('from_', None)
    return R
