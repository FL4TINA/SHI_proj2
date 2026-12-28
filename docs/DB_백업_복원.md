# DB 백업과 복원 (2026-10-19)

프로젝트를 마치고 Docker 데이터를 지우기 전에 DB 두 개와 프론트엔드를 백업했다.
나중에 GitHub에서 저장소를 받아 다시 실행할 때, 이 문서대로 하면 **발표·시연 때의 대화·판정·비용 기록을 그대로 되살릴 수 있다.**

---

## 1. 백업 파일

DB 백업은 **저장소 안 `backup\db_20261019\`**에 있다 (비공개 저장소라 함께 커밋, 2026-10-19). GitHub에서 받으면 같이 온다.
대화 원문·AI 답장·시연 계정의 비밀번호 해시가 들어 있으니 **저장소를 공개로 바꾸기 전에는 이 폴더를 지운다.**
처음 백업한 곳(저장소 밖 `C:\Users\samsung\SHI_proj2\db_backup_20261019\`)에도 같은 파일과 프론트엔드 백업이 남아 있다 (이 PC에만).

| 파일 | 내용 | 행 수 |
|---|---|---|
| `k8s_semcache.sql` | **쿠버네티스 DB** (발표·시연 기록) | 대화 75 · 메시지 365 · 판정 195 · 피드백 158 · 로그 797 · 고객 2 |
| `compose_semcache.sql` | 개발용 compose DB | 대화 23 · 메시지 64 · 판정 24 · 피드백 23 · 로그 110 · 고객 2 |
| (저장소 밖에만) `frontend_source_e161e6b\`, `frontend_full_source_e161e6b.zip`, `frontend_dist_build.zip` | 프론트엔드 백업. 파일 5개를 저장소에 되살려 커밋했으므로(`3f14214`) 이제 없어도 된다 | — |

- 백업 방식: `pg_dump --no-owner` (표 정의 + 데이터 + 번호 이어 붙이기 값). 스키마 `app`을 통째로 만든다
- 백업 시점의 코드: 브랜치 `New_Model` (커밋 `a87fb13`). 표 구조가 이 코드와 맞는다 (`customers` 표, `conversations.customer_id` 포함)
- 복원 확인 (2026-10-19): 빈 DB에 넣어 보니 행 수가 같고, 다음 대화 번호가 76부터 이어지고, 한글이 깨지지 않음

**어느 파일을 쓸까**: 발표 때 기록을 되살리려면 `k8s_semcache.sql`. 개발 PC의 예전 기록이 필요하면 `compose_semcache.sql`. 둘 다 같은 구조라 어느 DB(compose·쿠버네티스)에든 넣을 수 있다.

---

## 2. 복원의 핵심 규칙

**백엔드를 켜기 전에, 빈 DB에 넣는다.**

백엔드는 켜질 때 표를 만들고 시연 계정을 넣는다. 그 뒤에 백업을 넣으면 "이미 있음" 오류가 난다.
이미 백엔드를 켰다면 복원 전에 `app` 스키마를 지운다 (그 DB의 기존 기록은 사라진다):
```sql
DROP SCHEMA IF EXISTS app CASCADE;
```

명령은 모두 **Windows PowerShell, 저장소 루트**에서 실행한다.
백업 파일은 파이프(`Get-Content … |`)로 넘기지 않고 **컨테이너 안에 복사한 뒤** `psql -f`로 읽게 한다 (PowerShell 파이프는 한글 인코딩을 바꿀 수 있다).

---

## 3. 프론트엔드 파일 5개 (되살림 완료)

커밋 `8140cab`에서 프론트엔드 파일 5개가 지워졌다가 **커밋 `3f14214`에서 되살렸다.** 그 뒤 커밋을 받으면 이 단계는 필요 없다.
혹시 다시 빠져 있으면(`frontend\index.html`이 없으면) 아래처럼 되살린다.
`frontend_source_e161e6b\`의 파일을 `frontend\`에 넣거나, Git에서 바로 꺼낸다:
```bash
git checkout e161e6b -- frontend/index.html frontend/package.json frontend/package-lock.json frontend/vite.config.js frontend/nginx.conf
```
(되살린 뒤 커밋해 두면 다음부터는 이 단계가 필요 없다)

---

## 4. 개발용 compose DB에 복원

```bash
docker compose up -d postgres
```
```bash
docker compose exec postgres psql -U semcache -d semcache -c "DROP SCHEMA IF EXISTS app CASCADE;"
```
```bash
docker compose cp backup\db_20261019\k8s_semcache.sql postgres:/tmp/restore.sql
```
```bash
docker compose exec postgres psql -U semcache -d semcache -v ON_ERROR_STOP=1 -q -f /tmp/restore.sql
```
확인 (대화 75 · 메시지 365 · 판정 195 · 고객 2가 나오면 성공):
```bash
docker compose exec postgres psql -U semcache -d semcache -c "select (select count(*) from app.conversations) 대화, (select count(*) from app.messages) 메시지, (select count(*) from app.decisions) 판정, (select count(*) from app.customers) 고객;"
```
그 다음 개발 서버(백엔드·프론트엔드)를 켠다 (`PROGRESS.md` 1장 B).

---

## 5. 쿠버네티스 DB에 복원

처음 배포할 때 **DB(postgres)만 먼저** 올리고, 복원한 뒤에 백엔드·화면을 올린다.

```bash
docker compose build backend frontend
```
```bash
kubectl apply -f k8s/namespace.yaml -f k8s/configmap.yaml
```
```bash
powershell -ExecutionPolicy Bypass -File k8s\make-secret.ps1
```
```bash
kubectl apply -f k8s/postgres.yaml
```
```bash
kubectl -n semcache rollout status statefulset/postgres
```
복원:
```bash
kubectl -n semcache cp backup\db_20261019\k8s_semcache.sql postgres-0:/tmp/restore.sql
```
```bash
kubectl -n semcache exec postgres-0 -- psql -U semcache -d semcache -v ON_ERROR_STOP=1 -q -f /tmp/restore.sql
```
확인:
```bash
kubectl -n semcache exec postgres-0 -- psql -U semcache -d semcache -c "select (select count(*) from app.conversations) 대화, (select count(*) from app.messages) 메시지, (select count(*) from app.decisions) 판정;"
```
그 다음 백엔드·화면을 올린다:
```bash
kubectl apply -f k8s/backend.yaml -f k8s/frontend.yaml
```

이미 쿠버네티스 전체를 올려 둔 상태라면, 백엔드를 잠시 0개로 줄이고 스키마를 지운 뒤 위 복원을 하고 다시 1개로 늘린다:
```bash
kubectl -n semcache scale deployment/backend --replicas=0
```
```bash
kubectl -n semcache exec postgres-0 -- psql -U semcache -d semcache -c "DROP SCHEMA IF EXISTS app CASCADE;"
```
(복원 후)
```bash
kubectl -n semcache scale deployment/backend --replicas=1
```

---

## 6. 복원 뒤 알아 둘 점

- **시연 계정**: 백업에 이미 들어 있다 (`demo1@tocr.kr`, `demo2@tocr.kr`, 비밀번호 `demo1234`). 백엔드가 켜질 때 같은 이메일이 있으면 다시 넣지 않는다
- **고객 화면의 지난 대화 열기**: 대화 토큰은 `.env`의 `PUBLIC_TOKEN_SECRET`으로 만든다. **예전과 같은 값을 쓰면** 브라우저에 남아 있던 대화가 그대로 열리고, 값이 달라도 로그인해서 "내 문의 기록"으로 열면 새 토큰을 받아서 열린다
- **대시보드 비용·절감률**: 백업의 판정 기록으로 그대로 다시 계산된다 (오늘 비용은 복원한 날 기준 0원)
- **코드 버전**: 나중에 표 구조를 바꾼 코드로 실행하면 서버가 시작할 때 빠진 칸을 알려 주며 멈춘다. 그때는 `backend/README.md` "DB 변경 기록"의 SQL을 복원 뒤에 실행한다
- **모델·`.env`는 따로**: DB 백업에는 모델 파일과 비밀 값이 없다. `PROGRESS.md` 1장의 "Git에 없는 파일 3가지"를 함께 준비한다
