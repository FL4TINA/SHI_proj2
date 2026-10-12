// 실제 화면 코드를 실행해 구조 입력→실험 요청→복원이 같은 모델 순서·조건을 보관하는지 확인한다.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const root=path.join(__dirname,'../../src/ml_pipeline/resources/workbench');
const source=fs.readFileSync(path.join(root,'workbench.js'),'utf8'),html=fs.readFileSync(path.join(root,'workbench.html'),'utf8');
const elements=new Map();
class Element{
  constructor(tag='div'){this.tag=tag;this.children=[];this._value='';this.checked=false;this.hidden=false;this.disabled=false;this.textContent='';this.dataset={};this.style={};}
  set id(value){this._id=value;elements.set(value,this);}get id(){return this._id;}
  set value(value){this._value=String(value);}get value(){return this._value;}
  append(...children){this.children.push(...children);}
  replaceChildren(...children){this.children=children;}
  setAttribute(){}
}
for(const match of html.matchAll(/\bid="([^"]+)"/g)){const node=new Element();node.id=match[1];}
const el=id=>elements.get(id)||null;
const context={document:{getElementById:el,createElement:tag=>new Element(tag),querySelector:()=>({value:'compare'}),querySelectorAll:()=>[]},
 console,setTimeout,clearTimeout,setInterval,fetch:async()=>{throw Error('이 검사는 네트워크를 사용하지 않는다.');}};
vm.createContext(context);
vm.runInContext(source.replace('  initialize().catch(showError);',`  globalThis.structureTest={candidateSearch,previewComposites,draft,fillCandidatePools,renderStructures,structureError,
 setup(info){metadata=info;chosenModels=new Set(['lightgbm_base']);buildCandidatePools();}};`),context);
const api=context.structureTest,names=['logistic','random_forest','xgboost','catboost','lightgbm_base','lightgbm_tuned'];
const defaults={ensemble:{enabled:false,candidates:['logistic','random_forest','lightgbm_tuned'],sizes:[2,3],methods:['soft_voting'],weight_mode:'tune',weights:{},weight_candidates:[.25,.5,.75],vote_threshold:.5,tie_policy:'reject'},
 cascade:{enabled:false,first:['logistic','random_forest'],second:['lightgbm_tuned'],routing:'uncertain',boundary_mode:'tune',boundaries:[[.1,.9]]}};
api.setup({composite_defaults:defaults,model_fields:Object.fromEntries(names.map(name=>[name,{label:name,fields:{}}])),
 model_options:Object.fromEntries(names.map(name=>[name,{label:name,group:'single'}]))});
el('experiment-name').value='RF → XGB';el('target_precision').value=.95;el('device').value='cpu';el('comparison-profile').value='quick';el('fast-source').value='existing-run';
function selectPool(group,chosen){for(const name of names)el(`pool-${group}-${name}`).checked=chosen.includes(name);}
function json(value){return JSON.parse(JSON.stringify(value));}
function text(node){return [node.textContent,...node.children.map(text)].join(' ');}
// 사용자가 말한 RF→XGB 한 구조. 직접 정한 0.2~0.8 조건을 실제 요청에 넣는다.
selectPool('first',['random_forest']);selectPool('second',['xgboost']);el('cascade-enabled').checked=true;
el('cascade-boundary-mode').value='fixed';el('cascade-low-1').value=.2;el('cascade-high-1').value=.8;
let search=json(api.candidateSearch()),specs=json(api.previewComposites());
assert.equal(specs.length,1);assert.deepEqual(specs[0].members,['random_forest','xgboost']);
assert.equal(search.cascade.routing,'uncertain');assert.deepEqual(search.cascade.boundaries,[[.2,.8]]);
assert.deepEqual(json(api.draft()).composite_search,search);
api.renderStructures(specs,search);assert(text(el('structure-diagrams')).includes('1차 · 랜덤포레스트'));assert(text(el('structure-diagrams')).includes('2차 · XGBoost'));
// 세 번째 모델, 다른 넘김 조건, 단계마다 다른 경계도 복원된다.
el('cascade-depth').value=3;selectPool('third',['catboost']);el('cascade-routing').value='below_accept';el('cascade-low-2').value=.3;el('cascade-high-2').value=.7;
search=json(api.candidateSearch());assert.deepEqual(json(api.previewComposites())[0].members,['random_forest','xgboost','catboost']);
assert.equal(search.cascade.routing,'below_accept');assert.deepEqual(search.cascade.boundaries,[[0,.8],[0,.7]]);
api.fillCandidatePools(search);assert.deepEqual(json(api.candidateSearch()),search);
// 확률 평균 대신 투표를 선택하고 모델별 비율·찬성 기준·동점 처리도 요청에 반영한다.
el('ensemble-enabled').checked=true;selectPool('ensemble',['random_forest','xgboost']);
for(const size of [2,3,4,5,6])el('ensemble-size-'+size).checked=size===2;
el('ensemble-soft').checked=false;el('ensemble-hard').checked=true;el('ensemble-weight-mode').value='manual';
el('ensemble-weight-random_forest').value=1;el('ensemble-weight-xgboost').value=3;el('ensemble-vote-threshold').value=.6;el('ensemble-tie-policy').value='accept';
search=json(api.candidateSearch());specs=json(api.previewComposites());assert.equal(specs[0].architecture,'hard_voting');
assert.deepEqual(search.ensemble.weights,{random_forest:1,xgboost:3});assert.equal(search.ensemble.vote_threshold,.6);assert.equal(search.ensemble.tie_policy,'accept');
api.fillCandidatePools(search);assert.deepEqual(json(api.draft()).composite_search,search);
// 불가능한 동일 모델 순서와 잘못된 경계를 학습 전에 표시한다.
selectPool('second',['random_forest']);assert(api.structureError(api.candidateSearch(),api.previewComposites()).includes('서로 다른'));
selectPool('second',['xgboost']);el('cascade-routing').value='uncertain';el('cascade-low-1').value=.9;el('cascade-high-1').value=.2;
assert(api.structureError(api.candidateSearch(),api.previewComposites()).includes('단계 경계'));
console.log('PASS: structure controls preserve ordered models, actual gates, voting rules and restored requests');
