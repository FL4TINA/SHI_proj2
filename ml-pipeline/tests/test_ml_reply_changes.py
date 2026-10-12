"""ML 답변의 인터페이스·실제 최적 모델·검증 자료·배포 장애를 작은 자료로 검사한다."""
import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd

from ml_pipeline import embedding
from ml_pipeline.mlops import deployment
from ml_pipeline.mlops.backend_link import BackendOutcomeUnknown, reload_backend
from ml_pipeline.mlops.handoff import native_classifier, write_json
from ml_pipeline.mlops.registry import change_aliases
from semcache_core import load, Engine
from semcache_core.contract import sample_inputs, validate_samples
from semcache_core.encoder import encode
from tests.test_model_pipeline import TestEncoder


class TestMLReplyCore(unittest.TestCase):
    """이전 호출과 새 recommend 호출이 공존하고 기준값을 공유 상태에 쓰지 않는지 확인한다."""

    def setUp(self):
        """인텐트·벡터·모델만 있는 합성 자료를 준비한다. 공식 운영 기대값을 만들지 않는다."""
        from tests.test_handoff import TestHandoff
        self.fixture = TestHandoff(methodName="runTest")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.metadata["candidate_similarity"] = None
        self.fixture.thresholds["candidate_similarity"] = None
        write_json(self.fixture.paths["metadata"], self.fixture.metadata)

    def test_recommend_returns_miss_candidate_and_request_threshold_does_not_mutate_default(self):
        """미적중에도 후보를 반환한다. 기준을 바꿔도 다음 기본 요청과 파일은 바뀌지 않는다."""
        self.fixture.export()
        before = (self.fixture.bundle / "thresholds.json").read_bytes()
        with patch.object(embedding, "_get_encoder", return_value=TestEncoder()):
            model = load(self.fixture.bundle)
            self.assertIsInstance(model, Engine)
            missed = model.recommend("배송 문의", "식품", threshold=1.)
            accepted = model.recommend("배송 문의", "식품")
        self.assertFalse(missed["hit"])
        self.assertEqual(missed["templates"], ["배송 답변"])
        self.assertEqual(missed["template"], "")
        self.assertEqual(missed["cluster"]["id"], 10)
        self.assertEqual(missed["policy"], "all")
        self.assertTrue(accepted["hit"])
        self.assertEqual(accepted["threshold"], 0.)
        self.assertEqual(model.threshold, 0.)
        self.assertEqual(before, (self.fixture.bundle / "thresholds.json").read_bytes())
        for invalid in (True, -1, 2, float("nan"), float("inf"), "0.5"):
            with self.assertRaises(ValueError):
                model.recommend("배송 문의", "식품", invalid)

    def test_modern_sample_fields_compare_similarity_and_exact_hit_cluster_and_threshold(self):
        """case_id JSON 목록·hit_prob·similarity를 읽는다. 허용 오차가 있어도 hit/id/기준값은 정확 비교다."""
        self.fixture.export()
        samples, expected = self.fixture.samples()
        frame = pd.read_csv(samples, dtype=str).rename(columns={"id": "case_id"})
        frame.to_csv(samples, index=False)
        original = json.loads(expected.read_text())
        answers = [{"case_id": key, "hit": row["hit"], "cluster_id": row["cluster_id"],
                    "hit_prob": row["probability"], "similarity": .995, "policy": "all", "threshold": 0.}
                   for key, row in original.items()]
        write_json(expected, answers)
        with patch.object(embedding, "_get_encoder", return_value=TestEncoder()):
            model = load(self.fixture.bundle)
            self.assertTrue(validate_samples(model, samples, expected)["passed"])
            for field, value in (("hit", False), ("cluster_id", 999), ("threshold", .001), ("similarity", .9)):
                changed = copy.deepcopy(answers); changed[0][field] = value
                write_json(expected, changed)
                self.assertFalse(validate_samples(model, samples, expected)["passed"], field)
        write_json(expected, [{**answers[0], "probability": 0.}, *answers[1:]])
        with self.assertRaises(ValueError):
            sample_inputs(samples, expected)

    def test_duplicate_and_missing_templates_return_real_choices_only(self):
        """답장이 하나거나 중복이면 선택지 하나만 반환한다. 빈/중복 답장을 가짜로 채우지 않는다."""
        cache = pd.read_parquet(self.fixture.paths["cache"])
        cache.loc[0, "reply2"] = cache.loc[0, "reply1"]
        cache.to_parquet(self.fixture.paths["cache"], index=False)
        from semcache_core.contract import cache_fingerprint
        self.fixture.metadata["cache_fingerprint"] = cache_fingerprint(cache, np.load(self.fixture.paths["vectors"]))
        write_json(self.fixture.paths["metadata"], self.fixture.metadata)
        self.fixture.export()
        with patch.object(embedding, "_get_encoder", return_value=TestEncoder()):
            model = load(self.fixture.bundle)
            self.assertEqual(model.recommend("배송 문의", "식품")["templates"], ["배송 답변"])

    def test_best_iteration_export_uses_selected_subset_and_rejects_conflicts(self):
        """저장된 나무가 더 많아도 기록된 최적 iteration까지만 내보내고 원본 예측과 비교한다."""
        model = joblib.load(self.fixture.paths["verifier"])
        booster, selected = native_classifier({"model": model, "best_iteration": 2}, {"best_iteration": 2})
        path = self.fixture.root / "selected.txt"
        booster.save_model(str(path), num_iteration=selected)
        restored = lgb.Booster(model_file=str(path))
        x = pd.DataFrame(np.random.default_rng(9).uniform(size=(10, len(booster.feature_name()))), columns=booster.feature_name())
        self.assertEqual(restored.current_iteration(), 2)
        np.testing.assert_allclose(restored.predict(x), model.predict_proba(x, num_iteration=2)[:, 1])
        self.assertEqual(native_classifier(restored, {})[1], restored.current_iteration())
        for value in (True, False, 999):
            with self.assertRaises(ValueError):
                native_classifier(model, {"best_iteration": value})
        with self.assertRaises(ValueError):
            native_classifier({"model": model, "best_iteration": 2}, {"best_iteration": 3})

    def test_encoder_conditions_invalidate_sharing_and_failed_pooling_keeps_previous_object(self):
        """접두사가 바뀌면 다른 객체다. 실제 pooling이 다르면 실패하며 이전 객체는 유지된다."""
        config = {"source_mode": "download", "model_name": "fixture", "revision": "a"*40, "device": "cpu", "max_seq_length": 32}
        # 객체 재사용을 검증한다. 다운로드는 별도 검사에서 다루므로 외부 접속을 분리한다.
        with patch.object(embedding, "resolve_source", side_effect=lambda config: (config["model_name"], True)), \
             patch.object(embedding, "_encoder", None), patch.object(embedding, "_encoder_settings", None), \
             patch("sentence_transformers.SentenceTransformer", side_effect=lambda *a, **kw: TestEncoder()) as factory:
            first = embedding._get_encoder(config)
            self.assertIs(first, embedding._get_encoder(dict(config)))
            second = embedding._get_encoder({**config, "prefix": "query: "})
            self.assertIsNot(first, second)
            bad = TestEncoder()
            bad._modules = {"pooling": SimpleNamespace(pooling_mode_cls_token=False, pooling_mode_mean_tokens=True)}
            factory.side_effect = None; factory.return_value = bad
            with self.assertRaises(ValueError):
                embedding._get_encoder({**config, "revision": "b"*40})
            self.assertIs(embedding._encoder, second)

    def test_encoding_preserves_original_text_and_renormalizes_float32(self):
        """문장부호를 지우지 않는다. 실제 계산 벡터는 FP32 변환 뒤 길이 1로 맞춘다."""
        class Encoder:
            def encode(self, texts, **kwargs):
                self.seen = texts
                return np.tile(np.array([3, 4], dtype=np.float16), (len(texts), 1))
        encoder = Encoder()
        result = encode(encoder, ["금일? 금요일!"], {"model_name":"fixture", "max_seq_length":128}, 1)
        self.assertEqual(encoder.seen, ["금일? 금요일!"])
        self.assertEqual(result.dtype, np.float32)
        np.testing.assert_allclose(np.linalg.norm(result, axis=1), 1.)

    def test_concurrent_request_thresholds_remain_isolated(self):
        """한 Engine을 공유해도 낮은 기준 요청과 높은 기준 요청이 서로 기본값을 바꾸지 않는다."""
        from concurrent.futures import ThreadPoolExecutor
        self.fixture.export()
        with patch.object(embedding, "_get_encoder", return_value=TestEncoder()):
            model = load(self.fixture.bundle)
            with ThreadPoolExecutor(max_workers=4) as workers:
                output = list(workers.map(lambda threshold: model.recommend("배송 문의", "식품", threshold), [0.,1.,0.,1.]))
        self.assertEqual([row["hit"] for row in output], [True,False,True,False])
        self.assertEqual(model.threshold, 0.)

    def test_preview_api_accepts_threshold_and_rejects_bool(self):
        """내장 API도 요청별 기준값을 전달한다. bool을 숫자 기준값으로 조용히 변환하지 않는다."""
        from fastapi.testclient import TestClient
        from ml_pipeline.serving import ModelService, create_app
        self.fixture.export()
        service = ModelService("", self.fixture.root/"api.sqlite", "local", str(self.fixture.bundle))
        with patch.object(embedding, "_get_encoder", return_value=TestEncoder()):
            self.assertTrue(service.load())
            with TestClient(create_app(service)) as client:
                body = {"queries":[{"text":"배송 문의","category":"식품"}], "threshold":1.}
                response = client.post("/suggest",json=body)
                self.assertEqual(response.status_code,200,response.text)
                self.assertFalse(response.json()["suggestions"][0]["hit"])
                self.assertEqual(client.post("/suggest",json={**body,"threshold":True}).status_code,422)
                body.pop("threshold")
                self.assertTrue(client.post("/suggest",json=body).json()["suggestions"][0]["hit"])

    def test_timeout_is_reconciled_by_get_without_duplicate_post(self):
        """POST 시간 초과 후 실제 모델이 맞으면 GET으로만 완료를 확인한다."""
        self.fixture.export()
        config = copy.deepcopy(self.fixture.config)
        config["backend"].update(contract_confirmed=True, base_url="http://fixture", reload_body={"version":"12"})
        responses = [{"model_version":"11"}, BackendOutcomeUnknown("timeout"), {"status":"ready"},
                     {"model_version":"12", "bundle_version":"test-v1", "reloading":False}]
        with patch.dict("os.environ", {"MODEL_ADMIN_TOKEN":"fixture-secret"}), \
             patch.object(embedding, "_get_encoder", return_value=TestEncoder()), \
             patch("ml_pipeline.mlops.backend_link.json_request", side_effect=responses) as request:
            result = reload_backend(self.fixture.bundle, config, execute=True, version="12")
        self.assertTrue(result["reconciled_after_timeout"])
        self.assertEqual(sum(call.args[1:2] == ("POST",) for call in request.call_args_list), 1)


