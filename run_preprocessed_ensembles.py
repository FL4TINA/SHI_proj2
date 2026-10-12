"""Bounded exhaustive ensemble experiment; never select with historical test.

Run with Python 3.13 and the verified runtime overlay. Immutable baseline inputs.
GPU encoders run in separate short-lived processes; classifiers use CPU 2 threads.
"""
from __future__ import annotations
import argparse
import gc
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from sklearn.metrics import average_precision_score, log_loss, roc_auc_score, brier_score_loss
from run_preprocessed_bge_lightgbm import FEATURES, feature_function, sha, save, service, metric

ROOT = Path(__file__).resolve().parent
BASE = Path(r'D:\SHI_proj2_experiments\20261008_preprocessed_bge_lightgbm')
OLD = Path(r'D:\SHI_proj2_experiments\20261007_105014_encoder_classifier_matrix')
OUT = Path(r'D:\SHI_proj2_experiments\20261008_preprocessed_ensemble_tuning')
TAGS = ['BGE', 'KR_SBERT', 'MiniLM', 'E5']
ENCODERS = {
 'BGE': dict(repo='BAAI/bge-m3',revision='5617a9f61b028005a4858fdac845db406aefb181',dimension=1024,prefix='',pooling='cls'),
 'KR_SBERT': dict(repo='snunlp/KR-SBERT-V40K-klueNLI-augSTS',revision='92c6c2c7032f680bff0f9f0c63fadd3f97e635b2',dimension=768,prefix='',pooling='mean'),
 'MiniLM': dict(repo='sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2',revision='e8f8c211226b894fcb81acc59f3b34ba3efd5f42',dimension=384,prefix='',pooling='mean'),
 'E5': dict(repo='intfloat/multilingual-e5-base',revision='d128750597153bb5987e10b1c3493a34e5a4502a',dimension=768,prefix='query: ',pooling='mean'),
}
FAMILIES = ['LightGBM','CatBoost','XGBoost','LogisticRegression']
PARAMS = {
 'LightGBM': [dict(num_leaves=63,min_child_samples=50,reg_lambda=0.,reg_alpha=0.),
              dict(num_leaves=31,min_child_samples=100,reg_lambda=5.,reg_alpha=0.)],
 'CatBoost': [dict(depth=6,min_data_in_leaf=50,l2_leaf_reg=3.),
             dict(depth=4,min_data_in_leaf=100,l2_leaf_reg=10.)],
 'XGBoost': [dict(max_depth=6,min_child_weight=10,reg_lambda=1.,reg_alpha=0.),
             dict(max_depth=4,min_child_weight=30,reg_lambda=10.,reg_alpha=1.)],
 'LogisticRegression': [dict(C=.1),dict(C=1.)],
}
EXTRA_PARAMS = {
 'LightGBM':[dict(num_leaves=127,min_child_samples=20,reg_lambda=0.,reg_alpha=0.),dict(num_leaves=31,min_child_samples=200,reg_lambda=10.,reg_alpha=1.)],
 'CatBoost':[dict(depth=8,min_data_in_leaf=20,l2_leaf_reg=1.),dict(depth=4,min_data_in_leaf=200,l2_leaf_reg=20.)],
 'XGBoost':[dict(max_depth=7,min_child_weight=1,reg_lambda=1.,reg_alpha=0.),dict(max_depth=4,min_child_weight=20,reg_lambda=20.,reg_alpha=1.)],
 'LogisticRegression':[dict(C=.01),dict(C=10.)],
}
SUBSETS = [list(c) for n in range(1,5) for c in itertools.combinations(TAGS,n)]
ROUTES = {'+'.join(c):c for c in SUBSETS}
THRESHOLDS = np.round(np.linspace(0,1,101),2)

def emit(stage, **values):
    data = dict(stage=stage,time=time.strftime('%Y-%m-%d %H:%M:%S'),**values)
    save(OUT/'progress.json',data)
    with (OUT/'events.jsonl').open('a',encoding='utf-8') as f:
        f.write(json.dumps(data,ensure_ascii=False,default=str)+'\n')
    print(json.dumps(data,ensure_ascii=True,default=str),flush=True)

def csv(path, rows):
    pd.DataFrame(rows).to_csv(path,index=False,encoding='utf-8-sig')

def weights():
    found = set()
    for a in itertools.product(range(5),repeat=4):
        if sum(a)==4: found.add(tuple(x/4 for x in a))
    for n in range(1,5):
        for subset in itertools.combinations(range(4),n):
            found.add(tuple(1/n if i in subset else 0. for i in range(4)))
    return sorted(found)

def specs():
    result = [dict(name='soft_'+str(i),method='soft',weights=list(w)) for i,w in enumerate(weights())]
    for n in range(2,5):
        for sub in itertools.combinations(range(4),n):
            for method in ['minimum','logit_mean']:
                result.append(dict(name=method+'_'+'_'.join(map(str,sub)),method=method,indices=list(sub)))
    return result

def combine(matrix,spec):
    if spec['method']=='soft': return matrix@np.array(spec['weights'])
    p=matrix[:,spec['indices']]
    if spec['method']=='minimum': return p.min(axis=1)
    p=np.clip(p,1e-7,1-1e-7)
    return 1/(1+np.exp(-np.mean(np.log(p/(1-p)),axis=1)))

def select(y,p,eligible):
    # Every equal score is accepted/rejected together. Exactly the stated .01 grid.
    bins=np.searchsorted(THRESHOLDS,p[eligible],side='right')-1
    n=np.bincount(bins,minlength=101)[::-1].cumsum()[::-1]
    correct=np.bincount(bins,weights=y[eligible],minlength=101)[::-1].cumsum()[::-1]
    precision=np.divide(correct,n,out=np.zeros(101),where=n>0)
    good=np.flatnonzero((n>=200)&(precision>=.95))
    ix=max(good,key=lambda i:(n[i],THRESHOLDS[i])) if len(good) else None
    threshold=float(THRESHOLDS[ix]) if ix is not None else 1.01
    return dict(threshold=threshold,**service(y,p,eligible,threshold))

