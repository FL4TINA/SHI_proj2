"""기존 실행 명령·import 연결. 실제 작업 코드는 jobs/training.py에 있다."""
if __name__ == "__main__":
    from ml_pipeline.jobs.training import main
    main()
else:
    import sys
    from .jobs import training as _implementation
    sys.modules[__name__] = _implementation
