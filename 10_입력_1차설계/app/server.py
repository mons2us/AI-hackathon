"""FormProof input-stage GUI — local server (Python standard library only, no internet needed).

  python app/server.py            -> http://localhost:8765
  python app/server.py --port 9000 --no-browser

The page sends text + sketch (canvas PNG) or an attached image; the server runs the CPU pipeline
(formproof_input.pipeline.design) and returns the 1st design (CAD mesh for the 3D view, drawing,
performance check, hand-off conditions) plus the hand-off files."""
import argparse
import json
import mimetypes
import os
import sys
import threading
import time
import traceback
import uuid
import webbrowser
import numpy as np
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, urlparse

APP = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(APP)
sys.path.insert(0, ROOT)

from formproof_input import pipeline, progress             # noqa: E402
from formproof_input.templates.library import ALL as TEMPLATES    # noqa: E402

STATIC = os.path.join(APP, "static")
RUNS = os.path.join(APP, "runs")
EXAMPLES = os.path.join(ROOT, "examples")
LOCK = threading.Lock()                                    # one design at a time (matplotlib / OCC are not thread-safe)
APP_VERSION = "2026-12-03d"                                 # index.html 의 APP_V 와 같아야 함 (화면 · 서버 버전 확인)
JOBS = {}
OPT_JOBS = {}                                              # 간이 물리 최적화 job id -> 진행 (반복 · 기록 · 최신 표면)
WAITING = [0]                                              # 계산 차례를 기다리는 사용자 요청 수 (뒤 DB 채우기보다 먼저)
WAIT_LOCK = threading.Lock()
SPEC_LOCK = threading.Lock()                               # 설계 사양 표끼리만 차례로 (LOCK 과 별개)
FILL = dict(active=False, i=0, n=0, name="")               # 템플릿 결과 DB 채우는 중인지 (대기 문구에 씀)                                                  # job id -> 진행 상태 (단계 이름 · 시작 시각 · 끝난 단계 · 결과)
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("model/step", ".step")
mimetypes.add_type("model/stl", ".stl")
mimetypes.add_type("video/mp4", ".mp4")                     # 윈도우 레지스트리에 없을 수 있음 (영상 탭)


def _safe_join(base, rel):
    """base 안의 파일만 (경로 밖으로 나가는 요청 거부). realpath 는 쓰지 않음: 윈도우에서 경로가 260자를 넘으면
    realpath 가 '\\?\' 붙은 경로를 돌려줘 base 와 비교가 틀어지고 '없는 파일'이 됨 (긴 이름의 도면 PDF 만 not found 였던 원인)."""
    b = os.path.normcase(os.path.abspath(base))
    p = os.path.abspath(os.path.join(base, rel.replace("/", os.sep)))
    try:
        if os.path.commonpath([b, os.path.normcase(p)]) != b:
            return None
    except ValueError:                                   # 다른 드라이브
        return None
    lp = _long(p)
    return lp if os.path.isfile(lp) else None


def _long(p):
    """윈도우 긴 경로(260자 이상)도 열 수 있게 '\\?\' 접두어."""
    if os.name == "nt" and len(p) >= 240 and not p.startswith("\\\\?\\"):
        return "\\\\?\\" + p
    return p