def initialize():
    OUT.mkdir(parents=True,exist_ok=True)
    for p in ['embeddings','features','models','predictions','curves','graphs','locks','tmp']:
        (OUT/p).mkdir(exist_ok=True)
    # Must be saved BEFORE any new fitting or access to the historical test labels.
    plan=dict(created_at=time.strftime('%Y-%m-%d %H:%M:%S'),baseline=str(BASE),
      source_hashes={p:sha(BASE/'data'/p) for p in ['cache.parquet','train_queries.parquet','val_queries.parquet']},
      source_dataset_hash=json.loads((BASE/'prepared.json').read_text(encoding='utf-8')).get('input_sha256'),
      encoder_configs=ENCODERS,embedding_subsets=ROUTES,embedding_weight_search='all 15 nonempty subsets; equal cosine weights within each subset; no arbitrary continuous embedding weight optimization',
      features=FEATURES,cache_items=595,encoder_updates=0,maximum_tokens=128,
      classifier_grid=PARAMS,classifier_trials=120,classifier_seeds=[42],
      seed_repeats=[17,73],seed_repeat_scope='validation winner and BGE single comparator; report sensitivity without replacement',
      ensemble_specs=specs(),ensemble_candidates=15*len(specs()),
      training_split='original train consultation bucket==0 for early stop; all other buckets for fitting',
      validation_partition='MD5(ensemble-audit|consult_id) mod 10 < 3: locked audit; remaining: tuning',
      objective='tuning precision>=.95, at least200 recommendations, maximum coverage; AP breaks coverage ties',
      threshold_grid=THRESHOLDS.tolist(),maximum_iterations=dict(LightGBM=2000,CatBoost=1500,XGBoost=1500,LogisticRegression=2000),
      patience=100,early_stopping_metrics=dict(LightGBM='AP',CatBoost='Logloss',XGBoost='Logloss',LogisticRegression='solver convergence'),
      test_rule='Freeze all 15 route winners, 60 family comparators, baseline and overall winner before audit and historical test; evaluate all frozen items, do not replace winner',
      label='retrieved cache majority intent equals query intent; proxy, not human factual reply correctness',
      score_semantics='classifier probabilities only mixed for SAME retrieved candidate; cosine averaging retrieves common candidate first',
      fitting_threads=2,stacking='not included; avoids in-sample meta training; this is a bounded exhaustive soft/conservative ensemble search',
      test_status='previously exposed benchmark; not independent final evaluation; validation audit also historical source',
      references=['https://scikit-learn.org/stable/modules/ensemble.html#voting-classifier',
                  'https://lightgbm.readthedocs.io/en/stable/Parameters.html',
                  'https://catboost.ai/en/docs/concepts/overfitting-detector',
                  'https://xgboost.readthedocs.io/en/stable/python/python_api.html'])
    if (OUT/'protocol.json').exists():
        old=json.loads((OUT/'protocol.json').read_text(encoding='utf-8'))
        for key in ['source_hashes','embedding_subsets','classifier_grid','ensemble_specs']:
            assert old[key]==plan[key],key
    else: save(OUT/'protocol.json',plan)
    tq=pd.read_parquet(BASE/'data/train_queries.parquet')
    vq=pd.read_parquet(BASE/'data/val_queries.parquet')
    audit=vq.consult_id.map(lambda x:int(hashlib.md5(('ensemble-audit|'+x).encode()).hexdigest(),16)%10<3).to_numpy()
    np.save(OUT/'validation_audit_mask.npy',audit)
    assert set(vq.loc[audit,'consult_id']).isdisjoint(set(vq.loc[~audit,'consult_id']))
    rows=[]
    for name,q in [('fit',tq[tq.bucket.ne(0)]),('stop',tq[tq.bucket.eq(0)]),('tune',vq[~audit]),('audit',vq[audit])]:
        rows.append(dict(partition=name,rows=len(q),consultations=q.consult_id.nunique(),duplicate_text_fraction=q.text.duplicated().mean(),existing_fraction=q.seen_training_expression.mean(),categories=q.category.value_counts().to_dict()))
    save(OUT/'population.json',rows)
    save(OUT/'versions.json',dict(python=sys.version,packages={n:__import__('importlib.metadata',fromlist=['version']).version(n) for n in ['lightgbm','catboost','xgboost','scikit-learn','numpy','pandas','pyarrow','joblib']}))
    emit('protocol_frozen',routes=15,classifier_trials=120,ensemble_candidates=15*len(specs()),populations=rows)

def embedding_path(tag,split):
    return BASE/'embeddings'/f'{split}.npy' if tag=='BGE' else OUT/'embeddings'/tag/f'{split}.npy'

