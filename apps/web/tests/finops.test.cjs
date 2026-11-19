const test=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const path=require('node:path');const ts=require('typescript');const Module=require('node:module');
const filename=path.join(__dirname,'../lib/finops.ts');const moduleInstance=new Module(filename,module);moduleInstance.filename=filename;moduleInstance.paths=module.paths;moduleInstance._compile(ts.transpileModule(fs.readFileSync(filename,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText,filename);
const {parseCosts,analyzeCosts,reconcileAwsSnapshot,formatUnits}=moduleInstance.exports;const header='date,account,region,service,team,amount,currency\n';const scope={month:'2026-10',compare:'2026-09',currency:'USD',account:'',region:'',team:''};
test('decimal amounts, credits, currency isolation and waterfall reconcile exactly',()=>{const rows=parseCosts(header+'2026-09-01,a,r,EC2,t,0.1,USD\n2026-10-01,a,r,EC2,t,0.2,USD\n2026-10-02,a,r,RDS,t,-0.05,USD\n2026-10-02,a,r,RDS,t,500,VND');const result=analyzeCosts(rows,scope);assert.equal(result.total,150000);assert.equal(result.previous,100000);assert.equal(result.delta,50000);assert.equal(result.change_percent,50);assert.equal(result.drivers.reduce((s,r)=>s+r.delta,0),50000);});
test('quoted service names and escaped quotes remain data',()=>{const row=parseCosts(header+'2026-10-01,a,r,"EC2, \"\"compute\"\"",t,1.123456,USD')[0];assert.equal(row.service,'EC2, "compute"');assert.equal(row.units,1123456);});
test('account/region/team scope excludes other records',()=>{const rows=parseCosts(header+'2026-10-01,a,r,EC2,t,10,USD\n2026-10-01,b,r,EC2,t,20,USD\n2026-10-01,a,other,EC2,t,30,USD\n2026-10-01,a,r,EC2,other,40,USD');assert.equal(analyzeCosts(rows,{...scope,account:'a',region:'r',team:'t'}).total,10000000);});
test('zero or negative comparison baseline never invents percentage',()=>{for(const amount of ['0','-1']){const rows=parseCosts(header+`2026-09-01,a,r,EC2,t,${amount},USD\n2026-10-01,a,r,EC2,t,2,USD`);assert.equal(analyzeCosts(rows,scope).change_percent,null);}});
for(const amount of ['NaN','Infinity','1e6','0.1234567','=SUM(1)','1,000'])test(`rejects malformed amount ${amount}`,()=>assert.throws(()=>parseCosts(header+`2026-10-01,a,r,EC2,t,${amount},USD`)));
for(const date of ['2026-02-30','2026-13-01','2026-10-01T00:00:00Z'])test(`rejects invalid date ${date}`,()=>assert.throws(()=>parseCosts(header+`${date},a,r,EC2,t,1,USD`)));
test('rejects oversized input, wrong header, multiline quoted fields and missing metadata',()=>{for(const text of ['x'.repeat(2000001),'wrong\na,b',header+'2026-10-01,a,r,"broken\nname",t,1,USD',header+'2026-10-01,,r,EC2,t,1,USD'])assert.throws(()=>parseCosts(text));});
test('money sum cannot exceed safe integer precision',()=>{const rows=parseCosts(header+'2026-10-01,a,r,EC2,t,9000000000,USD\n2026-10-01,a,r,EC2,t,9000000000,USD');assert.throws(()=>analyzeCosts(rows,scope));});
test('same month comparison is rejected',()=>assert.throws(()=>analyzeCosts([],{...scope,compare:scope.month})));
test('missing period is unknown, not zero cost or a proven increase',()=>{const rows=parseCosts(header+'2026-10-01,a,r,EC2,t,1,USD');const result=analyzeCosts(rows,scope);assert.equal(result.previous,null);assert.equal(result.delta,null);assert.equal(result.drivers[0].delta,null);assert.equal(analyzeCosts(rows,{...scope,account:'missing'}).total,null);});
test('account and team breakdown reconcile with selected period total',()=>{const rows=parseCosts(header+'2026-10-01,a,r,EC2,t1,10,USD\n2026-10-01,b,r,RDS,t2,20,USD\n2026-10-02,b,r,RDS,t1,-5,USD');const result=analyzeCosts(rows,scope);assert.equal(result.accounts.reduce((s,r)=>s+r.units,0),result.total);assert.equal(result.teams.reduce((s,r)=>s+r.units,0),result.total);assert.deepEqual(result.teams,[{name:'t2',units:20000000},{name:'t1',units:5000000}]);});
test('AWS snapshot reconciliation computes exact delta and drivers or fails closed on mismatch',()=>{
 const snapshot={currency:'USD',periods:[
  {month:'2026-10',total:'15.25',estimated:false,services:[{service:'AmazonEC2',amount:'10.25'},{service:'AmazonRDS',amount:'5'}]},
  {month:'2026-09',total:'10',estimated:false,services:[{service:'AmazonEC2',amount:'8'},{service:'AmazonRDS',amount:'2'}]},
 ]};
 const rec=reconcileAwsSnapshot(snapshot);
 assert.equal(rec.total,15250000);assert.equal(rec.previous,10000000);assert.equal(rec.delta,5250000);
 assert.equal(rec.change_percent,52.5);assert.equal(formatUnits(rec.delta),'5.25');
 assert.equal(rec.drivers.reduce((s,d)=>s+d.delta,0),rec.delta);
 const missing=reconcileAwsSnapshot({...snapshot,periods:[snapshot.periods[0],{month:'2026-09',total:null,estimated:false,services:[]}]});
 assert.equal(missing.delta,null);assert.equal(missing.change_percent,null);
 assert.throws(()=>reconcileAwsSnapshot({...snapshot,periods:[{...snapshot.periods[0],total:'99'},snapshot.periods[1]]}));
});
