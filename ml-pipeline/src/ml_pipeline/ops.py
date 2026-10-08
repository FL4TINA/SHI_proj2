"""MLOps 명령: 기존 결과 등록, 품질 확인 후 배포, 이전 버전 복구, 운영 통계 기록."""
import argparse
import json
import os
from pathlib import Path


def current_context(project):
    """프로젝트의 실제 base/local 설정과 Catalog를 읽는다. 파이프라인을 다시 실행하지 않는다."""
    from kedro.framework.session import KedroSession
    from kedro.framework.startup import bootstrap_project
    # 운영 명령에도 Docker와 같은 사용 통계 비활성화 규칙을 적용한다.
    os.environ.setdefault("KEDRO_DISABLE_TELEMETRY", "1")
    bootstrap_project(project)
    session = KedroSession.create(project_path=project)
    return session, session.load_context()


def import_current(project, context):
    """이미 저장된 모델·평가·보고서를 MLflow로 가져온다. GPU 임베딩과 학습을 반복하지 않는다."""
    import mlflow
    from ml_pipeline.mlops.registry import register_bundle, log_comparison_models
    from ml_pipeline.mlops.tracking import RunRecorder, REPORT_IDS, MODEL_INPUT_IDS, dataset_path
    recorder = RunRecorder(project, context.params["mlops"], context.params, context.catalog, "import_current")
    try:
        recorder.record_setup()
        recorder.record_inputs(MODEL_INPUT_IDS)
        available = {name for name in REPORT_IDS if (path := dataset_path(context.catalog, name)) is not None and path.exists()}
        recorder.record_results(available)
        with mlflow.start_run(run_id=recorder.run_id, nested=True):
            version = register_bundle(recorder)
            models_path = dataset_path(context.catalog, "comparison_models")
            if recorder.configuration["log_comparison_models"] and models_path and models_path.is_file():
                log_comparison_models(recorder)
        recorder.finish()
        return {"run_id": recorder.run_id, "model_name": version.name, "candidate_version": version.version, "quality_passed": version.tags.get("quality.passed")}
    except Exception as error:
        recorder.finish("FAILED", error)
        raise