def encode(tag,parts):
    import torch
    from sentence_transformers import SentenceTransformer
    cfg=ENCODERS[tag]
    torch.set_num_threads(2)
    assert torch.cuda.is_available()
    model=SentenceTransformer(str(OLD/'fp16_models'/tag),device='cuda',local_files_only=True,
        model_kwargs={'use_safetensors':True,'dtype':torch.float16})
    model.max_seq_length=128; model.eval()
    assert model[1].pooling_mode==cfg['pooling']
    for p in model.parameters(): p.requires_grad_(False)
    dest=OUT/'embeddings'/tag; dest.mkdir(exist_ok=True)
    for split in parts:
        if split=='test': assert (OUT/'locks/final_selection.json').exists()
        src=BASE/'data'/('cache.parquet' if split=='cache' else f'{split}_queries.parquet')
        q=pd.read_parquet(src); texts=q.rep_text if split=='cache' else q.text
        file=dest/f'{split}.npy'; marker=dest/f'{split}.json'
        signature=dict(source=sha(src),weights=sha(OLD/'fp16_models'/tag/'model.safetensors'),encoder=cfg,max_tokens=128,batch=128)
        done=0
        if marker.exists():
            record=json.loads(marker.read_text(encoding='utf-8')); assert record['signature']==signature
            done=record['done']
            if done==len(texts): assert record['sha256']==sha(file); continue
        a=np.lib.format.open_memmap(file,mode='r+' if done else 'w+',dtype='float32',shape=(len(texts),cfg['dimension']))
        before=time.perf_counter()
        for start in range(done,len(texts),2000):
            sub=texts.iloc[start:start+2000]
            unique=sub.drop_duplicates().tolist(); encoded=[cfg['prefix']+s for s in unique]
            vec=model.encode(encoded,batch_size=128,normalize_embeddings=True,convert_to_numpy=True,show_progress_bar=False).astype('float32')
            vec/=np.maximum(np.linalg.norm(vec,axis=1,keepdims=True),1e-12)
            a[start:start+len(sub)]=vec[pd.Index(unique).get_indexer(sub)]
            a.flush(); save(marker,dict(signature=signature,done=start+len(sub),total=len(texts)))
            if start%10000==0 or start+len(sub)==len(texts): emit('encoding',encoder=tag,split=split,done=start+len(sub),total=len(texts),seconds=time.perf_counter()-before)
        save(marker,dict(signature=signature,done=len(texts),total=len(texts),sha256=sha(file),seconds=time.perf_counter()-before))
    del model; gc.collect(); torch.cuda.empty_cache()

def encoding_worker(parts):
    env=os.environ.copy()
    env['PYTHONPATH']=str(OLD/'runtime')+';'+str(ROOT/'.download_info/cuda_runtime_2.6.0_pending')+';'+str(ROOT)
    for name in ['TEMP','TMP','HF_HOME','CUDA_CACHE_PATH']: env[name]=str(OUT/'tmp')
    for tag in ['MiniLM','KR_SBERT','E5']:
        subprocess.run([sys.executable,str(Path(__file__)), '--stage','encode','--encoder',tag,'--parts',*parts],env=env,check=True)

def build_features(part):
    if part=='test': assert (OUT/'locks/final_selection.json').exists()
    q=pd.read_parquet(BASE/'data'/f'{part}_queries.parquet')
    cache=pd.read_parquet(BASE/'data/cache.parquet'); fn=feature_function(BASE)
    # BGE-only exact same historical features. Unchanged immutable retrieval data.
    folder=OUT/'features/BGE'; folder.mkdir(exist_ok=True)
    if not (folder/f'{part}.parquet').exists(): shutil.copy2(BASE/'features'/f'{part}.parquet',folder/f'{part}.parquet')
    cs={tag:np.load(embedding_path(tag,'cache'),mmap_mode='r') for tag in TAGS}
    qs={tag:np.load(embedding_path(tag,part),mmap_mode='r') for tag in TAGS}
    pending=[r for r in ROUTES if r!='BGE' and not (OUT/'features'/r/f'{part}.parquet').exists()]
    if not pending:
        emit('all_feature_files_reused',split=part,routes=15)
        return
    relevant=q.intent.map(cache.intent.value_counts()).fillna(0).to_numpy()
    for route in pending:
        folder=OUT/'features'/route; folder.mkdir(exist_ok=True)
    # Chunk output permits resume after interruption without all-route memory accumulation.
    started=time.perf_counter()
    for start in range(0,len(q),2000):
        sub=q.iloc[start:start+2000].reset_index(drop=True)
        score={tag:np.clip(qs[tag][start:start+len(sub)]@cs[tag].T,-1,1) for tag in TAGS}
        for route in pending:
            folder=OUT/'features'/route/part; folder.mkdir(exist_ok=True)
            file=folder/f'{start:07d}.parquet'
            if file.exists(): continue
            s=sum(score[tag] for tag in ROUTES[route])/len(ROUTES[route])
            order=np.argsort(-s,axis=1,kind='stable'); candidate=order[:,0]
            s1,s2=np.take_along_axis(s,order[:,:2],axis=1).T
            d=fn(sub[['text','category']],s1,s2,candidate,cache)
            assert d.columns.tolist()==FEATURES
            rel=cache.intent.to_numpy()[order]==sub.intent.to_numpy()[:,None]
            has=rel.any(axis=1); rank=np.where(has,rel.argmax(axis=1)+1,0)
            d['y']=rel[:,0].astype('int8'); d['candidate']=candidate
            d['RR']=np.divide(1.,rank,out=np.zeros(len(sub)),where=rank>0)
            for k in [1,5]:
                h=rel[:,:k].sum(axis=1)
                d[f'Hit{k}']=(h>0).astype('int8')
                d[f'Recall{k}']=np.divide(h,relevant[start:start+len(sub)],out=np.zeros(len(sub)),where=relevant[start:start+len(sub)]>0)
            d['source_id']=sub.source_id.to_numpy()
            d['too_short']=sub.text.map(lambda s:len(re.sub(r'[^0-9A-Za-z가-힣]','',s))<3).to_numpy()
            d['self_text_in_cache']=sub.text.isin(set(cache.rep_text)).to_numpy()
            d['available_reply']=(cache.reply1.ne('')|cache.reply2.ne('')).to_numpy()[candidate]
            assert np.isfinite(d[FEATURES].to_numpy()).all()
            d.to_parquet(file,index=False)
        if start%10000==0 or start+len(sub)==len(q): emit('feature_combinations',split=part,done=start+len(sub),total=len(q),routes=len(pending),seconds=time.perf_counter()-started)
    for route in pending:
        rows=[pd.read_parquet(p) for p in sorted((OUT/'features'/route/part).glob('*.parquet'))]
        d=pd.concat(rows,ignore_index=True)
        assert np.array_equal(d.source_id,q.source_id)
        d.to_parquet(OUT/'features'/route/f'{part}.parquet',index=False)
        del rows,d; gc.collect()
    emit('features_completed',split=part,routes=15,seconds=time.perf_counter()-started)

