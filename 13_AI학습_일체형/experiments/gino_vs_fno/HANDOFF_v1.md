# 인계 메모 v1 · FormProof 물리 AI 실험 · 아키텍처 · NVIDIA 비교 (2026-11-23)

다른 채팅방에서 이어 작업하기 위한 요약. 짝 문서: `claude/handoff_cad_ai_inverse_design_v2.md` (CAD에서 해석·역설계, BLU·DA). 이 문서는 FormProof(해커톤) 채팅방에서 한 실험 · 조사 · 프레임워크 정리를 담음. 최신 통합 결과물은 **물리 AI 설계 프레임워크 v4**.

## 0. 한 줄 결론
- 형상 AI(DeepSDF) + 물리 AI(FNO·GINO)로 **AI만 써서 탐색한 끝 형상은 9회 모두 정밀 판정(FEM) 불합격**(팀 능동학습 5회 + 비교 실험 4회). 공통 원인은 진동수 과대평가 (예: AI 94 Hz → 정밀 24 Hz).
- 시연 합격 형상(85.6 g · 151.1 Hz)은 **하이브리드**에서 나옴: AI 후보 → 정밀 계산 선별 → 정밀 최적화.
- 데이터 2배(389 → 734)나 모델 교체(FNO ↔ GINO)로는 해결 안 됨. 문헌 · NVIDIA 모두 **신뢰도 판단 + 솔버 판정 → 재학습 루프**를 핵심으로 둠. 우리 파이프라인에는 **신뢰도 단계가 비어 있음** → 다음 실험 1순위.

## 1. 결과물 (모두 버전별 별도 링크, 덮어쓰지 않음)
| 결과물 | 링크 | 내용 |
|---|---|---|
| GINO 검증 v1 | https://claude.ai/artifact/B7oSkKvrVeLGGiNFpPDLSN | GINO 단독 (389개) |
| GINO 검증 v2 | https://claude.ai/artifact/HfjQsgrkTQMWk2iuRP41Jb | FNO 같은 분할 재학습 + AI 탐색 → 정밀 판정. ※ "GUI FNO 80.1 g 합격" 문구는 오류 (종합 v1 에서 정정) |
| GINO 검증 v3 | https://claude.ai/artifact/FCStp1xazMzXMpzdVXZYzE | 데이터 389 → 734 비교. ※ 같은 오류 문구 있음 |
| 문헌 조사 v1 | https://claude.ai/artifact/Dk1PuNocSGBdeuVbeLgywJ | 대리모델 역설계 루프 구조 논문 10편 + NVIDIA |
| 실험 종합 v1 | https://claude.ai/artifact/HKwD22EnYmjWY6NtFNFyRg | 팀 능동학습 5회 · 하이브리드 · 비교 실험 · 문헌, 시연 형상 출처 정정 |
| 아키텍처 지도 v1 | https://claude.ai/artifact/BoGX7GVPPHWsvrVeTtd9DZ | 6계열 표 · PINO · PI-GANO · PhysicsNeMo |
| 아키텍처 지도 v2 | https://claude.ai/artifact/ChKKAsfw27JykVU9ipE4rA | 8단계 프레임워크(클릭) · 단계×방법 표 · 아키텍처 14개 구조 그림 |
| 아키텍처 지도 v3 | https://claude.ai/artifact/PJMTd8a1KxNcy6spNhbdqA | + 우리 형상을 각 구조가 보는 방식(실제 데이터 그림) |
| 통합 프레임워크 v1 | https://claude.ai/artifact/59GXfKDeL974NgQyCEBAWz | 기존 CAD·CAE vs 물리 AI, BLU(v12) + FormProof 같은 계층 |
| 통합 프레임워크 v2 | https://claude.ai/artifact/JZgyHZXpAme9N3Sc3d79ns | 모든 제품용 공통 뼈대 + 교체 부품, 파라메트릭 CAD 설명 |
| 물리 AI 설계 프레임워크 v3 | https://claude.ai/artifact/Qge74Gw2DZkYTNeZ9tjURp | 기존 단계 매칭 · 파라메트릭 구간 · 아키텍처 지도까지 한 페이지 |
| **물리 AI 설계 프레임워크 v4** | https://claude.ai/artifact/VD7ogwYjLmaEGL7BAUeAvv | v3 + NVIDIA PhysicsNeMo 비교 · 방향(12번) — **최신** |

