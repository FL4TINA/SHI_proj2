"""작업실의 10초 상태 갱신이 사용자의 실행 모드·자료를 덮어쓰는 버그를 실제 JS로 검사한다."""
from pathlib import Path
import shutil
import subprocess
import unittest


class TestWorkbenchRefresh(unittest.TestCase):
    def test_refresh_keeps_selected_mode_and_inputs(self):
        """최신 QA 기본 선택, 비교 모드 유지, 삭제된 자료의 재선택 동작을 확인한다."""
        node=shutil.which('node')
        if node is None:
            candidates=list((Path.home()/'.vscode-server/cli/servers').glob('Stable-*/server/node'))
            node=str(candidates[0]) if candidates else None
        if node is None:self.skipTest('Node가 없어 작업실 JS 실행 검사를 건너뜁니다.')
        result=subprocess.run([node,str(Path(__file__).with_name('workbench_refresh.cjs'))],
                              capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('PASS:',result.stdout)
