"""수정 상황별로 실행기가 다시 돌리는 단계와 예상 시간 (파일 해시를 바꾼 것처럼 계산만 한다)."""
import json, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import run_all as ra  # noqa: E402
saved = json.loads(ra.STAMPS.read_text(encoding="utf-8"))
mins = {n: m for n, *_, m in ra.STEPS}; total = sum(mins.values())
orig = ra.file_hash
rows = []
for label, changed in [("답장 틀 교정표만 수정 (template_fixes.csv)", "data/template_fixes.csv"), ("판정 모델 코드 수정 (verifier.py)", "verifier.py"),
                       ("그림만 수정 (viz.py)", "viz.py"), ("전처리 검증만 수정 (validate_prep.py)", "validate_prep.py"),
                       ("캐시 설정 수정 (semantic_cache.py)", "semantic_cache.py"), ("전처리 수정 (prepare.py)", "prepare.py")]:
    ra.file_hash = lambda p, c=changed: "changed" if p == c else orig(p)
    todo = ra.plan(saved, ra.fingerprints())
    t = sum(mins[n] for n in todo)
    rows.append(f"| {label} | {', '.join(todo)} | {t:.0f}분 | {total - t:.0f}분 ({(total - t) / total:.0%}) |")
ra.file_hash = orig
md = "| 수정한 것 | 다시 도는 단계 | 예상 시간 | 아끼는 시간 |\n|---|---|---|---|\n" + "\n".join(rows)
(HERE / "scenarios.md").write_text(md + "\n", encoding="utf-8"); print(md)
