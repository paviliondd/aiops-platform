/** Local CSV analysis only. Amounts are integer millionths, never binary float sums. */
export type CostRow={date:string;account:string;region:string;service:string;team:string;currency:string;units:number};
export type Scope={month:string;compare:string;currency:string;account:string;region:string;team:string};
export type AwsPeriod={month:string;total:string|null;estimated:boolean;services:{service:string;amount:string}[]};
export type AwsSnapshotInput={currency:string|null;periods:AwsPeriod[]};
const SCALE=1_000_000;
function safe(value:number){if(!Number.isSafeInteger(value))throw new Error('Total cost exceeds the safe numeric range.');return value;}
function add(a:number,b:number){return safe(a+b);}
export function parseUnits(amount:string):number{
 const trimmed=amount.trim();if(!/^-?\d{1,10}(\.\d{1,6})?$/.test(trimmed))throw new Error('Invalid amount.');
 const sign=trimmed.startsWith('-')?-1:1;const [whole,fraction='']=trimmed.replace(/^-/,'').split('.');
 return safe(sign*(Number(whole)*SCALE+Number(fraction.padEnd(6,'0'))));
}
export function formatUnits(units:number):string{
 const sign=units<0?'-':'';const abs=Math.abs(safe(units));const whole=Math.floor(abs/SCALE);const frac=String(abs%SCALE).padStart(6,'0').replace(/0+$/,'');
 return frac?`${sign}${whole}.${frac}`:`${sign}${whole}`;
}
function fields(line:string):string[]{const out:string[]=[];let value='',quoted=false,closed=false;
 for(let i=0;i<line.length;i++){const c=line[i];if(quoted){if(c==='"'){if(line[i+1]==='"'){value+='"';i++;}else{quoted=false;closed=true;}}else value+=c;}else if(c===','){out.push(value);value='';closed=false;}else if(c==='"'){if(value||closed)throw new Error('Invalid CSV quoting.');quoted=true;}else{if(closed)throw new Error('Unexpected character after a closing quote.');value+=c;}}
 if(quoted)throw new Error('Unclosed CSV quote. Each record must be on one line.');out.push(value);return out;
}
export function parseCosts(raw:string):CostRow[]{if(raw.length>2_000_000)throw new Error('CSV must be no larger than 2 MB.');const lines=raw.replace(/^\uFEFF/,'').split(/\r?\n/).filter(l=>l.trim());if(lines.length<2||lines.length>10001)throw new Error('CSV must have 1–10,000 records.');
 const header=fields(lines[0]);if(header.join(',')!=='date,account,region,service,team,amount,currency')throw new Error('Expected header: date,account,region,service,team,amount,currency.');
 return lines.slice(1).map((line,index)=>{const values=fields(line);if(values.length!==7||values.some(v=>v.length>200||/[\x00-\x1f\x7f]/.test(v)))throw new Error(`Record ${index+1}: invalid column count or characters.`);
  const [date,account,region,service,team,amount,currency]=values.map(v=>v.trim());if(!/^\d{4}-\d{2}-\d{2}$/.test(date)||!Number.isFinite(Date.parse(date+'T00:00:00Z'))||new Date(date+'T00:00:00Z').toISOString().slice(0,10)!==date)throw new Error(`Record ${index+1}: invalid date.`);
  if(!account||!region||!service||!team||! /^[A-Z]{3}$/.test(currency)||! /^-?\d{1,10}(\.\d{1,6})?$/.test(amount))throw new Error(`Record ${index+1}: invalid metadata, currency, or amount.`);
  const sign=amount.startsWith('-')?-1:1;const [whole,fraction='']=amount.replace(/^-/,'').split('.');const units=safe(sign*(Number(whole)*SCALE+Number(fraction.padEnd(6,'0'))));
  return {date,account,region,service,team,currency,units};
 });
}
export function analyzeCosts(rows:CostRow[],scope:Scope){if(scope.month===scope.compare)throw new Error('Select two different months.');
 const selected=rows.filter(r=>r.currency===scope.currency&&(!scope.account||r.account===scope.account)&&(!scope.region||r.region===scope.region)&&(!scope.team||r.team===scope.team));
 const current=selected.filter(r=>r.date.startsWith(scope.month+'-'));const before=selected.filter(r=>r.date.startsWith(scope.compare+'-'));const services=new Map<string,{service:string;current:number;before:number}>();
 let total=0,previous=0;for(const [items,side] of [[current,'current'],[before,'before']] as const){for(const row of items){const group=services.get(row.service)??{service:row.service,current:0,before:0};group[side]=add(group[side],row.units);services.set(row.service,group);if(side==='current')total=add(total,row.units);else previous=add(previous,row.units);}}
 const delta=safe(total-previous);const drivers=[...services.values()].map(r=>({...r,delta:safe(r.current-r.before)})).sort((a,b)=>Math.abs(b.delta)-Math.abs(a.delta)||a.service.localeCompare(b.service));
 if(drivers.reduce((sum,r)=>add(sum,r.delta),0)!==delta)throw new Error('Could not reconcile the cost difference.');
 const breakdown=(key:'account'|'team')=>{const groups=new Map<string,number>();for(const row of current)groups.set(row[key],add(groups.get(row[key])??0,row.units));return [...groups].map(([name,units])=>({name,units})).sort((a,b)=>b.units-a.units||a.name.localeCompare(b.name));};
 const comparable=current.length>0&&before.length>0;
 return {total:current.length?total:null,previous:before.length?previous:null,delta:comparable?delta:null,change_percent:comparable&&previous>0?delta/previous*100:null,current_rows:current.length,previous_rows:before.length,accounts:breakdown('account'),teams:breakdown('team'),drivers:drivers.map(r=>({...r,delta:comparable?r.delta:null}))};
}
export function displayCost(units:number,currency:string){return new Intl.NumberFormat('en-US',{style:'currency',currency,maximumFractionDigits:6}).format(units/SCALE);}
export function reconcileAwsSnapshot(snapshot:AwsSnapshotInput){
 if(snapshot.periods.length!==2)throw new Error('The snapshot must contain exactly two periods.');
 const [currentPeriod,beforePeriod]=snapshot.periods;
 const total=currentPeriod.total!==null?parseUnits(currentPeriod.total):null;
 const previous=beforePeriod.total!==null?parseUnits(beforePeriod.total):null;
 const services=new Map<string,{service:string;current:number;before:number}>();
 let sumCurrent=0,sumBefore=0;
 for(const item of currentPeriod.services){const u=parseUnits(item.amount);sumCurrent=add(sumCurrent,u);const g=services.get(item.service)??{service:item.service,current:0,before:0};g.current=add(g.current,u);services.set(item.service,g);}
 for(const item of beforePeriod.services){const u=parseUnits(item.amount);sumBefore=add(sumBefore,u);const g=services.get(item.service)??{service:item.service,current:0,before:0};g.before=add(g.before,u);services.set(item.service,g);}
 if(total!==null&&sumCurrent!==total)throw new Error('Current service costs do not add up to the reported total.');
 if(previous!==null&&sumBefore!==previous)throw new Error('Comparison service costs do not add up to the reported total.');
 const comparable=total!==null&&previous!==null;
 const delta=comparable?safe(total-previous):null;
 const drivers=[...services.values()].map(r=>({...r,delta:comparable?safe(r.current-r.before):null})).sort((a,b)=>Math.abs((b.delta??b.current))-Math.abs((a.delta??a.current))||a.service.localeCompare(b.service));
 if(comparable&&drivers.reduce((s,r)=>add(s,r.delta??0),0)!==delta)throw new Error('Could not reconcile the AWS cost difference.');
 return {month:currentPeriod.month,compare:beforePeriod.month,currency:snapshot.currency??'USD',total,previous,delta,change_percent:comparable&&previous>0?delta!/previous*100:null,estimated:currentPeriod.estimated||beforePeriod.estimated,drivers};
}