class Handler(BaseHTTPRequestHandler):
    server_version = "FormProofInput/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        gz = len(body) > 65536 and ctype.startswith("application/json") and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if gz:                                                  # 큰 JSON(최적화 프레임 · 분포)은 gzip — 브라우저가 알아서 풂
            import gzip
            body = gzip.compress(body, 5)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path, download=False):
        if not path:
            return self._send(404, {"error": "not found"})
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        extra = {"Content-Disposition": f"attachment; filename*=UTF-8''{os.path.basename(path)}"} if download else None
        rng = self.headers.get("Range") or ""
        if ctype.startswith("video/") and rng.startswith("bytes="):     # 영상 탭: 구간 요청(되감기 · 건너뛰기)
            size = os.path.getsize(path)
            a, _, b = rng[6:].split(",")[0].partition("-")
            a = int(a) if a else max(size - int(b or 0), 0)
            b = min(int(b), size - 1) if (b and rng[6:].split(",")[0][0] != "-") else size - 1
            if a >= size:
                return self._send(416, b"", ctype, {"Content-Range": f"bytes */{size}"})
            with open(path, "rb") as f:
                f.seek(a)
                body = f.read(b - a + 1)
            return self._send(206, body, ctype, {"Content-Range": f"bytes {a}-{b}/{size}", "Accept-Ranges": "bytes"})
        if ctype.startswith("video/"):
            extra = dict(extra or {}, **{"Accept-Ranges": "bytes"})
        with open(path, "rb") as f:
            self._send(200, f.read(), ctype, extra)

    def do_GET(self):
        u = urlparse(self.path)
        p = unquote(u.path)
        if p == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")
        if p in ("/layout", "/layout.html"):             # AI 글래스 부품 배치 · 방열 역설계 (특허 입력)
            return self._file(os.path.join(STATIC, "layout.html"))
        if p == "/api/layout_assets":                   # 머리 · 특허 형상 · 부품 메시, 특허 정보 (캐시 파일)
            from formproof_input.glasses_layout import study
            return self._file(study.ASSET) if os.path.exists(study.ASSET) else self._send(200, study.assets())
        if p in ("/optimize", "/optimize.html"):         # 간이 물리 최적화 화면 (메인 화면과 따로)
            return self._file(os.path.join(STATIC, "optimize.html"))
        if p in ("/", "/index.html"):
            return self._file(os.path.join(STATIC, "index.html"))
        if p.startswith("/static/"):
            return self._file(_safe_join(STATIC, p[len("/static/"):]))
        if p.startswith("/examples/"):
            return self._file(_safe_join(EXAMPLES, p[len("/examples/"):]))
        if p.startswith("/runs/"):
            return self._file(_safe_join(RUNS, p[len("/runs/"):]), download="dl=1" in (u.query or ""))
        if p == "/api/version":
            return self._send(200, {"version": APP_VERSION, "pid": os.getpid()})
        if p == "/api/job":                           # 진행 상태 (GUI 가 0.3 s 마다 물음)
            from urllib.parse import parse_qs
            jid = parse_qs(u.query).get("id", [""])[0]
            J = JOBS.get(jid)
            if not J:
                return self._send(404, {"error": "unknown job"})
            now = time.time()
            if J["stage"].startswith("대기") and FILL["active"]:
                J["detail"] = (f"템플릿 결과 DB 를 처음 만드는 중 ({FILL['i']}/{FILL['n']} {FILL['name']}) — "
                               "지금 템플릿 하나가 끝나면 이 요청을 먼저 계산합니다")
            out = dict(stage=J["stage"], detail=J["detail"], elapsed=now - J["t0"], stage_s=now - J["ts"],
                       history=J["history"], done=J["done"], error=J["error"])
            more = False
            if "frames" in J:                                   # 최적화: 아직 안 보낸 프레임만 (since = 받은 개수), 한 번에 8 개씩
                since = int(parse_qs(u.query).get("since", ["0"])[0] or 0)
                out["frames"] = J["frames"][since:since + (16 if float(J.get("speed", 1)) > 1 else 8)]     # (한꺼번에 보내면 응답이 수십 MB → 재생 시작이 늦음 · 빠르게면 16 개씩)
                if float(J.get("speed", 1)) >= 40:               # [결과로]: 중간 장면은 그리지 않으므로 무거운 자료를 빼고 한 번에 많이
                    fr = J["frames"][since:since + 64]
                    out["frames"] = [({k: v for k, v in f.items() if k not in ("T", "rho", "parts")} if f.get("kind") == "frame" and f.get("tag") in ("opt", "cad", "cad_fine")
                                      else dict(kind="al_shape", round=f.get("round")) if f.get("kind") == "al_shape" else f) for f in fr]
                out["nframes"] = len(J["frames"])
                more = since + len(out["frames"]) < len(J["frames"])
                out["done"] = J["done"] and not more
            if J["done"] and not more:
                out["result"] = J["rep"]
                JOBS.pop(jid, None)
            return self._send(200, out)
        if p == "/api/templates":
            from formproof_input.products.tv_stand import TEMPLATES as TV
            return self._send(200, [dict(id=t["id"], name=t["name"], desc=t["desc"],
                                         thumb=f"/examples/templates/{t['id']}.png") for t in TEMPLATES + TV])
        if p == "/api/p01_shape":                     # 발표 10쪽 비교 형상 하나 (표면 + 분포)
            from urllib.parse import parse_qs
            from formproof_input import integral
            sid = parse_qs(urlparse(self.path).query).get("id", ["base"])[0]
            if sid not in [s[0] for s in integral.SHAPES]:
                return self._send(404, {"error": "unknown shape"})
            return self._send(200, integral.shape_view(sid))
        if p == "/api/demos":                         # 데모 입력 3개 (말 + 스케치 획) — 지금 초기 설계 형상을 그대로 냄
            from formproof_input import demo_inputs
            out = []
            for d in demo_inputs.DEMOS:
                with open(d["strokes"], encoding="utf-8") as f:
                    out.append(dict(product=d["product"], label=d["label"], prompt=d["prompt"], sketch=json.load(f)))
            return self._send(200, out)
        if p == "/api/examples":
            hand = sorted(f for f in os.listdir(os.path.join(EXAMPLES, "hand"))      # T templates + reviewed looks G01-G16
                          if f.endswith(".png") and f[5] in "TG")
            return self._send(200, ["/examples/presentation/input_sketch.png"] + [f"/examples/hand/{f}" for f in hand])
        if p == "/api/opt_state":                     # 간이 물리 최적화 진행 (optimize.html 이 0.5 s 마다 물음)
            from urllib.parse import parse_qs
            q = parse_qs(u.query)
            J = OPT_JOBS.get(q.get("id", [""])[0])
            if not J:
                return self._send(404, {"error": "unknown job"})
            since = int(q.get("since", ["-1"])[0])
            out = {k: J[k] for k in ("run_id", "stage", "iter", "iters", "done", "error", "first", "target")}
            out["history"] = J["history"][since + 1:]
            if J["mesh"] is not None and J["mesh"]["iter"] > since:
                out["mesh"] = J["mesh"]
            out["elapsed"] = time.time() - J["t0"]
            return self._send(200, out)
        if p == "/api/opt_frame":                     # 끝난 최적화의 반복 k 형상 (다시 보기)
            from urllib.parse import parse_qs
            q = parse_qs(u.query)
            rid, k = q.get("run", [""])[0], int(q.get("k", ["-1"])[0])
            d = os.path.realpath(os.path.join(RUNS, rid))
            if not d.startswith(os.path.realpath(RUNS) + os.sep) or not os.path.isfile(os.path.join(d, "opt", "history.npz")):
                return self._send(404, {"error": "no optimisation history"})
            return self._send(200, _opt_frame(d, k))
        if p == "/api/files":                         # 파일 입력 예시 (문서 · CAD)
            d = os.path.join(EXAMPLES, "files")
            fs = sorted(os.listdir(d)) if os.path.isdir(d) else []
            return self._send(200, [f"/examples/files/{quote(f)}" for f in fs])
        if p == "/api/photos":                        # AI 글래스 예시 사진 (실제 제품 사진은 사용자가 넣음)
            d = os.path.join(EXAMPLES, "glasses")
            fs = sorted(f for f in os.listdir(d) if f.lower().endswith((".png", ".jpg", ".jpeg"))) if os.path.isdir(d) else []
            return self._send(200, [f"/examples/glasses/{f}" for f in fs])
        return self._send(404, {"error": "not found"})

    def _optimize(self):
        """물리 기반 최적화 (P01): GUI 에서 고른 성능 항목을 기준으로 역설계(형상 AI × 물리 AI) — 작업(job)으로 돌리고
        프레임(형상 · 예측값 · 분포)을 진행 조회 때 조금씩 보냄. 끝나면 FEM 검증 관문 + 결과 파일(최적 형상 STL · 최적화 기록 ·
        최적화 입력 묶음 optimize_input.zip)."""
        import re
        import zipfile
        from formproof_input import inverse as OPT
        n = int(self.headers.get("Content-Length", 0))
        try:
            req = json.loads(self.rfile.read(n).decode("utf-8"))
            rid = str(req["run"])
            sel = [str(k) for k in req["targets"]]
        except Exception as e:                                  # noqa: BLE001
            return self._send(400, {"error": f"잘못된 요청: {e}"})
        out = os.path.join(RUNS, rid)
        if not re.fullmatch(r"[\w.-]+", rid) or rid.startswith(".") or not os.path.isfile(os.path.join(out, "handoff.zip")):
            return self._send(404, {"error": "이 초기 설계의 결과 폴더가 없습니다. 초기 설계를 다시 만들어 주세요."})
        conf = {}
        try:
            with open(os.path.join(out, "design_spec_confirmed.json"), encoding="utf-8") as f:
                conf = json.load(f)
        except (OSError, ValueError):
            pass
        lim = {k: tuple(v) for k, v in (conf.get("limits") or {}).items()}
        if (conf.get("template") or {}).get("id", "P01") != "P01":
            # TV 스탠드 · AI 글래스 · 템플릿 거치대: 치수 최적화 (formproof_input/dimopt.py) — 초기 설계와 같은 정밀 계산을
            # 치수를 바꿔 가며 반복 (매 후보가 정밀 계산, 대리 모델 없음). 같은 문제는 결과 DB 의 계산 기록을 재생
            if not sel:
                return self._send(400, {"error": "최적화할 항목을 하나 이상 고르세요"})
            from formproof_input import tplai
            if conf.get("product") == "glasses":
                from formproof_input.products import glasses_ai
                if glasses_ai.available(out):                 # ① 외형 · 방열 치수 최적화가 끝났고 그 형상의 학습 모델이 있으면 ② 내부 구조 형상 AI
                    return self._tplai(rid, out, sel, conf, runner=glasses_ai.run, internal=True)
            if tplai.available(out):                      # 학습한 형상 AI × 물리 AI 가 있는 템플릿 (P01 과 같은 방법론)
                return self._tplai(rid, out, sel, conf)
            return self._dimopt(rid, out, sel, conf)
        sel = [k for k in sel if k in OPT.KEYS]
        if not sel:
            return self._send(400, {"error": "최적화할 항목을 하나 이상 고르세요"})
        jid = "opt-" + uuid.uuid4().hex[:8]
        now = time.time()
        J = JOBS[jid] = dict(stage="대기 (앞 요청 계산 중)", detail="", t0=now, ts=now, history=[], done=False, error=None, rep=None, frames=[])
        with WAIT_LOCK:
            WAITING[0] += 1

        def work():
            try:
                with LOCK:
                    with WAIT_LOCK:
                        WAITING[0] -= 1
                    J.update(stage="역설계 준비 (형상 AI · 물리 AI)", ts=time.time())

                    def on_frame(fr):
                        J["frames"].append(fr)
                        J.update(stage=f"역설계 반복 {fr['it']} / {fr['iters']}", detail=(f"무게 {fr['mass_g']:.1f} g" if fr.get('mass_g') is not None else "밀도 정리 중") + f" · 기준 벌점 {fr.get('pen') or 0:.2f}")
                    res = OPT.run(sel, on_frame, lim_override=lim)
                    J.update(stage="정밀 시뮬레이션 검증 (마지막 형상 다시 계산)", detail="", ts=time.time())
                    g = OPT.gate(res, out=out)
                    with open(os.path.join(out, "optimize_targets.json"), "w", encoding="utf-8") as f:
                        json.dump(dict(run=rid, targets=sel, limits=res["limits"], created=time.strftime("%Y-%m-%d %H:%M:%S")), f, ensure_ascii=False, indent=2)
                    with zipfile.ZipFile(os.path.join(out, "handoff.zip")) as zi, \
                            zipfile.ZipFile(os.path.join(out, "optimize_input.zip"), "w", zipfile.ZIP_DEFLATED) as zo:
                        for it in zi.infolist():
                            zo.writestr(it, zi.read(it.filename))
                        for f in ("optimize_targets.json", "optimize_result.json", "optimize_result_internal.json", "opt_final.stl", "opt_final_rho.npy"):
                            if os.path.exists(os.path.join(out, f)):
                                zo.write(os.path.join(out, f), f)
                files = {f: f"/runs/{rid}/{f}" for f in ("opt_final.stl", "opt_final_body.stl", "optimize_result.json", "optimize_input.zip",
                                                         "opt_final_drawing.png", "opt_final_drawing.pdf") if os.path.exists(os.path.join(out, f))}
                J.update(rep=json.loads(json.dumps(dict(gate=g, files=files, fit=res["fit"], seconds=res["seconds"], cached=res["cached"],
                                                        selection=sel), ensure_ascii=False, default=float)), done=True)
            except Exception as e:                                      # noqa: BLE001
                traceback.print_exc()
                J.update(error=f"최적화 실패: {e}", done=True)

        threading.Thread(target=work, daemon=True).start()
        return self._send(200, {"job": jid})

    def _dimopt(self, rid, out, sel, conf):
        import zipfile
        from formproof_input import dimopt, spec_table
        lim = spec_table.limits([x for x in conf.get("rows") or [] if x.get("edited")])
        jid = "opt-" + uuid.uuid4().hex[:8]
        now = time.time()
        J = JOBS[jid] = dict(stage="대기 (앞 요청 계산 중)", detail="", t0=now, ts=now, history=[], done=False, error=None, rep=None, frames=[])
        with WAIT_LOCK:
            WAITING[0] += 1

        def work():
            try:
                with LOCK:
                    with WAIT_LOCK:
                        WAITING[0] -= 1
                    J.update(stage="치수 최적화 준비", ts=time.time())

                    def on_frame(fr):
                        J["frames"].append(fr)
                        J.update(stage=f"치수 최적화 {fr['it']} / {fr['iters']}", detail=fr.get("note", ""), ts=time.time())
                    res = dimopt.run(out, sel, on_frame, lim=lim)
                    with open(os.path.join(out, "optimize_targets.json"), "w", encoding="utf-8") as f:
                        json.dump(dict(run=rid, product=conf.get("product"), template=conf.get("template"), targets=sel, keys=res["keys"],
                                       limits=res["limits"], created=time.strftime("%Y-%m-%d %H:%M:%S")), f, ensure_ascii=False, indent=2)
                    with zipfile.ZipFile(os.path.join(out, "handoff.zip")) as zi, \
                            zipfile.ZipFile(os.path.join(out, "optimize_input.zip"), "w", zipfile.ZIP_DEFLATED) as zo:
                        for it in zi.infolist():
                            zo.writestr(it, zi.read(it.filename))
                        for f in ("optimize_targets.json", "optimize_result.json", "opt_final.stl", "opt_final.step", "opt_final_drawing.pdf"):
                            if os.path.exists(os.path.join(out, f)):
                                zo.write(os.path.join(out, f), f)
                files = {f: f"/runs/{rid}/{f}" for f in ("opt_final.stl", "opt_final.step", "optimize_result.json", "optimize_input.zip",
                                                         "opt_final_drawing.png", "opt_final_drawing.pdf") if os.path.exists(os.path.join(out, f))}
                nxt = None
                if conf.get("product") == "glasses" and res.get("pass_"):
                    from formproof_input.products import glasses_ai
                    if glasses_ai.available(out):
                        nxt = dict(kind="internal", label="② 내부 구조 최적화 (형상 AI × 물리 AI)")
                J.update(rep=json.loads(json.dumps(dict(dim=res, files=files, selection=sel, next=nxt), ensure_ascii=False, default=float)), done=True)
            except Exception as e:                                      # noqa: BLE001
                traceback.print_exc()
                J.update(error=f"최적화 실패: {e}", done=True)

        threading.Thread(target=work, daemon=True).start()
        return self._send(200, {"job": jid, "mode": "dim"})

    def _tplai(self, rid, out, sel, conf, runner=None, internal=False):
        """템플릿 거치대 형상 AI × 물리 AI 역설계 (formproof_input/tplai) — 프레임 · 결과 형식은 P01 과 같음 (화면 재생 코드 공용)."""
        import zipfile
        from formproof_input import tplai
        jid = "opt-" + uuid.uuid4().hex[:8]
        now = time.time()
        J = JOBS[jid] = dict(stage="대기 (앞 요청 계산 중)", detail="", t0=now, ts=now, history=[], done=False, error=None, rep=None, frames=[])
        with WAIT_LOCK:
            WAITING[0] += 1

        def work():
            try:
                with LOCK:
                    with WAIT_LOCK:
                        WAITING[0] -= 1
                    J.update(stage="역설계 준비 (형상 AI · 물리 AI)", ts=time.time())

                    def on_frame(fr):
                        J["frames"].append(fr)
                        J.update(stage=f"역설계 반복 {fr['it']} / {fr['iters']}", detail=f"무게 {fr['mass_g']:.1f} g", ts=time.time())
                    res = (runner or tplai.run)(out, sel, on_frame)
                    with open(os.path.join(out, "optimize_targets.json"), "w", encoding="utf-8") as f:
                        json.dump(dict(run=rid, product=conf.get("product"), template=conf.get("template"), targets=sel, keys=res["selection"],
                                       model=res["model"], created=time.strftime("%Y-%m-%d %H:%M:%S")), f, ensure_ascii=False, indent=2)
                    with zipfile.ZipFile(os.path.join(out, "handoff.zip")) as zi, \
                            zipfile.ZipFile(os.path.join(out, "optimize_input.zip"), "w", zipfile.ZIP_DEFLATED) as zo:
                        for it in zi.infolist():
                            zo.writestr(it, zi.read(it.filename))
                        for f in ("optimize_targets.json", "optimize_result.json", "optimize_result_internal.json", "opt_final.stl", "opt_final_rho.npy"):
                            if os.path.exists(os.path.join(out, f)):
                                zo.write(os.path.join(out, f), f)
                files = {f: f"/runs/{rid}/{f}" for f in ("opt_final.stl", "opt_final_body.stl", "optimize_result.json", "optimize_input.zip",
                                                         "opt_final_drawing.png", "opt_final_drawing.pdf") if os.path.exists(os.path.join(out, f))}
                if internal and os.path.exists(os.path.join(out, "optimize_result_internal.json")):
                    files["optimize_result.json"] = f"/runs/{rid}/optimize_result_internal.json"
                J.update(rep=json.loads(json.dumps(dict(gate=res["gate"], files=files, fit=res["fit"], seconds=res["seconds"], cached=res["cached"],
                                                        selection=res["selection"], model=res["model"], internal=internal), ensure_ascii=False, default=float)), done=True)
            except Exception as e:                                      # noqa: BLE001
                traceback.print_exc()
                J.update(error=f"최적화 실패: {e}", done=True)

        threading.Thread(target=work, daemon=True).start()
        return self._send(200, {"job": jid, "mode": "ai"})

    def _ingest(self):
        """파일 입력 (문서 · CAD · 이미지) → 요청문 글 · 형상 그림 · 설계 사양 행 (formproof_input/file_input.py)."""
        try:
            n = int(self.headers.get("Content-Length", 0))
            req = json.loads(self.rfile.read(n).decode("utf-8"))
            from formproof_input import file_input
            out = file_input.ingest(req.get("name") or "", file_input.decode(req.get("data") or ""))
            return self._send(200, json.loads(json.dumps(out, ensure_ascii=False, default=float)))
        except Exception as e:                                          # noqa: BLE001
            traceback.print_exc()
            return self._send(400, {"error": f"파일을 읽지 못했습니다: {e}"})

    def _spec(self):
        """'설계 사양' 버튼: 말 + 스케치 → 설계 사양 표 (초기 설계 전에, 사용자가 고친 뒤 확정). edits 가 있으면 고친 값 반영해 다시."""
        try:
            n = int(self.headers.get("Content-Length", 0))
            req = json.loads(self.rfile.read(n).decode("utf-8"))
            sketch = pipeline.decode_image(req["sketch"]) if req.get("sketch") else None
            image = pipeline.decode_image(req["image"]) if req.get("image") else None
            if sketch is None and image is None and not (req.get("text") or "").strip() and not req.get("attach"):
                return self._send(400, {"error": "원하는 조건을 쓰거나, 스케치를 그리거나, 사진을 올려 주세요."})
            from formproof_input import spec_table
            t = time.time()
            if any((a or {}).get("flow") == "glasses_layout" for a in req.get("attach") or []):   # 입력 특허 → AI 글래스 부품 배치 사양
                from formproof_input.glasses_layout import patent
                return self._send(200, dict(product="glasses_patent", template=None, flow="glasses_layout",
                                            note="특허 US 12,265,226 · 부품 배치 · 방열", rows=patent.spec_rows(req.get("edits")),
                                            seconds=round(time.time() - t, 2)))
            # 사양 표는 스케치 비교 + 규칙 표만 계산(그림 · CAD 없음) → 초기 설계 · 뒤 DB 채우기의 LOCK 을 기다리지 않는다.
            # (예전엔 LOCK 을 잡아, 서버 첫 실행 때 DB 를 채우는 동안 '설계 사양'이 수십 초 반응 없음)
            with SPEC_LOCK:
                sp = spec_table.preview(req.get("text", ""), sketch, image, req.get("template") or None, None, edits=req.get("edits"),
                                        attach=req.get("attach") or None)
            sp["seconds"] = round(time.time() - t, 2)
            return self._send(200, json.loads(json.dumps(sp, ensure_ascii=False, default=float)))
        except Exception as e:                                          # noqa: BLE001
            traceback.print_exc()
            msg = str(e)
            if "no strokes" in msg:
                msg = "스케치나 이미지에서 선을 찾지 못했습니다. 조금 더 진하게 그려 주세요."
            return self._send(400, {"error": msg})

    def do_POST(self):
        if urlparse(self.path).path == "/api/optimize":
            return self._optimize()
        if urlparse(self.path).path == "/api/layout_run":              # AI 글래스 부품 배치 최적화 (layout.html)
            return self._layout_run()
        if urlparse(self.path).path == "/api/job_speed":               # 재생 속도 (화면의 [빠르게] · [결과로])
            try:
                n = int(self.headers.get("Content-Length", 0)); req = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                J = JOBS.get(str(req.get("job")))
                if J is None:
                    return self._send(404, {"error": "unknown job"})
                J["speed"] = max(1.0, min(100.0, float(req.get("speed", 1))))
                return self._send(200, {"speed": J["speed"]})
            except Exception as e:                                      # noqa: BLE001
                return self._send(400, {"error": str(e)})
        if urlparse(self.path).path == "/api/layout_files":            # AI 글래스 결과 파일 (비교 도면 PNG · PDF, STL)
            return self._layout_files()
        if urlparse(self.path).path == "/api/opt_run":                 # 간이 물리 최적화 실행 (optimize.html)
            return self._opt_run()
        if urlparse(self.path).path == "/api/spec":
            return self._spec()
        if urlparse(self.path).path == "/api/ingest":
            return self._ingest()
        if urlparse(self.path).path != "/api/design":
            return self._send(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length", 0))
            req = json.loads(self.rfile.read(n).decode("utf-8"))
            sketch = pipeline.decode_image(req["sketch"]) if req.get("sketch") else None
            image = pipeline.decode_image(req["image"]) if req.get("image") else None
            rid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
            out = os.path.join(RUNS, rid)
            now = time.time()
            J = JOBS[rid] = dict(stage="대기 (앞 요청 계산 중)", detail="", t0=now, ts=now, history=[], done=False, error=None, rep=None)
            with WAIT_LOCK:
                WAITING[0] += 1

            def note(name, detail=""):
                t = time.time()
                if J["stage"] and not J["stage"].startswith("대기"):
                    J["history"].append(dict(name=J["stage"], s=round(t - J["ts"], 2)))
                J.update(stage=name, detail=detail, ts=t)

            def work():
                try:
                    with LOCK:
                        with WAIT_LOCK:
                            WAITING[0] -= 1
                        progress.set_listener(note)
                        note("입력 읽기 · 확정한 설계 사양")
                        try:
                            rep = pipeline.design(req.get("text", ""), sketch, image, req.get("template") or None, out, with_mesh=True,
                                                  product=req.get("product") or None, spec=req.get("spec") or None,
                                                  attach=req.get("attach") or None)
                        finally:
                            note("결과 보내는 중")
                            progress.set_listener(None)
                    rep["run_id"] = rid
                    rep["timings"] = J["history"][:]
                    rep["files"] = {name: f"/runs/{rid}/{name}" for name in sorted(os.listdir(out))}
                    J.update(rep=json.loads(json.dumps(rep, ensure_ascii=False)), done=True)
                except Exception as e:                                   # show the reason in the page
                    traceback.print_exc()
                    msg = str(e)
                    if "no strokes" in msg:
                        msg = "스케치나 이미지에서 선을 찾지 못했습니다. 조금 더 진하게 그려 주세요."
                    J.update(error=msg, done=True)

            if urlparse(self.path).query == "wait=1":                    # 명령줄 · 시험용: 끝날 때까지 기다려 결과 바로
                work()
                if J["error"]:
                    return self._send(400, {"error": J["error"]})
                JOBS.pop(rid, None)
                return self._send(200, J["rep"])
            threading.Thread(target=work, daemon=True).start()
            return self._send(200, {"job": rid})
        except Exception as e:                                          # show the reason in the page
            traceback.print_exc()
            msg = str(e)
            if "no strokes" in msg:
                msg = "스케치나 이미지에서 선을 찾지 못했습니다. 조금 더 진하게 그려 주세요."
            return self._send(400, {"error": msg})


    def _layout_run(self):
        """{mode: 'initial' | 'live' | 'replay', params: 설계 사양에서 고친 값}
        initial = 특허 구조 판정까지 (초기 설계 단계, 실제 계산), live = 최적화까지 지금 실제로 계산 (약 1~2 분),
        replay = 같은 입력(같은 사양 값)으로 저장한 계산을 다시 보여 줌 (화면에 표시). 저장본이 없으면 live."""
        from formproof_input.glasses_layout import study, patent
        n = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        params = patent.params(req.get("params"))
        memo = os.path.join(os.path.dirname(study.ASSET), f"run_{study.VERSION}_{patent.key(params)}.json")
        # 초기 설계(특허 구조 3D 열해석) 기록: 같은 사양이면 다시 계산하지 않고 바로 보여 줌 (2026-12-08 — 예전엔 매번 25초~수 분 계산)
        init = os.path.join(os.path.dirname(study.ASSET), f"init_{study.VERSION}_{patent.key(params)}.json")
        mode = req.get("mode") if req.get("mode") == "initial" else "replay" if req.get("mode") == "replay" and os.path.exists(memo) else "live"
        jid = "lay-" + uuid.uuid4().hex[:8]
        now = time.time()
        J = JOBS[jid] = dict(stage="대기 (앞 요청 계산 중)", detail="", t0=now, ts=now, history=[], done=False, error=None, rep=None, frames=[])

        def work():
            try:
                if mode == "initial" and os.path.exists(init):
                    with open(init, encoding="utf-8") as f:
                        M = json.load(f)
                    J.update(stage="특허 구조 계산 기록 (같은 사양)", ts=time.time())
                    for e in M["events"]:
                        J["frames"].append(e)
                        time.sleep(0.08 if e.get("kind") == "frame" else 0.15)      # 화면이 단계를 따라갈 만큼만 (몇 초)
                    J.update(rep=dict(result=M["result"], mode=mode, saved=M.get("saved"), cached=True, has_memo=os.path.exists(memo)), done=True)
                    return
                if mode == "replay":
                    with open(memo, encoding="utf-8") as f:
                        M = json.load(f)
                    J.update(stage="저장된 계산 재생", ts=time.time())
                    for e in M["events"]:
                        J["frames"].append(e)
                        quick = e.get("tag") == "patent_sweep" or (e.get("kind") == "stage" and str(e.get("note", "")).startswith("학습 데이터 계산"))
                        time.sleep((0.05 if quick else 0.18 if e.get("kind") == "frame" else 1.2 if e.get("kind") == "al_shape" else 0.6) / max(1.0, float(J.get("speed", 1))))   # 후보 형상은 조금 오래 · 화면의 [빠르게] · [결과로] 배속
                    J.update(rep=dict(result=M["result"], mode="replay", saved=M.get("saved")), done=True)
                    return
                with LOCK:
                    J.update(stage="계산 중", ts=time.time())
                    ev = []

                    def on(e):
                        ev.append(e); J["frames"].append(e)
                        if e.get("kind") == "stage":
                            J.update(stage=e["stage"], detail=e.get("note", ""), ts=time.time())
                    res = study.run(on, params=params, initial=mode == "initial")
                    saved = time.strftime("%Y-%m-%d %H:%M")
                    if mode in ("live", "initial"):
                        with open(memo if mode == "live" else init, "w", encoding="utf-8") as f:
                            json.dump(dict(result=res, events=ev, saved=saved), f, ensure_ascii=False)
                J.update(rep=dict(result=res, mode=mode, saved=saved, has_memo=os.path.exists(memo)), done=True)
            except Exception as e:                                      # noqa: BLE001
                traceback.print_exc()
                J.update(error=f"계산 실패: {e}", done=True)

        threading.Thread(target=work, daemon=True).start()
        return self._send(200, {"job": jid, "mode": mode, "has_memo": os.path.exists(memo)})

    def _layout_files(self):
        """{params} → 저장된 최적화 기록으로 비교 도면 · 3D 파일을 만들어 (같은 사양이면 이미 만든 것) 주소를 돌려줌."""
        from formproof_input.glasses_layout import study, patent, drawing
        try:
            n = int(self.headers.get("Content-Length", 0))
            req = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            params = patent.params(req.get("params")); key = patent.key(params)
            memo = os.path.join(os.path.dirname(study.ASSET), f"run_{study.VERSION}_{key}.json")
            if not os.path.exists(memo):
                return self._send(404, {"error": "이 사양의 최적화 기록이 없습니다 — 물리 기반 최적화를 먼저 실행하세요"})
            rid = f"glasses_{study.VERSION}_{key}"; out = os.path.join(RUNS, rid)
            names = dict(dxf="glasses_copper_sheet.dxf", png="glasses_drawing.png", pdf="glasses_drawing.pdf", stl="glasses_opt_housing.stl", asm="glasses_opt_assembly.stl", patent_stl="glasses_patent_housing.stl")
            t0 = time.time()
            if not all(os.path.exists(os.path.join(out, f)) for f in names.values()) or os.path.getmtime(os.path.join(out, names["png"])) < os.path.getmtime(memo):
                with open(memo, encoding="utf-8") as f:
                    M = json.load(f)
                A = study.assets()
                drawing.make(M, A, out)
            return self._send(200, {"files": {k: f"/runs/{rid}/{v}" for k, v in names.items()}, "seconds": round(time.time() - t0, 1)})
        except Exception as e:                                      # noqa: BLE001
            traceback.print_exc()
            return self._send(500, {"error": f"파일 만들기 실패: {e}"})

    def _opt_run(self):
        """간이 물리 최적화 시작: {run_id} (이미 만든 초기 설계) 또는 {template} (먼저 초기 설계), iters, vol_frac."""
        try:
            n = int(self.headers.get("Content-Length", 0))
            req = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            rid = req.get("run_id") or ""
            if rid:
                d = os.path.realpath(os.path.join(RUNS, rid))
                if not d.startswith(os.path.realpath(RUNS) + os.sep) or not os.path.isfile(os.path.join(d, "spec.json")):
                    return self._send(400, {"error": "run_id 의 초기 설계가 없습니다"})
            elif not req.get("template"):
                return self._send(400, {"error": "run_id 또는 template 이 필요합니다"})
            iters = max(1, min(int(req.get("iters", 40)), 120))
            vf = float(req.get("vol_frac", 0.15))
            jid = "opt-" + uuid.uuid4().hex[:8]
            J = OPT_JOBS[jid] = dict(run_id=rid, stage="대기 (앞 요청 계산 중)", iter=0, iters=iters, done=False, error=None,
                                     history=[], mesh=None, first=None, target=vf, t0=time.time())

            def work():
                from formproof_input import optimize
                try:
                    with LOCK:
                        r = rid
                        if not r:
                            J["stage"] = "초기 설계 만드는 중"
                            r = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
                            pipeline.design("", None, None, req["template"], os.path.join(RUNS, r))
                            J["run_id"] = r
                        d = os.path.join(RUNS, r)

                        def on_iter(rec, opt):
                            if rec["iter"] == 0:
                                J["first"] = rec.get("eval")
                            J["history"].append(rec)
                            J.update(iter=rec["iter"], stage=f"최적화 {rec['iter']}/{iters}")
                            from formproof_input import fem
                            dens = opt.full_density()
                            if not fem.connected(opt.P, fem.on_mask(opt.P, dens))[0]:
                                return                                   # 끊긴 중간 형상은 보내지 않음
                            v, f = optimize.surface(opt.P, dens)
                            J["mesh"] = dict(iter=rec["iter"], v=np.round(v, 2).ravel().tolist(), f=f.ravel().tolist())

                        J["stage"] = "최적화 준비"
                        optimize.run(d, iters=iters, vol_frac=vf, on_iter=on_iter, render=False)
                    J.update(stage="끝", done=True)
                except Exception as e:
                    traceback.print_exc()
                    J.update(error=str(e) or type(e).__name__, done=True)

            threading.Thread(target=work, daemon=True).start()
            return self._send(200, {"job": jid})
        except Exception as e:
            traceback.print_exc()
            return self._send(400, {"error": str(e)})


def _opt_frame(d, k):
    from formproof_input import optimize
    from formproof_input.compile import Problem
    H = np.load(os.path.join(d, "opt", "history.npz"))
    x = H["x"]
    k = len(x) - 1 if k < 0 or k >= len(x) else k
    P = Problem(json.load(open(os.path.join(d, "spec.json"), encoding="utf-8")))
    dens = np.zeros(len(P.label))
    dens[P.solid | P.rigid] = 1.0
    dens[H["var"]] = x[k] / 255.0
    from formproof_input import fem
    if not fem.connected(P, fem.on_mask(P, dens))[0]:
        return dict(iter=int(k), n=int(len(x)), broken=True)          # 끊긴 중간 형상은 보여 주지 않음
    v, f = optimize.surface(P, dens)
    return dict(iter=int(k), n=int(len(x)), v=np.round(v, 2).ravel().tolist(), f=f.ravel().tolist())


class Server(ThreadingHTTPServer):
    """윈도우에서 SO_REUSEADDR 는 같은 포트에 서버 두 개가 동시에 붙게 해, 요청이 예전 서버와 새 서버로 나뉘어 간다
    (예: 진행 상태 조회가 다른 프로세스로 가서 'Cannot read properties of undefined'). 포트를 혼자 쓰게 막는다."""
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self):
        import socket
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def fill_template_db():
    """템플릿 결과 DB 의 빈 항목을 뒤에서 채움 (한 항목씩 LOCK — 사용자가 누른 요청이 먼저 끼어들 수 있게).
    이미 있는 항목은 0.3 s 안에 넘어감. setup.bat 이 미리 채워 두면 여기서는 할 일이 없다."""
    import tempfile
    from formproof_input import memo
    done_mark = memo.marker()
    if os.path.exists(done_mark):                                    # 이미 다 채움 -> 요청을 기다리게 하지 않음
        return
    t, n = time.time(), 0
    jobs = memo.jobs()
    FILL.update(active=True, n=len(jobs))
    for i, (name, fn) in enumerate(jobs, 1):
        FILL.update(i=i, name=name)
        while WAITING[0] > 0:                                       # 사용자 요청이 기다리면 양보
            time.sleep(0.1)
        try:
            with LOCK:
                t1 = time.time()
                with tempfile.TemporaryDirectory() as d:
                    fn(d)
                if time.time() - t1 > 1.0:
                    n += 1
        except Exception as e:                                      # 한 항목이 실패해도 서버는 계속
            sys.stderr.write(f"[템플릿 DB] {name}: {e}\n")
    FILL.update(active=False)
    try:
        open(done_mark, "w").close()
    except OSError:
        pass
    if n:
        print(f"[템플릿 DB] 새로 계산한 템플릿 {n}개 ({time.time() - t:.0f}s) — 이제 모두 4 s 안에 나옵니다", flush=True)