- 프로젝트 문서에는 통합 프레임워크 v1·v2 만 올라감 (v3·v4 는 약 1.9 MB 라 프로젝트 용량 초과로 거절).
- 같은 파일이 저장소 `13_AI학습_일체형/experiments/gino_vs_fno/pages/` 에 있음.

## 2. 저장소 · 파일 위치
- 저장소: github.com/mons2us/ai-hackathon (이전 이름 mons2us/AI-hackathon, 자동 이동), 브랜치 `feature/gui-ai`, 최신 커밋 `c2125c6`.
- 실험 폴더: `13_AI학습_일체형/experiments/gino_vs_fno/` — README.md 에 파일 설명.
  - 학습: `train_fno_ckpt.py`(중간 저장 · 이어 학습, 2시간 작업 제한 대응), `train_gino.py`, `train_gino_ck.py`, `gino_data.py`, `gino_model.py`
  - 평가: `cmp_eval.py`(389), `cmp_eval_v.py <태그> <fno.pt> <gino.pt>`
  - 탐색: `search_cmp.py` (`TAG=734` 로 734 모델), 판정: `fem_check.py` (팀 엔진 `opt_int.py MODE=eval`)
  - 그림 · 페이지: `viz.py`, `fig_v3.py`, `viz_arch.py`, `page*.py`, `build_v3.py`, `build_v4.py`, `new_secs.py`, `nv_sec.py`, `fw2_template.html`
  - `results/` 지표 json · 탐색 결과 · 형상, `results/nan_*` = NaN 기울기로 무효인 첫 FNO 탐색(보존만), `logs/`
- **학습된 모델(.pt)은 저장소에 없음** (9~35 MB, 세션 임시 폴더에만 있었음 → 새 세션에선 재학습 필요). 스크립트 일부 경로가 옛 임시 폴더(`.../scratchpad/gino`) 기준이라 수정 필요.
- 팀 능동학습 기록: `13_AI학습_일체형/data/al/r1~r5_pred_vs_fem.json`, 하이브리드 기록: GUI `10_입력_1차설계/app/runs/.../optimize_result.json`, `13_AI학습_일체형/runs/ppt_from_al3_020/`.
- 해커톤 결과물: `06_발표/FormProof_발표초안_v35.pptx`(최종), 데모 영상 v35, 참가신청서 `01_제출서류/버전이력/..._v35.docx`.

## 3. 실험 설정
- 형상 AI: DeepSDF 자동 디코더, 잠재 숫자 16개, 초기 설계(94.89 g)에 맞춘 z0 = `models/fp11/z0_3a61befe66c5_1500.npy`.
- 해석 격자: 2 mm 육면체 88×20(대칭 반쪽)×37 — 팀 FEM 엔진도 같은 격자, 정밀 계산 형상당 약 1분.
- 물리 AI: FNO(width 12, modes 8·5·12, 1.11 M 파라미터, 복셀 입력) / GINO(neuraloperator 2.0.0, 표면 점 2,048 + 잠재 격자 44×10×19, 반경 0.045, 1.50 M).
- 출력: 무게(정확식으로 대체) · 진동수 f1 · f2 · 폰 온도 · 휨(위·아래) · 충격 응력 + 온도 · 응력 분포.
- 탐색: 목적 = 무게 + 3·(Σ 정규화 위반×10)² + 1e-3‖z‖², Adam lr 0.02, 300회 (FNO 약 6.5분). 기준: f1 ≥ 95 Hz, 폰 온도 ≤ 21, 휨 ≤ 0.3 mm.
- NaN 수정: 학습 안 한 무게 출력을 0 으로 둔 뒤 decode (exp 넘침 → inf×0 방지), 무게는 정확식.
- 검증 58개 형상 고정 (`results/test_names.json`), 학습 331(389) / 676(734).
- 머신: 2코어 · 8 GB, 학습 중 FEM 동시 실행 금지(메모리 부족).

