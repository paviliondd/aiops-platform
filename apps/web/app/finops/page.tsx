"use client";
import {useMemo,useState} from 'react';
import Gate from '../Gate';
import AwsCosts from './AwsCosts';
import {apiFetch,errorText} from '../../lib/auth';
import {parseCosts,analyzeCosts,displayCost,formatUnits,CostRow} from '../../lib/finops';
type AiExplanation={summary:string;key_drivers:{service:string;direction:string;observation:string}[];assumptions:string[];missing_evidence:string[]};
function FinOps({canAsk}:{canAsk:boolean}){
 const [spendBy,setSpendBy]=useState<'account'|'team'>('account');
 const [rows,setRows]=useState<CostRow[]>([]),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const [month,setMonth]=useState(''),[compare,setCompare]=useState(''),[currency,setCurrency]=useState(''),[account,setAccount]=useState(''),[region,setRegion]=useState(''),[team,setTeam]=useState('');
 const [question,setQuestion]=useState(''),[explaining,setExplaining]=useState(false),[aiResult,setAiResult]=useState<AiExplanation|null>(null),[aiError,setAiError]=useState('');
 const values=(key:'account'|'region'|'team'|'currency')=>[...new Set(rows.map(r=>r[key]))].sort();const months=[...new Set(rows.map(r=>r.date.slice(0,7)))].sort().reverse();
 const scope={month,compare,currency,account,region,team};
 const result=useMemo(()=>{if(!rows.length)return {data:null,error:''};try{return {data:analyzeCosts(rows,{month,compare,currency,account,region,team}),error:''};}catch(e){return {data:null,error:String(e)};}},[rows,month,compare,currency,account,region,team]);
 const data=result.data;const money=(units:number|null)=>units===null?'No data':displayCost(units,currency);
 async function upload(file:File|undefined){if(!file)return;setBusy(true);setRows([]);setError('');try{if(file.size>2_000_000)throw new Error('Maximum file size is 2 MB.');const parsed=parseCosts(await file.text());const periods=[...new Set(parsed.map(r=>r.date.slice(0,7)))].sort().reverse();setRows(parsed);setMonth(periods[0]);setCompare(periods[1]??'');setCurrency(parsed[0].currency);setAccount('');setRegion('');setTeam('');}catch(e){setError(String(e));}finally{setBusy(false);}}
 function exportData(){if(!data)return;const content={version:1,source:'local normalized CSV, not a cloud connector',coverage:'provided rows only; invoice completeness unverified',scope,...data,amount_unit:'integer millionths of selected currency',forecast:null,savings:null};const url=URL.createObjectURL(new Blob([JSON.stringify(content,null,2)],{type:'application/json'}));const link=document.createElement('a');link.href=url;link.download=`aiops-finops-${month}-${currency}.json`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
 async function askAi(){
  if(!data||data.total===null||data.previous===null||data.delta===null)return;
  setExplaining(true);setAiError('');setAiResult(null);
  try{
   const top=data.drivers.slice(0,19);const rest=data.drivers.slice(19);
   const drivers=top.map(d=>({service:d.service,current:formatUnits(d.current),before:formatUnits(d.before),delta:formatUnits(d.delta??0)}));
   if(rest.length){const rc=rest.reduce((s,d)=>s+d.current,0),rb=rest.reduce((s,d)=>s+d.before,0),rd=rest.reduce((s,d)=>s+(d.delta??0),0);drivers.push({service:'Other services',current:formatUnits(rc),before:formatUnits(rb),delta:formatUnits(rd)});}
   const res=await apiFetch('/api/finops/explain','POST',{source:'csv',month,compare,currency,total:formatUnits(data.total),previous:formatUnits(data.previous),delta:formatUnits(data.delta),drivers,question});
   if(res.status!==200)throw new Error(errorText(res.status,res.body));
   setAiResult(res.body as AiExplanation);
  }catch(e){setAiError(e instanceof Error?e.message:'Could not load the AI explanation.');}finally{setExplaining(false);}
 }
 const breakdown=data?[...data.drivers].sort((a,b)=>b.current-a.current):[];const maxSpend=Math.max(1,...breakdown.map(r=>Math.max(0,r.current)));
 const split=data?(spendBy==='account'?data.accounts:data.teams):[];const maxSplit=Math.max(1,...split.map(r=>Math.max(0,r.units)));
 const groups=data?.drivers.slice(0,10).map(r=>({service:r.service,delta:r.delta??0}))??[];
 if(data&&data.delta!==null&&data.drivers.length>10)groups.push({service:'Other services',delta:data.drivers.slice(10).reduce((s,r)=>s+(r.delta??0),0)});
 let running=data?.previous??0;const segments=groups.map(g=>{const start=running;running+=g.delta;return {...g,start,end:running};});const low=Math.min(0,data?.previous??0,data?.total??0,...segments.map(r=>Math.min(r.start,r.end)));const high=Math.max(1,data?.previous??0,data?.total??0,...segments.map(r=>Math.max(r.start,r.end)));const span=high-low;
 return <><header className="ops-heading"><div><div className="ops-eyebrow">CLOUD / FINOPS</div><h1>Cost analysis</h1><p>Analyze a cost CSV in your browser.</p></div><button className="ops-button" disabled={!data||busy} onClick={exportData}>Export analysis</button></header>
 <section className="ops-panel"><h2>Data source</h2><p className="ops-callout">Results cover the supplied rows only. Each currency is analyzed separately.</p><label className="finops-upload">Select a cost CSV (up to 2 MB and 10,000 rows)<input aria-label="Cost CSV" type="file" accept=".csv,text/csv" disabled={busy} onChange={e=>{void upload(e.target.files?.[0]);e.target.value='';}}/></label><details><summary>CSV format</summary><p className="ops-copy">Use the column order below, one record per line, dates as YYYY-MM-DD, and amounts with up to six decimal places. Use negative amounts for credits and refunds. Use the same cost basis throughout.</p><code>date,account,region,service,team,amount,currency</code><p className="ops-subtle">Normalize provider exports to this schema before import. Files are processed in your browser.</p></details>{(error||result.error)&&<p role="alert" className="ops-callout">{error||result.error}</p>}{busy&&<p role="status">Validating file…</p>}
 {rows.length>0&&<><p className="ops-subtle">Loaded {rows.length} records. Selecting a file replaces the current data. Reloading clears it.</p><div className="ops-filters"><label>Current period<select value={month} onChange={e=>setMonth(e.target.value)}>{months.map(m=><option key={m}>{m}</option>)}</select></label><label>Compare with<select value={compare} onChange={e=>setCompare(e.target.value)}><option value="">No comparison period</option>{months.map(m=><option key={m}>{m}</option>)}</select></label><label>Currency<select value={currency} onChange={e=>setCurrency(e.target.value)}>{values('currency').map(v=><option key={v}>{v}</option>)}</select></label>{(['account','region','team'] as const).map(key=><label key={key}>{key}<select value={{account,region,team}[key]} onChange={e=>({account:setAccount,region:setRegion,team:setTeam}[key])(e.target.value)}><option value="">All</option>{values(key).map(v=><option key={v}>{v}</option>)}</select></label>)}</div></>}
 </section>
 {data&&<><div className="now-metrics"><article className="now-metric"><div className="ops-eyebrow">File costs · {month}</div><strong className="finops-money">{money(data.total)}</strong><small>{data.current_rows} matching records</small></article><article className="now-metric"><div className="ops-eyebrow">Change · {compare||'Not selected'}</div><strong className="finops-money">{data.delta!==null&&data.delta>0?'+':''}{money(data.delta)}</strong><small>{data.change_percent===null?'Percentage unavailable':`${data.change_percent.toFixed(2)}%`} · previous period {money(data.previous)}</small></article><article className="now-metric"><div className="ops-eyebrow">Forecast</div><strong className="finops-money">Insufficient evidence</strong><small>Requires daily coverage and a validated forecast model</small></article><article className="now-metric"><div className="ops-eyebrow">Savings</div><strong className="finops-money">Not assessed</strong><small>Requires usage, resource details, and pricing assumptions</small></article></div>
 <section className="ops-panel"><h2>Cost drivers</h2><p className="ops-copy">Compare service totals from the file. Team labels come from the CSV. Both periods must contain data to calculate the difference.</p>{data.delta===null?<p className="ops-callout">At least one matching record is needed in each period.</p>:<><div className="finops-waterfall-row"><strong>{compare} · start</strong><div className="finops-track"><span style={{left:`${(Math.min(0,data.previous??0)-low)/span*100}%`,width:`${Math.abs(data.previous??0)/span*100}%`,background:'#8b9ba5'}}/></div><span>{money(data.previous)}</span></div>{segments.map(s=><div className="finops-waterfall-row" key={s.service}><span>{s.service}</span><div className="finops-track" aria-label={`${s.service}: ${money(s.delta)}`}><span style={{left:`${(Math.min(s.start,s.end)-low)/span*100}%`,width:`${Math.abs(s.delta)/span*100}%`,background:s.delta>0?'#e8a66d':'#9bdfbf'}}/></div><span>{s.delta>0?'+':''}{money(s.delta)}</span></div>)}<div className="finops-waterfall-row"><strong>{month} · end</strong><div className="finops-track"><span style={{left:`${(Math.min(0,data.total??0)-low)/span*100}%`,width:`${Math.abs(data.total??0)/span*100}%`,background:'#8b9ba5'}}/></div><span>{money(data.total)}</span></div><p className="ops-subtle">The chart shows up to 10 cost drivers and groups the rest. Credits and refunds can make totals negative.</p></>}</section>
 <section className="ops-panel"><h2>Costs by service</h2>{breakdown.slice(0,20).map(r=><div className="finops-waterfall-row" key={r.service}><span>{r.service}</span><div className="finops-track"><span style={{left:0,width:`${Math.max(0,r.current)/maxSpend*100}%`,background:'#9bdfbf'}}/></div><span>{money(r.current)}</span></div>)}<p className="ops-subtle">Shows up to 20 services. The export includes all aggregates for the selected scope.</p></section><section className="ops-panel"><h2>Allocation by account and team</h2><div className="ops-tabs" role="group" aria-label="Cost allocation">{(['account','team'] as const).map(key=><button key={key} aria-pressed={spendBy===key} onClick={()=>setSpendBy(key)}>{key}</button>)}</div>{split.slice(0,20).map(r=><div className="finops-waterfall-row" key={r.name}><span>{r.name}</span><div className="finops-track"><span style={{left:0,width:`${Math.max(0,r.units)/maxSplit*100}%`,background:'#9bdfbf'}}/></div><span>{money(r.units)}</span></div>)}<p className="ops-subtle">Groups the current period by labels in the CSV. Shows up to 20 groups.</p></section>
 {canAsk&&data.delta!==null&&<section className="ops-panel"><h2>FinOps assistant</h2><p className="ops-copy">Explain changes using reconciled totals by service. The assistant receives aggregated costs only.</p><form onSubmit={e=>{e.preventDefault();void askAi();}}><div className="ops-filters"><label style={{flex:1}}>Specific question (optional)<input value={question} maxLength={500} disabled={explaining} placeholder="Which service increased the most, and what evidence should I check?" onChange={e=>setQuestion(e.target.value)}/></label></div><button className="ops-button" disabled={explaining}>{explaining?'Analyzing…':'Explain cost changes'}</button></form>{aiError&&<p role="alert" className="ops-callout">{aiError}</p>}{aiResult&&<div className="ops-callout"><p><strong>Summary:</strong> {aiResult.summary}</p><ul>{aiResult.key_drivers.map(d=><li key={d.service}><strong>{d.service}</strong> ({d.direction}): {d.observation}</li>)}</ul>{aiResult.missing_evidence.length>0&&<p className="ops-subtle">Additional evidence: {aiResult.missing_evidence.join('; ')}</p>}</div>}</section>}
 </>}
 </>;
}
export default function Page() {
  const [source, setSource] = useState<"csv" | "aws">("csv");
  return (
    <main className="ops-workspace">
      <Gate min="viewer">
        {(me) => <>
          <div className="ops-tabs" role="group" aria-label="Cost source">
            <button aria-pressed={source === "csv"} onClick={() => setSource("csv")}>Local CSV</button>
            <button aria-pressed={source === "aws"} onClick={() => setSource("aws")}>AWS Billing View</button>
          </div>
          <div hidden={source !== "csv"}><FinOps canAsk={me.role !== "viewer"} /></div>
          {source === "aws" && <AwsCosts admin={me.role === "admin"} canAsk={me.role !== "viewer"} />}
        </>}
      </Gate>
    </main>
  );
}
