const test=require('node:test');const assert=require('node:assert/strict');const {load}=require('./load.cjs');
const {analyzeCosts,reconcileAwsSnapshot,formatUnits}=load('finops.ts');const {convert,dateOrder,guess,readTable}=load('cost-file.ts');
const parseCosts=(raw,options={})=>{const table=readTable(raw);return convert(table,guess(table.header),{currency:'',order:'',...options}).rows;};
const header='date,account,region,service,team,amount,currency\n';const scope={month:'2026-10',compare:'2026-09',currency:'USD',account:'',region:'',team:''};
test('decimal amounts, credits, currency isolation and waterfall reconcile exactly',()=>{const rows=parseCosts(header+'2026-09-01,a,r,EC2,t,0.1,USD\n2026-10-01,a,r,EC2,t,0.2,USD\n2026-10-02,a,r,RDS,t,-0.05,USD\n2026-10-02,a,r,RDS,t,500,VND');const result=analyzeCosts(rows,scope);assert.equal(result.total,150000);assert.equal(result.previous,100000);assert.equal(result.delta,50000);assert.equal(result.change_percent,50);assert.equal(result.drivers.reduce((s,r)=>s+r.delta,0),50000);});
test('quoted service names and escaped quotes remain data',()=>{const row=parseCosts(header+'2026-10-01,a,r,"EC2, \"\"compute\"\"",t,1.123456,USD')[0];assert.equal(row.service,'EC2, "compute"');assert.equal(row.units,1123456);});
test('account/region/team scope excludes other records',()=>{const rows=parseCosts(header+'2026-10-01,a,r,EC2,t,10,USD\n2026-10-01,b,r,EC2,t,20,USD\n2026-10-01,a,other,EC2,t,30,USD\n2026-10-01,a,r,EC2,other,40,USD');assert.equal(analyzeCosts(rows,{...scope,account:'a',region:'r',team:'t'}).total,10000000);});
test('zero or negative comparison baseline never invents percentage',()=>{for(const amount of ['0','-1']){const rows=parseCosts(header+`2026-09-01,a,r,EC2,t,${amount},USD\n2026-10-01,a,r,EC2,t,2,USD`);assert.equal(analyzeCosts(rows,scope).change_percent,null);}});
for(const amount of ['NaN','Infinity','1e12','=SUM(1)','1,000','12345678901','1.2.3',''])test(`rejects malformed amount ${amount}`,()=>assert.throws(()=>parseCosts(header+`2026-10-01,a,r,EC2,t,${amount},USD`)));
for(const date of ['2026-02-30','2026-13-01','yesterday','31/31/2026'])test(`rejects invalid date ${date}`,()=>assert.throws(()=>parseCosts(header+`${date},a,r,EC2,t,1,USD`)));
test('rejects oversized input, a file without the needed columns, labels over two lines and open quotes',()=>{for(const text of ['x'.repeat(20000001),'wrong\na,b','one,two\na,b',header,header+'2026-10-01,a,r,"broken\nname",t,1,USD',header+'2026-10-01,a,r,"EC2,t,1,USD',header+'2026-10-01,a,r,EC2,t,1,dollars'])assert.throws(()=>parseCosts(text));});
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
test('exports of AWS, Azure, Google Cloud and FOCUS are read without choosing columns',()=>{
 const files={
  aws:'identity/LineItemId,lineItem/UsageAccountId,lineItem/UsageStartDate,lineItem/ProductCode,lineItem/UnblendedCost,lineItem/CurrencyCode,product/region,resourceTags/user:team\nx,1111,2026-10-01T00:00:00Z,AmazonEC2,0.0104000000,USD,ap-southeast-1,web',
  azure:'SubscriptionName,Date,ServiceName,ResourceLocation,CostInBillingCurrency,BillingCurrency\n1111,2026-10-01,AmazonEC2,ap-southeast-1,0.0104,USD',
  google:'project.id;service.description;usage_start_time;location.region;cost;currency\n1111;AmazonEC2;2026-10-01 00:00:00 UTC;ap-southeast-1;0.0104;USD',
  focus:'BilledCost,BillingCurrency,ChargePeriodStart,ServiceName,SubAccountId,RegionId\n0.0104,USD,2026-10-01T00:00:00Z,AmazonEC2,1111,ap-southeast-1'};
 for(const [name,raw] of Object.entries(files)){const [row]=parseCosts(raw);assert.deepEqual({...row,team:''},{date:'2026-10-01',account:'1111',region:'ap-southeast-1',service:'AmazonEC2',team:'',currency:'USD',units:10400},name);assert.equal(row.team,name==='aws'?'web':'—',name);}
});
test('a file without a currency column needs the currency, and missing labels stay visible',()=>{const raw='Ngày,Dịch vụ,Chi phí\n2026-10-01,EC2,5';assert.throws(()=>parseCosts(raw),/currency/);const [row]=parseCosts(raw,{currency:'VND'});assert.deepEqual([row.currency,row.account,row.region,row.team,row.units],['VND','—','—','—',5000000]);});
test('day and month are never guessed when the file does not decide them',()=>{
 const file=(...dates)=>'date,service,amount,currency\n'+dates.map(d=>`${d},EC2,1,USD`).join('\n');
 assert.equal(dateOrder(readTable(file('03/04/2026')),0),'');assert.throws(()=>parseCosts(file('03/04/2026')),/day or the month/);
 assert.equal(parseCosts(file('03/04/2026'),{order:'dmy'})[0].date,'2026-04-03');assert.equal(parseCosts(file('03/04/2026'),{order:'mdy'})[0].date,'2026-03-04');
 assert.equal(parseCosts(file('03/04/2026','25/04/2026'),{order:'mdy'})[0].date,'2026-04-03');assert.equal(parseCosts(file('2026-10'))[0].date,'2026-10-01');
});
test('amounts of every notation become the same millionths, and rounding is counted',()=>{
 const one=(amount,d=',')=>{const table=readTable(['date','service','amount','currency'].join(d)+'\n'+['2026-10-01','EC2',amount,'USD'].join(d));const r=convert(table,guess(table.header),{currency:'',order:''});return [r.rows[0].units,r.rounded];};
 assert.deepEqual(one('"1,234.56"'),[1234560000,0]);assert.deepEqual(one('1.234,56',';'),[1234560000,0]);assert.deepEqual(one('1234,5',';'),[1234500000,0]);assert.deepEqual(one('"1,000"'),[1000000000,0]);assert.deepEqual(one('"1,234,567"'),[1234567000000,0]);
 assert.deepEqual(one('$12.5'),[12500000,0]);assert.deepEqual(one('(3)'),[-3000000,0]);assert.deepEqual(one('1.5E-3'),[1500,0]);assert.deepEqual(one('0.0000005'),[1,1]);assert.deepEqual(one('-0.0000004'),[0,1]);assert.deepEqual(one('.5'),[500000,0]);
});
test('total lines without a date are left out and counted',()=>{const table=readTable(header+'2026-10-01,a,r,EC2,t,1,USD\n,,,Total,,1,USD');const r=convert(table,guess(table.header),{currency:'',order:''});assert.equal(r.rows.length,1);assert.equal(r.skipped,1);assert.throws(()=>parseCosts(header+',,,Total,,1,USD'),/No line/);});