## 4. 핵심 수치
### 검증 58개 (389 → 734)
| 지표 | FNO 389 | FNO 734 | GINO 389 | GINO 734 |
|---|---|---|---|---|
| 진동수 MAPE (50~200 Hz) | 17.5% | 20.5% | 10.9% | 16.7% |
| 진동수 R² | 0.846 | 0.824 | 0.945 | 0.914 |
| 충격 응력 R²(로그) | 0.22 | 0.55 | 0.62 | 0.81 |
| 폰 온도 R² | 0.982 | 0.986 | 0.995 | 0.996 |
| 휨 위 / 아래 R²(로그) | 0.82 / 0.85 | 0.82 / 0.83 | 0.93 / 0.86 | 0.89 / 0.82 |
| 온도 / 응력 분포 오차 | 8.6 / 32.7% | 9.3 / 37.3% | 6.6 / 29.6% | 7.8 / 33.4% |
| 예측 시간 (1스레드) | 0.05초 | 0.05초 | 2.5초 | 2.4초 |
- 734 는 학습 단계 수를 389 와 같게 둬서 형상당 학습 횟수 약 절반 — 원인 분리는 확인 필요.

### AI 탐색 끝 형상 → 정밀 판정 (모두 불합격)
| | 무게 | 진동수 AI → 정밀 | 휨 정밀 | 형상 연결 |
|---|---|---|---|---|
| GINO 389 | 58.9 g | 103 → 2.2 Hz | 138 mm | 끊김 (805칸 덩어리 · 고정 부품 1개 분리) |
| GINO 734 | 402.2 g | 31 → 40.1 Hz | 0.024 mm | 탐색 수렴 실패 |
| FNO 389 | 88.1 g | 92 → 34.7 Hz | 0.767 mm | 거의 붙음 |
| FNO 734 | 72.8 g | 94 → 24.0 Hz | 1.68 mm | 붙음 |

### 팀 능동학습 기록 (회당 탐색 경로 31형상 정밀 계산)
| 회차 | 목표 | 진동수 오차 평균 | 끝 형상 AI → 정밀 |
|---|---|---|---|
| 1 | ≥ 95 Hz | 85% | 94.3 → 24.4 Hz |
| 2 | ≥ 95 Hz | 33% | 94.8 → 50.3 Hz |
| 3 | ≥ 95 Hz | 16% | 94.1 → 67.9 Hz (경로 31개 중 11개 통과 → 하이브리드 출발점 al3_020) |
| 4 | 150 Hz + 45° 출력 필터 | 72% | 138.0 → 78.3 Hz |
| 5 | 150 Hz + 45° 출력 필터 | 110% | 103.1 → 44.8 Hz (통과 0) |
- 같은 조건 반복 시 오차 감소, 새 영역(출력 가능 형상)으로 가면 다시 커짐.
- 하이브리드 v3: al3 후보 31개 정밀 → 11개 통과 → al3_020 → 정밀 최적화 120회 → **85.6 g · 151.1 Hz** (시연 형상).

