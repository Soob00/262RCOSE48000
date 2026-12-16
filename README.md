<h1 align="center">
  <img src="frontend/public/pixelclean-logo.png" width="72" alt=""><br>
  PixelClean · 픽셀클린
</h1>

<p align="center">
  <strong>스크린샷을 공유하기 전에 API 키와 비밀번호를 내 컴퓨터에서 찾아 가립니다.</strong><br>
  여러 장을 한 번에 검사하고, 사진마다 가릴 부분을 확인한 뒤 PNG나 ZIP으로 저장하세요.
</p>

<p align="center">
  <a href="#빠른-시작">빠른 시작</a> ·
  <a href="#탐지-범위">탐지 범위</a> ·
  <a href="#검수와-저장">검수와 저장</a> ·
  <a href="#명령줄-사용">명령줄 사용</a> ·
  <a href="#개발-문서">개발 문서</a>
</p>

> [!IMPORTANT]
> **기본 설정에서는 이메일과 전화번호 등 개인정보를 검사하지 않습니다.** 개인정보가 포함된 화면은 [탐지 범위](#탐지-범위)를 `all`로 바꾸세요. 작은 글씨나 흐린 글씨는 놓칠 수 있으니 공유 전에 미리보기를 확인하세요.

## 빠른 시작

**Python 3.10 이상**과 **Node.js 및 npm**이 필요합니다. Node.js는 [CI](.github/workflows/ci.yml)와 같은 24를 권장합니다. GPU는 필요 없습니다. macOS에서는 먼저 `brew install libomp`로 LightGBM 실행에 필요한 라이브러리를 설치하세요.

### 1. 저장소를 받고 화면 빌드하기

```sh
git clone -b master https://github.com/Soob00/pixelclean.git
cd pixelclean
npm --prefix frontend ci
npm --prefix frontend run build
```

### 2. 로컬 서버 시작하기

저장소 루트에서 운영체제에 맞는 명령을 실행하세요. 처음에는 OCR 모델을 내려받기 위해 인터넷 연결이 필요할 수 있습니다.

**macOS · Linux**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[ocr,server]"
.venv/bin/python -m pixelclean.server --open
```

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[ocr,server]"
.\.venv\Scripts\python.exe -m pixelclean.server --open
```

기본 주소는 <http://127.0.0.1:8000/>입니다. 터미널에서 `Ctrl+C`로 종료하고, 다음부터는 위의 마지막 줄만 실행하세요.

<details>
<summary>화면이 열리지 않을 때</summary>

- [서버 상태](http://127.0.0.1:8000/health)에서 `ok`가 `true`인데 화면이 없다면 `frontend/dist/index.html`이 있는지 확인하세요. 빌드 결과가 없으면 API만 실행됩니다. `npm --prefix frontend run build`를 실행하고 서버를 다시 시작하세요.
- 8000번 포트를 이미 사용 중이라면 서버 실행 명령 끝에 `--port 8001`을 붙여 <http://127.0.0.1:8001/>로 접속하세요.

</details>

### 3. 예시로 확인하기

**파일 선택**에서 [채팅](demo/demo_chat.png)과 [브라우저](demo/demo_browser.png) 예시를 함께 열어 보세요. [demo/](demo/)의 이미지는 모두 가짜 데이터를 사용합니다.

| 채팅 예시에서 가려지는 항목 | 기본 설정 (`mvp`) | 개인정보 포함 (`all`) |
| --- | :---: | :---: |
| 임시 비밀번호 | 가림 | 가림 |
| 토큰 | 가림 | 가림 |
| 이메일 주소 | 그대로 표시 | 가림 |

## 탐지 범위

기본값 `mvp`는 API 키, 토큰, 비밀번호, 접속 문자열, 개인 키를 검사합니다. `all`은 여기에 이메일, 전화번호, 주민등록번호, 카드번호, 계좌번호 등을 추가합니다. 화면의 **민감도**는 애매한 후보까지 가릴지 조절하며, 검사 대상의 종류는 바꾸지 않습니다.

개인정보도 검사하려면 실행 중인 서버를 종료한 뒤 아래 명령으로 다시 시작하세요. [서버 상태](http://127.0.0.1:8000/health)의 `scope`가 `all`이면 적용된 상태입니다.

```bash
# macOS · Linux
PIXELCLEAN_SCOPE=all .venv/bin/python -m pixelclean.server --open
```

```powershell
# Windows PowerShell
$env:PIXELCLEAN_SCOPE = "all"
.\.venv\Scripts\python.exe -m pixelclean.server --open
```

PowerShell에서는 설정이 현재 터미널에 남습니다. 기본값으로 돌아가려면 `$env:PIXELCLEAN_SCOPE = "mvp"`를 실행하고 서버를 다시 시작하세요.

## 검수와 저장

1. **사진 추가** — 파일 선택, 드래그 앤 드롭, 붙여넣기로 여러 장을 추가하면 순서대로 검사합니다. PNG, JPEG, WebP를 지원하며 한 장당 최대 15MB, 4천만 픽셀입니다.
2. **편집** — 사진을 선택하고 빈 곳을 드래그해 가릴 영역을 추가하세요. 박스를 끌거나 방향키로 옮기고, 모서리를 끌어 크기를 조절합니다. **주황색 점선**은 글자를 읽기 어려운 곳으로, 표시만으로는 가려지지 않습니다.
3. **미리보기** — 사진마다 가릴 부분이 모두 덮였는지 확인하세요. 특히 여러 줄에 걸친 토큰은 끝부분까지 확인하세요.
4. **저장** — 현재 사진은 **PNG 저장** 또는 **클립보드 복사**를 선택하세요. 모든 사진의 검사가 끝나면 **전체 저장 (ZIP)**으로 목록 순서대로 PNG를 받을 수 있습니다. 실패한 사진은 다시 검사하거나 목록에서 닫아 주세요.

**저장 완료**는 브라우저에 다운로드를 요청했다는 뜻입니다. 클립보드 복사는 저장 상태를 바꾸지 않습니다. 그 뒤 가림 영역을 바꾸면 **저장 후 수정**으로 표시됩니다. 사진을 닫거나 페이지를 새로고침하면 편집 내용이 사라지므로 먼저 다운로드를 확인하세요.

## 명령줄 사용

이미지 한 장은 웹 서버나 Node.js 없이 처리할 수 있습니다. 저장소 루트에서 Python 가상환경을 활성화한 뒤 실행하세요. macOS·Linux는 `source .venv/bin/activate`, PowerShell은 `.\.venv\Scripts\Activate.ps1`을 사용합니다.

```sh
python -m pip install -e ".[ocr]"
python -m pixelclean.cli scan demo/demo_chat.png
python -m pixelclean.cli mask demo/demo_chat.png -o masked.png
```

`scan`은 민감한 값 자체를 제외하고 탐지 종류와 좌표 등을 JSON으로 출력합니다. `mask`는 기본 가림 설정을 적용한 새 PNG를 만듭니다. `-o`를 생략하면 원본과 같은 폴더에 `demo_chat.masked.png`가 생성됩니다.

## 동작 방식

- **인식** — RapidOCR로 글자와 위치를 읽고, 줄바꿈으로 나뉜 텍스트를 블록으로 합칩니다.
- **탐지** — 규칙과 주변 문맥에서 후보를 찾고 [LightGBM 모델](models/stage2_lgbm.txt)로 판별합니다. 찾아낸 문자열을 원본 이미지의 좌표로 변환합니다.
- **내보내기** — 브라우저가 선택한 영역을 불투명한 단색으로 덮고 새 PNG로 인코딩합니다. 원본 파일은 변경하지 않으며 원본의 EXIF 정보도 복사하지 않습니다.

기본 서버는 `127.0.0.1`에서만 요청을 받습니다. 이미지와 OCR 원문은 로컬 메모리에서 처리하며 서버의 파일이나 로그에 남기지 않습니다.

## 개발 문서

| 작업 | 참고 자료 |
| --- | --- |
| 검수 화면 개발 | [프론트엔드 실행과 테스트](frontend/README.md) |
| 서버 연동 | [API 계약 1.4](docs/contracts.md) · [탐지 유형](pixelclean/taxonomy.yaml) · [민감도 설정](pixelclean/config/presets.yaml) |
| 탐지기 개발 | [모델 카드](docs/MODEL_CARD.md) · [실험 기록](docs/HANDOFF.md) · [관련 연구](docs/RELATED_WORK.md) |
| 데이터와 평가 | [평가셋 구성](evalset/README.md) · [라벨링 가이드](docs/REDTEAM_GUIDE.md) · [동결 규칙과 검증](docs/HARNESS.md) |

<details>
<summary>개발 서버와 테스트 명령</summary>

가상환경을 활성화하고 빠른 시작의 화면 빌드를 마친 뒤 저장소 루트에서 실행합니다.

```sh
python -m pip install -e ".[ocr,server,synth,dev]"
python scripts/harness.py check-freeze
python -m pytest -q
npm --prefix frontend test
npm --prefix frontend run build
```

화면을 개발할 때는 백엔드를 8000번 포트에 띄우고 별도 터미널에서 `npm --prefix frontend run dev`를 실행합니다. <http://localhost:5173/>에서 `/api` 요청을 백엔드로 전달합니다.

</details>

<details>
<summary>탐지기 평가와 학습 자료</summary>

```sh
python -m pixelclean.eval.ablation --n 300 --noise 0.03 --split holdout
python -m pixelclean.eval.e2e --n 50
```

[동결판 변경 기록](docs/STATUS_2026-12-01_v3.13.1.html) · [합성 데이터 생성](pixelclean/data/synth/build.py) · [판별기 학습](pixelclean/detect/filter/train_v3.py) · [GPU 학습 스크립트](scripts/gpu_run.sh)

</details>

**실제 키, 비밀번호, 개인정보를 코드·테스트·예시 이미지에 넣지 마세요.** 평가용 데이터는 학습에 사용하지 않습니다.

[탐지 규칙 파일](pixelclean/detect/rules/gitleaks.toml)은 [Gitleaks](https://github.com/gitleaks/gitleaks)의 기본 설정을 사용합니다(MIT).