def lan_ips():
    """이 PC 의 사내망 IPv4 주소 (다른 PC 가 접속할 주소). 인터넷에 실제로 보내는 것은 없음 (UDP connect 는 경로만 고름)."""
    import socket
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        ips += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    return [ip for ip in dict.fromkeys(ips) if not ip.startswith("127.")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--share", action="store_true", help="사내 다른 PC 에서도 접속 (--host 0.0.0.0 과 같음)")
    ap.add_argument("--no-fill", action="store_true", help="템플릿 결과 DB 를 뒤에서 채우지 않음 (실시간 데모: 계산이 데모 요청과 겹치지 않게)")
    ap.add_argument("--open", default="", help="브라우저로 열 주소 뒷부분 (예: '?ui=pro&video' — 실시간 데모 화면)")
    a = ap.parse_args()
    if a.share:
        a.host = "0.0.0.0"
    os.makedirs(RUNS, exist_ok=True)
    t = time.time()
    pipeline.matcher()                                     # warm up: template references for sketch matching
    import cadquery  # noqa: F401  (first import is slow; do it before the first request)
    print(f"준비 완료 ({time.time() - t:.1f}s) → http://localhost:{a.port}/{a.open.lstrip('/')}", flush=True)
    try:
        srv = Server((a.host, a.port), Handler)
    except OSError:
        print(f"\n포트 {a.port} 를 이미 다른 서버가 쓰고 있습니다. 예전 서버 창(검은 창)을 닫고 다시 실행하세요."
              f"\n(다른 포트: start.bat --port 8766)\n", flush=True)
        sys.exit(1)
    if not a.no_fill:
        threading.Thread(target=fill_template_db, daemon=True).start()
    if a.host in ("0.0.0.0", ""):
        ips = lan_ips()
        print("\n다른 PC 에서 접속 (같은 사내망, 브라우저 주소창에 입력):", flush=True)
        for ip in ips or ["(이 PC 의 IP 를 찾지 못함 — 명령 프롬프트에서 ipconfig 로 IPv4 주소 확인)"]:
            print(f"    http://{ip}:{a.port}/{a.open.lstrip('/')}" if ips else f"    {ip}", flush=True)   # 데모: 주소 뒷부분(?ui=pro&video)까지
        print("  안 열리면: 이 PC 의 Windows 방화벽에서 Python(또는 포트 %d) 들어오는 연결 허용\n" % a.port, flush=True)
    if not a.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(f"http://localhost:{a.port}/{a.open.lstrip('/')}")).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