## 5. 문헌 · 아키텍처 조사 요지
- 실패 구조: "한 번 학습 → 기울기 탐색 → 마지막만 정밀 계산" = 오프라인 최적화, 탐색이 AI 과대평가 지점으로 감 (COMs, SOLO 의 Offline 비교군, NeuralFoil 제약 제거, 메타표면 PSO).
- 성공 구조: 탐색 → 후보 몇 개 정밀 계산 → 학습 추가 → 재학습 반복 (SOLO, DEBOSH, 가중 재학습 LSO, MoE 연산자) + 불확실성 · 신뢰 영역 제약 + 보수적 학습(COMs) + 기울기 학습(Shape-DINO) + 끊김 억제(TopoDiff).
- VehicleSDF(DeepSDF + 대리모델) 도 잠재공간 항력 예측 실패를 결론에 적음 — 우리와 가장 비슷한 사례.
- 아키텍처 6계열: 신경 연산자(FNO · GINO · DeepONet · DoMINO) · 트랜스포머(Transolver · GeoTransolver · UPT) · 그래프(MeshGraphNet) · 합성곱(3D U-Net · FigConvUNet) · 생성(확산 · TopoDiff) · 물리 정보(PINN · PINO · PI-GANO · 레일리 몫).
- Physics-informed 는 구조가 아니라 학습 방식 (데이터+방정식 / 데이터 후 물리 미세조정 / 방정식만). GINO 원 논문은 물리 손실 없음, 3D 구조에 GINO + 물리 손실 사례는 못 찾음.
- 우리 FNO 는 진동수를 숫자로 바로 출력해 물리 손실 걸 분포가 없음 → 물리 정보 시험은 온도 분포(열전도 잔차)부터 가능. 레일리 몫은 항상 실제 이상이라 과대평가 자체를 막진 못함.

## 6. 통합 프레임워크 정리 (v4 기준)
- 모듈: 0 목표 입력 · A 형상 변환 · B 데이터 생성 · C 물리 AI · **신뢰도(추가)** · D 역설계 · **판정 → 재학습 루프(추가)** · E CAD 재출력 (A~E 는 CAD에서 해석까지 v12 모듈명).
- 공통 뼈대(제품 무관) + 교체 부품(솔버 어댑터 · 지배 방정식 · 제조 제약). 제품 표: 기구(FormProof, 끝까지 1회) · LCD BLU(계획 P0~P4) · 센서 내장 디스플레이(진행 중) · 방열 · 광학 촉각 · 렌티큘러/HUD · 음향 · 패널/회로 — 상세 미정 칸은 "확인 필요".
- 기존 CAD·CAE 10단계 ↔ 모듈 매칭 (자동화 / AI 대체 / 솔버 유지 + AI / 새로 추가) + FormProof 구현 근거.
- **파라메트릭 구간**: 입력(문장 · 스케치 · 사진 · 문서 · STEP·IGES·STL·DXF) → 키워드 규칙 · 템플릿 매칭(T 22 + 외형 185) → spec.json → **초기 설계 = 파라메트릭(CadQuery)** → 2 mm 격자 **자유 형상 최적화(비파라메트릭)** → 출력용 몸체 = **자유 형상 몸체 + 파라메트릭 기능부**(하우징 · 걸이 · 구멍 · 슬롯) → STL · A3 도면 · 3D 프린트. 올린 CAD 는 크기 · 부피 · 구멍만 읽음. STEP 은 이력 없는 형식.
- CAD 되돌리는 길: a 템플릿 안 탐색 · b 표면 맞추기 · c 특징 인식 · d CAD 명령열 생성(DeepCAD, 성숙도 확인 필요) · e 자유 몸체 + 파라메트릭 기능부(FormProof 현재).