def predict(bundle,d,last=False):
    m=bundle['model']; x=d[FEATURES]; n=bundle['last_iteration'] if last else bundle['best_iteration']
    if bundle['family']=='LightGBM': return m.predict(x,num_iteration=n)
    if bundle['family']=='CatBoost': return m.predict_proba(x,ntree_end=n)[:,1]
    if bundle['family']=='XGBoost': return m.predict_proba(x,iteration_range=(0,n))[:,1]
    return m.predict_proba(x)[:,1]

def fit(route,family,config,d,fitmask,stopmask,seed=42):
    name=f'{route}__{family}__{config}__{seed}'
    path=OUT/'models'/f'{name}.joblib'
    if path.exists(): return joblib.load(path)
    params=(PARAMS[family]+EXTRA_PARAMS[family])[config]
    xf,xs=d.loc[fitmask,FEATURES],d.loc[stopmask,FEATURES]
    yf,ys=d.y.to_numpy()[fitmask],d.y.to_numpy()[stopmask]
    before=time.perf_counter(); history={}; emit('fitting',model=name,fit_rows=len(xf),stop_rows=len(xs))
    if family=='LightGBM':
        import lightgbm as lgb
        capture={'last':None,'AP':-np.inf,'iteration':0}
        def callback(env):
            ap=next(x[2] for x in env.evaluation_result_list if x[0]=='stop' and x[1]=='average_precision')
            if ap>capture['AP']:
                capture['AP']=ap; capture['iteration']=env.iteration
            # Serialize only the terminal model, before early_stopping truncates it.
            if env.iteration-capture['iteration']>=100 or env.iteration==1999:
                capture['last']=env.model.model_to_string(num_iteration=-1)
            if env.iteration%200==0: emit('training_iteration',model=name,iteration=env.iteration+1)
        callback.order=29
        m=lgb.LGBMClassifier(n_estimators=2000,learning_rate=.05,subsample=.8,subsample_freq=1,colsample_bytree=.8,
            n_jobs=2,verbosity=-1,random_state=seed,metric=['average_precision','binary_logloss'],**params)
        m.fit(xf,yf,eval_set=[(xf,yf),(xs,ys)],eval_names=['fit','stop'],
            callbacks=[lgb.record_evaluation(history),callback,lgb.early_stopping(100,first_metric_only=True,verbose=False)])
        best=m.best_iteration_; assert capture['last'] is not None
        m=lgb.Booster(model_str=capture['last']); last=m.num_trees()
    elif family=='CatBoost':
        from catboost import CatBoostClassifier
        class Progress:
            def after_iteration(self,info):
                if info.iteration%200==1: emit('training_iteration',model=name,iteration=info.iteration)
                return True
        m=CatBoostClassifier(iterations=1500,learning_rate=.05,loss_function='Logloss',eval_metric='Logloss',
            grow_policy='Depthwise',bootstrap_type='Bernoulli',subsample=.8,rsm=.8,random_seed=seed,
            thread_count=2,allow_writing_files=False,verbose=False,**params)
        m.fit(xf,yf,eval_set=(xs,ys),early_stopping_rounds=100,use_best_model=False,callbacks=[Progress()])
        best=m.get_best_iteration()+1; last=m.tree_count_; history=m.get_evals_result()
    elif family=='XGBoost':
        import xgboost as xgb
        class Progress(xgb.callback.TrainingCallback):
            def after_iteration(self,model,epoch,evals_log):
                if epoch%200==0: emit('training_iteration',model=name,iteration=epoch+1)
                return False
        m=xgb.XGBClassifier(n_estimators=1500,learning_rate=.05,objective='binary:logistic',tree_method='hist',device='cpu',
            subsample=.8,colsample_bytree=.8,n_jobs=2,random_state=seed,eval_metric=['aucpr','logloss'],
            early_stopping_rounds=100,callbacks=[Progress()],**params)
        m.fit(xf,yf,eval_set=[(xf,yf),(xs,ys)],verbose=False)
        best=m.best_iteration+1; last=m.get_booster().num_boosted_rounds(); history=m.evals_result(); m.callbacks=None
    else:
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler
        from sklearn.linear_model import LogisticRegression
        m=make_pipeline(StandardScaler(),LogisticRegression(max_iter=2000,tol=1e-4,random_state=seed,**params))
        m.fit(xf,yf); best=last=int(m[-1].n_iter_.max())
    rows=[dict(iteration=i+1,partition=p,metric=metricname,value=float(v)) for p,items in history.items() for metricname,seq in items.items() for i,v in enumerate(seq)]
    csv(OUT/'curves'/f'{name}.csv',rows)
    bundle=dict(name=name,route=route,family=family,config=config,parameters=params,seed=seed,model=m,
        best_iteration=int(best),last_iteration=int(last),seconds=time.perf_counter()-before,features=FEATURES,
        fit_rows=len(xf),stop_rows=len(xs),patience=100 if family!='LogisticRegression' else None)
    for part,mask in [('fit',fitmask),('stop',stopmask)]:
        p=predict(bundle,d.loc[mask]); plast=predict(bundle,d.loc[mask],True)
        bundle[part+'_metrics']=metric(d.y.to_numpy()[mask],p)
        bundle[part+'_last_metrics']=metric(d.y.to_numpy()[mask],plast)
    joblib.dump(bundle,path)
    save(OUT/'models'/f'{name}.json',{k:v for k,v in bundle.items() if k!='model'})
    emit('fitted',model=name,best=best,last=last,seconds=bundle['seconds'])
    return bundle

