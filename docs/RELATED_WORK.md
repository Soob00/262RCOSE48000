# 관련 연구

조사: 2026-10-11 · 주제 3갈래(스크린샷 유출 측정·마스킹 복원 / 시크릿 탐지 / OCR 노이즈·한국어 PII)

**표기 규칙**
- `검증됨` = 해당 페이지를 직접 열어 서지·초록을 확인함
- `미확인` = 검색 스니펫만 봄. **인용 전 원문 확인 필수**
- 수치는 초록에 있는 것만 적었다. 본문 표에서만 확인된 것은 그렇게 표시했다.

---

## 1. 반드시 인용할 6편

### [A] Secret Leak Detection in Software Issue Reports using LLMs — **최우선**
Sadif Ahmed, Md Nafiu Rahman, Zahin Wahab, Gias Uddin, Rifat Shahriyar · **MSR 2026** · [arXiv:2410.23657](https://arxiv.org/abs/2410.23657) · `검증됨`

GitHub 이슈 리포트(= 코드가 아닌 비정형 텍스트) 54,148건 벤치마크를 만들고, **정규식 후보 추출 + 문맥 분류기** 2단 구조로 탐지한다. 결과: **정규식만 쓰면 F1 12.8%**(정밀도 6.8%, 재현율 100%), CodeBERT 92.70%, 파인튜닝 Qwen-7B 94.46%.

> **우리 프로젝트에 가장 중요한 논문이다.** 계획서가 "비코드 텍스트에서 정규식 F1이 12.8%까지 하락"이라고 쓴 수치의 출처가 바로 이것이다. 그리고 구조가 우리와 동형이다(후보 생성 → 문맥 판별). "OCR 텍스트는 코드가 아니므로 룰만으로는 안 된다"는 우리 주장의 유일한 정량 근거.
> **데이터 즉시 사용 가능:** Zenodo `10.5281/zenodo.17430335`. 신청 불필요. 우리 도메인에 가장 가까운 외부 벤치마크다.

### [B] Keys on Doormats: Exposed API Credentials on the Web
Nurullah Demir, Yash Vekaria, Georgios Smaragdakis, Zakir Durumeric · **ACM CCS 2026** · [arXiv:2603.12498](https://arxiv.org/abs/2603.12498) · `검증됨`

1,000만 개 웹사이트를 **렌더링**해 API 키 노출을 측정, 14개 provider에서 검증된 크리덴셜 1,748건을 찾았다. **정적 분석은 상당수를 놓치고**, JS 유출 대부분은 컴파일된 배포 번들에만 나타난다. 많은 키가 수개월~수년간 유효했다.

> Tier-1 보안 학회에서 "텍스트 스캐너로는 안 보이고 렌더링해야 보인다"를 입증했다. 우리가 gitleaks류를 넘어 OCR로 가는 이유의 최강 인용.

### [C] On the (In)effectiveness of Mosaicing and Blurring as Tools for Document Redaction
Steven Hill, Zhimin Zhou, Lawrence Saul, Hovav Shacham · **PoPETs 2016**, 16(4), 403–417 · [DOI 10.1515/popets-2016-0047](https://petsymposium.org/popets/2016/popets-2016-0047.php) · `검증됨`

HMM으로 모자이크·블러 처리된 텍스트를 복원했다. 서체·폰트 크기·격자 크기·오프셋·노이즈를 바꿔가며 짧은 문자열과 매우 긴 문자열 모두 복원했고, 실제 공개된 리댁션 사례도 해독했다.

> **"블러·모자이크 금지, 단색 박스만"** 원칙의 1순위 peer-reviewed 근거. 2022년 딥러닝 버전은 아래 [G].

### [D] The Silent Spill: Measuring Sensitive Data Leaks Across Public URL Repositories
Tarek Ramadan, AbdelRahman Abdou, Mohammad Mannan, Amr Youssef · arXiv 프리프린트, 2026-02 · [arXiv:2602.21826](https://arxiv.org/abs/2602.21826) · `검증됨`

공개 URL **6,094,475개**에 lexical 필터 → 동적 렌더링 → **OCR 추출** → 분류 파이프라인을 돌려 **12,331건**의 노출을 찾았다. authentication / financial / personal / document 4범주.

> 계획서가 인용한 수치가 **정확히 일치**한다(609만, 12,331). 우리 파이프라인과 설계가 거의 같은 선행 측정 연구라 "문제 실재성"과 "아키텍처 정당화"를 동시에 준다.
> 주의: **학회 게재 표기 없는 프리프린트**다. 12,331은 자동 분류 기반 후보 수이고 스크린샷 기인 비율은 초록에 없다.

### [E] NAT: Noise-Aware Training for Robust Neural Sequence Labeling
Marcin Namysl, Sven Behnke, Joachim Köhler · **ACL 2020** · [aclanthology.org/2020.acl-main.138](https://aclanthology.org/2020.acl-main.138/) · `검증됨`

노이즈 시퀀스 라벨링을 정식 정의하고 ① clean+noisy 혼합 증강 ② 노이즈 불변 표현을 유도하는 stability training을 제안한다. **학습은 합성 노이즈로, 평가는 실제 OCR 오류로** 수행해 원본 정확도를 유지하면서 강건성을 개선했다.

> "합성 노이즈로 학습하면 실제 OCR 노이즈에서도 동작한다"는 **우리의 핵심 가정을 실제 OCR 평가셋으로 뒷받침하는 유일한 1급 인용.**
> ⚠️ **성립 조건이 있다.** 저자들은 실제 OCR 출력에서 오류 분포를 추정해 노이즈를 모사했다. 우리 `data/augment.py`의 혼동표는 손으로 쓴 것이라, 이 논문을 근거로 쓰려면 **RapidOCR 실측 혼동행렬로 캘리브레이션해야 한다.** (6절 참조)

### [F] Lights, Camera, Action! A Framework to Improve NLP Accuracy over OCR documents
Amit Gupte 외 (Microsoft) · **KDD 2021** Document Intelligence Workshop · [arXiv:2108.02899](https://arxiv.org/abs/2108.02899) · `검증됨 (본문 표 직접 확인)`

깨끗한 코퍼스에 합성 문서 열화를 적용해 OCR을 거친 노이즈 텍스트를 만들고 NER 정확도 격차를 측정했다.

| 조건 | 수치 |
| --- | --- |
| CER 0.5~0.9%(light) | CoNLL-2003 F1 0.860 → 0.820, CoNLL-2012 0.832 → 0.783 |
| **도메인 외(CNN)** | **F1 0.989 → 0.590** |
| heavy 열화(CER 8.5~9.7%) | CoNLL-2012 0.807 → 0.517 |

> ① **CER이 1% 미만이어도 F1이 4~5p 빠진다** → 우리가 KPI를 "OCR이 읽은 텍스트 기준"과 "이미지 E2E 기준"으로 나눈 결정이 선행연구와 일치.
> ② **도메인 외에서 0.99 → 0.59로 붕괴** → "합성 인도메인 수치를 KPI로 쓰지 않는다"는 우리 원칙의 근거.

---

## 2. 주제별 추가 목록

### 2.1 스크린샷·문서 이미지 민감정보

| 논문 | 발표 | 요지 | 상태 |
| --- | --- | --- | --- |
| **LeakageBench: Document-Level Leakage Risk for Redacting PII in Document Images** ([arXiv:2609.02207](https://arxiv.org/abs/2609.02207)) | 프리프린트 2026-09 | 스캔·**스크린샷**·PDF 500장에 GDPR 정렬 PII 11,954건 주석. "한 건만 놓쳐도 그 페이지는 안전하지 않다"는 **문서 단위 위험** 지표 제안. OCR-free VLM 비교 포함 | `검증됨` |
| **WebPII: Benchmarking Visual PII Detection for Computer-Use Agents** ([arXiv:2603.17357](https://arxiv.org/abs/2603.17357)) | 프리프린트 2026-03, CC BY 4.0 | 합성 UI 스크린샷 44,865장 + PII 주석. 자체 모델이 **mAP@50 0.753 vs 텍스트 추출 베이스라인 0.357** | `검증됨` |
| **CAPED: Context-Aware Privacy Exposure Defense for Mobile GUI Agents** ([arXiv:2606.12666](https://arxiv.org/abs/2606.12666)) | 프리프린트 2026-06 | GUI 에이전트 스크린샷의 "부수적 시각 프라이버시 노출"을 정의. trajectory 유출 0.766 → 0.268. **과도 마스킹의 유용성 비용**을 정량화 | `검증됨` |
| **Zooming Into Video Conferencing Privacy** ([arXiv:2007.01059](https://arxiv.org/abs/2007.01059)) | IEEE TCSS | 공개된 화상회의 이미지 15,700여 장·얼굴 142,000여 장을 문자 인식·SNA로 처리해 실명까지 식별 | `검증됨` (권/호/페이지는 미확인) |
| **Screen Recognition: Creating Accessibility Metadata for Mobile Applications from Pixels** ([arXiv:2101.04893](https://arxiv.org/abs/2101.04893)) | **CHI 2021 Best Paper** | 화면 픽셀만으로 UI 요소 검출. 앱 4,068개 화면 77,637장 주석, **온디바이스 모델** | `검증됨` (저자 전체 목록은 PDF 재확인 권장) |
| **Pix2Struct: Screenshot Parsing as Pretraining** ([arXiv:2210.03347](https://arxiv.org/abs/2210.03347)) | **ICML 2023** | 스크린샷 → 단순화 HTML 예측 사전학습. 우리가 택하지 **않은** 경로(이미지 모델 직접 처리)의 대표 | `검증됨` |
| **To show or not to show: Redacting sensitive text from videos of electronic displays** ([arXiv:2208.10270](https://arxiv.org/abs/2208.10270)) | 프리프린트 2022 | **OCR + NLP로 PII를 찾아 가리는** 파이프라인. Tesseract vs Google Cloud Vision 비교 | `검증됨` · 라이선스 CC BY-NC-ND, **수치 인용 금지** |

### 2.2 마스킹 복원 공격

| 자료 | 종류 | 요지 |
| --- | --- | --- |
| **PoPETs 2016** (위 [C]) | peer-reviewed | HMM으로 모자이크·블러 텍스트 복원 |
| **[G] Revisiting the privacy of censored credentials** — Viktor Garske, Andreas Noack, **INFORMATIK 2022 / IWDF**, [DOI 10.18420/inf2022_04](https://dl.gi.de/items/2d29272a-dcee-4911-9b17-c14b9326e1af/full) | peer-reviewed `검증됨` | **CNN+LSTM+CTC**로 픽셀화·블러 이미지에서 문자열 복원. JPEG 손실도 보정 |
| **Defeating Image Obfuscation with Deep Learning** ([arXiv:1609.00408](https://arxiv.org/abs/1609.00408)) | 프리프린트 `검증됨` | 모자이크·블러·P3를 신경망이 뚫는다. 단 **얼굴·객체** 대상이라 텍스트와 구분해 인용할 것 |
| **aCropalypse (CVE-2023-21036)** — [David Buchanan 기술 분석](https://www.da.vidbuchanan.co.uk/blog/exploiting-acropalypse.html) | 기술 분석(비학술) `검증됨` | 크롭 이미지를 원본 파일에 덮어쓰며 **truncate를 안 해**(`O_TRUNC` 누락) 원본 꼬리가 남는다. Pixel + Windows 캡처 도구 | **"새 캔버스 재인코딩" 규칙의 직접 근거** |
| **Depix / Unredacter** | **학술 논문 아님** | Depix는 Sipke Mellema의 PoC, Unredacter는 Bishop Fox 도구. 인용 시 "도구"로 표기하고 근거는 [C]·[G]를 쓸 것 |

### 2.3 시크릿 탐지

| 논문 | 발표 | 요지 | 상태 |
| --- | --- | --- | --- |
| **SecretBench: A Dataset of Software Secrets** ([arXiv:2303.06729](https://arxiv.org/abs/2303.06729)) | **MSR 2023** | 818개 레포에서 **후보 97,479개 중 진짜 15,084개**. 49개 언어 | `검증됨` · **수치 전부 일치** |
| **A Comparative Study of Software Secrets Reporting by Secret Detection Tools** ([arXiv:2307.00714](https://arxiv.org/abs/2307.00714)) | **ESEM 2023** | 도구 9종 비교. **Gitleaks 재현율 88% / 정밀도 46%**. 오탐 원인 = 일반적 정규식 + 부실한 엔트로피 계산. **FPSecretBench가 이 논문의 산출물** | `검증됨` |
| **Secrets in Source Code: Reducing False Positives using Machine Learning** ([IEEE 9027850](https://ieeexplore.ieee.org/document/9027350/)) | **COMSNETS 2020** | **정규식 + 경량 ML로 오탐 제거**. 보팅 분류기(LR+NB+SVM) | `검증됨`(서지) · **수치는 본문 미확인** |
| **Secret Breach Detection in Source Code with LLMs** ([arXiv:2504.18784](https://arxiv.org/abs/2504.18784)) | **ESEM 2025** | 정규식 후보 + LLM 분류. LLaMA-3.1 8B F1 0.9852. **로컬 배포 가능 소형 모델도 평가** | `검증됨` |
| **Argus: Multi-Agent Sensitive Information Leakage Detection** ([arXiv:2512.08326](https://arxiv.org/abs/2512.08326)) | **ICSE 2026** | 키 내용 → 파일 문맥 → 프로젝트 참조의 3계층 LLM 판정. **오탐 필터링 전용 벤치마크 신규 구축** | `검증됨` · 데이터 실물 미확인 |
| **IssueGuard: Real-Time Secret Leak Prevention Tool** ([arXiv:2602.08072](https://arxiv.org/abs/2602.08072)) | 프리프린트 2026 | [A]의 도구화. 입력 즉시 분석 → **제출 전 시각적 경고**. [코드 공개](https://github.com/disa-lab/IssueGuard) | `검증됨` |
| **How Bad Can It Git?** ([NDSS 2019](https://www.ndss-symposium.org/ndss-paper/how-bad-can-it-git-characterizing-secret-leakage-in-public-github-repositories/)) | **NDSS 2019** | 최초 대규모 종단 측정. **10만+ 레포 유출**, 매일 수천 건 신규 | `검증됨` · "16일 후 81% 잔존"은 초록에 없음 |
| **Secrets Revealed in Container Images** ([DOI 10.1145/3579856.3590329](https://www.comsys.rwth-aachen.de/publication/2023/2023_dahlmanns_secrets-revealed-in-container/)) | **ASIA CCS 2023** | Docker 이미지 **8.5%에 시크릿**. 유출 키를 쓰는 실제 호스트 275,269대 확인 | `검증됨` |
| **Pushed by Accident** ([USENIX Sec '23](https://www.usenix.org/conference/usenixsecurity23/presentation/krause)) | **USENIX Security 2023** | 개발자 109명 설문 + 14명 인터뷰. **약 30%가 유출 경험**, 원하는 것은 **도입 장벽이 낮은 도구** | `검증됨` · 재현 패키지 CC-BY-SA-3.0 |
| **Boundary-Mutation Testing for Pattern-Based Secret Detection** ([arXiv:2609.02983](https://arxiv.org/abs/2609.02983)) | 프리프린트 2026, 단독 저자 | 룰 단위 채점. **크리덴셜이 하이픈으로 끝나면 탐지율 0.99 → 0.52로 급락**, Gitleaks allowlist 결함 보고 | `검증됨` · **우리 gitleaks 로더 경계 테스트에 바로 활용 가능** |

### 2.4 OCR 노이즈 · 토크나이제이션

| 논문 | 발표 | 요지 | 상태 |
| --- | --- | --- | --- |
| **In-depth analysis of the impact of OCR errors on NER and linking** ([DOI 10.1017/S1351324922000110](https://doi.org/10.1017/S1351324922000110)) | *Natural Language Engineering* 29(2), 2023 | OCR 오류 유형별로 NER·NEL이 어떻게 망가지는지 분석. OCR 품질 하한과 post-OCR 교정 전략 권고 | `검증됨`(서지) · **본문 표는 페이월로 미확인** |
| **Assessing the Impact of OCR Quality on Downstream NLP Tasks** ([SciTePress](https://www.scitepress.org/Papers/2020/91690/)) | **ICAART 2020** | 6개 과제를 OCR 품질 구간별 평가. **OCR 정확도 80~90% 이상**을 사용 하한으로 권고. NER은 짧고 형식적인 엔티티에서 특히 민감 | `검증됨` · 구체 F1은 figure로만 제시 |
| **Alleviating Digitization Errors in NER for Historical Documents** ([CoNLL 2020](https://aclanthology.org/2020.conll-1.35/)) | **CoNLL 2020** | 계층적 Transformer로 OCR 오탈자 대응. **깨끗한 입력 성능은 희생하지 않음** | `검증됨` |
| **Combating Adversarial Misspellings with Robust Word Recognition** ([ACL 2019](https://aclanthology.org/P19-1561/)) | **ACL 2019** | **문자 1개 공격으로 BERT 분류 정확도 90.3% → 45.8%** 붕괴, 방어로 약 75% 회복 | `검증됨` |
| **CharBERT: Character-aware Pre-trained Language Model** ([COLING 2020](https://aclanthology.org/2020.coling-main.4/)) | **COLING 2020** | subword 백본 + **문자 채널 융합** + 노이즈 복원 사전학습. 시퀀스 라벨링을 문자 교란 테스트셋에서 평가해 하락폭 최소 | `검증됨` |
| **Noise-Aware NER for Historical VET Documents** ([arXiv:2601.00488](https://arxiv.org/abs/2601.00488)) | VISAPP 2026 (arXiv는 비심사 확장본) | **noisy / clean / artificial 세 학습 전략 직접 비교** | `검증됨` · 인용은 심사본으로 |

### 2.5 PII 탐지 · 한국어

| 자료 | 발표 | 요지 | 상태 |
| --- | --- | --- | --- |
| **KDPII: A New Korean Dialogic Dataset for the Deidentification of PII** · Li Fei, Yejee Kang, Seoyoon Park, Yeonji Jang, Jongkyu Lee, Hansaem Kim · **IEEE Access** 12:135626–135641, 2024 · [DOI 10.1109/ACCESS.2024.3461804](https://doi.org/10.1109/ACCESS.2024.3461804) · 데이터 [Zenodo](https://zenodo.org/records/16759166) | IEEE Access 2024 | 한국어 PII 분류 체계 + 대화체 데이터셋. **핵심 결론: 모델이 universal PII(이메일·URL)는 잘 잡지만 한국어 특화 PII는 현저히 약하다** | `검증됨` · **라이선스 CC BY 4.0 → 우리 정책 통과** |
| **KLUE: Korean Language Understanding Evaluation** ([arXiv:2105.09680](https://arxiv.org/abs/2105.09680)) | NeurIPS 2021 D&B | ① **KLUE-NER은 문자 수준 BIO**이고 entity-level + character-level F1을 함께 보고 ② **사전학습 코퍼스 PII를 치환해도 성능 손실 최소** ③ BPE + 형태소 pre-tokenization | `검증됨` |
| **Mind the Gap: Robustness Risks in PII Detection Systems** ([arXiv:2609.03464](https://arxiv.org/abs/2609.03464)) | 프리프린트 2026-09 | 7가지 분포 변화로 스트레스 테스트. 인코더 NER / **룰 하이브리드(Presidio)** / 생성형 LLM 세 계열 모두 OOD에서 열화하되 **실패 양상이 다르다** | `검증됨` · 미심사 |
| **KR-BERT** ([arXiv:2008.03979](https://arxiv.org/abs/2008.03979)) | 2020 | **문자 단위 WordPiece 16,424** 변형 | `검증됨` · 라이선스 미표기 |

---

## 3. 우리 설계 결정 ↔ 선행연구 대응표

발표·논문에서 "왜 이렇게 했는가"를 물으면 이 표로 답한다.

| 우리 결정 | 근거 논문 | 핵심 수치 |
| --- | --- | --- |
| 룰만으로는 부족하다 | [A] MSR 2026 | 비코드 텍스트 정규식 F1 **12.8%** |
| 텍스트 스캔이 아니라 렌더링·OCR이 필요하다 | [B] CCS 2026 | 정적 분석이 놓치는 키 다수 |
| 블러·모자이크 금지, 단색 박스만 | [C] PoPETs 2016, [G] INFORMATIK 2022 | HMM·CNN으로 복원 성공 |
| 새 캔버스에 재인코딩 | aCropalypse | `O_TRUNC` 누락으로 원본 잔존 |
| KPI를 텍스트 기준 / 이미지 기준으로 분리 | [F] KDD 2021 | CER 0.5%에도 F1 -4~5p |
| 합성 인도메인 수치를 KPI로 안 쓴다 | [F] KDD 2021 | 도메인 외 F1 0.989 → **0.590** |
| 합성 노이즈로 학습 | [E] ACL 2020 | 실제 OCR 평가셋에서 검증 (단, 6절 조건) |
| 후보 생성 → 문맥 판별 2단 구조 | [A], ESEM 2025, COMSNETS 2020 | SecretBench 후보:진짜 = **6.5 : 1** |
| 룰 베이스라인 기준점 | ESEM 2023 | Gitleaks 재현율 88% / 정밀도 46% |
| 미탐 우선, 정밀도는 검수 UI가 회복 | IssueGuard, Imago Obscura | 제출 전 경고 + 사람 검수 |
| 과도 마스킹을 경계한다 | CAPED | 유출 0.766 → 0.268이되 유용성 비용 발생 |
| 로컬·경량·저마찰 | USENIX Sec 2023, CHI 2021 | 개발자는 **도입 장벽이 낮은 도구**를 원함 |
| subword 백본 유지 + 문자 피처 보강 | CharBERT | 순수 문자 전환이 아니라 **융합**이 답 |
| MVP를 시크릿 5종으로 축소, 한국어는 확장 | KDPII | **universal PII는 쉽고 한국어 특화가 어렵다** |

---

## 4. 인용하면 안 되는 것 (날조 방지)

| 항목 | 판정 | 대신 쓸 것 |
| --- | --- | --- |
| **"Separating Secrets from Placeholders"** | ❌ **해당 제목의 학술 논문을 찾지 못함. 인용 금지** | placeholder 구분은 [A], ESEM 2025, COMSNETS 2020 |
| **ScreenLeak** | ❌ 논문 아님. GitHub 레포 `screenpipe/screenleak` (Apache-2.0 코드 / CC BY 4.0 데이터) | 학술 대응물은 LeakageBench, WebPII. 레포는 "non-peer-reviewed open benchmark"로만 표기 |
| **Microsoft Presidio 자체 논문** | ❌ 존재하지 않음 | 소프트웨어로 인용하거나 Mind the Gap 경유 |
| **KoELECTRA 논문** | ❌ 존재하지 않음(GitHub 프로젝트) | 모델 카드를 소프트웨어로 인용 |
| **Naver NER 데이터셋 독립 논문** | ❌ 없음(2018 챌린지 산출물) | KLUE-NER 사용 |
| **FPSecretBench** | ⚠️ 실재하나 독립 논문 아님 | ESEM 2023 논문의 데이터셋 아티팩트로 인용 |
| **"유출 키가 수분 내 악용된다"** | ⚠️ peer-reviewed 근거 없음. 전부 벤더 리포트 | 쓰려면 "업계 보고"로 명시 |
| **KDPII "약 40,000 샘플"** | ⚠️ 확인 불가. 3자 출처가 2,252 / 4,891 등으로 엇갈림 | IEEE Access 전문에서 확인 후 인용 |
| **Depix / Unredacter** | ⚠️ 도구이지 논문 아님 | [C]·[G]를 근거로 |

---

## 5. 데이터셋 접근성

| 데이터셋 | 즉시 사용 | 조건 |
| --- | --- | --- |
| **MSR 2026 이슈 리포트 벤치마크** | ✅ **가능** | Zenodo 10.5281/zenodo.17430335. **비코드 텍스트라 우리 도메인에 가장 근접 — 1순위** |
| KDPII | ✅ 가능 | CC BY 4.0. ⚠️ **revised v2는 train/dev/test 분할이 없다** → 평가 전용으로 쓰려면 분할을 직접 정의할 것 |
| WebPII | ✅ 가능 | CC BY 4.0 |
| IssueGuard 코드 | ✅ 가능 | 라이선스 확인 필요 |
| Krause et al. 재현 패키지 | ✅ 가능 | CC-BY-SA-3.0. 사용성 평가 시 설문 문항 재활용 가능 |
| **SecretBench** | ❌ 신청 필요 | 저자 메일 → **데이터보호협약 서명** → GCP 계정 필요. 코드는 MIT. **리드타임 고려할 것** |
| **FPSecretBench** | ❌ 신청 필요 | 동일 조건. ⚠️ 저자가 "일부 진짜 양성이 오라벨될 수 있다"고 경고 |
| Argus 벤치마크 | ❓ 미확인 | "공개" 주장, 실물 확인 필요 |

### 라이선스 경고

| 대상 | 라이선스 | 판정 |
| --- | --- | --- |
| **`screenpipe/pii-redactor` 모델** | **CC BY-NC 4.0** | ❌ **사용 금지** (Piiranha·EXAONE과 같은 범주). 벤치마크 데이터·지표 정의 참조만 가능 |
| `monologg/koelectra-base-v3-discriminator` | **Apache-2.0** | ✅ **MVP 백본으로 가장 안전** |
| `klue/roberta-base` | 모델 카드에 **라이선스 미표기** | ⚠️ GitHub LICENSE 확인 후 사용 |
| `snunlp/KR-BERT-char16424` | 모델 카드에 **라이선스 미표기** | ⚠️ GitHub LICENSE 확인 후 사용 |
| PoPETs 2016 논문 | CC BY-NC-ND 3.0 | 본문 재배포 주의 |

---

## 6. 조사가 바꾼 것 (할 일)

1. **`data/augment.py`의 혼동표를 실측으로 캘리브레이션할 것.** [E] NAT는 "실제 OCR 오류 분포를 추정해 모사"하는 것을 전제로 효과를 보였다. 우리 혼동표(`0↔O`, `1↔l` 등)는 손으로 쓴 것이다. 우리는 렌더 → OCR 파이프라인이 있으므로 **(원문 문자, OCR 출력 문자) 쌍을 모아 실제 혼동행렬을 뽑을 수 있다.** 이걸 해야 [E]를 근거로 쓸 수 있다.
2. **외부 벤치마크 행을 ablation 표에 추가할 것.** MSR 2026 이슈 리포트 벤치마크는 신청 없이 쓸 수 있고 비코드 텍스트라 우리 도메인에 가깝다. 자체 평가셋 500장과 별개로 "외부 텍스트 벤치마크" 수치를 내면 설득력이 올라간다.
3. **SecretBench·FPSecretBench 신청을 서두를 것.** 데이터보호협약 서명과 GCP 계정이 필요해 리드타임이 길다.
4. **gitleaks 경계 조건 테스트 추가.** Boundary-Mutation 논문이 "크리덴셜이 하이픈으로 끝나면 탐지율 0.99 → 0.52"를 보고했다. 우리 `detect/rules/gitleaks.py`에 같은 케이스가 있는지 확인할 가치가 있다.
5. **평가 지표에 document-level leakage 추가 검토.** LeakageBench의 "한 건만 놓쳐도 그 페이지는 안전하지 않다"는 관점은 우리 zero-leak rate와 같은 발상이고, entity-level / group-wise / document-level 3단으로 세분화할 수 있다.

---

## 7. 선행연구 공백 (우리 기여점)

조사 결과 다음이 비어 있었다. 발표에서 기여점으로 주장할 수 있다.

1. **코드 에디터·터미널 스크린샷 OCR 전용 데이터셋·벤치마크가 없다.** UI 텍스트를 scene text로 다룬 연구만 있고, 코드 전사에 대한 OCR 엔진 정확도의 실증 평가가 존재하지 않는다.
2. **한국어 PII × 스크린샷 조합의 학술 연구가 전무하다**(영문 검색 범위 기준).
3. **문자 수준 vs subword 중 어느 쪽이 OCR 노이즈 시퀀스 라벨링에 유리한지 결론 낸 논문이 없다.** 증거가 양방향으로 갈린다. → "선행연구 미결 쟁점"으로 서술하고 우리 ablation으로 측정하는 것이 정직하다.
4. **개발자 포럼·이슈의 이미지 속 시크릿을 다룬 peer-reviewed 측정 연구가 없다.** 가장 가까운 것이 [B] Keys on Doormats(대상이 웹사이트)와 비학술 벤더 리서치다.
