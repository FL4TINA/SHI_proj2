// 실제 HTML의 요소만 만든다. 동적 체크박스가 없으면 null을 반환하여 초기화 오류를 재현한다.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const root=process.argv[3]||path.join(__dirname,'../../src/ml_pipeline/resources/workbench'),metadata=JSON.parse(process.argv[2]),html=fs.readFileSync(path.join(root,'workbench.html'),'utf8');
const elements=new Map(),radios=[],steps=[],requests=[];
class Element{
 constructor(tag='div'){this.tag=tag;this.children=[];this.dataset={};this.style={};this.attrs={};this._value='';this._checked=false;this.disabled=false;this.hidden=false;this.files=[];this.textContent='';}
 set id(value){this._id=value;elements.set(value,this);}get id(){return this._id;}
 set value(value){this._value=String(value);}get value(){return this._value;}
 set checked(value){this._checked=!!value;if(value&&this.type==='radio')for(const node of radios)if(node!==this&&node.name===this.name)node._checked=false;}get checked(){return this._checked;}
 append(...nodes){this.children.push(...nodes);if(this.tag==='select'&&!this.value)this.value=nodes[0]?.value||'';}
 replaceChildren(...nodes){this.children=[];this.value='';this.append(...nodes);}
 setAttribute(key,value){this.attrs[key]=String(value);}
 querySelectorAll(tag){return this.children.flatMap(node=>[...(node.tag===tag?[node]:[]),...node.querySelectorAll(tag)]);}
 click(){this.clicked=true;}focus(){this.focused=true;}scrollIntoView(options){this.scrolled=options;}
}
function attrs(text){return Object.fromEntries([...text.matchAll(/([\w-]+)="([^"]*)"/g)].map(match=>[match[1],match[2]]));}
for(const match of html.matchAll(/<([a-z][a-z0-9]*)\b([^>]*)>/g)){
 const values=attrs(match[2]);if(!values.id&&!values['data-step-target']&&!(match[1]==='input'&&values.name))continue;
 const node=values.id&&elements.get(values.id)||new Element(match[1]);if(values.id)node.id=values.id;
 node.type=values.type;node.name=values.name;node.value=values.value||'';node.hidden=/\bhidden\b/.test(match[2]);node.disabled=/\bdisabled\b/.test(match[2]);
 if(node.type==='radio'){radios.push(node);node.checked=/\bchecked\b/.test(match[2]);}
 else node.checked=/\bchecked\b/.test(match[2]);
 if(values['data-step-target']){node.dataset.stepTarget=values['data-step-target'];steps.push(node);}
}
const el=id=>elements.get(id)||null;
const document={getElementById:el,createElement:tag=>new Element(tag),createElementNS:(_,tag)=>new Element(tag),
 querySelector(selector){const name=selector.match(/name="([^"]+)"/)?.[1],value=selector.match(/value="([^"]+)"/)?.[1];return radios.find(node=>node.name===name&&(value?node.value===value:node.checked))||null;},
 querySelectorAll(selector){if(selector==='[data-step-target]')return steps;const name=selector.match(/name="([^"]+)"/)?.[1];return radios.filter(node=>node.name===name);}};
const dataset='e'.repeat(32);
class XHR{
 constructor(){this.upload={};this.status=200;}open(method,url){this.method=method;this.url=url;}setRequestHeader(){}
 send(file){requests.push({method:this.method,url:this.url,file});metadata.datasets.push({id:'upload-'+dataset,name:'QA A',kind:'processed',ready:true,rows:780});this.responseText='{}';Promise.resolve().then(()=>this.onload());}
}
const prepId='f'.repeat(32),runId='c'.repeat(32);let runStatus='completed';
const browser={location:{hash:'#experiment-settings'},history:{replaceState(_state,_title,hash){browser.location.hash=hash;}},addEventListener(name,callback){this[name]=callback;}};
const context={document,window:browser,XMLHttpRequest:XHR,URL,console,setTimeout,clearTimeout,setInterval:()=>0,
 fetch:async(url,options={})=>{
  requests.push({url,options});let response;
  if(url.endsWith('/status'))response=metadata;
  else if(url.includes('/workbench/source?')){const id=new URL(url,'http://test').searchParams.get('identifier'),item=metadata.datasets.find(row=>row.id===id);response={id,kind:item?.kind,available:true,path:id?.startsWith('prepared-')?'data/web_runs/'+prepId+'/03_primary/shop_qa_clean.parquet':'data/QA.parquet',rows:780,columns:['qa_id','text'],download_url:'/editor/api/workbench/source/download?identifier='+id};}
  else if(url.endsWith('/datasets'))response={id:dataset};
  else if(url.startsWith('/editor/api/config'))response={config:metadata.preprocessing};
  else if(url.startsWith('/editor/api/jobs?'))response={id:prepId,status:'queued'};
  else if(url==='/editor/api/jobs/'+prepId){if(!metadata.datasets.some(row=>row.id==='prepared-'+prepId))metadata.datasets.push({id:'prepared-'+prepId,name:'전처리 결과',kind:'processed',ready:true});response={id:prepId,status:'completed',rows:780,output:'data/web_runs/'+prepId+'/03_primary/shop_qa_clean.parquet'};}
  else if(url.endsWith('/workbench/jobs')&&options.method==='POST')response={id:runId,status:'queued',name:'QA 학습'};
  else if(url.endsWith('/workbench/jobs/'+runId))response={id:runId,status:runStatus,name:'QA 학습',metrics:{},architecture_results:[],sweep_results:[]};
  else response=[];
  return {ok:true,json:async()=>response};
 }};
vm.createContext(context);vm.runInContext(fs.readFileSync(path.join(root,'workbench-sweep.js'),'utf8'),context);
const source=fs.readFileSync(path.join(root,'workbench.js'),'utf8');
vm.runInContext(source.replace('function showError(error) {notice','function showError(error) {console.error(error);notice').replace('  initialize().catch(showError);','  globalThis.initializationTest={initialize,refreshStatus,draft,watch};'),context);
function text(node){return [node.textContent,...node.children.map(text)].join(' ');}
(async()=>{
 assert.equal(radios.filter(node=>node.name==='mode').length,4,'학습 모드는 임베딩 선택 영역에 중복되어서는 안 됨');
 await context.initializationTest.initialize();assert.notEqual(el('notice').className,'error');
 assert(el('pool-first-random_forest'));assert(el('pool-second-xgboost'));assert.equal(typeof el('upload').onclick,'function');assert.equal(el('start').disabled,false);
 // CPU만 연결돼 있을 때 GPU를 선택하면 즉시 막고 정확한 실행 명령을 표시한다.
 assert.equal(el('device').value,'auto');el('device').value='cuda';el('device').onchange();
 assert.equal(el('start').disabled,true);assert(el('worker-help-message').textContent.includes('GPU 실행기 미연결'));assert(el('worker-help-message').textContent.includes('-Gpu'));
 await context.initializationTest.refreshStatus();assert.equal(el('device').value,'cuda');assert.equal(el('start').disabled,true);
 const cpuWorker=metadata.workers[0];metadata.workers=[{...cpuWorker,device:'cuda'}];await context.initializationTest.refreshStatus();assert.equal(el('start').disabled,false);
 el('device').value='cpu';el('device').onchange();assert.equal(el('start').disabled,true);assert(el('worker-help-message').textContent.includes('CPU 실행기 미연결'));
 metadata.workers=[cpuWorker];el('device').value='auto';el('device').onchange();assert.equal(el('start').disabled,false);
 // 기본값/직접 설정은 하나만 적용하며, 추가 분석은 설정 출처와 독립이다.
 assert(el('settings-preset').checked);el('run-ablation').checked=true;el('run-ablation').onchange();
 el('comparison-profile').value='quick';el('comparison-profile').onchange();assert(el('run-ablation').checked);
 let drafted=context.initializationTest.draft();assert.equal(drafted.settings_mode,'preset');assert.deepEqual(JSON.parse(JSON.stringify(drafted.model_settings)),{});assert.equal(drafted.run_ablation,true);assert(drafted.selected_models.includes('lightgbm_tuned'));
 el('model-lightgbm_base-n_estimators').value=27;el('model-lightgbm_base-n_estimators').oninput();assert(el('settings-custom').checked);assert(el('comparison-profile').disabled);
 drafted=context.initializationTest.draft();assert.equal(drafted.model_settings.lightgbm_base.n_estimators,27);assert(!('comparison_profile' in drafted));
 el('settings-preset').checked=true;el('settings-preset').onchange();assert.equal(el('model-lightgbm_base-n_estimators').value,String(metadata.model_quick_defaults.lightgbm_base.n_estimators));assert(el('run-ablation').checked);
 el('run-ablation').checked=false;el('run-ablation').onchange();
 const sweep=radios.find(node=>node.name==='mode'&&node.value==='sweep');sweep.checked=true;sweep.onchange();
 assert(el('target_precision').disabled);el('target_precision').value='';assert(!('target_precision' in context.initializationTest.draft().settings));el('target_precision').value=.95;
 el('sweep-threshold-mode').value='val_target';el('sweep-fixed-threshold').value='';el('sweep-threshold-mode').onchange();
 el('model-xgboost-early_stopping_rounds').value='';drafted=context.initializationTest.draft();assert.equal(drafted.settings_mode,'custom');assert(!('fixed_threshold' in drafted.parameter_sweep));assert(!('early_stopping_rounds' in drafted.model_settings.xgboost));assert(el('model-xgboost-n_estimators').disabled);
 const full=radios.find(node=>node.name==='mode'&&node.value==='full');full.checked=true;full.onchange();el('settings-preset').checked=true;el('settings-preset').onchange();
 // 화면은 다섯 개 중 하나만 보인다. URL 복원과 전환은 데이터·설정을 바꾸지 않는다.
 const panels=['data-preparation','data-processing','experiment-settings','training-stage','results-stage'];
 function visibleStage(index){panels.forEach((id,i)=>assert.equal(el(id).hidden,i!==index,id));assert.equal(steps[index].attrs['aria-current'],'step');}
 visibleStage(2);assert.equal(el('workspace-title').textContent,'모델 선택');
 const sourceBefore=el('source').value,modelsBefore=JSON.stringify(context.initializationTest.draft().selected_models);
 el('experiment-name').value='화면 바꿔도 유지';el('model-lightgbm_base-n_estimators').value=73;
 for(const [index,step] of steps.entries()){step.onclick();visibleStage(index);assert(el(step.dataset.stepTarget).scrolled);assert(el(step.dataset.stepTarget).focused);assert.equal(browser.location.hash,'#'+step.dataset.stepTarget);}
 assert.equal(el('source').value,sourceBefore);assert.equal(el('experiment-name').value,'화면 바꿔도 유지');assert.equal(el('model-lightgbm_base-n_estimators').value,'73');assert.equal(JSON.stringify(context.initializationTest.draft().selected_models),modelsBefore);
 assert(el('next-step').disabled);el('previous-step').onclick();visibleStage(3);el('next-step').onclick();visibleStage(4);
 steps[0].onclick();assert(el('previous-step').disabled);el('next-step').onclick();visibleStage(1);
 browser.location.hash='#experiment-settings';browser.hashchange();visibleStage(2);
 await context.initializationTest.refreshStatus();visibleStage(2);assert.equal(el('experiment-name').value,'화면 바꿔도 유지');
 browser.location.hash='#unknown';browser.hashchange();visibleStage(0);

 el('progress-panel').hidden=false;steps[3].onclick();assert(el('progress-panel').scrolled);el('progress-panel').hidden=true;el('architecture-panel').hidden=false;steps[4].onclick();assert(el('architecture-panel').scrolled);el('architecture-panel').hidden=true;
 // 기존 후보 비교 모드에서도 업로드 폼이 살아 있고, 등록이 실행 모드를 자동 변경하지 않는다.
 const compare=radios.find(node=>node.name==='mode'&&node.value==='compare');compare.checked=true;compare.onchange();
 assert.equal(el('source-panel').hidden,false);el('choose-qa-file').onclick();assert(el('qa-file').clicked);
 el('dataset-name').value='QA A';el('qa-file').files=[{name:'qa.parquet',size:100}];el('qa-file').onchange();assert(el('upload-selection').textContent.includes('qa.parquet'));
 await el('upload').onclick();assert.equal(document.querySelector('input[name="mode"]:checked').value,'compare');
 assert(requests.some(row=>row.url?.includes('/files?filename=qa.parquet&split=qa')));assert.equal(el('source').value,'upload-'+dataset);assert.equal(el('notice').className,'success');
 el('use-source').onclick();assert.equal(document.querySelector('input[name="mode"]:checked').value,'full');assert.equal(el('preprocessing-panel').hidden,true);
 const local=radios.find(node=>node.name==='embedding-source'&&node.value==='local');local.checked=true;local.onchange();
 assert.equal(el('embedding-local').disabled,false);assert.equal(el('embedding-local').value,'bge-local');assert(el('embedding-choice-help').textContent.includes('bge-local'));assert.equal(el('start').disabled,false);
 metadata.embedding.models=[];await context.initializationTest.refreshStatus();assert.equal(el('start').disabled,true);assert(local.checked);assert(el('embedding-choice-help').textContent.includes('비어'));
 metadata.embedding.models=[{id:'bge-local',ready:true,path:'data/06_models/embedding_models/bge-local'}];await context.initializationTest.refreshStatus();assert.equal(el('start').disabled,false);
 // 다른 저장 QA를 골라도 상태 갱신을 기다리지 않고 학습할 수 있다.
 el('source').value='latest_qa';await el('source').onchange();assert.equal(el('start').disabled,false);
 el('source').value='upload-'+dataset;await el('source').onchange();assert.equal(el('start').disabled,false);
 // 부품 이름·모델 설명·단계 순서가 화면과 그림에 표시된다.
 el('ensemble-enabled').checked=true;el('ensemble-weight-mode').value='equal';el('ensemble-size-2').checked=true;
 for(const size of [3,4,5,6])el('ensemble-size-'+size).checked=false;
 for(const name of Object.keys(metadata.model_fields))el('pool-ensemble-'+name).checked=['random_forest','xgboost'].includes(name);
 el('ensemble-enabled').onchange();assert(el('ensemble-members').textContent.includes('랜덤포레스트 + XGBoost'));assert(text(el('ensemble-candidates')).includes('부스팅'));
 el('cascade-enabled').checked=true;el('cascade-depth').value=2;
 for(const name of Object.keys(metadata.model_fields)){el('pool-first-'+name).checked=name==='random_forest';el('pool-second-'+name).checked=name==='xgboost';}
 el('cascade-enabled').onchange();assert(el('cascade-members').textContent.includes('1차 [랜덤포레스트] → 2차 [XGBoost]'));assert(text(el('structure-diagrams')).includes('1차 · 랜덤포레스트'));assert(text(el('structure-diagrams')).includes('2차 · XGBoost'));
 el('ensemble-weight-candidates').value='';el('ensemble-weight-random_forest').value='invalid';el('ensemble-enabled').onchange();assert.equal(el('start').disabled,false);assert(el('ensemble-weight-candidates').disabled);assert(el('ensemble-weight-random_forest').disabled);
 el('cascade-boundary-mode').value='fixed';el('cascade-routing').value='below_accept';el('cascade-low-1').value='invalid';el('cascade-high-1').value=.8;el('cascade-routing').onchange();assert(el('cascade-low-1').disabled);assert.equal(el('start').disabled,false);assert.equal(context.initializationTest.draft().composite_search.cascade.boundaries[0][0],0);
 // 원천을 전처리하면 실제 저장 결과가 다음 입력이 된다. 원천 목록을 지운 뒤에도 학습 요청이 QA만 사용한다.
 metadata.datasets.push({id:'upload-raw',name:'원천 A',kind:'raw',ready:true});el('source').value='upload-raw';await el('source').onchange();
 assert.equal(el('start').disabled,true);assert(requests.some(row=>row.url==='/editor/api/config?dataset=upload-raw'));
 el('method').value='minimal';await el('run-preprocessing').onclick();
 const preprocessingRequest=requests.findLast(row=>row.url.startsWith('/editor/api/jobs?'));assert.equal(JSON.parse(preprocessingRequest.options.body).method,'minimal');
 assert.equal(el('source').value,'prepared-'+prepId);assert(el('qa-output-path').textContent.includes('shop_qa_clean.parquet'));assert.equal(el('prepared-data-output').hidden,false);
 assert(el('download-prepared').href.includes('prepared-'+prepId));metadata.datasets=metadata.datasets.filter(row=>row.kind!=='raw');
 await context.initializationTest.refreshStatus();assert.equal(el('source').value,'prepared-'+prepId);assert.equal(el('start').disabled,false);
 await el('use-prepared').onclick();assert(el('experiment-settings').scrolled);visibleStage(2);await el('start').onclick();visibleStage(3);
 steps[4].onclick();visibleStage(4);await context.initializationTest.refreshStatus();visibleStage(4);
 const request=requests.findLast(row=>row.url==='/editor/api/workbench/jobs'&&row.options.method==='POST');assert.equal(JSON.parse(request.options.body).source,'prepared-'+prepId);
 assert.equal(el('notice').className,'success',el('notice').textContent);assert.equal(el('flow-training').textContent,'완료');assert.equal(el('flow-results').textContent,'결과 있음');
 // 학습 상태를 읽는 동안에도 현재 작업을 유지하고, 완료 알림이 화면을 강제로 바꾸지 않는다.
 runStatus='running';await context.initializationTest.watch(runId);steps[1].onclick();visibleStage(1);
 await context.initializationTest.watch(runId);visibleStage(1);assert.equal(el('flow-training').textContent,'학습 중');
 runStatus='completed';await context.initializationTest.watch(runId);visibleStage(1);assert.equal(el('flow-training').textContent,'완료');
 console.log('PASS: full initialization, no null hidden error, Parquet upload, local embedding choice, exclusive sidebar stages, URL restoration, input persistence and polling stability, stored QA handoff and training without original data');
})().catch(error=>{console.error(error);process.exitCode=1;});
