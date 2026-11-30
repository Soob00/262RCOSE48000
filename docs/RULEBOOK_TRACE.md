# 룰북 ↔ 코드 ↔ 테스트 대응표

기준: 탐지 룰북 v3.8.1([RULEBOOK_v3.8.1_detect.pdf](RULEBOOK_v3.8.1_detect.pdf) — 마스킹 룰북 v3.8.1과 결정 D1~D4를 탐지 룰북 v3.8의 표로 합친 것).
정책의 원문은 [RULEBOOK_v3.8.1.pdf](RULEBOOK_v3.8.1.pdf)와 [DECISIONS_2026-11-04.md](DECISIONS_2026-11-04.md)다.

**쓰는 법.** 탐지 코드를 고칠 때는 아래 표에서 "이 수정이 어느 행을 지키게 하는가"를 먼저 찾는다.

- 행이 있다 → 구현의 빈틈이다. 고치고, 그 행의 사례를 `tests/test_rulebook.py`에 더한다.
- 행이 없다 → 정책 문제다. 코드를 고치지 말고 룰북 안건으로 올린다(맨 아래 "룰북에 없는 것").
- OCR이 값을 못 읽었다 → 규칙으로 고칠 일이 아니다. OCR 쪽 과제다.

어느 쪽인지는 평가의 **미탐 단계**(`eval/evalset.py` 출력, `eval/attrib.py`)가 알려 준다: OCR 줄 미검출·OCR 오독 → OCR,
후보 없음·엔트로피 후보만·범위가 좁음·줄바꿈 꼬리 → 후보 생성, 판별기 탈락 → 판별기, 정책에서 빠짐 → 출력 정책.

## 가리는 것

| 룰북 행 | 코드 규칙 (`rule_id`) | 코드 위치 | 대조 테스트 |
| --- | --- | --- | --- |
| API 키·토큰 — 공급자 형식 | gitleaks 규칙 id 222개(`aws-access-token`, `github-pat` …), `provider-ocr`(OCR이 `_`를 공백·점으로) | `rules/gitleaks.py`·`gitleaks.toml`, `rules/__init__.py::find_provider_ocr` | `test_rulebook.py` "API 키·토큰", `test_stage0.py` |
| API 키·토큰 — 키 이름 뒤의 값, `Bearer`, URL `?token=` | `struct-assign` `struct-label` `struct-space` `struct-header` `struct-url` `struct-flag` | `rules/structural.py::find_structural_candidates` | `test_rulebook.py`, `test_structural.py` |
| API 키·토큰 — 해시처럼 생겨도 시크릿 키 이름 바로 뒤면 가린다 (마스킹 룰북 2절 단서) | 위 후보 + `reason="needs_review"` — `secret_key_name`, `_secret_key_slot`, `_bearer_slot` | `rules/structural.py`, `filter/__init__.py::stage2` | `test_rulebook.py`, `test_v311.py` |
| 비밀번호 — `PW=값`, `-p 값`, `admin/값`, `비번 값`, SQL, .pgpass | `struct-assign` `struct-flag` `struct-pair` `struct-korean` `struct-sql` `struct-pgpass` `struct-repl` `struct-glued` | `rules/structural.py::find_structural_candidates` | `test_rulebook.py` "비밀번호", `test_structural.py`, `test_v39.py`, `test_v310.py` |
| 비밀번호 — 라벨 옆·아래 칸, 표 열 | `layout-right` `layout-below` `layout-col` `layout-colx` `layout-pipe` `layout-sql` `layout-repl` | `rules/structural.py::find_layout_candidates` | `test_rulebook.py`, `test_layout.py` |
| 비밀번호 D2 — 호스트 없는 약한 값 | 위 자리 규칙 + `_value_at(weak_pw=)`·`_weak_slot_value`·`literal_password_slot` | `rules/structural.py` | `test_rulebook.py` "비밀번호 D2", `test_policy.py` |
| 비밀번호 D3 — 판별기가 내려도 가리고 확인 필요 | `reason="needs_review"` | `filter/__init__.py::stage2` | `test_rulebook.py` "비밀번호 D3", `test_policy.py` |
| 비밀번호 (채팅) | `ctx-chat`(대화 줄의 뚜렷한 모양) `ctx-answer`(질문 아래 5줄) `ctx-neighbor`(앞 말풍선의 언급) | `rules/structural.py::find_chat_lone_candidates`·`find_chat_answer_candidates`·`find_neighbor_context_candidates` | `test_rulebook.py` "비밀번호(채팅)", `test_layout.py` |
| 접속 문자열 D1 — 자격증명 URL 전체 | `conn-string`(`_CONN` `_CONN_URL` `_CONN_NO_AT` `_CONN_SPACED` `_CONN_NO_SLASH`) | `rules/__init__.py::find_structural` | `test_rulebook.py` "접속 문자열 D1", `test_policy.py`, `test_v310.py` |
| 접속 문자열 D1 — JDBC·ADO.NET은 값만 | `struct-assign`·`struct-url` → 출력 단계에서 타입만 `connection_string` | `pipeline.py::_apply_policy` | `test_rulebook.py`, `test_policy.py` |
| 접속 문자열 D2 — 로컬·예시 호스트의 단어형 비밀번호는 회색 | `placeholder` 판정 | `filter/__init__.py::_placeholder_conn` | `test_rulebook.py` "접속 문자열 D2", `test_policy.py` |
| 개인 키 — PEM 본문만 | `pem-block` | `rules/__init__.py::find_structural`·`find_pem_across_blocks` | `test_rulebook.py` "개인 키", `test_stage0.py`, `test_v310.py` |
| SSH 키 지문 | `entropy`(해시 접두어 예외에서 `SHA256:`만 뺌) | `rules/entropy.py` | `test_rulebook.py` "SSH 키 지문" |
| 무작위 토큰 — 16자 이상, 판별기 통과분만 | `entropy`, gitleaks `generic-api-key` | `rules/entropy.py`, `filter/__init__.py` | `test_data_eval.py` |
| 줄바꿈된 값 — 모든 줄에 박스 (6절) | `wrap-line` `wrap-rejoin` `conn-wrap` | `pipeline.py::extend_wrapped`·`continue_wrapped_lines`·`_rejoin_wrapped` | `test_extend.py`, `test_v39.py`, `test_v310.py` |
| 박스 여유 — 좌우 1글자, 위아래 10% (6절) | — | `blocks/backmap.py`(`PAD_CHARS`, `PAD_Y_RATIO`) | `test_blocks.py` |

