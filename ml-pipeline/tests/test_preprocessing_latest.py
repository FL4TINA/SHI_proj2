"""첨부 최신 명세의 위험한 경계 조건을 실제 코드로 확인한다. 고객 원문은 사용하지 않는다."""
import hashlib
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from ml_pipeline.datasets import ParquetBatchDataset, ParquetBatchSource
from ml_pipeline.pipelines.data_processing.nodes import prepare_shop_qa, load_shop_csvs, stream_shop_qa, clean_intent_batches
from ml_pipeline.pipelines.cache_building.nodes import select_model_data, correct_cache_templates, validate_template_fixes
from ml_pipeline.preprocessing.validation import validate_prepared
from semcache_core.features import FEATURES
from semcache_core.preprocessing import too_short, templatize
from tests.pipelines.data_processing.test_pipeline import turn
from tests.test_model_pipeline import fixture_qa, TestEncoder


class TestLatestPreprocessing(unittest.TestCase):
    def test_runs_entities_first_label_and_repeated_qa_id(self):
        """질문/답변 묶음, 선행 A 제거, -2 식별자와 엔티티 방향을 한 번에 확인한다."""
        frame = pd.DataFrame([
            turn(0, 's', '선행 답'), turn(1, 'c', '배송 질문', 인텐트='첫 라벨', 장소='서울'),
            turn(2, 'c', '추가 질문', 인텐트='다른 라벨', 장소='부산|서울'),
            turn(3, 's', '3000원', 가격='3000원'), turn(4, 's', '4000원', 가격='4000원'),
            turn(5, 'c', '반품 질문'), turn(6, 's', '반품 답'), turn(7, 'c', '답 없는 질문'),
        ])
        qa = prepare_shop_qa(frame)
        self.assertEqual(qa.qa_id.tolist(), ['T|식품|1|1','T|식품|1|1-2'])
        self.assertEqual(qa.iloc[0].text, '배송 질문 추가 질문')
        self.assertEqual(qa.iloc[0].reply, '3000원 4000원')
        self.assertEqual(qa.iloc[0].reply_tmpl, '{가격} {가격}')
        self.assertEqual(qa.iloc[0].ent_장소, '서울|부산')
        self.assertEqual(qa.iloc[0].ent_가격, '')
        self.assertEqual(qa.iloc[0].intent, '첫 라벨')
        self.assertEqual(qa.attrs['pairing_audit']['leading_answer_turns'], 1)
        self.assertEqual(qa.attrs['pairing_audit']['unanswered_question_blocks'], 1)

    def test_qa_number_prevents_cross_pair_and_recovers_only_single_set(self):
        """c/c 복구는 상담 전체 QA가 하나일 때만. 다음 점원 말이 다른 QA이면 연결하지 않는다."""
        raw = pd.DataFrame([
            turn(1,'c','복구 질문',consult='single'),turn(2,'c','복구 답',consult='single',QA여부='a'),
            turn(1,'c','복구 금지 질문',consult='multi'),turn(2,'c','복구 금지 답',consult='multi',QA여부='a'),
            turn(3,'c','별도 질문',consult='multi',QA번호='2'),turn(4,'s','별도 답',consult='multi',QA번호='2'),
            turn(1,'c','짝 없는 다른 QA 질문',consult='cross',QA번호='1'),turn(2,'s','다른 QA의 답',consult='cross',QA번호='2'),
        ])
        qa=prepare_shop_qa(raw)
        self.assertEqual(set(qa.text), {'복구 질문','별도 질문'})
        self.assertEqual(qa.attrs['pairing_audit']['recovered_before_dedup'],1)

    def test_equal_sequence_clerk_questions_and_mixed_speakers_rejected(self):
        """동일 순번 Q/A, 점원 질문, 질문 묶음 안 화자 혼합은 채택하지 않는다."""
        raw=pd.DataFrame([
            turn(1,'c','순서 모름',consult='tie'),turn(1,'s','동일 순번 답',consult='tie'),
            turn(1,'s','점원 질문',consult='clerk',QA여부='q'),turn(2,'c','손님 답',consult='clerk',QA여부='a'),
            turn(1,'c','혼합 질문',consult='mixed'),turn(2,'s','점원 질문',consult='mixed',QA여부='q'),turn(3,'s','혼합 답',consult='mixed'),
        ])
        qa=prepare_shop_qa(raw)
        self.assertTrue(qa.empty)
        self.assertEqual(qa.attrs['pairing_audit']['rejected_sequence'],1)
        self.assertEqual(qa.attrs['pairing_audit']['rejected_speakers'],2)

    def test_exact_dedup_t_wins_but_different_reply_is_kept(self):
        """V를 먼저 읽어도 동일 쌍은 T만 남기며, 문의만 같고 답이 다르면 보존한다."""
        rows=[]
        for split,consult,reply in [('V','v','같은 답'),('T','t','같은 답'),('T','other','다른 답')]:
            rows += [turn(1,'c','같은 질문',consult=consult,split=split),turn(2,'s',reply,consult=consult,split=split)]
        qa=prepare_shop_qa(pd.DataFrame(rows))
        self.assertEqual(len(qa),2)
        self.assertEqual(set(qa.split),{'T'})
        self.assertEqual(set(qa.reply),{'같은 답','다른 답'})
        self.assertEqual(qa.attrs['pairing_audit']['T_V_duplicate_groups'],1)

    def test_hash_sampling_independent_of_order_chunks_and_seed(self):
        """파일 순서·배치·seed 변화로 캐시/학습 표본이 갈아엎어지지 않아야 한다."""
        raw=fixture_qa()
        config={'n_build':40,'n_train':80,'seed':42,'exclude_build_consults':True,'max_eval_rows':None}
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'qa.parquet'; dataset=ParquetBatchDataset(str(path),clean=True)
            dataset.save(iter([raw])); one=select_model_data(ParquetBatchSource(path,17),config)
            dataset.save(iter([raw.sample(frac=1,random_state=7)]))
            two=select_model_data(ParquetBatchSource(path,103),{**config,'seed':99})
            for left,right in zip(one[:2],two[:2]):
                self.assertEqual(left.qa_id.tolist(),right.qa_id.tolist())
            expected=sorted(raw.loc[raw.split=='T','qa_id'],key=lambda q:hashlib.md5(q.encode()).hexdigest())[:40]
            self.assertEqual(one[0].qa_id.tolist(),expected)
            self.assertEqual(set(one[2].qa_id),set(two[2].qa_id))
            self.assertEqual(set(one[3].qa_id),set(two[3].qa_id))

    def test_prepared_path_preserves_supplied_intent_labels_and_extra_columns(self):
        """완성 Parquet를 다시 짝짓거나 과거 병합표로 최신 라벨을 덮어쓰지 않는다."""
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'qa.parquet'; frame=fixture_qa().head(8).copy()
            frame['intent_clean']='최신 라벨';frame['intent_clean30']='추가 라벨'
            ParquetBatchDataset(str(path),clean=True).save(iter([frame]))
            config={'input_format':'qa_parquet','prepared_path':str(path),'batch_size':3}
            manifest=load_shop_csvs(folder,config)
            output=pd.concat(clean_intent_batches(stream_shop_qa(manifest,config),{'배송':'옛 라벨'},config),ignore_index=True)
            pd.testing.assert_frame_equal(output,frame,check_dtype=False)
            self.assertEqual(validate_prepared(path)['rows'],8)
            ParquetBatchDataset(str(path),clean=True).save(iter([pd.concat([frame,frame.head(1)],ignore_index=True)]))
            with self.assertRaisesRegex(ValueError,'검수 실패'):
                list(stream_shop_qa(manifest,config))

    def test_manual_fix_tracks_original_not_cluster_and_delete_is_empty(self):
        """캐시 번호가 바뀌어도 원문 교정은 유지하며 <삭제> 자체를 추천하지 않는다."""
        cache=pd.DataFrame({'cluster':[99],'reply1':['옛 원문'],'reply2':['제외할 문구']})
        fixes=pd.DataFrame({'군집':[1,2],'추천':[2,1],'원문':['옛 원문','제외할 문구'],'수정':['수정 문구','<삭제>']})
        result,changes=correct_cache_templates(cache,fixes)
        self.assertEqual(result.iloc[0].reply1,'수정 문구');self.assertEqual(result.iloc[0].reply2,'')
        self.assertEqual(len(changes),2)
        conflict=pd.concat([fixes,fixes.head(1).assign(수정='다른 수정')])
        with self.assertRaisesRegex(ValueError,'서로 다른 교정'):correct_cache_templates(cache,conflict)

    def test_conflicting_corrections_fail_before_reading_model_data(self):
        fixes=pd.DataFrame({"원문":["{크기}에요","{크기}에요"],"수정":["{크기}입니다.","{크기}예요."]})
        def unread_source():
            raise AssertionError("교정 검수 전에 모델 자료를 읽으면 안 된다")
            yield None
        with self.assertRaisesRegex(ValueError,"template_fixes.csv"):
            select_model_data(unread_source(),{},template_fixes=fixes)
        consistent=fixes.assign(수정=[" {크기}예요. ","{크기}예요."])
        self.assertEqual(validate_template_fixes(consistent),{"{크기}에요":"{크기}예요."})

    def test_anonymous_markers_and_short_query_rule(self):
        """익명 표시를 빈칸으로 바꾸되 영어 단어를 깨지 않는다. 짧은 문의만 차단한다."""
        self.assertEqual(templatize('oo oooo *** food #이름# #주소# #전화번호#',{}),'{조직} {조직} {조직} food {이름} {주소} {전화번호}')
        for text in ['네','뭐죠?',' 네 !!!','a b','!?']:self.assertTrue(too_short(text))
        for text in ['배송문의','a b c','배송비?']:self.assertFalse(too_short(text))
        self.assertEqual(FEATURES,['sim','sim_gap','purity','log_size','consistency','fact_rate','len_q','len_r','배송동작_jacc','처리_only_q','제품_jacc'])

    def test_runtime_short_query_does_not_change_probability_or_training_scores(self):
        """높은 모델 점수라도 2글자 문의는 hit=False. 후보/점수는 진단을 위해 보존한다."""
        from semcache_core.model import DecisionEngine
        engine=DecisionEngine.__new__(DecisionEngine)
        engine.threshold=.5;engine.metadata={'candidate_similarity':None,'model_version':'new'}
        engine.encoder_config={'model_name':'test-fixture','device':'cpu','pooling':'cls','prefix':'','max_seq_length':256}
        engine.encoder=TestEncoder();engine.lock=threading.Lock();engine.policy={}
        engine.vectors=np.array([[1,0,0,0,0,0],[0,1,0,0,0,0]],np.float32)
        engine.cache=pd.DataFrame({'cluster':[0,1],'reply1':['배송 답','반품 답'],'reply2':['',''],'intent':['배송','반품'],'category':['식품','식품'],
                                   'rep_text':['배송 문의','반품 문의'],'size':[10,10],'purity':[1.,1.],'consistency':[1.,1.],'fact_rate':[0.,0.]})
        class Classifier:
            def predict(self,x):
                assert x.columns.tolist()==FEATURES
                return np.ones(len(x))
        engine.clf=Classifier()
        result=engine.predict(pd.DataFrame({'text':['네!','배송문의'],'category':['식품','식품']}))
        self.assertEqual(result.hit.tolist(),[False,True]);self.assertEqual(result.probability.tolist(),[1.,1.])
        self.assertEqual(result.iloc[0].blocked_reason,'query_too_short');self.assertEqual(result.iloc[0].template,'')
        self.assertTrue(result.iloc[0].templates)
        engine.cache.loc[:,["reply1","reply2"]]=''
        missing=engine.recommend('배송문의','식품')
        self.assertFalse(missing['hit']);self.assertEqual(missing['blocked_reason'],'no_templates')

if __name__=='__main__':unittest.main()
