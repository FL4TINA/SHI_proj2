// 실제 보기 스크립트가 공유 링크와 사용자의 파이프라인 선택을 보존하는지 검사한다.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../../src/ml_pipeline/resources/viz/viz-regions.js'),'utf8');
function run(address){
 let redirected=null;
 const location={href:address,pathname:new URL(address).pathname,replace(value){redirected=String(value);}};
 class Element{constructor(){this.attrs={};}setAttribute(key,value){this.attrs[key]=String(value);}}
 const context={URL,console,window:{location,requestAnimationFrame(){},addEventListener(){}},document:{body:{},querySelector(){return null;},createElement(){return new Element();}},MutationObserver:class{observe(){}},fetch(){return new Promise(()=>{});}};
 vm.createContext(context);vm.runInContext(source.replace('  schedule();\n})();','  globalThis.vizTest={viewLink,stages,setEdgeGraph,edgeAppearance};\n})();'),context);
 return {context,redirected,location};
}
let result=run('http://local/');let query=new URL(result.redirected).searchParams;
assert.equal(query.get('expandAllPipelines'),'false');assert.equal(query.get('types'),'nodes');
result=run('http://local/workflow?pid=research');query=new URL(result.redirected).searchParams;assert.equal(query.get('pid'),'research');assert.equal(query.get('expandAllPipelines'),'false');
result=run('http://local/?expandAllPipelines=true&types=datasets&pid=cache_building');assert.equal(result.redirected,null);
const views=result.context.vizTest;
let link=views.viewLink('작업',true,'nodes');query=new URL(link.href).searchParams;assert.equal(query.get('pid'),'cache_building');assert.equal(query.get('types'),'nodes');
// Kedro의 왼쪽 선택기를 바꾼 뒤에도 현재 선택을 기준으로 이동한다.
result.location.href='http://local/?expandAllPipelines=false&types=nodes&pid=evaluation&fid=old&sid=old&tags=tag';link.onclick();query=new URL(link.href).searchParams;
assert.equal(query.get('pid'),'evaluation');assert.equal(query.get('tags'),'tag');assert.equal(query.has('sid'),false);assert.equal(query.has('fid'),false);
link=views.viewLink('전처리',true,'nodes','data_processing');link.onclick();query=new URL(link.href).searchParams;assert.equal(query.get('pid'),'data_processing');assert.equal(query.has('tags'),false);
assert(views.stages.some(stage=>stage.pipeline==='parameter_sweep'));
result=run('http://local/?expandAllPipelines=false&types=nodes');assert.equal(result.redirected,null);
// Shared datasets keep the producer colour; params and ambiguous producers stay neutral.
views.setEdgeGraph({nodes:[
 {id:'cache-maker',type:'task',modular_pipelines:['02_임베딩과캐시']},
 {id:'trainer',type:'task',modular_pipelines:['03_재사용판단학습']},
 {id:'shared-cache',type:'data',modular_pipelines:['02_임베딩과캐시','05_EDA와비교실험']},
 {id:'params',type:'parameters',modular_pipelines:['03_재사용판단학습']},
 {id:'ambiguous',type:'data',modular_pipelines:['02_임베딩과캐시','03_재사용판단학습']}
],edges:[{source:'cache-maker',target:'shared-cache'},{source:'cache-maker',target:'ambiguous'},{source:'trainer',target:'ambiguous'}]});
assert.equal(views.edgeAppearance({source:'shared-cache'}).color,'#b69cff');
assert.equal(views.edgeAppearance({source:'params'}).color,'#95a4b8');assert.equal(views.edgeAppearance({source:'params'}).parameter,true);
assert.equal(views.edgeAppearance({source:'01_전처리',sourceNode:{type:'modularPipeline'}}).color,'#47c9ff');
assert.equal(views.edgeAppearance({source:'ambiguous'}).key,'neutral');
assert.equal(views.edgeAppearance({source:'fresh',sourceNode:{type:'task',fullName:'06_파라미터변화비교.18_값별모델학습과검증'}}).color,'#68dedb');
views.setEdgeGraph({nodes:[],edges:[]});assert.equal(views.edgeAppearance({source:'shared-cache'}).key,'neutral');
console.log('PASS: readable defaults, shared filter preservation, stage focus and native selection kept');