def train_all():
    if (OUT/'locks/final_selection.json').exists(): return
    tq=pd.read_parquet(BASE/'data/train_queries.parquet')
    fitmask=tq.bucket.ne(0).to_numpy(); stopmask=~fitmask
    vq=pd.read_parquet(BASE/'data/val_queries.parquet'); tune=~np.load(OUT/'validation_audit_mask.npy')
    trials=[]; combinations=[]; locks=[]
    for ri,route in enumerate(ROUTES):
        d=pd.read_parquet(OUT/'features'/route/'train.parquet'); v=pd.read_parquet(OUT/'features'/route/'val.parquet')
        assert np.array_equal(d.source_id,tq.source_id) and np.array_equal(v.source_id,vq.source_id)
        eligible=(~v.too_short & v.available_reply).to_numpy(); y=v.y.to_numpy()
        familybest=[]; probs=[]
        for family in FAMILIES:
            candidates=[]
            for config in range(2):
                b=fit(route,family,config,d,fitmask,stopmask)
                p=predict(b,v)
                record=dict(route=route,family=family,config=config,name=b['name'],best_iteration=b['best_iteration'],last_iteration=b['last_iteration'],seconds=b['seconds'],
                    **select(y[tune],p[tune],eligible[tune]),**{'tune_'+k:vv for k,vv in metric(y[tune],p[tune]).items()},
                    **{'fit_'+k:vv for k,vv in b['fit_metrics'].items()},**{'stop_'+k:vv for k,vv in b['stop_metrics'].items()})
                plast=predict(b,v,True)
                record.update({'tune_last_'+k:vv for k,vv in metric(y[tune],plast[tune]).items()})
                trials.append(record); candidates.append((record,p,b['name']))
                csv(OUT/'classifier_trials.csv',trials)
            winner=max(candidates,key=lambda z:(z[0]['coverage'],z[0]['tune_AP'],-z[0]['config']))
            familybest.append(winner[2]); probs.append(winner[1])
        matrix=np.column_stack(probs)
        np.save(OUT/'predictions'/f'{route}__val_family.npy',matrix)
        items=[]
        for spec in specs():
            p=combine(matrix,spec)
            record=dict(route=route,name=spec['name'],method=spec['method'],weights=json.dumps(spec.get('weights',spec.get('indices'))),**select(y[tune],p[tune],eligible[tune]))
            combinations.append(record); items.append((record,spec))
        chosen=max(items,key=lambda z:(z[0]['coverage'],z[0]['precision'] or 0,-z[0]['threshold']))
        rec,spec=chosen
        lock=dict(route=route,family_models=familybest,ensemble=spec,tuning=rec,
            family_comparators=[dict(model=nm,threshold=next(r['threshold'] for r in trials if r['name']==nm)) for nm in familybest])
        locks.append(lock); save(OUT/'locks'/f'{route}.json',lock); csv(OUT/'ensemble_trials.csv',combinations)
        emit('route_tuned',route=route,completed=ri+1,total=15,**{k:rec[k] for k in ['threshold','coverage','precision','recommendations']})
        del d,v,matrix,probs; gc.collect()
    selected=max(locks,key=lambda z:(z['tuning']['coverage'],z['tuning']['precision'] or 0))
    save(OUT/'locks/final_selection.json',dict(selected=selected,routes=locks,
      selection_only='tuning 70% validation; no audit/test metric inspected',locked_at=time.strftime('%Y-%m-%d %H:%M:%S'),
      model_hashes={p.name:sha(p) for p in (OUT/'models').glob('*.joblib')},baseline=dict(route='BGE',file=str(BASE/'models/all_regularized.txt'),threshold=.84),
      evaluated_items='15 fixed route winners + 60 fixed family comparators + unchanged baseline; no audit/test replacement'))
    emit('all_selections_locked',winner=selected['route'],tuning=selected['tuning'],trials=len(trials),ensemble_candidates=len(combinations))

