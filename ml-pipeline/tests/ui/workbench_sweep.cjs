// 실제 화면 JS로 범위 입력→요청→복원→그래프를 확인한다. 브라우저나 서버는 띄우지 않는다.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const root=path.join(__dirname,'../../src/ml_pipeline/resources/workbench'),metadata=JSON.parse(process.argv[2]),elements=new Map();
class Element{
 constructor(tag='div'){this.tag=tag;this.children=[];this._value='';this.checked=false;this.hidden=false;this.disabled=false;this.textContent='';this.dataset={};this.style={};this.attrs={};}
 set id(value){this._id=value;elements.set(value,this);}get id(){return this._id;}
 set value(value){this._value=String(value);}get value(){return this._value;}
 append(...children){this.children.push(...children);if(this.tag==='select'&&!this.value&&children.length)this.value=children[0].value;}
 replaceChildren(...children){this.children=[];this.append(...children);}
 setAttribute(key,value){this.attrs[key]=String(value);}
}
for(const match of fs.readFileSync(path.join(root,'workbench.html'),'utf8').matchAll(/\bid="([^"]+)"/g)){const node=new Element();node.id=match[1];}
const el=id=>elements.get(id)||null,context={window:{},document:{getElementById:el,createElement:tag=>new Element(tag),createElementNS:(_,tag)=>new Element(tag),querySelector:()=>({value:'sweep'}),querySelectorAll:()=>[]},console,setTimeout,clearTimeout,setInterval};
vm.createContext(context);vm.runInContext(fs.readFileSync(path.join(root,'workbench-sweep.js'),'utf8'),context);
const form=new context.window.ParameterSweepForm(metadata,()=>{}),json=value=>JSON.parse(JSON.stringify(value));
assert.deepEqual(json(form.names()),['random_forest','xgboost']);assert(el('sweep-plan').textContent.includes('6회'));
assert.equal(Object.keys(form.rows).length,6);
const original=json(form.read());form.fill(original);assert.deepEqual(json(form.read()),original);
form.rows.random_forest.step.value=0;assert.equal(form.valid(),false);assert.throws(()=>form.read());
form.rows.random_forest.step.value=1;form.rows.random_forest.stop.value=1000;assert.equal(form.valid(),false);
form.fill(original);form.rows.logistic.check.checked=true;form.rows.logistic.start.value=.1;form.rows.logistic.stop.value=.3;form.rows.logistic.step.value=.1;
assert.equal(form.read().models.logistic.stop,.3);form.fill(original);
// 작업실 본체도 검사한다. 선택 모델·고정값만 보내고 결합 탐색은 보내지 않는다.
const source=fs.readFileSync(path.join(root,'workbench.js'),'utf8');
vm.runInContext(source.replace('  initialize().catch(showError);',`  globalThis.sweepTest={draft,setup(info,form){metadata=info;sweepUI=form;buildModelSettings();}};`),context);
context.sweepTest.setup(metadata,form);
el('target_precision').value=.95;el('experiment-name').value='나무 1~3';el('device').value='cpu';el('fast-source').value='existing_candidates';
for(const model of form.names())for(const [key,value] of Object.entries(metadata.model_defaults[model]))el('model-'+model+'-'+key).value=Array.isArray(value)?value[0]:value;
let request=json(context.sweepTest.draft());assert.equal(request.mode,'sweep');assert.deepEqual(request.parameter_sweep,original);
assert.deepEqual(Object.keys(request.model_settings),['random_forest','xgboost']);assert(!('selected_models'in request));assert(!('composite_search'in request));
assert(!('n_estimators'in request.model_settings.random_forest));assert(!('trials'in request.model_settings.xgboost));
el('model-random_forest-min_samples_leaf').value='2, 3';assert.throws(()=>context.sweepTest.draft(),/하나/);
// 결과 선·누락 정밀도·다른 단위 분리·지표 변경·모델 선 숨기기와 CSV 링크.
const rows=[{model:'random_forest',parameter:'n_estimators',plot_group:'n_estimators',value:1,point:1,candidate_ap:.7,precision:null,hit_rate:0,effective_rounds:1,threshold:.5},
{model:'random_forest',parameter:'n_estimators',plot_group:'n_estimators',value:2,point:2,candidate_ap:.8,precision:.95,hit_rate:.2,effective_rounds:2,threshold:.5},
{model:'xgboost',parameter:'n_estimators',plot_group:'n_estimators',value:1,point:1,candidate_ap:.9,precision:.96,hit_rate:.3,effective_rounds:1,threshold:.5},
{model:'logistic',parameter:'C',plot_group:'C',value:.1,point:1,candidate_ap:.8,precision:.96,hit_rate:.3,effective_rounds:10,threshold:.5}];
el('sweep-metric').value='candidate_ap';context.window.drawParameterSweep({id:'abc',name:'검사',status:'completed',sweep_results:rows,sweep_summary:{validation_queries:10,config:original}});
assert.equal(el('sweep-charts').children.length,2);assert.equal(el('sweep-result-rows').children.length,4);
assert.equal(el('sweep-result-rows').children[0].children[5].textContent,'—');assert(el('sweep-download').href.endsWith('/abc/sweep.csv'));
const chart=el('sweep-charts').children[0],graph=chart.children[1],legend=chart.children[2],layer=graph.children.filter(node=>node.tag==='g')[0];
legend.children[0].onclick();assert.equal(layer.style.display,'none');legend.children[0].onclick();assert.equal(layer.style.display,'');
el('sweep-metric').value='precision';el('sweep-metric').onchange();assert(el('sweep-charts').children[0].children[0].textContent.includes('정밀도'));
context.window.drawParameterSweep({sweep_results:[]});assert.equal(el('sweep-results-panel').hidden,true);
console.log('PASS: sweep form, single fixed settings, isolated request, real-value SVG, metric switch and CSV');
