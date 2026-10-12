"""실제 작은 모델로 모든 값 학습·고정 조건·test 격리·화면 범위를 확인한다."""
import inspect
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch, Mock

import pandas as pd
from ml_pipeline.parameter_sweep import sweep_values,validate_sweep
from ml_pipeline.pipelines.parameter_sweep.nodes import run_parameter_sweep,create_sweep_report
from ml_pipeline.pipelines.parameter_sweep.pipeline import create_pipeline
from ml_pipeline.pipelines.analysis_reporting.model_nodes import fit_trial as real_fit_trial


def spec(model='random_forest',parameter='n_estimators',start=1,stop=3,step=1):
    return {'models':{model:{'parameter':parameter,'start':start,'stop':stop,'step':step}},'early_stopping':False,'threshold_mode':'fixed','fixed_threshold':.5}



class TestSweepInput(unittest.TestCase):
    def test_decimal_inclusive_range_and_integer_rounds(self):
        self.assertEqual(sweep_values('logistic',{'parameter':'C','start':.1,'stop':.3,'step':.1}),[.1,.2,.3])
        self.assertEqual(sweep_values('random_forest',spec()['models']['random_forest']),[1,2,3])
        self.assertEqual(sweep_values('lightgbm_base',{'parameter':'n_estimators','start':1,'stop':2,'step':1}),[1,2])
    def test_invalid_or_excessive_ranges(self):
        for bad in [spec(start=0),spec(step=0),spec(stop=4,step=2),spec(start=1.5),spec(stop=1000),
                    spec(model='similarity'),{'models':{}},spec(parameter='not_a_parameter')]:
            with self.subTest(bad=bad),self.assertRaises(ValueError):validate_sweep(bad)
    def test_automatic_threshold_ignores_inactive_fixed_value(self):
        config=spec();config.update(threshold_mode="val_target",fixed_threshold="unused")
        self.assertEqual(validate_sweep(config)["fixed_threshold"],.5)
        config["threshold_mode"]="fixed"
        with self.assertRaises(ValueError):validate_sweep(config)
    def test_pipeline_has_only_train_val_inputs(self):
        self.assertNotIn('test_candidates',create_pipeline().inputs())
        self.assertNotIn('test',inspect.signature(run_parameter_sweep).parameters)
        self.assertNotIn('verifier_model',create_pipeline().inputs())


class TestSweepModels(unittest.TestCase):
    def setUp(self):
        import numpy as np
        from ml_pipeline.features import FEATURES
        rng=np.random.default_rng(42)
        def frame(prefix,count):
            data=pd.DataFrame(rng.normal(size=(count,len(FEATURES))),columns=FEATURES)
            data['consult_id']=[prefix+str(i) for i in range(count)];data['qa_id']=data.consult_id+'|1';data['keep']=True
            data['y']=(data['sim']+data['sim_gap']*.5>0).astype(int);return data
        self.train=frame('T|',240);self.val=frame('V|',100)
        self.verifier={'seed':42,'n_jobs':1,'target_precision':.8,'min_val_hits':2,'candidate_similarity':.8,
                       'learning_rate':.05,'n_estimators':30,'num_leaves':7,'min_child_samples':2,'early_stopping_rounds':5,
                       'colsample_bytree':.8,'reg_lambda':0.}
        self.settings={'logistic':{'C':[1.],'max_iter':100},'forest':{'n_estimators':4,'min_samples_leaf':[2],'max_features':['sqrt']},
                       'xgb':{'n_estimators':4,'max_depth':[2],'learning_rate':[.1],'reg_lambda':[1.],'early_stopping_rounds':2},
                       'cat':{'iterations':4,'depth':[2],'learning_rate':[.1],'l2_leaf_reg':[3.],'early_stopping_rounds':2},
                       'lgb':{'n_estimators':4,'num_leaves':[7],'min_child_samples':[2],'learning_rate':[.1],'colsample_bytree':[.8],'reg_lambda':[0.],'early_stopping_rounds':2}}
    def test_all_six_models_are_real_and_every_point_retained(self):
        config=spec();config['models'].update({model:{'parameter':parameter,'start':1,'stop':2,'step':1}
             for model,parameter in [('xgboost','n_estimators'),('catboost','iterations'),('lightgbm_tuned','n_estimators'),('lightgbm_base','n_estimators')]})
        config['models']['logistic']={'parameter':'C','start':.1,'stop':.2,'step':.1}
        rows,summary=run_parameter_sweep(self.train,self.val,config,self.verifier,**self.settings)
        self.assertEqual(len(rows),13);self.assertEqual(summary['fits'],13);self.assertEqual(set(rows.model),set(config['models']))
        rf=rows[rows.model.eq('random_forest')];self.assertEqual(rf.value.tolist(),[1,2,3]);self.assertEqual(rf.effective_rounds.tolist(),[1,2,3])
        xgb=rows[rows.model.eq('xgboost')];self.assertEqual(xgb.effective_rounds.tolist(),[1,2])
        cat=rows[rows.model.eq('catboost')];self.assertEqual(cat.effective_rounds.tolist(),[1,2])
        self.assertTrue(rows.candidate_ap.between(0,1).all());self.assertTrue(rows.fit_seconds.ge(0).all())
        for item in rf.parameters.map(json.loads):self.assertEqual(item['min_samples_leaf'],2)
        self.assertEqual(summary['evaluation_split'],'val')
        report=create_sweep_report(rows,summary)
        self.assertTrue(report['n_estimators.png'].startswith(b'\x89PNG'));self.assertIn('sweep.csv',report);self.assertIn('C.png',report)
    def test_early_stopping_policy_and_same_data_for_every_point(self):
        seen=[]
        def capture(kind,training,names,parameters,verifier,controls):
            seen.append((training.copy(),dict(parameters),dict(controls)));return real_fit_trial(kind,training,names,parameters,verifier,controls)
        config=spec('xgboost',start=2,stop=4,step=2);config['early_stopping']=True;config['threshold_mode']='val_target'
        with patch('ml_pipeline.pipelines.parameter_sweep.nodes.fit_trial',side_effect=capture):
            rows,summary=run_parameter_sweep(self.train,self.val,config,self.verifier,**self.settings)
        pd.testing.assert_frame_equal(seen[0][0],seen[1][0]);self.assertFalse(seen[0][2]['disable_early_stopping'])
        one,two=seen[0][1],seen[1][1];self.assertEqual({k:v for k,v in one.items() if k!='n_estimators'},{k:v for k,v in two.items() if k!='n_estimators'})
        self.assertEqual(rows.value.tolist(),[2,4]);self.assertTrue(rows.effective_rounds.le(rows.value).all())
    def test_base_lightgbm_preserves_hidden_fixed_conditions(self):
        """화면에 노출되지 않은 기본 LGB 표본·특징 비율도 임의 기본값으로 돌아가지 않는다."""
        verifier={**self.verifier,"subsample":.7,"colsample_bytree":.6}
        seen=[]
        def capture(kind,training,names,parameters,verifier,controls):
            seen.append((dict(parameters),dict(controls)))
            return real_fit_trial(kind,training,names,parameters,verifier,controls)
        with patch("ml_pipeline.pipelines.parameter_sweep.nodes.fit_trial",side_effect=capture):
            rows,summary=run_parameter_sweep(self.train,self.val,spec("lightgbm_base",stop=2),verifier,**self.settings)
        for params,controls in seen:
            self.assertEqual(params["colsample_bytree"],.6);self.assertEqual(controls["subsample"],.7)
        self.assertEqual(summary["fixed_settings"]["lightgbm_base"]["subsample"],.7)
        self.assertEqual(rows.value.tolist(),[1,2])

    def test_consult_leakage_rejected(self):
        bad=self.val.copy();bad.loc[0,'consult_id']=self.train.loc[0,'consult_id']
        with self.assertRaisesRegex(ValueError,'같은 상담'):run_parameter_sweep(self.train,bad,spec(),self.verifier,**self.settings)

