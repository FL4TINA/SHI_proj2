"""실제 CUDA 다운로드 없이 설치 환경 재사용·갱신·실패 처리와 Windows 시작 흐름 검사."""

import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parents[1]
PWSH = os.environ.get("SHI_TEST_PWSH") or shutil.which("pwsh")

# Docker가 처리하는 상태를 파일에 기록한다. 네트워크/사용자 Docker에는 접속하지 않는다.
FAKE_DOCKER = r'''
import json,os,pathlib,sys,time
p=pathlib.Path(os.environ['SHI_RUNTIME_TEST_STATE']); s=json.loads(p.read_text()); a=sys.argv[1:]
s['calls'].append(a)
def finish(code=0,text=''):
 p.write_text(json.dumps(s)); print(text,end=''); sys.exit(code)
if a[0]=='info':
 if s.get('slow_info'):time.sleep(10)
 if s.get('fail_info'):finish(1,'Docker engine unavailable')
 finish(text='linux')
if a[0]=='compose':
 if 'config' in a:finish(text=json.dumps(s['config']) if '--format' in a else '')
 if a[1]=='ps':finish()
 if a[1]=='port':finish(text='127.0.0.1:'+str(s['config']['services'][a[2]]['ports'][0]['published']))
 finish()
if a[:2]==['image','inspect']:
 name=a[-1]
 if name not in s['images']:finish(1)
 finish(text=json.dumps(s['images'][name]) if '--format' in a else '{}')
if a[0]=='run':finish(1 if s.get('reject_import') else 0)
if a[0]=='build':
 if s.get('fail_build'):finish(1)
 vals={a[i+1].split('=',1)[0]:a[i+1].split('=',1)[1] for i,x in enumerate(a) if x=='--build-arg'}
 kind=vals.get('RUNTIME_KIND',a[a.index('--target')+1] if '--target' in a else '')
 if kind=='training-update':kind='training'
 labels={'io.shi.runtime.kind':kind,'io.shi.runtime.lock':vals['RUNTIME_LOCK'],'io.shi.runtime.recipe':vals['RUNTIME_RECIPE']}
 if kind=='training':
  for key,suffix in [('TORCH_VERSION','torch'),('TORCH_INDEX_URL','index'),('CUDA_REQUIRED','cuda')]:labels['io.shi.runtime.'+suffix]=vals[key]
 s['images'][a[a.index('-t')+1]]=labels;finish()
finish(1)
'''


