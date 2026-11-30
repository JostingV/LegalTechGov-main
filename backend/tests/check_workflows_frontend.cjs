// DOM contract tests. These do not replace visual browser inspection.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
class Element {
  constructor(tag){this.tag=tag;this.children=[];this.hidden=false;this.value='';this.events={};this._text='';}
  set textContent(v){this._text=String(v);this.children=[];} get textContent(){return this._text+this.children.map(c=>c.textContent).join('');}
  set innerHTML(_){throw new Error('Untrusted HTML sink used');}
  append(...nodes){this.children.push(...nodes);} replaceChildren(...nodes){this._text='';this.children=nodes;}
  setAttribute(k,v){this[k]=v;} addEventListener(k,v){this.events[k]=v;} reportValidity(){return true;}
}
const nodes=new Map(),calls=[];
const get=id=>{if(!nodes.has(id))nodes.set(id,new Element('div'));return nodes.get(id);};
const datasetId='00000000-0000-0000-0000-000000000001';
const responses={
  '/auth/me':{identity:{authenticated:true,subject:'creator',roles:['researcher'],permissions:['workflow:batch','opendata:prepare','opendata:approve']}},
  '/api/public/opendata/catalog':{'dcat:dataset':[{'dct:identifier':datasetId,'dcat:version':'1','dct:title':'<img src=x onerror=alert(1)>','dct:description':'Safe description'}]},
  '/api/v1/review-batches':{items:[]},'/api/v1/workflow-schedules':{items:[]},
  '/api/v1/opendata/datasets':{items:[{id:datasetId,version:1,status:'DRAFT',created_by:'another',data:[{process:'141',outcome:'SIN_EVIDENCIA',cases_rounded:5}]}]},
};
const context={document:{getElementById:get,createElement:tag=>new Element(tag)},console,location:{},
  crypto:{randomUUID:()=>datasetId},fetch:async(url,opts)=>{calls.push({url,opts});return {ok:true,json:async()=>responses[url]||{}};}};
vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(__dirname,'../../frontend/assets/js/workflow-operations.js'),'utf8'),context);
(async()=>{
  for(let i=0;i<10;i++)await new Promise(setImmediate);
  assert.equal(get('notice').textContent,'');
  assert.equal(get('lots').hidden,false);assert.equal(get('governance').hidden,false);
  assert(get('catalog-items').textContent.includes('<img src=x onerror=alert(1)>'));
  assert(get('candidate-items').textContent.includes('Aprobar'));
  assert(calls.every(c=>c.opts.method==='GET'));
  get('lot-kind').value='PERIOD';get('lot-kind').onchange();
  assert.equal(get('unit-field').hidden,true);assert.equal(get('start-field').hidden,false);
  responses['/auth/me']={identity:{authenticated:false,permissions:[]}};
  await context.boot();
  assert(get('lots').hidden && get('governance').hidden);
  console.log('9 comprobaciones de permisos, render y privacidad correctas');
})().catch(e=>{console.error(e);process.exitCode=1;});
