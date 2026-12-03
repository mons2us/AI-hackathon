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
    results.append(ok)
    print(f"  [{'통과' if ok else '실패'}] {name}  ({time.time() - t:.1f}s)  {msg}", flush=True)
    return ok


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


def torch_ok():
    try:
        import torch
    except Exception as e:  # noqa: BLE001
        return False, (f"PyTorch 없음 ({e}) → 없으면 최적화가 경로 재생이 아니라 그 자리 탐색(수 분, 형상 다름). "
                       "설치: .venv\\Scripts\\python.exe -m pip install torch")
    return True, f"PyTorch {torch.__version__}"


def backend_ok():
    from formproof_input import inverse as I
    B = I.backend()
    if getattr(B, "id", None) is None or B.__class__.__name__ == "AnchorBackend":
        return False, f"학습 모델이 아니라 대체 모델로 돎 ({getattr(B, 'reason', '')})"
    return True, f"{B.name}"


def replay_ok():
    from formproof_input import inverse as I
    p = I.hybrid_pack(DEMO_SELECTION, I.backend())
    if p is None:
        return False, "데모 선택(떨림 · 폰 온도 · 휨 · 흔들림)으로 미리 계산한 경로를 재생할 수 없음 (모델 · 경로 파일 확인)"
    return True, f"경로 재생 가능 · 프레임 {len(p['frames'])}개"


def db_ok():
    from formproof_input import memo
    m = memo.marker()
    if os.path.exists(m):
        return True, "결과 DB 채워짐"
    return False, "결과 DB 없음 → 아래 명령 한 번 (약 3분):  python -m formproof_input.memo"


def final_ok():
    from formproof_input import inverse as I
    res = I.run(DEMO_SELECTION)
    g = I.gate(res)
    m = g["mass_g"]
    ok = g["pass_"] and abs(m - EXPECT_MASS) < 0.6
    return ok, f"최종 형상 판정 {'5/5 충족' if g['pass_'] else '미충족'} · {m} g (영상 {EXPECT_MASS} g)"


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
    if check("PyTorch", torch_ok):
        if check("학습 모델", backend_ok):
            check("경로 재생 조건", replay_ok)
    check("결과 DB", db_ok)
    if all(results):
        check("최종 형상 (영상과 같은 결과)", final_ok)
    if "--no-port" not in sys.argv:
        check("포트", port_ok)
    if all(results):
        print("\n데모 준비 완료 — 순서: 키보드 1 → [설계 사양] → [확정] → [초기 설계 만들기] → "
              "떨림 주파수 · 폰 온도 상승 · 화면 누를 때 휨 · 흔들림 (충격 X) → [물리 기반 최적화 실행] → [도면]", flush=True)
        return 0
    print("\n준비 안 됨 — 위 '실패' 항목을 고친 뒤 다시 실행하세요.", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