def refine_top_routes():
    if (OUT/'locks/refinement_completed.json').exists(): return
    # Adaptive refinement is confined to tuning; audit/test have not been scored.
    assert not (OUT/'final_metrics.csv').exists(), 'Refinement cannot follow audit/test inspection'
    coarse=json.loads((OUT/'locks/final_selection.json').read_text(encoding='utf-8'))
    save(OUT/'locks/coarse_selection.json',coarse)
    top=sorted(coarse['routes'],key=lambda r:(r['tuning']['coverage'],r['tuning']['precision'] or 0),reverse=True)[:3]
    plan=dict(recorded_at=time.strftime('%Y-%m-%d %H:%M:%S'),reason='tuning-only coarse ranking; expand complexity and regularization before any audit/test score',
        routes=[r['route'] for r in top],extra_params=EXTRA_PARAMS,additional_fits=24,
        additional_ensemble_candidates=3*len(specs()),no_audit_or_test_for_selection=True,same_caps_and_stopping_as_coarse=True)
    save(OUT/'refinement_protocol.json',plan)
    tq=pd.read_parquet(BASE/'data/train_queries.parquet'); vq=pd.read_parquet(BASE/'data/val_queries.parquet')
    fm=tq.bucket.ne(0).to_numpy(); sm=~fm; tune=~np.load(OUT/'validation_audit_mask.npy')
    trials=pd.read_csv(OUT/'classifier_trials.csv').to_dict('records')
    ensembles=pd.read_csv(OUT/'ensemble_trials.csv').to_dict('records')
    for row in ensembles: row.setdefault('phase','coarse')
    for original in top:
        route=original['route']; d=pd.read_parquet(OUT/'features'/route/'train.parquet'); v=pd.read_parquet(OUT/'features'/route/'val.parquet')
        eligible=(~v.too_short & v.available_reply).to_numpy(); y=v.y.to_numpy(); familybest=[]; probabilities=[]
        for family in FAMILIES:
            options=[]
            for config in range(4):
                b=fit(route,family,config,d,fm,sm); p=predict(b,v)
                record=dict(route=route,family=family,config=config,name=b['name'],best_iteration=b['best_iteration'],last_iteration=b['last_iteration'],seconds=b['seconds'],
                    **select(y[tune],p[tune],eligible[tune]),**{'tune_'+k:val for k,val in metric(y[tune],p[tune]).items()},
                    **{'fit_'+k:val for k,val in b['fit_metrics'].items()},**{'stop_'+k:val for k,val in b['stop_metrics'].items()})
                if config>=2:
                    plast=predict(b,v,True); record.update({'tune_last_'+k:val for k,val in metric(y[tune],plast[tune]).items()})
                    trials=[r for r in trials if r['name']!=b['name']]+[record]
                    csv(OUT/'classifier_trials.csv',trials)
                options.append((record,p,b['name']))
            selected=max(options,key=lambda z:(z[0]['coverage'],z[0]['tune_AP'],-z[0]['config']))
            familybest.append(selected[2]); probabilities.append(selected[1])
        matrix=np.column_stack(probabilities); np.save(OUT/'predictions'/f'{route}__val_family.npy',matrix)
        items=[]
        for spec in specs():
            p=combine(matrix,spec)
            rec=dict(route=route,name=spec['name'],phase='refined',method=spec['method'],weights=json.dumps(spec.get('weights',spec.get('indices'))),**select(y[tune],p[tune],eligible[tune]))
            items.append((rec,spec))
        # Restart replaces incomplete rows, never appends duplicate refinement results.
        ensembles=[r for r in ensembles if not(r['route']==route and r.get('phase')=='refined')]+[z[0] for z in items]
        csv(OUT/'ensemble_trials.csv',ensembles)
        rec,spec=max(items,key=lambda z:(z[0]['coverage'],z[0]['precision'] or 0,-z[0]['threshold']))
        updated=dict(route=route,phase='refined',family_models=familybest,ensemble=spec,tuning=rec,
            family_comparators=[dict(model=nm,threshold=next(r['threshold'] for r in trials if r['name']==nm)) for nm in familybest])
        # Expanding a search must retain the already available coarse winner.
        standalone_comparators=updated['family_comparators']
        if (rec['coverage'],rec['precision'] or 0)<(original['tuning']['coverage'],original['tuning']['precision'] or 0):
            updated=dict(original,phase='coarse_retained',family_comparators=standalone_comparators)
        updated['refinement_best']=rec
        coarse['routes']=[updated if r['route']==route else r for r in coarse['routes']]
        save(OUT/'locks'/f'{route}.json',updated)
        emit('route_refined',route=route,coverage=rec['coverage'],precision=rec['precision'],threshold=rec['threshold'])
        del d,v,matrix,probabilities; gc.collect()
    coarse['selected']=max(coarse['routes'],key=lambda r:(r['tuning']['coverage'],r['tuning']['precision'] or 0))
    coarse['locked_at']=time.strftime('%Y-%m-%d %H:%M:%S'); coarse['refinement']=plan
    coarse['model_hashes']={p.name:sha(p) for p in (OUT/'models').glob('*.joblib')}
    save(OUT/'locks/final_selection.json',coarse)
    save(OUT/'locks/refinement_completed.json',dict(models=len(trials),ensemble_candidates=len(ensembles),selected=coarse['selected']['route']))
    emit('refined_selections_locked',winner=coarse['selected']['route'],models=len(trials),ensemble_candidates=len(ensembles))

def metrics(y,p):
    return dict(**metric(y,p),Brier=float(brier_score_loss(y,p)))

def groups(q,d):
    counts=q.text.map(lambda s:len(s.split())).to_numpy(); seen=q.seen_training_expression.to_numpy()
    out={'all':np.ones(len(q),bool),'existing':seen,'new':~seen,'no_exact_cache_self':~d.self_text_in_cache.to_numpy(), 'unique_text_no_cache_self':~q.text.duplicated().to_numpy() & ~d.self_text_in_cache.to_numpy()}
    for key,m in [('1~3어절',counts<=3),('4~7어절',(counts>=4)&(counts<=7)),('8어절 이상',counts>=8)]:
        out[key]=m; out[key+'|existing']=m&seen; out[key+'|new']=m&~seen
    out.update({'category:'+str(c):q.category.eq(c).to_numpy() for c in sorted(q.category.unique())})
    return out

