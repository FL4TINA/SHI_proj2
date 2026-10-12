"""규칙 편집이 실제 QA·템플릿·평가 누수에 미치는 영향을 작은 가상 자료로 검증한다."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import pandas as pd
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ml_pipeline.web.editor import Editor, register_editor
from ml_pipeline.pipelines.data_processing.nodes import prepare_shop_qa, clean_intents, stream_shop_qa, load_shop_csvs, clean_intent_batches
from ml_pipeline.preprocessing.loader import load_method
from ml_pipeline.preprocessing.rules import validate_rules
from semcache_core.preprocessing import normalize, templatize
from tests.pipelines.data_processing.test_pipeline import turn
from tests.test_editor import fixture_project


class TestPreprocessingRules(unittest.TestCase):
    def test_actual_rules_form_serializes_restores_and_validates(self):
        node=shutil.which('node')
        if not node:
            candidates=list((Path.home()/'.vscode-server/cli/servers').glob('Stable-*/server/node'))
            node=str(candidates[0]) if candidates else None
        if not node:self.skipTest('Node가 없습니다.')
        result=subprocess.run([node,str((Path(__file__).parent / "ui" / "preprocessing_rules.cjs"))],capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('PASS:',result.stdout)

    def test_disabled_rules_ignore_unused_columns_and_mapping(self):
        from ml_pipeline.preprocessing.rules import validate_rules
        config={"method":"mldata","method_options":{"merge_intents":False},
                "rules":{"dedup":{"enabled":False,"columns":[]},"intent_merge":"unused"}}
        result=validate_rules(config)
        self.assertEqual(result["dedup"]["columns"],["category","text","reply"])
        self.assertEqual(result["intent_merge"],{})
        minimal={"method":"minimal","rules":{"intent_merge":{"old":"new"}}}
        self.assertEqual(validate_rules(minimal)["intent_merge"],{"old":"new"})
        config["rules"]["dedup"]["enabled"]=True
        with self.assertRaises(ValueError):validate_rules(config)

    def test_default_text_and_template_match_shared_core(self):
        method=load_method()
        for text in ['ㅋㅋ ABC??',' 배송비! 3,000원\n','food oo *** #이름#','___ 배송_문의']:
            self.assertEqual(method.normalize(text),normalize(text))
            self.assertEqual(method.templatize(text,{'가격':'3,000원'}),templatize(text,{'가격':'3,000원'}))

    def test_selected_sentences_keep_matching_entities_and_labels(self):
        raw=pd.DataFrame([turn(1,'c','첫 질문',장소='서울',인텐트='처음'),turn(2,'c','끝 질문',장소='부산',인텐트='마지막'),
                          turn(3,'s','첫 답 3000원',가격='3000원'),turn(4,'s','끝 답 4000원',가격='4000원')])
        qa=prepare_shop_qa(raw,{'rules':{'pairing':{'questions':'last','answers':'first'}}})
        self.assertEqual(qa.text.tolist(),['끝 질문']);self.assertEqual(qa.reply.tolist(),['첫 답 3000원'])
        self.assertEqual(qa.seq.tolist(),[2.]);self.assertEqual(qa.intent.tolist(),['마지막']);self.assertEqual(qa.ent_장소.tolist(),['부산'])
        self.assertEqual(qa.reply_tmpl.tolist(),['첫 답 {가격}'])

    def test_optional_recovery_never_enables_wrong_speakers_or_orphan_questions(self):
        raw=pd.DataFrame([turn(1,'c','복구 질문'),turn(2,'c','복구 답',QA여부='a'),turn(3,'c','답 없음')])
        self.assertEqual(len(prepare_shop_qa(raw)),1)
        result=prepare_shop_qa(raw,{'rules':{'pairing':{'recover_speakers':False}}})
        self.assertTrue(result.empty);self.assertEqual(result.attrs['pairing_audit']['unanswered_question_blocks'],1)

    def test_custom_normalization_and_template_preserve_originals(self):
        config={'method_options':{'remove_reactions':False,'remove_punctuation':False,'remove_spaces':False,'lowercase':False,
                                'template_entities':['상품명'],'template_numbers':False,'template_anonymous':False}}
        qa=prepare_shop_qa(pd.DataFrame([turn(1,'c','ㅋㅋ ABC?'),turn(2,'s','사과 3000원 oo',상품명='사과',가격='3000원')]),config)
        self.assertEqual(qa.norm.tolist(),['ㅋㅋ ABC?']);self.assertEqual(qa.text.tolist(),['ㅋㅋ ABC?'])
        self.assertEqual(qa.reply_tmpl.tolist(),['{상품명} 3000원 oo']);self.assertEqual(qa.reply.tolist(),['사과 3000원 oo'])

    def test_custom_intent_override_and_disable_merge(self):
        qa=prepare_shop_qa(pd.DataFrame([turn(1,'c','문의'),turn(2,'s','답')]))
        config={'rules':{'intent_merge':{'배송문의':'최종통합'}}}
        output=clean_intents(qa,{'배송문의':'기본통합'},config)
        self.assertEqual(output.intent_clean.tolist(),['최종통합']);self.assertEqual(output.intent.tolist(),['배송문의'])
        output=clean_intents(qa,{'배송문의':'기본통합'},{**config,'method_options':{'merge_intents':False}})
        self.assertEqual(output.intent_clean.tolist(),['배송문의'])

    def test_dedup_disabled_still_removes_cross_split_leakage(self):
        rows=[]
        for split,consult in [('T','a'),('T','b'),('V','c')]:
            rows.extend([turn(1,'c','같은 문의',consult,split=split),turn(2,'s','같은 답',consult,split=split)])
        output=prepare_shop_qa(pd.DataFrame(rows),{'rules':{'dedup':{'enabled':False}}})
        self.assertEqual(len(output),2);self.assertEqual(set(output.split),{'T'})
        self.assertEqual(output.attrs['pairing_audit']['leakage_rows_removed'],1)

    def test_custom_global_dedup_and_split_priority(self):
        rows=[]
        for split,consult,reply in [('V','v','별도 답'),('T','t','기본 답')]:
            rows.extend([turn(1,'c','동일 질문',consult,split=split),turn(2,'s',reply,consult,split=split)])
        output=prepare_shop_qa(pd.DataFrame(rows),{'rules':{'dedup':{'columns':['text']}}})
        self.assertEqual(len(output),1);self.assertEqual(output.split.tolist(),['T'])

    def test_invalid_config_rejected_before_execution(self):
        for config in [ {'rules':{'dedup':{'columns':['text); DROP TABLE turns;']}}},
                        {'rules':{'pairing':{'questions':[]}}}, {'rules':{'dedup':{'columns':[]}}},
                        {'rules':{'intent_merge':{'x':''}}}, {'method_options':{'template_entities':['unknown']}},
                        {'method_options':{'template_numbers':'false'}}, {'rules':{'pairing':{'recover_speakers':0}}}]:
            with self.subTest(config=config),self.assertRaises(ValueError):validate_rules(config)

    def test_stream_across_files_matches_preview_with_custom_rules(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'shop';source.mkdir()
            rows=[turn(1,'c','먼저 질문',장소='서울'),turn(2,'c','나중 질문',장소='부산'),turn(3,'s','3000원',가격='3000원')]
            for i,row in enumerate(rows):pd.DataFrame([row]).drop(columns='split').to_csv(source/f'train{i}.csv',index=False)
            config={'rules':{'pairing':{'questions':'last'}},'batch_size':1,'scratch_dir':str(Path(folder)/'scratch')}
            streamed=pd.concat(list(clean_intent_batches(stream_shop_qa(load_shop_csvs(str(source),config),config),{},config)),ignore_index=True)
            preview=clean_intents(prepare_shop_qa(pd.DataFrame(rows),config),{},config)
            pd.testing.assert_frame_equal(streamed,preview,check_dtype=False)

    def test_editor_presets_preview_and_http_api(self):
        with tempfile.TemporaryDirectory() as folder:
            project=fixture_project(folder);editor=Editor(project)
            config={'method_options':{'template_entities':[],'template_numbers':False,'remove_punctuation':False,'remove_spaces':False},
                    'csv':{'delimiter':';','column_map':{'발화문':'문의내용'}},'rules':{'pairing':{'answers':'first'}}}
            before=editor.config();stored=editor.save_preset({'name':'규칙 A','config':config})
            self.assertEqual(editor.config(),before)
            restored=editor.preset(stored['id']);self.assertEqual(restored['config']['rules'],config['rules'])
            self.assertEqual(len(editor.presets()),1)
            preview=editor.preview(restored['config'])
            self.assertEqual(preview['baseline_rows'],1)
            self.assertIn('3000원입니다.',str(preview['after']));self.assertIn('{가격}',str(preview['before']))
            self.assertEqual(preview['rule_sha256'],stored['rule_sha256'])
            with self.assertRaises(ValueError):editor.preset('../../secrets')
            app=FastAPI();register_editor(app,project,enabled=True)
            with TestClient(app) as client:
                self.assertEqual(client.get('/editor/api/presets').status_code,200)
                self.assertEqual(client.get('/editor/api/presets/'+stored['id']).json()['name'],'규칙 A')
                self.assertEqual(client.get('/editor/assets/preprocessing-rules.js').status_code,200)
                self.assertEqual(client.post('/editor/api/presets',json={'name':'','config':config}).status_code,400)

    def test_real_kedro_job_retains_rules_and_quality_snapshot(self):
        import time,yaml
        with tempfile.TemporaryDirectory() as folder:
            project=fixture_project(folder);editor=Editor(project)
            config={'csv':{'delimiter':';','column_map':{'발화문':'문의내용'}},
                    'method_options':{'template_numbers':False,'template_entities':[]},'rules':{'intent_merge':{'배송_지역_요청':'사용자통합'}}}
            state=editor.start(config);deadline=time.monotonic()+45
            while state['status'] in ('queued','running') and time.monotonic()<deadline:
                time.sleep(.2);state=editor.job(state['id'])
            self.assertEqual(state['status'],'completed',state['log'])
            job=editor.job_path(state['id']);output=pd.read_parquet(job/'03_primary/shop_qa_clean.parquet')
            self.assertEqual(output.reply_tmpl.tolist(),['3000원입니다.']);self.assertEqual(output.intent_clean.tolist(),['사용자통합'])
            audit=json.loads((job/'preprocessing_quality.json').read_text())
            self.assertEqual(audit['rules']['intent_merge'],config['rules']['intent_merge'])
            self.assertFalse((project/'data/08_reporting/preprocessing_quality.json').exists())
            snapshot=yaml.safe_load((job/'conf/base/catalog.yml').read_text())
            self.assertEqual(snapshot['intent_merge']['filepath'],f'data/web_runs/{state["id"]}/intent_merge.json')

if __name__=='__main__':unittest.main()
