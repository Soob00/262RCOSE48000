# evalset/ — 실제 화면 평가셋 (git에 올리지 않음)

여기에 `<이름>.png` + `<이름>.json`(정답)을 넣는다. 폴더 내용은 `.gitignore`로 제외되고 이 README만 올라간다.
원본은 팀 비공개 드라이브에 둔다. 형식은 [docs/contracts.md](../docs/contracts.md) 6절, 구성·조건은 팀 계획 문서의 "데이터 세부".
가짜 값만 쓴다: `python -c "from pixelclean.data.synth.fakes import Fakes; f=Fakes(); print(f.github_pat(), f.password())"`