## 안 가리는 것

| 룰북 행 | 코드 | 대조 테스트 |
| --- | --- | --- |
| 예시값 `XXXXXXXX` `****` `<TOKEN>` `${VAR}` `{{…}}` `%VAR%` | `filter._HARD_PLACEHOLDER`, `structural._PLACEHOLDER` | `test_rulebook.py` "안 가리는 것" |
| 예시 키 (example·sample·dummy·fake·mock) | `filter.stage2`의 키 이름 검사 | 〃 |
| 코드 식 `token[:-1]` `n.lower()` `self.x` | `structural._codeish` | 〃 |
| 해시 `sha256:` `sha512-` `h1:` 커밋 해시, UUID, k8s 파드명 | `rules/entropy.py::looks_like_hash_or_id`, 판별기 | 〃 |
| 공유 링크 D4 — 회색 + 근거, 링크 속 토큰은 가림 | `share-link`, `reason="share_link"` — `rules.find_share_links`, `pipeline._apply_policy` | 〃 "안 가리는 것 D4", `test_policy.py` |
| 혼자 있는 호스트명 | 후보 규칙 없음(엔트로피가 내도 판별기가 회색으로 내림). 대화 줄에서도 비밀번호 모양으로 보지 않는다 — `structural._HOSTNAME` | 〃, `test_v311.py` |
| 개인정보 — MVP에서는 끔 | `PIXELCLEAN_SCOPE`, `pipeline._apply_policy` · 규칙은 `rules/korean.py` | 〃 "개인정보 범위", `test_stage0.py` |
| 판정 순서 (템플릿 → 코드 식 → D2 → D3 → 가림) | `filter/__init__.py::stage2`의 분기 순서 | `test_policy.py` |

## 룰북에 없는 것 — 팀이 정할 안건

코드는 하고 있는데 룰북 문구에는 없는 것이다. 룰북에 한 줄을 더하거나 코드에서 빼야 한다. 정해질 때까지 대조 테스트에 넣지 않았다.

| 코드가 하는 것 | 들어온 판 | 룰북 문구 | 제안 |
| --- | --- | --- | --- |
| 비밀번호 질문 아래의 **숫자뿐인** 답(`161281`)도 가린다 | v3.9 | "소문자+숫자인 값은 질문 아래 5줄 안에서만" | 룰북에 추가 — D2(약한 비밀번호일수록 위험)와 같은 취지 |
| 한글 메모 줄이면 **계정명이 무엇이든** `계정 / 값` 쌍을 받는다(`깃랩: jieun / 값`) | v3.9 | "`admin/값`" | 룰북에 추가 — 값 조건(8자 이상 + 숫자, 또는 비밀번호 기호)을 같이 적는다 |
| OCR 오독을 어디까지 받아 주는가 | v3.8~v3.10 | "OCR 오독 보정"·"OCR 오독 허용"(범위 없음) | 원칙을 한 줄로: 값의 글자가 맞게 읽혔으면 공백·구분자 오독은 받는다. 한 글자 조각은 받지 않는다 |
| 혼자 있는 호스트명에 회색 표시가 붙는다 | 처음부터 | "안 가림" | 그대로 둔다(가리지 않으므로 위반 아님) |

## 룰북에 있는데 코드가 못 하는 것

글자만 넣는 대조 테스트(`tests/test_rulebook.py`)는 v3.10부터 전부 통과한다. 그런데 같은 사례를 **렌더해 OCR에 통과시키면**(잡음 벤치마크) v3.10은
룰북 문장 세 개를 못 지켰다 — 키 이름 뒤 hex, 대화 줄의 호스트명, 시각이 붙은 답 말풍선. v3.11에서 고쳤다(`tests/test_v311.py`).
지금 판(v3.11.1)에 남은 것: 작은 글씨(9~11px)에서 OCR이 값을 틀리게 읽는 경우 — 규칙으로 고칠 수 없다. 배포 후보 v3.8.3은 "비밀번호 D2 — 약한 값 × 자리" 세 사례
(`비번 1234`, `-padmin`, `admin / 8882`)를 못 가린다 — v3.9에서 고쳐졌다.