class TestRuntimeImages(unittest.TestCase):
    def setUp(self):
        """매 검사마다 별도 작은 프로젝트와 가짜 Docker 상태를 만든다."""
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        for name in ("scripts/build-runtime.py", "scripts/Build-Runtime.ps1", "scripts/Deploy-MLOps.ps1", "scripts/start-workbench.sh",
                     "docker/Dockerfile.runtime", "requirements/requirements-web.lock.txt",
                     "requirements/requirements-training.lock.txt"):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(PROJECT / name, target)
        self.state_path = self.root / "state.json"
        services = {}
        for job, image, runtime, cuda in (("viz", "app:web", "runtime:web", None),
                                         ("ml-pipeline", "app:gpu", "runtime:gpu", "1"),
                                         ("ml-pipeline-cpu", "app:cpu", "runtime:cpu", "0")):
            args = {"WEB_RUNTIME_IMAGE": "runtime:web"}
            if cuda is not None:
                args.update(TRAINING_RUNTIME_IMAGE=runtime, TORCH_VERSION="2.11.0",
                            TORCH_INDEX_URL="https://download.pytorch.org/whl/" + ("cu126" if cuda == "1" else "cpu"),
                            CUDA_REQUIRED=cuda)
            services[job] = {"image": image, "build": {"args": args}}
        for i, service in enumerate(("viz", "editor", "mlflow")):
            services.setdefault(service, {})["ports"] = [{"published": str(33970 + i), "target": 4141, "host_ip": "127.0.0.1"}]
        self.state_path.write_text(json.dumps({"calls": [], "images": {}, "config": {"services": services}}))
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "docker"
        fake.write_text("#!" + sys.executable + "\n" + FAKE_DOCKER)
        fake.chmod(0o755)
        self.env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
                        SHI_RUNTIME_TEST_STATE=str(self.state_path), DOTNET_SYSTEM_GLOBALIZATION_INVARIANT="1")

    def state(self, **changes):
        state = json.loads(self.state_path.read_text())
        if changes:
            state.update(changes)
            self.state_path.write_text(json.dumps(state))
        return state

    def run_builder(self, *args, powershell=False, deploy=False):
        """실제 배포 도구를 실행하되 docker 실행 파일만 임시 가짜로 교체한다."""
        if powershell:
            if not PWSH:
                self.skipTest("PowerShell not available; Python runtime orchestration still tested")
            script = "Deploy-MLOps.ps1" if deploy else "Build-Runtime.ps1"
            command = [PWSH, "-NoProfile", "-File", str(self.root / "scripts" / script), *args]
        else:
            command = [sys.executable, str(self.root / "scripts/build-runtime.py"), *args]
        return subprocess.run(command, env=self.env, capture_output=True, text=True, timeout=40)

    def test_first_install_then_update_skips_dependency_build(self):
        for powershell in (False, True) if PWSH else (False,):
            with self.subTest(powershell=powershell):
                self.state(images={}, calls=[])
                flag = "-Ensure" if powershell else "--ensure"
                first = self.run_builder(flag, powershell=powershell)
                self.assertEqual(first.returncode, 0, first.stderr)
                self.assertEqual(len([c for c in self.state()["calls"] if c[0] == "build"]), 2)
                self.state(calls=[])
                second = self.run_builder(flag, powershell=powershell)
                self.assertEqual(second.returncode, 0, second.stderr)
                self.assertIn("ENV REUSED", second.stdout)
                self.assertFalse(any(c[0] in ("build", "run", "pull") for c in self.state()["calls"]))

    def test_existing_cuda_is_imported_and_wrong_environment_is_rejected(self):
        for powershell in (False, True) if PWSH else (False,):
            with self.subTest(powershell=powershell):
                self.state(images={"app:web": {}, "app:gpu": {}}, calls=[], reject_import=False)
                flag = "-Ensure" if powershell else "--ensure"
                first = self.run_builder(flag, powershell=powershell)
                self.assertEqual(first.returncode, 0, first.stderr)
                self.assertEqual(len([c for c in self.state()["calls"] if "docker/Dockerfile.runtime-import" in c]), 2)
                self.assertFalse(any("docker/Dockerfile.runtime" in c for c in self.state()["calls"]))
                self.state(images={"app:web": {}, "app:gpu": {}}, calls=[], reject_import=True)
                rejected = self.run_builder(flag, powershell=powershell)
                self.assertEqual(rejected.returncode, 0, rejected.stderr)
                self.assertEqual(len([c for c in self.state()["calls"] if "docker/Dockerfile.runtime" in c]), 2)

    @unittest.skipUnless(PWSH, "PowerShell unavailable")
    def test_all_powershell_scripts_parse_before_any_docker_action(self):
        """실제 PowerShell 파서로 전체 스크립트를 읽는다. Docker 작업은 실행하지 않는다."""
        folder=str(PROJECT/"scripts").replace("'", "''")
        script="""$failed=@(); Get-ChildItem -LiteralPath '__SCRIPTS__' -Filter *.ps1 | ForEach-Object {
            $parseTokens=$null; $parseErrors=$null;
            [System.Management.Automation.Language.Parser]::ParseFile($_.FullName,[ref]$parseTokens,[ref]$parseErrors) | Out-Null;
            if ($parseErrors.Count -gt 0) { $failed += $parseErrors }
        }; if ($failed.Count -gt 0) { $failed | Format-List; exit 1 }; Write-Output 'POWERSHELL SYNTAX OK'""".replace("__SCRIPTS__",folder)
        result=subprocess.run([PWSH,"-NoLogo","-NoProfile","-Command",script],env=self.env,capture_output=True,text=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn("POWERSHELL SYNTAX OK",result.stdout)

    def test_powershell_colons_do_not_turn_plain_variables_into_drive_references(self):
        """Windows가 없어도 전체 실행 스크립트의 잘못된 변수·콜론 표기를 잡는다."""
        scopes={"env","script","global","local","private","using","function","variable","alias"}
        for path in (PROJECT/"scripts").glob("*.ps1"):
            text=path.read_text()
            for match in re.finditer(r"(?<!`)\$([A-Za-z_]\w*):",text):
                with self.subTest(file=path.name,variable=match.group(0)):
                    self.assertIn(match.group(1).lower(),scopes,
                                  "일반 변수 뒤 콜론은 ${name}: 형식으로 구분해야 한다.")

    def test_explicit_prepare_skips_all_builds_when_environment_is_unchanged(self):
        self.assertEqual(self.run_builder().returncode,0)
        self.state(calls=[])
        result=self.run_builder()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse(any(call[0] in ("build","run","pull") for call in self.state()["calls"]))

    def test_missing_runtime_reuses_explicit_old_gpu_tag_without_installation(self):
        for powershell in (False,True) if PWSH else (False,):
            with self.subTest(powershell=powershell):
                self.state(images={"app:web":{},"app:0.9.1-gpu":{}},calls=[],reject_import=False)
                flags=["-ReuseOnly","-TrainingSourceImage","app:0.9.1-gpu"] if powershell else ["--reuse-only","--training-source-image","app:0.9.1-gpu"]
                result=self.run_builder(*flags,powershell=powershell)
                self.assertEqual(result.returncode,0,result.stderr)
                calls=self.state()["calls"]
                imports=[call for call in calls if "docker/Dockerfile.runtime-import" in call]
                self.assertEqual(len(imports),2)
                self.assertTrue(any("EXISTING_IMAGE=app:0.9.1-gpu" in call for call in imports))
                self.assertTrue(all("--pull=false" in call and "none" in call for call in imports))
                self.assertTrue(all("--pull=never" in call and "none" in call for call in calls if call[0]=="run"))
                self.assertFalse(any(call[0]=="pull" or "docker/Dockerfile.runtime" in call for call in calls))
                self.state(images={"app:web":{},"app:0.9.1-gpu":{}},calls=[],reject_import=True)
                failed=self.run_builder(*flags,powershell=powershell)
                self.assertNotEqual(failed.returncode,0)
                self.assertIn("Cannot reuse",failed.stderr)
                self.assertFalse(any(call[0] in ("build","pull") for call in self.state()["calls"]))

    def test_missing_web_runtime_reports_web_only_repair(self):
        for powershell in (False,True) if PWSH else (False,):
            self.state(images={},calls=[])
            result=self.run_builder("-CheckOnly" if powershell else "--check-only",powershell=powershell)
            self.assertNotEqual(result.returncode,0)
            self.assertIn("-WebOnly" if powershell else "--web-only",result.stderr)
            self.assertFalse(any(call[0] in ("build","run","pull") for call in self.state()["calls"]))

    def test_changed_lock_requires_explicit_update_and_then_reuses(self):
        self.assertEqual(self.run_builder("--ensure").returncode, 0)
        lock = self.root / "requirements/requirements-training.lock.txt"
        lock.write_text(lock.read_text() + "\n# updated dependency list\n")
        self.state(calls=[])
        for powershell in (False, True) if PWSH else (False,):
            result = self.run_builder("-Ensure" if powershell else "--ensure", powershell=powershell)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Environment changed", result.stderr)
        self.assertFalse(any(c[0] in ("build", "pull", "run") for c in self.state()["calls"]))
        self.state(calls=[])
        update = self.run_builder()
        self.assertEqual(update.returncode, 0, update.stderr)
        self.assertIn('CUDA REUSED', update.stdout)
        self.assertTrue(any('training-update' in c for c in self.state()['calls']))
        self.assertEqual(self.run_builder("--ensure").returncode, 0)

    def test_cpu_and_web_only_never_build_cuda_and_build_failure_propagates(self):
        for powershell in (False, True) if PWSH else (False,):
            with self.subTest(powershell=powershell):
                self.state(images={}, calls=[], fail_build=False)
                result = self.run_builder("-Cpu" if powershell else "--cpu", powershell=powershell)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("runtime:cpu", self.state()["images"])
                self.assertNotIn("runtime:gpu", self.state()["images"])
                self.state(images={}, calls=[])
                result = self.run_builder("-WebOnly" if powershell else "--web-only", powershell=powershell)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(set(self.state()["images"]), {"runtime:web"})
                self.state(images={}, calls=[], fail_build=True)
                self.assertNotEqual(self.run_builder(powershell=powershell).returncode, 0)

    def test_cuda_change_requires_explicit_install_and_reuses_afterward(self):
        """CUDA wheel 주소 변경은 조용히 설치하지 않고, 명시적 갱신 때 설치 경로를 선택한다."""
        for powershell in (False, True) if PWSH else (False,):
            with self.subTest(powershell=powershell):
                state = self.state(images={}, calls=[])
                state['config']['services']['ml-pipeline']['build']['args']['TORCH_INDEX_URL'] = 'https://download.pytorch.org/whl/cu126'
                self.state_path.write_text(json.dumps(state))
                flag = '-Ensure' if powershell else '--ensure'
                self.assertEqual(self.run_builder(flag, powershell=powershell).returncode, 0)
                state = self.state(calls=[])
                state['config']['services']['ml-pipeline']['build']['args']['TORCH_INDEX_URL'] = 'https://download.pytorch.org/whl/cu128'
                self.state_path.write_text(json.dumps(state))
                self.assertNotEqual(self.run_builder(flag, powershell=powershell).returncode, 0)
                self.assertFalse(any(c[0] == 'build' for c in self.state()['calls']))
                updated = self.run_builder(powershell=powershell)
                self.assertEqual(updated.returncode, 0, updated.stderr)
                calls = self.state()['calls']
                self.assertTrue(any(c[0] == 'build' and 'training' in c for c in calls))
                self.assertFalse(any('training-update' in c for c in calls))
                self.assertEqual(self.run_builder(flag, powershell=powershell).returncode, 0)

    def test_linux_start_defaults_to_cpu_and_gpu_is_explicit(self):
        for option, job, worker, stopped, runtime in (
            (None, "ml-pipeline-cpu", "worker-cpu", "worker", "runtime:cpu"),
            ("--gpu", "ml-pipeline", "worker", "worker-cpu", "runtime:gpu"),
        ):
            with self.subTest(option=option):
                self.state(images={}, calls=[])
                command = ["bash", str(self.root / "scripts/start-workbench.sh")]
                if option:
                    command.append(option)
                prepare = self.run_builder(*([] if option == "--gpu" else ["--cpu"]))
                self.assertEqual(prepare.returncode, 0, prepare.stderr)
                self.state(calls=[])
                result = subprocess.run(command, env=self.env, capture_output=True, text=True, timeout=40)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                calls = self.state()["calls"]
                self.assertIn(["compose", "build", "mlflow", "viz", "editor", job], calls)
                self.assertIn(["compose", "stop", stopped], calls)
                self.assertTrue(any(c[:2] == ["compose", "up"] and worker in c for c in calls))
                self.assertIn(runtime, self.state()["images"])
                other = "runtime:gpu" if option is None else "runtime:cpu"
                self.assertNotIn(other, self.state()["images"])
                self.assertIn("WORKBENCH READY:", result.stdout)
                self.state(calls=[])
                again = subprocess.run(command, env=self.env, capture_output=True, text=True, timeout=40)
                self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
                self.assertFalse(any(c[0] in ("build", "run", "pull") for c in self.state()["calls"]))

    def test_check_only_blocks_missing_environment_without_any_installation(self):
        """기존 CUDA 앱이 있어도 Start 검사에서 환경 설치·가져오기·다운로드를 하지 않는다."""
        for powershell in (False, True) if PWSH else (False,):
            self.state(images={"app:web": {}, "app:gpu": {}}, calls=[])
            result=self.run_builder("-CheckOnly" if powershell else "--check-only",powershell=powershell)
            self.assertNotEqual(result.returncode,0)
            self.assertIn("Environment missing",result.stderr)
            self.assertFalse(any(call[0] in ("build","run","pull") for call in self.state()["calls"]))

    def test_app_version_change_reuses_cuda_with_no_dependency_installation(self):
        """앱 이미지 버전만 변경해도 기존 CUDA 환경을 검사하고 설치를 0번 실행한다."""
        self.assertEqual(self.run_builder().returncode,0)
        state=self.state(calls=[])
        state["config"]["services"]["ml-pipeline"]["image"]="app:999.0.0-gpu"
        self.state_path.write_text(json.dumps(state))
        for powershell in (False, True) if PWSH else (False,):
            result=self.run_builder("-CheckOnly" if powershell else "--check-only",powershell=powershell)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn("ENV REUSED",result.stdout)
        self.assertFalse(any(call[0] in ("build","run","pull") for call in self.state()["calls"]))
        state=self.state(calls=[])
        state["config"]["services"]["ml-pipeline"]["build"]["args"]["TORCH_INDEX_URL"]="https://download.pytorch.org/whl/cu128"
        self.state_path.write_text(json.dumps(state))
        result=self.run_builder("--check-only")
        self.assertNotEqual(result.returncode,0)
        self.assertIn("Environment changed",result.stderr)
        self.assertFalse(any(call[0] in ("build","run","pull") for call in self.state()["calls"]))

    def test_start_cannot_install_even_on_an_empty_machine(self):
        """새 PC와 환경을 삭제한 PC 모두 시작 버튼으로 자동 설치되지 않는다."""
        for option in (None,"--gpu"):
            self.state(images={},calls=[])
            command=["bash",str(self.root/"scripts/start-workbench.sh")]
            if option:command.append(option)
            result=subprocess.run(command,env=self.env,capture_output=True,text=True,timeout=40)
            self.assertNotEqual(result.returncode,0)
            calls=self.state()["calls"]
            self.assertFalse(any(call[0] in ("build","pull","run") or call[:2]==["compose","build"] for call in calls))
        windows=(PROJECT/"scripts/Deploy-MLOps.ps1").read_text()
        self.assertIn("-CheckOnly -Cpu:$Cpu",windows)
        self.assertNotIn("-Ensure -Cpu:$Cpu",windows)
        self.assertLess(windows.index("-CheckOnly -Cpu:$Cpu"),windows.index("    if (-not $SkipBuild)"))

    def test_local_app_tags_stay_separate_from_release_versions(self):
        """로컬 앱 버전 변경이 이미지 이름과 CUDA 환경 이름을 새로 만들지 않는다."""
        compose=(PROJECT/"compose.yaml").read_text()
        environment=(PROJECT/".env.example").read_text()
        for key,role in (("VIZ_IMAGE","viz"),("GPU_IMAGE","gpu"),("CPU_IMAGE","cpu"),("MLFLOW_IMAGE","mlflow")):
            self.assertIn("${"+key+":-shi-ml-pipeline:"+role+"}",compose)
            self.assertIn(key+"=shi-ml-pipeline:"+role+"\n",environment)
        self.assertIn("GPU_RUNTIME_IMAGE=shi-ml-runtime:py313-cu126-torch211-v1",environment)

    @unittest.skipUnless(PWSH, "PowerShell unavailable")
    def test_windows_start_updates_only_app_after_initial_environment(self):
        self.assertEqual(self.run_builder("-Ensure", "-Cpu", powershell=True).returncode, 0)
        self.state(calls=[])
        result = self.run_builder("-Workbench", powershell=True, deploy=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        calls = self.state()["calls"]
        self.assertFalse(any(c[0] == "build" for c in calls))
        self.assertIn(["compose", "build", "mlflow", "viz", "editor", "ml-pipeline-cpu"], calls)
        self.assertTrue(any(c[:2] == ["compose", "up"] and "worker-cpu" in c for c in calls))
        for step in range(2, 7):
            self.assertIn(f'[{step}/6]', result.stdout)

    @unittest.skipUnless(PWSH, "PowerShell unavailable")
    def test_windows_start_times_out_before_build_when_docker_is_unresponsive(self):
        """Docker 읽기가 멈추면 단계 표시 후 정해진 시간에 실패하고 빌드/설치를 시작하지 않는가."""
        self.state(slow_info=True, calls=[])
        result = self.run_builder('-DockerTimeoutSeconds', '1', powershell=True, deploy=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('[2/6] Checking Docker Desktop', result.stdout)
        self.assertIn('did not respond within 1 seconds', result.stderr)
        self.assertFalse(any(c[0] in ('build', 'compose') for c in self.state()['calls']))

    @unittest.skipUnless(PWSH, "PowerShell unavailable")
    def test_windows_start_reports_docker_error_and_never_builds(self):
        """Docker 오류 원문을 표시하고 잘못된 상태에서 빌드를 시작하지 않는가."""
        self.state(fail_info=True, calls=[])
        result = self.run_builder(powershell=True, deploy=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Docker engine unavailable', result.stderr)
        self.assertFalse(any(c[0] in ('build', 'compose') for c in self.state()['calls']))


if __name__ == "__main__":
    unittest.main()
