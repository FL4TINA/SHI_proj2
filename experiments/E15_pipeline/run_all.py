"""E15 파이프라인 실행기: 바뀐 단계와 그 뒤 단계만 다시 돌린다 (운영 코드는 그대로 호출).

단계마다 '지문'(그 단계 코드·입력 파일 내용의 해시 + 앞 단계 지문)을 .stamps.json에 기록한다.
지문이 저장된 값과 같으면 건너뛰고, 다르면 실행한다. 앞 단계가 다시 돌면 뒤 단계 지문도 바뀌어 함께 다시 돈다.

사용:
  python experiments/E15_pipeline/run_all.py --init      # 지금 상태를 '최신'으로 기록 (방금 전체를 돌렸을 때)
  python experiments/E15_pipeline/run_all.py --dry-run   # 무엇을 다시 돌릴지만 보기
  python experiments/E15_pipeline/run_all.py             # 필요한 단계만 실행
  python experiments/E15_pipeline/run_all.py --force verifier   # 특정 단계부터 강제로
"""
import argparse, hashlib, json, subprocess, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
STAMPS = Path(__file__).resolve().parent / ".stamps.json"
PY = ROOT / ".venv" / "Scripts" / "python.exe"
# (단계, 실행 인자, 지문에 넣을 파일, 앞 단계, 최근 실행 시간(분, 10/8 로그 기준))
STEPS = [
    ("prepare",        ["prepare.py"],                         ["prepare.py"],                                   [],                          5.7),
    ("label_clean",    ["label_clean.py"],                     ["label_clean.py"],                               ["prepare"],                 0.2),
    ("semantic_cache", ["semantic_cache.py"],                  ["semantic_cache.py"],                            ["label_clean"],             14.0),
    ("fix_templates",  ["fix_templates.py", "--label", "intent_clean"], ["fix_templates.py", "data/template_fixes.csv"], ["semantic_cache"], 0.1),
    ("verifier",       ["verifier.py"],                        ["verifier.py"],                                  ["fix_templates"],           4.2),
    ("model_compare",  ["model_compare.py"],                   ["model_compare.py"],                             ["verifier"],                1.2),
    ("eda",            ["eda.py"],                             ["eda.py"],                                       ["verifier"],                0.5),
    ("viz",            ["viz.py"],                             ["viz.py"],                                       ["model_compare", "eda"],    0.1),
    ("feature_select", ["feature_select.py"],                  ["feature_select.py"],                            ["verifier"],                3.1),
    ("validate_prep",  ["validate_prep.py"],                   ["validate_prep.py"],                             ["fix_templates"],           7.0),
]


def file_hash(p):
    return hashlib.md5((ROOT / p).read_bytes()).hexdigest()


def fingerprints():
    fp = {}
    for name, _, files, deps, _ in STEPS:
        h = hashlib.md5()
        for f in files:
            h.update(file_hash(f).encode())
        for d in deps:
            h.update(fp[d].encode())
        fp[name] = h.hexdigest()
    return fp


def plan(saved, fp, force=None):
    todo, forced = [], False
    for name, *_ in STEPS:
        forced = forced or name == force
        if forced or saved.get(name) != fp[name]:
            todo.append(name)
    return todo


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--init", action="store_true"); ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--force")
    a = ap.parse_args()
    fp = fingerprints()
    saved = json.loads(STAMPS.read_text(encoding="utf-8")) if STAMPS.exists() else {}
    if a.init:
        STAMPS.write_text(json.dumps(fp, indent=1), encoding="utf-8"); print("현재 상태를 최신으로 기록했습니다."); return
    todo = plan(saved, fp, a.force)
    mins = {n: m for n, *_, m in STEPS}
    print(f"다시 돌릴 단계: {', '.join(todo) or '없음'} (예상 {sum(mins[n] for n in todo):.0f}분, 전체 {sum(mins.values()):.0f}분)")
    if a.dry_run:
        return
    for name, args, *_ in STEPS:
        if name not in todo:
            continue
        t = time.time(); print(f"===== {name}", flush=True)
        r = subprocess.run([str(PY), "-X", "utf8", *args], cwd=ROOT)
        if r.returncode:
            print(f"[실패] {name}"); sys.exit(1)
        saved[name] = fp[name]; STAMPS.write_text(json.dumps(saved, indent=1), encoding="utf-8")
        print(f"  {name} {time.time() - t:.0f}초")


if __name__ == "__main__":
    main()