def main():
    """명령줄을 읽어 요청한 운영 작업만 실행한다. 배포나 복구는 해당 명령을 직접 호출해야 한다."""
    from mlflow import MlflowClient
    import mlflow
    from ml_pipeline.mlops.registry import promote, rollback
    from ml_pipeline.mlops.tracking import tracking_uri, RunRecorder
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=".")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("import-current", help="기존 결과를 등록. 학습 재실행 없음")
    sub.add_parser("status", help="현재 모델 버전과 별명")
    deploy = sub.add_parser("promote", help="성능 기준 확인 후 champion 선택")
    deploy.add_argument("--version", required=True, type=int)
    sub.add_parser("rollback", help="이전 승인 모델로 복구")
    observe = sub.add_parser("monitor", help="운영 통계 한 번을 MLflow에 기록")
    observe.add_argument("--version", required=True)
    export = sub.add_parser("export-bundle", help="기존 학습 결과를 백엔드 전달 폴더로 복사")
    export.add_argument("--output", required=True)
    export.add_argument("--version", required=True, help="meta.json에 기록할 묶음 식별자")
    export.add_argument("--samples")
    export.add_argument("--expected")
    export.add_argument("--prepare-only", action="store_true", help="공식 검증 없는 준비용 포장. 운영 교체 불가")
    receive = sub.add_parser("fetch-bundle", help="MLflow에서 같은 규격의 전달 폴더 받기")
    receive.add_argument("--model-uri", required=True)
    receive.add_argument("--output", required=True)
    validate = sub.add_parser("validate-bundle", help="전달 파일과 담당자의 샘플 10건 검증")
    validate.add_argument("--bundle", required=True)
    validate.add_argument("--samples")
    validate.add_argument("--expected")
    validate.add_argument("--require-ready", action="store_true")
    reload = sub.add_parser("reload-backend", help="검증 후 서버 모델 교체. 기본은 계획 확인만")
    reload.add_argument("--version", help="명시적으로 reload할 MLflow 등록 버전 번호")
    reload.add_argument("--bundle", required=True)
    reload.add_argument("--samples")
    reload.add_argument("--expected")
    reload.add_argument("--execute", action="store_true", help="규격·토큰·기대 결과가 준비됐을 때 실제 호출")
    coordinated = sub.add_parser("deploy-backend", help="공유 잠금 아래 모델 교체·승격·재확인·실패 복구")
    coordinated.add_argument("--bundle", required=True)
    coordinated.add_argument("--version", required=True, type=int)
    coordinated.add_argument("--execute", action="store_true", help="준비 완료 후 실제 교체와 승격 실행")
    reconcile = sub.add_parser("reconcile-deployment", help="서버·별칭을 확인해 미완료 배포 기록 정리. POST/승격 없음")
    reconcile.add_argument("--id", required=True)
    args = parser.parse_args()
    project = Path(args.project).resolve()
    os.chdir(project)
    session, context = current_context(project)
    config = context.params["mlops"]
    uri = tracking_uri(project, config)
    mlflow.set_tracking_uri(uri)
    # 파일 포장/검사는 MLflow DB를 열거나 바꾸지 않아도 할 수 있다.
    client = MlflowClient(tracking_uri=uri) if args.action in {"status", "promote", "rollback", "reconcile-deployment"} or args.action == "deploy-backend" and args.execute else None
    name = config["registered_model"]
    try:
        if args.action == "import-current":
            result = import_current(project, context)
        elif args.action == "status":
            result = {"name": name, "aliases": client.get_registered_model(name).aliases}
        elif args.action == "promote":
            from ml_pipeline.mlops.deployment import deployment_lock
            with deployment_lock(project / config["deployment"]["lock_dir"], uri, name):
                result = promote(client, name, args.version, config["promotion"])
        elif args.action == "rollback":
            from ml_pipeline.mlops.deployment import deployment_lock
            with deployment_lock(project / config["deployment"]["lock_dir"], uri, name):
                result = rollback(client, name)
        elif args.action == "export-bundle":
            from ml_pipeline.mlops.handoff import export_bundle
            from ml_pipeline.mlops.tracking import dataset_path
            paths = {key: dataset_path(context.catalog, dataset) for key, dataset in {
                "cache": "cache_entries", "vectors": "cache_vectors", "verifier": "verifier_model", "metadata": "verifier_metadata"}.items()}
            metrics = context.catalog.load("test_metrics")
            if config.get("data_origin") == "synthetic_demo":
                metrics = {**metrics, "is_demo_data": True}
            result = export_bundle(paths, context.catalog.load("thresholds"), metrics, config["promotion"],
                                   args.output, args.version, serving_policy=config["serving"],
                                   samples=args.samples or config["handoff"]["samples"].get("path"),
                                   expected=args.expected or config["handoff"]["samples"].get("expected"),
                                   require_samples=not args.prepare_only, tolerance=config["handoff"]["samples"]["tolerance"])
        elif args.action == "fetch-bundle":
            from ml_pipeline.mlops.handoff import fetch_bundle
            result = fetch_bundle(args.model_uri, args.output)
        elif args.action == "validate-bundle":
            from ml_pipeline.mlops.handoff import validate_bundle, validate_samples
            result = validate_bundle(args.bundle, require_ready=args.require_ready, check_environment=args.require_ready)
            sample_config = config["handoff"]["samples"]
            if args.samples or args.expected or args.require_ready:
                result["samples"] = validate_samples(args.bundle, args.samples, args.expected,
                                                       count=sample_config["count"], tolerance=sample_config["tolerance"])
                if not result["samples"]["passed"]:
                    raise ValueError("담당자의 기대 결과와 다릅니다. 교체할 수 없습니다.")
            else:
                result["samples"] = {"status": "pending", "passed": False}
        elif args.action == "reload-backend":
            from ml_pipeline.mlops.backend_link import reload_backend
            result = reload_backend(args.bundle, config["handoff"], args.samples, args.expected, args.execute, version=args.version)
        elif args.action == "deploy-backend":
            from ml_pipeline.mlops.deployment import deploy_backend
            result = deploy_backend(args.bundle, config["handoff"], config["promotion"], client, name, args.version,
                                    project / config["deployment"]["lock_dir"], uri, execute=args.execute)
        elif args.action == "reconcile-deployment":
            from ml_pipeline.mlops.deployment import reconcile_deployment
            result = reconcile_deployment(args.id, config["handoff"], client, name,
                                          project / config["deployment"]["lock_dir"], uri)
        else:
            from ml_pipeline.mlops.monitoring import InferenceMonitor
            result = InferenceMonitor(project / "data/09_tracking/inference.sqlite").summarize(args.version)
            recorder = RunRecorder(project, config, context.params, context.catalog, "monitoring")
            try:
                recorder.log_metrics(result, "serving")
                recorder.record_json("monitoring.json", result)
                recorder.finish()
            except Exception as error:
                recorder.finish("FAILED", error)
                raise
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        session.close()


if __name__ == "__main__":
    main()