def evaluate():
    lock=json.loads((OUT/'locks/final_selection.json').read_text(encoding='utf-8'))
    audit=np.load(OUT/'validation_audit_mask.npy'); rows=[]; subs=[]; retrieval=[]; gaps=[]; checks=[]
    for split in ['train','val','test']:
        q=pd.read_parquet(BASE/'data'/f'{split}_queries.parquet')
        parts={'fit':q.bucket.ne(0).to_numpy(),'stop':q.bucket.eq(0).to_numpy()} if split=='train' else ({'tune':~audit,'audit':audit,'validation_full':np.ones(len(q),bool)} if split=='val' else {'test':np.ones(len(q),bool)})
        for r in lock['routes']:
            route=r['route']; d=pd.read_parquet(OUT/'features'/route/f'{split}.parquet')
            assert np.array_equal(d.source_id,q.source_id)
            eligible=(~d.too_short & d.available_reply).to_numpy(); y=d.y.to_numpy(); matrix=[]
            for nm in r['family_models']:
                b=joblib.load(OUT/'models'/f'{nm}.joblib'); matrix.append(predict(b,d)); del b
            matrix=np.column_stack(matrix); p=combine(matrix,r['ensemble'])
            np.save(OUT/'predictions'/f'{route}__{split}_winner.npy',p)
            items=[('ensemble',p,r['tuning']['threshold'])]
            for i,c in enumerate(r['family_comparators']):
                if c['model']==r['family_models'][i]: cp=matrix[:,i]
                else:
                    cb=joblib.load(OUT/'models'/f'{c["model"]}.joblib'); cp=predict(cb,d); del cb
                items.append((FAMILIES[i],cp,c['threshold']))
            if route=='BGE':
                import lightgbm as lgb
                m=lgb.Booster(model_file=str(BASE/'models/all_regularized.txt')); bp=m.predict(d[FEATURES]); items.append(('original_BGE_LightGBM',bp,.84))
            for part,mask in parts.items():
                retrieval.append(dict(route=route,partition=part,rows=int(mask.sum()),positive_rate=float(y[mask].mean()),
                    **{col:float(d.loc[mask,col].mean()) for col in ['Hit1','Hit5','Recall1','Recall5','RR']},
                    exact_cache_self_fraction=float(d.loc[mask,'self_text_in_cache'].mean())))
                for name,pred,threshold in items:
                    rows.append(dict(route=route,model=name,partition=part,threshold=threshold,**metrics(y[mask],pred[mask]),**service(y[mask],pred[mask],eligible[mask],threshold)))
                    if name=='ensemble' or name=='original_BGE_LightGBM':
                        for group,gmask in groups(q,d).items():
                            sm=mask&gmask
                            if sm.any(): subs.append(dict(route=route,model=name,partition=part,subgroup=group,threshold=threshold,**service(y[sm],pred[sm],eligible[sm],threshold)))
            if split=='val':
                # Correlation is diagnostic only, never additional candidate selection.
                save(OUT/'predictions'/f'{route}__tune_correlation.json',dict(families=FAMILIES,correlation=np.corrcoef(matrix[~audit].T).tolist(),different_binary_decision_fraction={FAMILIES[i]+'_'+FAMILIES[j]:float(((matrix[~audit,i]>=.5)!=(matrix[~audit,j]>=.5)).mean()) for i in range(4) for j in range(i+1,4)}))
            if split=='test':
                for nm in dict.fromkeys(r['family_models']+[c['model'] for c in r['family_comparators']]):
                    b=joblib.load(OUT/'models'/f'{nm}.joblib'); before=predict(b,d.iloc[:100]); b2=joblib.load(OUT/'models'/f'{nm}.joblib'); after=predict(b2,d.iloc[:100])
                    assert np.array_equal(before,after)
                    changed=d.iloc[:100].copy(); changed['y']=1-changed['y']; assert np.array_equal(before,predict(b2,changed))
                    checks.append(dict(model=nm,reload_exact=True,gold_label_does_not_change_prediction=True,feature_columns=b['features'],model_bytes=(OUT/'models'/f'{nm}.joblib').stat().st_size))
                    del b,b2
            del d,matrix; gc.collect()
            emit('final_evaluation',split=split,route=route)
        csv(OUT/'final_metrics.csv',rows); csv(OUT/'subgroup_metrics.csv',subs); csv(OUT/'retrieval_metrics.csv',retrieval)
    save(OUT/'functional_checks.json',checks)
    df=pd.DataFrame(rows)
    for route in ROUTES:
        for model in ['ensemble']+FAMILIES:
            g=df[(df.route==route)&(df.model==model)].set_index('partition')
            gaps.append(dict(route=route,model=model,fit_AP=g.loc['fit','AP'],stop_AP=g.loc['stop','AP'],tune_AP=g.loc['tune','AP'],audit_AP=g.loc['audit','AP'],test_AP=g.loc['test','AP'],
                fit_minus_tune_AP=g.loc['fit','AP']-g.loc['tune','AP'],fit_minus_stop_AP=g.loc['fit','AP']-g.loc['stop','AP'],tune_minus_audit_coverage=g.loc['tune','coverage']-g.loc['audit','coverage']))
    csv(OUT/'generalization_gaps.csv',gaps)
    emit('final_evaluation_completed',rows=len(rows),subgroups=len(subs),checks=len(checks))

def repeat_seeds():
    lock=json.loads((OUT/'locks/final_selection.json').read_text(encoding='utf-8'))
    routes=list(dict.fromkeys([lock['selected']['route'],'BGE']))
    tq=pd.read_parquet(BASE/'data/train_queries.parquet'); vq=pd.read_parquet(BASE/'data/val_queries.parquet'); testq=pd.read_parquet(BASE/'data/test_queries.parquet')
    fitmask=tq.bucket.ne(0).to_numpy(); stopmask=~fitmask; audit=np.load(OUT/'validation_audit_mask.npy'); records=[]
    for route in routes:
        r=next(z for z in lock['routes'] if z['route']==route)
        ds={s:pd.read_parquet(OUT/'features'/route/f'{s}.parquet') for s in ['train','val','test']}
        # No new selection: use SAME config, ensemble weights and threshold for each seed.
        for seed in [17,73]:
            matrix={s:[] for s in ds}; iterations=[]
            for nm in r['family_models']:
                original=json.loads((OUT/'models'/f'{nm}.json').read_text(encoding='utf-8'))
                b=fit(route,original['family'],original['config'],ds['train'],fitmask,stopmask,seed)
                iterations.append(b['best_iteration'])
                for s,d in ds.items(): matrix[s].append(predict(b,d))
                del b
            for s in ['val','test']:
                d=ds[s]; p=combine(np.column_stack(matrix[s]),r['ensemble']); elig=(~d.too_short & d.available_reply).to_numpy()
                for name,mask in ({'tune':~audit,'audit':audit} if s=='val' else {'test':np.ones(len(d),bool)}).items():
                    records.append(dict(route=route,seed=seed,partition=name,iterations=json.dumps(iterations),threshold=r['tuning']['threshold'],**metrics(d.y.to_numpy()[mask],p[mask]),**service(d.y.to_numpy()[mask],p[mask],elig[mask],r['tuning']['threshold'])))
            csv(OUT/'seed_sensitivity.csv',records); emit('seed_sensitivity',route=route,seed=seed)
        del ds; gc.collect()