## 7. NVIDIA PhysicsNeMo 비교 (v4 12번)
- 세션 "Building Autonomous AI Engineers with NVIDIA PhysicsNeMo" (AI Day Seoul 2026, NVIDIA + 삼성 반도체연구소 CSE 팀). **영상은 직접 못 봄** — 삼성 반도체 블로그 요약 · NVIDIA 발표문(2026-07-26) · NVIDIA 블로그 · PhysicsNeMo 문서 · 릴리스 노트 기준.
- 에이전트: 목표 → 해석 입력 → AI 또는 정밀 솔버 호출 → 평가 → 다음 후보. Agent Toolkit = Nemotron 3 Ultra(모델) · NemoClaw(하네스) · OpenShell(보안 런타임) · 스킬(PhysicsNeMo · CUDA-X).
- 삼성 5단계: 합성 레이아웃 → Warp GPU 솔버 데이터 → PhysicsNeMo 학습 → 유효 물성 예측 → 대규모 해석. 10억 칸 → 100만 칸, 18시간(32코어) → 41초(Hopper 1장), 약 1,600배, 열전도율 99.17% (균질화 + 거친 격자 + GPU 합친 효과). FP-DDM(DAC 2026) 예제 위치는 확인 필요.
- PhysicsNeMo 에 이미 있음: 가드레일(형상 새로움 GMM · 잠재 kNN · PDE 잔차) · 불확실성(concrete dropout · 변분 GP 머리 · 앙상블) · 능동학습(불확실성 · 균형 무작위 · 잠재 새로움) · Mesh(SDF · 미분 가능 변형) · LoRA · ShardTensor. GINO 는 PhysicsNeMo 모델 목록에 없음.
- 우리 몫(NVIDIA 자료에 없음): 형상 AI(자유 형상 생성) · 목표 → 형상 역설계 · 하이브리드 판정 경로 · CAD · 도면 재출력 · 다제품 어댑터.
- 방향 제안: 바닥(모델 · UQ · 가드레일 · AL · 메시)은 PhysicsNeMo, 위(역설계 · CAD · 어댑터)는 우리 / GPU 확보 후 첫 실험 = 734 형상으로 GeoTransolver + GP 머리 + 가드레일 → 탐색 합격률 비교 / FEM 의 Warp 이식 검토 / 대형 패널은 균질화 · 영역 분해 검토(광학 적용 확인 필요) / 에이전트화는 마지막 / 반도체연구소 CSE 팀 접점 확인.

## 8. 남은 일
1. **신뢰도 실험 (1순위)**: FNO 5개 앙상블 진동수 예측 차이를 탐색 벌점에 → 경로 형상 정밀 판정. (GPU 생기면 PhysicsNeMo UQ · 가드레일로)
2. 비교 실험에도 경로 후보 선별 적용 (지금은 끝 형상만 판정) · 끊긴 형상 벌점.
3. Transolver 추가 비교 · 온도 분포에 열전도 잔차 손실 시험 · 활성화 함수 매끄러움 점검.
4. 734 · 단계 수 2배 재학습 (데이터 효과 분리).
5. 문서: v5 통합 — NVIDIA 내용을 1번 매칭표 · 3번 공통 뼈대 · 9번 8단계 지도에도 반영 (지금은 12번에 따로). 세션 슬라이드 PDF 를 받으면 반영.
6. 오늘(11-23) 미팅 내용 · CAD 인계 v2(DA · BLU) 와 합쳐 한 프레임워크로.

## 9. 작업 원칙 (사용자 요청)
- 모든 답변 한국어, 간결 · 밀도. 확인한 사실만, 미확인은 "확인 필요".
- 결과물은 버전별 별도 파일 · 별도 링크 (덮어쓰기 금지). 요청 전까지 HTML, PPT 는 요청 시.
- 설명은 글보다 시각화 (실제 형상 · 시뮬레이션 그림 선호).
- 청중용 자료에 "FEM" 같은 용어 쓰지 않음 (해커톤 발표 기준). 용어 "초기 설계"(1차 설계 아님).
- 저장소 변경은 커밋 + push, 커밋 끝에 Co-Authored-By · Claude-Session 줄. 남의 커밋 push 금지.
- 재생 · 사전 계산 부분은 정직하게 표시. 사용자 판단이 필요한 건 단정하지 말 것.
