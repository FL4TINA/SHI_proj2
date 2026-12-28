# 쿠버네티스 (Docker Desktop, B4)

F7에서 만든 이미지 두 개(`semcache-backend:local`, `semcache-frontend:local`)를 Docker Desktop 쿠버네티스에 올린다.
명령은 모두 **Windows PowerShell, 저장소 루트**에서 실행한다.

```
브라우저 http://localhost ──▶ Service frontend (LoadBalancer) ──▶ 파드 frontend (nginx)
                                                                   └─ /api ──▶ Service backend ──▶ 파드 backend (모델 포함)
파이프라인 담당 http://localhost:30801 ──▶ Service backend-admin (NodePort) ─┘   ├─ Service postgres ──▶ 파드 postgres-0 (PVC)
                                                                                   └─ 모델 폴더 (PC 폴더를 읽기 전용 연결)
```

| 파일 | 내용 |
|---|---|
| `namespace.yaml` | `semcache` 네임스페이스 |
| `configmap.yaml` | 비밀이 아닌 설정 (LLM 모델·단가, MODEL_SOURCE·MODEL_VERSION, DB 주소) |
| `make-secret.ps1` | `.env`에서 비밀 값 6개(OPENAI_API_KEY, POSTGRES_PASSWORD, MODEL_ADMIN_TOKEN, SITE_USER, SITE_PASSWORD, PUBLIC_TOKEN_SECRET)를 읽어 Secret을 만든다. 파일로 남기지 않는다 |
| `postgres.yaml` | StatefulSet + PVC 2Gi + Service |
| `backend.yaml` | Deployment(1개) + Service `backend` + NodePort `backend-admin`(30801). DB 기다리기(init 컨테이너), startup/readiness/liveness 확인, 메모리 2.5~3.5Gi |
| `frontend.yaml` | Deployment + Service `frontend`(LoadBalancer → http://localhost) |

## 준비

1. Docker Desktop → Settings → Kubernetes → **Enable Kubernetes**, 클러스터 종류 **Kubeadm** (이 PC에서 빌드한 이미지를 그대로 쓴다. kind를 고르면 이미지를 따로 넣어야 한다) → Apply & restart
   ```bash
   kubectl config current-context
   ```
   `docker-desktop`이 나오면 준비 완료.
2. **메모리**: Docker에 할당된 메모리가 약 8GB라면 다른 것을 끄고 시작한다. 백엔드 파드가 모델로 2~3GB, 쿠버네티스 자체가 약 1GB를 쓴다.
   - compose의 backend·frontend: `docker compose stop backend frontend` (frontend는 포트 80도 겹친다)
   - dev container의 uvicorn (`Ctrl+C`), 쓰지 않으면 ML 파이프라인 (`ml-pipeline`에서 `docker compose --profile workbench down`)
3. **이미지**: F7과 같다. 코드를 바꿨으면 다시 빌드한다
   ```bash
   docker compose build backend frontend
   ```
4. **모델 폴더 경로**: `backend.yaml`의 `hostPath`가 `C:\Users\samsung\SHI_proj2\SHI_proj2\ml-pipeline\data\10_delivery`를 가리킨다 (Docker Desktop은 C: 드라이브를 `/run/desktop/mnt/host/c`로 보여 준다). 저장소가 다른 위치면 이 줄을 바꾼다.

## 적용 (처음 한 번)

```bash
kubectl apply -f k8s/namespace.yaml -f k8s/configmap.yaml
```
```bash
powershell -ExecutionPolicy Bypass -File k8s\make-secret.ps1
```
```bash
kubectl apply -f k8s/postgres.yaml -f k8s/backend.yaml -f k8s/frontend.yaml
```

## 확인

```bash
kubectl -n semcache get pods
```
세 파드가 `1/1 Running`이면 준비 완료. backend는 모델 로딩·샘플 검증 때문에 약 30초 뒤에 `1/1`이 된다 (그동안 `0/1 Running`은 정상).

```bash
kubectl -n semcache rollout status deployment/backend
```
```bash
kubectl -n semcache logs deployment/backend --tail 30
```

- 화면: http://localhost
- 백엔드 관리용: http://localhost:30801/readyz, http://localhost:30801/docs
- 쿠버네티스 안의 DB는 **새 DB**다. compose DB의 기록은 보이지 않는다.

## 자주 쓰는 명령

| 할 일 | 명령 |
|---|---|
| 코드를 바꾼 뒤 다시 배포 | `docker compose build backend` → `kubectl -n semcache rollout restart deployment/backend` (새 파드가 준비된 뒤 옛 파드를 끈다, 끊김 없음) |
| 화면 다시 배포 | `docker compose build frontend` → `kubectl -n semcache rollout restart deployment/frontend` |
| 설정(configmap) 바꾸기 | `kubectl apply -f k8s/configmap.yaml` → `kubectl -n semcache rollout restart deployment/backend` |
| `.env` 비밀 값 바꾸기 | `make-secret.ps1` 다시 실행 → `rollout restart deployment/backend` (접속 비밀번호 `SITE_USER`·`SITE_PASSWORD`면 `deployment/frontend`) |
| 하루 AI 비용 한도 바꾸기 | `configmap.yaml`의 `LLM_DAILY_BUDGET_KRW` → `kubectl apply -f k8s/configmap.yaml` → `rollout restart deployment/backend` |
| 모델 교체 (파이프라인 담당) | 새 전달 폴더를 `ml-pipeline/data/10_delivery/<버전>/`에 넣고 아래 curl (토큰은 `.env`의 `MODEL_ADMIN_TOKEN`) |
| 잠시 끄기 (DB 기록은 남음) | `kubectl -n semcache scale deployment/backend deployment/frontend statefulset/postgres --replicas=0` (다시 켤 때 `--replicas=1`) |
| 모두 지우기 (**DB 기록도 지워짐**) | `kubectl delete namespace semcache` |

모델 교체 (같은 인코더 조건이면 약 2초, 실패하면 기존 모델 유지):
```bash
curl -X POST http://localhost:30801/admin/reload -H "Authorization: Bearer <MODEL_ADMIN_TOKEN>" -H "Content-Type: application/json" -d "{\"version\": \"full-source-split-20261014-precision95-maxcoverage-v1\"}"
```
- 이미지에 설치된 판정 패키지(지금 1.1.0)로 읽을 수 있는 폴더만 바꿀 수 있다. 패키지가 다른 모델은 이미지를 다시 빌드한다 (`backend/README.md` "되돌리기").
- 파드를 다시 시작하면 configmap의 `MODEL_VERSION`을 다시 읽는다. 교체한 버전을 계속 쓰려면 configmap의 `MODEL_VERSION`도 바꾼다.
- 백엔드가 1개라서 교체도 한 곳에서만 일어난다. 2개 이상으로 늘리면 `/admin/reload`가 파드 하나만 바꾸므로 교체 방법을 다시 정해야 한다.

## 문제 해결

| 증상 | 확인 |
|---|---|
| backend가 `0/1`에서 오래 머묾 | `kubectl -n semcache logs deployment/backend`. 모델 폴더 경로(`hostPath`)가 틀리면 파드가 `ContainerCreating`에서 멈추고 `kubectl -n semcache describe pod -l app=backend`에 경로 오류가 보인다 |
| backend가 `OOMKilled`로 재시작 | 메모리 부족. 다른 컨테이너를 끄거나 `backend.yaml`의 `limits.memory`를 늘린다 |
| backend가 `Init:0/1`에서 머묾 | DB를 기다리는 중. `kubectl -n semcache get pods`에서 `postgres-0` 상태 확인 |
| http://localhost가 안 열림 | compose의 frontend가 80번을 쓰고 있는지: `docker compose ps` |
| `SchemaMismatchError` | 코드에 새 DB 칸이 생겼다. `backend/README.md` "DB 변경 기록"의 SQL을 `kubectl -n semcache exec -it postgres-0 -- psql -U semcache -d semcache -c "..."`로 실행 |
| `ErrImageNeverPull`·`ImagePullBackOff` | 이미지가 없다. `docker compose build backend frontend`. 클러스터 종류가 kind면 Kubeadm으로 바꾸거나 이미지를 넣어야 한다 |