def finish():
    # Publication-ready plots, no document dependencies in the ML runtime.
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    df=pd.read_csv(OUT/'final_metrics.csv')
    winner=json.loads((OUT/'locks/final_selection.json').read_text(encoding='utf-8'))['selected']
    chosen=df[(df.model=='ensemble')&(df.partition.isin(['tune','audit','test']))]
    fig,axes=plt.subplots(1,2,figsize=(11,4.6))
    for part in ['tune','audit','test']:
        d=chosen[chosen.partition==part].set_index('route').reindex(ROUTES)
        axes[0].plot(range(15),100*d.precision,marker='o',label=part)
        axes[1].plot(range(15),100*d.coverage,marker='o',label=part)
    for ax,title in zip(axes,['Recommendation precision (%)','Coverage (%)']):
        ax.set_title(title); ax.set_xticks(range(15),[str(i+1) for i in range(15)]); ax.set_xlabel('Retrieval route ID (report table)'); ax.legend(); ax.grid(alpha=.2)
    axes[0].axhline(95,linestyle='--',color='grey'); fig.tight_layout(); fig.savefig(OUT/'graphs/ensemble_generalization.png',dpi=170); plt.close(fig)
    for nm in winner['family_models']:
        b=json.loads((OUT/'models'/f'{nm}.json').read_text(encoding='utf-8'))
        curve=pd.read_csv(OUT/'curves'/f'{nm}.csv') if (OUT/'curves'/f'{nm}.csv').stat().st_size>5 else pd.DataFrame()
        if not len(curve): continue
        fig,ax=plt.subplots(figsize=(8,3.7))
        for (part,met),g in curve.groupby(['partition','metric']):
            if met in ['binary_logloss','Logloss','logloss']: ax.plot(g.iteration,g.value,label=part+' '+met)
        ax.axvline(b['best_iteration'],color='black',linestyle='--',label='best checkpoint')
        ax.set_title(b['family']+' learning curve (selected retrieval)'); ax.set_xlabel('Iteration'); ax.set_ylabel('Log loss'); ax.legend(); ax.grid(alpha=.2); fig.tight_layout()
        fig.savefig(OUT/'graphs'/f'{b["family"]}_learning.png',dpi=150); plt.close(fig)
    # Paired consultation bootstrap of frozen baseline vs frozen winner; unconditional claim not justified.
    q=pd.read_parquet(BASE/'data/test_queries.parquet'); base=pd.read_parquet(OUT/'features/BGE/test.parquet'); new=pd.read_parquet(OUT/'features'/winner['route']/'test.parquet')
    import lightgbm as lgb
    bp=lgb.Booster(model_file=str(BASE/'models/all_regularized.txt')).predict(base[FEATURES])
    npred=np.load(OUT/'predictions'/f'{winner["route"]}__test_winner.npy')
    bm=(~base.too_short & base.available_reply).to_numpy()&(bp>=.84)
    nm=(~new.too_short & new.available_reply).to_numpy()&(npred>=winner['tuning']['threshold'])
    codes,_=pd.factorize(q.consult_id); n=int(codes.max()+1)
    counts=np.bincount(codes,minlength=n); bc=np.bincount(codes,weights=bm,minlength=n); nc=np.bincount(codes,weights=nm,minlength=n)
    bt=np.bincount(codes,weights=bm*base.y.to_numpy(),minlength=n); nt=np.bincount(codes,weights=nm*new.y.to_numpy(),minlength=n)
    rng=np.random.default_rng(20261008); samples=[]
    for _ in range(500):
        w=rng.poisson(1,n); den=w@counts
        samples.append([(w@nt)/(w@nc)-(w@bt)/(w@bc),(w@nc-w@bc)/den])
    save(OUT/'paired_bootstrap.json',dict(iterations=500,unit='consultation',method='paired Poisson bootstrap; conditional on frozen choices; not correcting adaptive search/history exposure',precision_difference_95CI=np.quantile(np.array(samples)[:,0],[.025,.975]).tolist(),coverage_difference_95CI=np.quantile(np.array(samples)[:,1],[.025,.975]).tolist()))
    publication=ROOT/'reports/experiments/20261008_preprocessed_ensemble_tuning'; publication.mkdir(parents=True,exist_ok=True)
    for p in OUT.glob('*'):
        if p.suffix in ['.json','.csv','.jsonl']: shutil.copy2(p,publication/p.name)
    shutil.copytree(OUT/'locks',publication/'locks',dirs_exist_ok=True)
    shutil.copytree(OUT/'graphs',publication/'graphs',dirs_exist_ok=True)
    save(OUT/'completed.json',dict(completed_at=time.strftime('%Y-%m-%d %H:%M:%S'),winner=winner['route'],all_trials_completed=len(pd.read_csv(OUT/'classifier_trials.csv')),ensemble_candidates=len(pd.read_csv(OUT/'ensemble_trials.csv')),publication=str(publication)))
    emit('completed',winner=winner['route'],publication=str(publication))

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--stage',choices=['all','encode','dev','train','refine','evaluate','finish'],default='all'); ap.add_argument('--encoder',choices=TAGS); ap.add_argument('--parts',nargs='+',default=['cache','train','val']); a=ap.parse_args()
    with threadpool_limits(limits=2):
        if a.stage=='encode': encode(a.encoder,a.parts); return
        initialize()
        if a.stage in ['all','dev']:
            encoding_worker(['cache','train','val']); build_features('train'); build_features('val')
        if a.stage in ['all','train']: train_all()
        if a.stage in ['all','refine']: refine_top_routes()
        if a.stage in ['all','evaluate']:
            encoding_worker(['test']); build_features('test'); evaluate(); repeat_seeds()
        if a.stage in ['all','finish']: finish()

if __name__=='__main__': main()
