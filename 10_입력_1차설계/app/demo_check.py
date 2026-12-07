"""실시간 데모 사전 점검 (2026-12-03) — 결선 영상 v35 와 같은 화면 · 결과가 나오는지 시연 전에 확인.

사용:  python app/demo_check.py          (start_demo.bat · start_demo.sh 가 시작할 때 자동 실행)
확인 항목: 파이썬 버전 · 패키지 · 학습 모델(PyTorch) · 미리 계산한 최적화 경로 재생 조건 · 결과 DB · 최종 형상 판정 · 포트
모두 통과면 "데모 준비 완료". 하나라도 실패면 고치는 방법을 출력하고 종료 코드 1.
"""
import os
import socket
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

# 데모에서 누르는 성능 항목: 떨림 주파수 · 폰 온도 상승 · 화면 누를 때 휨 · 흔들림 (충격은 누르지 않음)
DEMO_SELECTION = ("f1", "Tmax", "touch", "shake")
EXPECT_MASS = 80.1
PORT = int(os.environ.get("FP_PORT", "8765"))

results = []


def check(name, fn):
    t = time.time()
    try:
        ok, msg = fn()
    except Exception as e:  # noqa: BLE001
        ok, msg = False, f"{type(e).__name__}: {e}"
    if ok == "warn":                                   # 주의: 메인 시연(폰 거치대)에는 지장 없음 → 준비 완료를 막지 않음
        print(f"  [주의] {name}  ({time.time() - t:.1f}s)  {msg}", flush=True)
        return True
    results.append(ok)
    print(f"  [{'통과' if ok else '실패'}] {name}  ({time.time() - t:.1f}s)  {msg}", flush=True)
    return ok


def optional(fn):
    """다른 예시(TV · 글래스 · 템플릿 거치대) 점검: 실패해도 '주의' — 메인 시연(폰 거치대)은 그대로 됨 (2026-12-04).
    예전엔 PyTorch 가 없으면 '템플릿 거치대' 점검이 실패 → '준비 안 됨' 으로 start_demo 가 멈춤."""
    def run():
        try:
            ok, msg = fn()
        except Exception as e:  # noqa: BLE001
            ok, msg = False, f"{type(e).__name__}: {e}"
        return (True, msg) if ok else ("warn", msg + " — 폰 거치대 시연에는 지장 없음")
    return run


def py_version():
    v = sys.version_info[:2]
    return (3, 11) <= v <= (3, 13), f"Python {v[0]}.{v[1]}" + ("" if (3, 11) <= v <= (3, 13) else " — 3.11~3.13 필요")


def packages():
    missing = []
    for m in ("numpy", "scipy", "skimage", "cadquery", "ezdxf", "trimesh", "manifold3d", "pypardiso", "mmapy"):
        try:
            __import__(m)
        except Exception:  # noqa: BLE001
            missing.append(m)
    return not missing, "모두 있음" if not missing else f"없음: {', '.join(missing)} → app\\setup.bat 다시 실행"


def model_ok():
    """학습 모델 파일 (results_fp11.zip · grid_meta.npz). 시연 경로 재생은 PyTorch 없이도 됨 — 모델 파일이 경로를 만든 모델과 같은지만 봄."""
    from formproof_input import inverse as I
    files = I.model_files()
    if not files:
        return False, "학습 모델 파일 없음 → models\\results_fp11.zip · models\\grid_meta.npz 확인"
    try:
        import torch  # noqa: F401
        t = "PyTorch 있음 (다른 항목 조합도 학습 모델로 그 자리 탐색 가능)"
    except Exception:  # noqa: BLE001
        t = "PyTorch 없음 — 시연 경로 재생에는 필요 없음"
    return True, f"{os.path.basename(os.path.dirname(os.path.dirname(files[0])))} · {t}"


def replay_ok():
    from formproof_input import inverse as I
    p = I.hybrid_pack(DEMO_SELECTION, I.backend())
    if p is None:
        return False, "데모 선택(떨림 · 폰 온도 · 휨 · 흔들림)으로 미리 계산한 경로를 재생할 수 없음 (모델 · 경로 파일 확인)"
    return True, f"경로 재생 가능 · 프레임 {len(p['frames'])}개"


def db_ok():
    """시연에 필요한 것은 폰 거치대(P01) 초기 설계 · 최적화 결과뿐 — 전체 DB(TV · 글래스 포함)가 없으면 그 둘만 바로 채움(약 15초).
    나머지는 start.bat 서버가 뒤에서 채움 (start_demo 는 데모와 겹치지 않게 안 채움). (예전: 전체 DB 표시 파일이 없으면 무조건 실패)"""
    from formproof_input import memo
    if os.path.exists(memo.marker()):
        return True, "결과 DB 채워짐"
    print("        결과 DB 가 다 채워지지 않음 → 시연에 쓰는 폰 거치대 항목만 지금 채움 (약 15초)…", flush=True)
    failed = memo.fill(["P01", "P01-opt"], log=lambda s: print("        " + s, flush=True))
    if failed:
        return False, (f"폰 거치대 결과 계산 실패({', '.join(failed)}) → 위 오류 내용을 알려 주세요. "
                       "다시 시도:  .venv\\Scripts\\python.exe -m formproof_input.memo P01 P01-opt")
    return True, "시연용 폰 거치대 결과 채움 (TV · 글래스는 누를 때 계산)"


