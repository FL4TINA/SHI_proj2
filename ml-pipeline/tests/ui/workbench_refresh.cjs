// 실제 작업실 JS를 실행한다. 서버 응답을 갱신해도 사용자의 선택이 유지되는지 검사한다.
// 가벼운 DOM 대역을 사용하여 Node만 있으면 실행할 수 있다. 브라우저/모델을 다운로드하지 않는다.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../../src/ml_pipeline/resources/workbench/workbench.js'),'utf8');
const elements=new Map();
class Element {
  constructor(){this.value='';this.hidden=false;this.disabled=false;this.textContent='';this.children=[];}
  replaceChildren(...nodes){this.children=nodes;this.value=nodes[0]?.value||'';}
  setAttribute(){}
}
const el=id=>{if(!elements.has(id))elements.set(id,new Element());return elements.get(id);};
let chosenMode='compare',state;
const radio=name=>({value:name,get checked(){return chosenMode===name;},set checked(value){if(value)chosenMode=name;}});
const document={getElementById(id){if(id==="cascade-depth")return null;return el(id);},createElement:()=>new Element(),
 querySelector(selector){if(selector.includes(':checked'))return radio(chosenMode);const match=selector.match(/value="([^"]+)"/);return radio(match[1]);},
 querySelectorAll(){return [];}};
const context={document,fetch:async(url)=>({ok:true,json:async()=>{if(url.includes('/source?')){const id=new URL(url,'http://test').searchParams.get('identifier'),item=state.datasets.find(row=>row.id===id);return {id,kind:item?.kind,available:item?.ready!==false,path:'data/prepared.parquet',rows:item?.rows||780,columns:[],download_url:'/download'};}return state;}}),console,setTimeout,clearTimeout,setInterval};
vm.createContext(context);
// 초기 HTTP 실행을 멈추고 실제 갱신 함수를 호출한다. 제품 코드에 테스트용 입구를 넣지 않는다.
assert(source.includes('  initialize().catch(showError);'));
vm.runInContext(source.replace('  initialize().catch(showError);','  controlsReady=true;globalThis.workbenchTest={refreshStatus,updateUploadForm,embeddingChoice:()=>embeddingChoice};'),context);
const refresh=context.workbenchTest.refreshStatus;
const base=()=>({datasets:[{id:'raw',name:'원천 자료',kind:'raw'},{id:'latest_qa',name:'최신 QA',kind:'processed'}],
 fast_available:false,fast_sources:[],workers:[{device:'cpu',capabilities:['qa_20261008','embedding_sources','preprocessing_rules','model_specific_settings','composite_candidates','composite_structures','seven_model_comparison']}],
 model_fields:{},model_options:{lightgbm_base:{group:'single',label:'LightGBM',dependencies:[]}},
 embedding:{cached:false,model_name:'BAAI/bge-m3',folder:'data/06_models/embedding_models',models:[]}});
(async()=>{
 state=base();await refresh(undefined,true);
 assert.equal(context.workbenchTest.embeddingChoice().mode,'download');
 assert.equal(chosenMode,'full');assert.equal(el('source').value,'latest_qa');
 assert.equal(el('preprocessing-panel').hidden,true);
 assert(el('source-info').textContent.includes('전처리 건너뛰고'));
 // 사용자가 비교로 바꾼 뒤 매번 후보가 없어도 전체 학습으로 다시 보내지 않는다.
 for(const mode of ['compare','fast']){
  chosenMode=mode;
  for(let tick=0;tick<3;tick++)await refresh();
  assert.equal(chosenMode,mode);assert.equal(el('start').disabled,true);
 }
 // 원천을 명시적으로 골랐다면 최신 QA가 있어도 선택을 유지한다.
 chosenMode='full';el('source').value='raw';await refresh();
 assert.equal(el('source').value,'raw');assert.equal(el('preprocessing-panel').hidden,false);
 // 선택한 자료가 삭제되면 원천으로 되돌리지 않고 다시 선택하도록 한다.
 el('source').value='latest_qa';state.datasets=state.datasets.filter(item=>item.id!=='latest_qa');await refresh();
 assert.equal(chosenMode,'full');assert.equal(el('source').value,'');assert.equal(el('start').disabled,true);
 // 기존 후보를 자동 선택하는 것은 첫 접속뿐이다. 이후 후보 소멸도 모드 전환을 유발하지 않는다.
 state={...base(),fast_available:true,fast_sources:[{id:'run-a',name:'실험 A'},{id:'run-b',name:'실험 B'}]};
 await refresh(undefined,true);assert.equal(chosenMode,'full');assert.equal(el('fast-source').value,'run-a');chosenMode='compare';
 el('fast-source').value='run-b';await refresh();assert.equal(el('fast-source').value,'run-b');
 state.fast_sources=[{id:'run-a',name:'실험 A'}];await refresh();
 assert.equal(chosenMode,'compare');assert.equal(el('fast-source').value,'');assert.equal(el('start').disabled,true);
 // 업로드 직후 명시한 새 자료는 선택할 수 있다. 실행 모드는 갱신 때문에 바뀌지 않는다.
 state=base();chosenMode='full';await refresh('raw');assert.equal(el('source').value,'raw');
 // 새 Parquet는 완성 QA로 표시하고 전처리 화면을 숨긴다. 미완료 업로드는 학습할 수 없다.
 state=base();state.embedding.cached=true;
 state.datasets.push({id:'upload-qa',name:'QA A',kind:'processed',ready:true,rows:780});
 await refresh('upload-qa');assert.equal(el('source').value,'upload-qa');
 assert.equal(el('preprocessing-panel').hidden,true);assert.equal(el('start').disabled,false);
 state.datasets[2].ready=false;await refresh();assert.equal(el('start').disabled,true);
 assert(el('source-info').textContent.includes('QA Parquet 업로드·검수'));
 // 원천/완성 QA 업로드 폼을 전환해도 선택 자료와 학습 모드를 바꾸지 않는다.
 el('upload-kind').value='processed';context.workbenchTest.updateUploadForm();
 assert.equal(el('qa-upload-panel').hidden,false);assert.equal(el('raw-upload-panel').hidden,true);
 el('upload-kind').value='raw';context.workbenchTest.updateUploadForm();
 assert.equal(el('qa-upload-panel').hidden,true);assert.equal(el('raw-upload-panel').hidden,false);
 assert.equal(el('source').value,'upload-qa');assert.equal(chosenMode,'full');
 console.log('PASS: mode and source remain stable across workbench status refreshes');
})().catch(error=>{console.error(error);process.exitCode=1;});