class TestSweepRecordsAndScreen(unittest.TestCase):
    def test_mlflow_preserves_steps_and_skips_missing_precision(self):
        """MLflow에 각 지점을 별도 step으로 기록하며 승인 0건을 정밀도 0으로 만들지 않는다."""
        from ml_pipeline.mlops.tracking import RunRecorder
        recorder=RunRecorder.__new__(RunRecorder)
        recorder.catalog=Mock();recorder.run_id="run";recorder.client=Mock();recorder.configuration={"log_review_samples":False}
        recorder.record_json=Mock()
        with tempfile.TemporaryDirectory() as folder:
            csv=Path(folder)/"sweep.csv"
            pd.DataFrame([{"model":"random_forest","point":i,"value":i,"candidate_ap":.8,"precision":None if i==1 else .95} for i in range(1,102)]).to_csv(csv,index=False)
            with patch("ml_pipeline.mlops.tracking.dataset_path",return_value=csv):
                recorder.record_results(["parameter_sweep_results"])
        metrics=[metric for call in recorder.client.log_batch.call_args_list for metric in call.kwargs["metrics"]]
        values=[metric for metric in metrics if metric.key=="sweep.random_forest.value"]
        self.assertEqual([metric.step for metric in values],list(range(1,102)))
        self.assertEqual([metric.value for metric in values],list(range(1,102)))
        self.assertEqual(len([metric for metric in metrics if metric.key.endswith(".precision")]),100)
        self.assertEqual(len(recorder.client.log_batch.call_args_list),2)
        self.assertTrue(all(len(call.kwargs["metrics"])<=200 for call in recorder.client.log_batch.call_args_list))
        recorder.client.log_artifact.assert_called_once()
        recorder.client.log_metric.assert_not_called()

    def test_actual_screen_form_request_and_charts(self):
        """실제 UI JS를 실행해서 범위·복원·고정 조건·그래프 상호작용을 검사한다."""
        from ml_pipeline.parameter_sweep import field_descriptions
        from ml_pipeline.model_settings import field_descriptions as model_fields,model_defaults
        import yaml
        project=Path(__file__).resolve().parents[1]
        parameters={}
        for path in (project/"conf/base").glob("parameters_*.yml"):parameters.update(yaml.safe_load(path.read_text()) or {})
        info={"sweep_fields":field_descriptions(),"model_fields":model_fields(),"model_defaults":model_defaults(parameters)}
        info["sweep_defaults"]=spec();info["sweep_defaults"]["models"]["xgboost"]={"parameter":"n_estimators","start":1,"stop":3,"step":1}
        node=shutil.which("node")
        if node is None:
            candidates=list((Path.home()/".vscode-server/cli/servers").glob("Stable-*/server/node"))
            node=str(candidates[0]) if candidates else None
        if node is None:self.skipTest("Node가 없어 화면 실행 검사를 건너뜁니다.")
        result=subprocess.run([node,str((Path(__file__).parent / "ui" / "workbench_sweep.cjs")),json.dumps(info)],capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn("PASS:",result.stdout)

if __name__=='__main__':unittest.main()