def first_ok():
    """초기 설계가 영상과 같은지: 미충족 4개(떨림 30.5 Hz · 온도 32.57 °C · 휨 0.967 mm · 흔들림 5.58배), 충격 17.4 MPa 충족."""
    import tempfile
    from formproof_input import integral
    with tempfile.TemporaryDirectory() as d:
        rep = integral.design("", out=d)
    rows = {r["key"]: r for r in rep["judge"]["rows"]}
    want = {"f1": (30.5, False), "Tmax": (32.57, False), "touch": (0.967, False), "stress": (17.4, True), "shake": (5.58, False)}
    bad = [f"{k} {rows[k]['value'] if k in rows else '없음'}" for k, (v, ok) in want.items()
           if k not in rows or abs(rows[k]["value"] - v) > 0.02 * abs(v) or bool(rows[k]["ok"]) != ok]
    fails = [k for k in want if k in rows and not rows[k]["ok"]]
    if bad:
        return False, f"영상과 다름: {', '.join(bad)} (미충족 {len(fails)}개: {', '.join(fails)})"
    return True, "미충족 4개(떨림 · 폰 온도 · 휨 · 흔들림) · 충격 충족 — 영상과 같음"


def final_ok():
    from formproof_input import inverse as I
    res = I.run(DEMO_SELECTION)
    g = I.gate(res)
    m = g["mass_g"]
    ok = g["pass_"] and abs(m - EXPECT_MASS) < 0.6
    return ok, f"최종 형상 판정 {'5/5 충족' if g['pass_'] else '미충족'} · {m} g (영상 {EXPECT_MASS} g)"


def dimopt_ok():
    """TV · 글래스 · 템플릿 거치대 치수 최적화 (dimopt). 글래스는 정밀 계산 1회 약 20 초 × 12회 → 기본 예시 기록을 미리 저장."""
    from formproof_input import dimopt as D
    if D.default_glasses_cached():
        return True, "AI 글래스 계산 기록 있음 (모든 항목 선택 시 재생) · TV 는 실시간 계산 (약 30–50 초)"
    print("    AI 글래스 치수 최적화 기록이 없어 지금 한 번 계산합니다 (약 4–5분, 다음부터는 바로)...", flush=True)
    r = D.fill(log=lambda s: print("    " + s, flush=True))
    ok = D.default_glasses_cached() and r["pass_"]
    return ok, f"AI 글래스 {r['mass0']} → {r['mass']} g · {'기준 모두 충족' if r['pass_'] else '미충족 ' + ', '.join(r['unmet'])}"


def tplai_ok():
    """DXF · STEP · STL 예시 (자전거 거치대 템플릿): 형상 AI × 물리 AI 학습 모델 (models/tplai/*.pt)."""
    import glob
    from formproof_input import tplai
    fs = sorted(glob.glob(os.path.join(tplai.MODELS, "*.pt")))
    if not fs:
        return False, "models/tplai/*.pt 없음 → 템플릿 거치대는 치수 최적화로 대신 돎"
    try:
        import torch  # noqa: F401
    except ImportError:
        return False, "PyTorch 없음 → DXF · STEP · STL 거치대는 치수 최적화로 대신 돎 (결과 · 화면 정상)"
    return True, "학습 모델 " + ", ".join(os.path.basename(f)[:-3] for f in fs)


def glasses_patent_ok():
    """AI 글래스 특허 예시 (examples/files/특허_US12265226_AR글래스.pdf): 물리 AI 에 scikit-learn 필요 (2026-12-04 requirements 추가)."""
    try:
        import sklearn  # noqa: F401
    except ImportError:
        return False, "scikit-learn 없음 → AI 글래스 특허 예시 최적화가 안 됨. app\\setup.bat 다시 실행 (또는 pip install scikit-learn)"
    import glob
    from formproof_input import glasses_layout
    runs = glob.glob(os.path.join(os.path.dirname(glasses_layout.__file__), "assets", "run_glasses-layout-v7*.json"))
    return True, f"scikit-learn 있음 · 저장된 계산 기록 {len(runs)}개 (특허 예시 최적화 재생 약 1–2분)"


def port_ok():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", PORT))
        return True, f"포트 {PORT} 비어 있음"
    except OSError:
        return False, f"포트 {PORT} 사용 중 → 예전 서버 창을 닫거나 다른 포트 (start_demo.bat --port 8766)"
    finally:
        s.close()


def main():
    print("FormProof 실시간 데모 사전 점검", flush=True)
    check("파이썬", py_version)
    check("패키지", packages)
    if check("학습 모델", model_ok):
        check("경로 재생 조건", replay_ok)
    check("결과 DB", db_ok)
    if all(results):
        check("초기 설계 (영상과 같은 미충족 4개)", first_ok)
        check("최종 형상 (영상과 같은 결과)", final_ok)
    if all(results) and "--no-dimopt" not in sys.argv:
        check("치수 최적화 (TV · 글래스)", optional(dimopt_ok))
        check("템플릿 거치대 형상 AI × 물리 AI (DXF · STEP · STL)", optional(tplai_ok))
        check("AI 글래스 특허 예시 (문서 · CAD → 특허 PDF)", optional(glasses_patent_ok))
    if "--no-port" not in sys.argv:
        check("포트", port_ok)
    if all(results):
        print("\n데모 준비 완료 — 순서: 키보드 1 → [설계 사양] → [확정] → [초기 설계 만들기] → "
              "떨림 주파수 · 폰 온도 상승 · 화면 누를 때 휨 · 흔들림 (충격 X) → [물리 기반 최적화 실행] → [도면]\n"
              "  다른 예시 (2 TV 스탠드 · 3 AI 글래스 · 사진 · 문서 · CAD): 초기 설계 → 성능 항목 모두 고르기 → [물리 기반 최적화 실행]", flush=True)
        return 0
    print("\n준비 안 됨 — 위 '실패' 항목을 고친 뒤 다시 실행하세요.", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