class AliasClient:
    """외부 MLflow 대신 별칭 상태·실패를 재현한다. 실제 사용자 모델은 건드리지 않는다."""
    def __init__(self):
        """이미 운영 중인 모델 11과 이전 모델 10을 준비한다."""
        self.values = {"champion":"11", "previous":"10"}
    def get_registered_model(self, name):
        """읽기만 한 별칭 사본을 반환한다."""
        return SimpleNamespace(aliases=dict(self.values))
    def set_registered_model_alias(self, name, alias, version):
        """특정 별칭이 가리키는 버전만 바꾼다."""
        self.values[alias] = str(version)
    def delete_registered_model_alias(self, name, alias):
        """처음부터 없었던 별칭 상태로 복구한다."""
        self.values.pop(alias, None)


class TestCoordinatedDeployment(unittest.TestCase):
    """교체 성공 뒤 승격 실패·서버 재시작·결과 미확인 상황에서 잘못된 성공/중복 POST를 막는다."""
    def setUp(self):
        """서버·등록 파일을 흉내낸 임시 상태를 준비한다. 운영 서버는 호출하지 않는다."""
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.bundle = self.root / "bundle"; self.bundle.mkdir()
        write_json(self.bundle / "meta.json", {"model_version":"target-bundle"})
        self.client = AliasClient()
        self.active = {"model_version":"11", "bundle_version":"previous-bundle", "reloading":False}
        self.config = {"backend":{"base_url":"http://fixture", "ready_path":"/readyz", "model_path":"/api/model",
                                  "version_field":"model_version", "bundle_version_field":"bundle_version"}}
        self.executions = []

    def fetch(self, uri, folder):
        """등록 버전마다 정해진 별도 파일을 받는다."""
        folder.mkdir()
        write_json(folder / "meta.json", {"model_version":"target-bundle" if uri.endswith("/12") else "previous-bundle"})

    def reload(self, bundle, config, execute=False, version=None):
        """실행할 때만 포인터를 바꾼다. 호출 횟수로 불필요한 재시도를 검사한다."""
        meta = json.loads((Path(bundle)/"meta.json").read_text())
        if execute:
            self.executions.append(str(version))
            self.active.update(model_version=str(version), bundle_version=meta["model_version"])
        return {"blocked_by":[], "bundle_version":meta["model_version"], "verified":execute}

    def promote(self, client, name, version, policy, apply=True):
        """승격을 흉내내되 실제 저장소에는 연결하지 않는다."""
        if apply:
            client.values.update(champion=str(version), previous="11")
        return {"champion":str(version)}

    def run_deploy(self, promotion=None, state=None):
        """I/O 경계만 대체하고 실제 배포 잠금·순서·복구 코드는 실행한다."""
        with patch.object(deployment, "fetch_bundle", side_effect=self.fetch), \
             patch.object(deployment, "validate_bundle"), \
             patch.object(deployment, "reload_backend", side_effect=self.reload), \
             patch.object(deployment, "backend_state", side_effect=state or (lambda *a,**kw: ({"status":"ready"}, dict(self.active)))), \
             patch.object(deployment, "promote", side_effect=promotion or self.promote) as promote:
            return deployment.deploy_backend(self.bundle,self.config,{},self.client,"fixture",12,self.root/"locks","fixture-uri",execute=True)

    def test_success_checks_before_and_after_promotion(self):
        """완료는 서버와 별칭이 모두 대상 버전일 때만 기록한다."""
        self.assertTrue(self.run_deploy()["promoted"])
        self.assertEqual(self.executions, ["12"])
        self.assertEqual(self.client.values, {"champion":"12", "previous":"11"})
        self.assertEqual(json.loads(next((self.root/"locks").glob("*.json")).read_text())["status"], "completed")

    def test_promotion_failure_restores_server_and_both_aliases(self):
        """교체 뒤 등록 작업이 실패하면 서버·두 별칭을 이전 상태로 복구한다."""
        def failed(*args, **kwargs):
            if kwargs.get("apply") is False:
                return self.promote(*args, **kwargs)
            self.promote(*args)
            raise RuntimeError("lost response")
        with self.assertRaisesRegex(RuntimeError, "rolled_back"):
            self.run_deploy(promotion=failed)
        self.assertEqual(self.executions, ["12","11"])
        self.assertEqual(self.client.values, {"champion":"11", "previous":"10"})
        self.assertEqual(self.active["model_version"], "11")

    def test_restart_before_promotion_does_not_report_success(self):
        """승격 전 재시작으로 옛 모델이 활성화되면 성공으로 표시하지 않는다."""
        count = 0
        def state(*args,**kwargs):
            nonlocal count
            count += 1
            if count == 2:
                self.active.update(model_version="11",bundle_version="previous-bundle")
            return {"status":"ready"},dict(self.active)
        with self.assertRaisesRegex(RuntimeError,"rolled_back"):
            self.run_deploy(state=state)
        self.assertEqual(self.executions,["12"])
        self.assertEqual(self.client.values["champion"],"11")

    def test_unknown_reloading_state_requires_manual_check_without_second_post(self):
        """아직 교체 중이면 복구 POST로 진행 중 요청과 경쟁하지 않는다."""
        def failure(*args, **kwargs):
            if kwargs.get("apply") is False:
                return self.promote(*args, **kwargs)
            self.active["reloading"] = True
            raise BackendOutcomeUnknown("unknown")
        with self.assertRaisesRegex(RuntimeError,"recovery_required"):
            self.run_deploy(promotion=failure)
        self.assertEqual(self.executions,["12"])

    def test_alias_partial_failure_restores_previous_snapshot(self):
        """Previous만 바뀐 뒤 실패해도 처음의 두 별칭을 복구한다."""
        original = self.client.set_registered_model_alias
        def set_alias(name, alias, version):
            if alias == "champion" and version == "12":
                raise RuntimeError("registry failure")
            original(name,alias,version)
        with patch.object(self.client,"set_registered_model_alias",side_effect=set_alias), self.assertRaises(RuntimeError):
            change_aliases(self.client,"fixture",{"previous":"11","champion":"12"})
        self.assertEqual(self.client.values,{"champion":"11","previous":"10"})

    def test_lock_refuses_concurrent_deployment_and_is_reusable_after_release(self):
        """중복 배포를 거절하고 작업 종료 후에는 잠금을 다시 사용할 수 있다."""
        with deployment.deployment_lock(self.root,"uri","model"):
            with self.assertRaises(RuntimeError):
                with deployment.deployment_lock(self.root,"uri","model"):
                    self.fail("concurrent deployment entered")
        with deployment.deployment_lock(self.root,"uri","model"):
            pass

    def test_unfinished_record_blocks_new_deployment_before_post(self):
        """배포 프로세스가 중단된 기록은 새 배포가 지워 덮어쓰지 않는다."""
        import hashlib
        locks = self.root/"locks";locks.mkdir()
        write_json(locks/("a"*32+".json"),{"model_name":"fixture","registry_sha256":hashlib.sha256(b"fixture-uri").hexdigest(),"status":"reloading"})
        with self.assertRaisesRegex(RuntimeError,"미완료 배포"):
            self.run_deploy()
        self.assertEqual(self.executions,[])

    def test_reconcile_only_finishes_when_server_and_aliases_match(self):
        """GET 확인만으로 이전 상태가 맞는 기록을 정리한다. 모델이 다르면 기록을 바꾸지 않는다."""
        import hashlib
        locks = self.root/"locks";locks.mkdir()
        identifier="b"*32;path=locks/(identifier+".json")
        state={"model_name":"fixture","registry_sha256":hashlib.sha256(b"fixture-uri").hexdigest(),
               "target_version":"12","target_bundle":"target-bundle","previous_aliases":dict(self.client.values),
               "previous_bundle":"previous-bundle","status":"recovery_required"}
        write_json(path,state)
        with patch.object(deployment,"backend_state",side_effect=lambda *a,**kw: ({"status":"ready"},dict(self.active))):
            self.assertEqual(deployment.reconcile_deployment(identifier,self.config,self.client,"fixture",locks,"fixture-uri")["status"],"rolled_back")
            write_json(path,state);self.active["model_version"]="999"
            with self.assertRaises(RuntimeError):
                deployment.reconcile_deployment(identifier,self.config,self.client,"fixture",locks,"fixture-uri")
            self.assertEqual(json.loads(path.read_text())["status"],"recovery_required")


if __name__ == "__main__":
    unittest.main()
