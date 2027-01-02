"use client";
import { t } from "../../lib/i18n";
import {useMemo,useState} from 'react';
import Gate from '../Gate';
import AwsCosts from './AwsCosts';
import {apiFetch,errorText} from '../../lib/auth';
import {analyzeCosts,displayCost,formatUnits,type CostRow} from '../../lib/finops';
import {convert,guess,MAX_BYTES,readTable,type Converted,type Mapping,type Options,type Table} from '../../lib/cost-file';
import Columns from './Columns';
import {problem} from './problem';
type Source={name:string;table:Table;mapping:Mapping;options:Options;skipped:number;rounded:number};
type AiExplanation={summary:string;key_drivers:{service:string;direction:string;observation:string}[];assumptions:string[];missing_evidence:string[]};
function FinOps({canAsk}:{canAsk:boolean}){
 const [spendBy,setSpendBy]=useState<'account'|'team'>('account');
 const [rows,setRows]=useState<CostRow[]>([]),[error,setError]=useState(''),[busy,setBusy]=useState(false),[source,setSource]=useState<Source|null>(null),[choosing,setChoosing]=useState(false);
 const [month,setMonth]=useState(''),[compare,setCompare]=useState(''),[currency,setCurrency]=useState(''),[account,setAccount]=useState(''),[region,setRegion]=useState(''),[team,setTeam]=useState('');
 const [question,setQuestion]=useState(''),[explaining,setExplaining]=useState(false),[aiResult,setAiResult]=useState<AiExplanation|null>(null),[aiError,setAiError]=useState('');
 const values=(key:'account'|'region'|'team'|'currency')=>[...new Set(rows.map(r=>r[key]))].sort();const months=[...new Set(rows.map(r=>r.date.slice(0,7)))].sort().reverse();
 const scope={month,compare,currency,account,region,team};
 const result=useMemo(()=>{if(!rows.length)return {data:null,error:''};try{return {data:analyzeCosts(rows,{month,compare,currency,account,region,team}),error:''};}catch(e){return {data:null,error:problem(e)};}},[rows,month,compare,currency,account,region,team]);
 const data=result.data;const money=(units:number|null)=>units===null?t("No data"):displayCost(units,currency);
 function show(read:Converted,name:string,table:Table,mapping:Mapping,options:Options){const periods=[...new Set(read.rows.map(r=>r.date.slice(0,7)))].sort().reverse();setRows(read.rows);setSource({name,table,mapping,options,skipped:read.skipped,rounded:read.rounded});setChoosing(false);setMonth(periods[0]);setCompare(periods[1]??'');setCurrency(read.rows[0].currency);setAccount('');setRegion('');setTeam('');}
 async function upload(file:File|undefined){if(!file)return;setBusy(true);setRows([]);setError('');setSource(null);setChoosing(false);
  try{if(file.size>MAX_BYTES)throw new Error('The file must be no larger than 20 MB.');const table=readTable(await file.text()),mapping=guess(table.header),options:Options={currency:'',order:''};
   // A file whose columns are all clear is read at once. Otherwise the person decides, and sees the reason on the first lines.
   try{show(convert(table,mapping,options),file.name,table,mapping,options);}catch{setSource({name:file.name,table,mapping,options,skipped:0,rounded:0});setChoosing(true);}
  }catch(e){setError(problem(e));}finally{setBusy(false);}}
 function exportData(){if(!data)return;const content={version:1,source:'local normalized CSV, not a cloud connector',coverage:'provided rows only; invoice completeness unverified',scope,...data,amount_unit:'integer millionths of selected currency',forecast:null,savings:null};const url=URL.createObjectURL(new Blob([JSON.stringify(content,null,2)],{type:'application/json'}));const link=document.createElement('a');link.href=url;link.download=`aiops-finops-${month}-${currency}.json`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
 async function askAi(){
  if(!data||data.total===null||data.previous===null||data.delta===null)return;
  setExplaining(true);setAiError('');setAiResult(null);
  try{
   const top=data.drivers.slice(0,19);const rest=data.drivers.slice(19);
   const drivers=top.map(d=>({service:d.service,current:formatUnits(d.current),before:formatUnits(d.before),delta:formatUnits(d.delta??0)}));
   if(rest.length){const rc=rest.reduce((s,d)=>s+d.current,0),rb=rest.reduce((s,d)=>s+d.before,0),rd=rest.reduce((s,d)=>s+(d.delta??0),0);drivers.push({service:t("Other services"),current:formatUnits(rc),before:formatUnits(rb),delta:formatUnits(rd)});}
   const res=await apiFetch('/api/finops/explain','POST',{source:'csv',month,compare,currency,total:formatUnits(data.total),previous:formatUnits(data.previous),delta:formatUnits(data.delta),drivers,question});
   if(res.status!==200)throw new Error(errorText(res.status,res.body));
   setAiResult(res.body as AiExplanation);
  }catch(e){setAiError(e instanceof Error?e.message:t("Could not load the AI explanation."));}finally{setExplaining(false);}
 }
 const breakdown=data?[...data.drivers].sort((a,b)=>b.current-a.current):[];const maxSpend=Math.max(1,...breakdown.map(r=>Math.max(0,r.current)));
 const split=data?(spendBy==='account'?data.accounts:data.teams):[];const maxSplit=Math.max(1,...split.map(r=>Math.max(0,r.units)));
 const groups=data?.drivers.slice(0,10).map(r=>({service:r.service,delta:r.delta??0}))??[];
 if(data&&data.delta!==null&&data.drivers.length>10)groups.push({service:t("Other services"),delta:data.drivers.slice(10).reduce((s,r)=>s+(r.delta??0),0)});
 let running=data?.previous??0;const segments=groups.map(g=>{const start=running;running+=g.delta;return {...g,start,end:running};});const low=Math.min(0,data?.previous??0,data?.total??0,...segments.map(r=>Math.min(r.start,r.end)));const high=Math.max(1,data?.previous??0,data?.total??0,...segments.map(r=>Math.max(r.start,r.end)));const span=high-low;
 return <><header className="ops-heading"><div><h1>{t("Cost analysis")}</h1><p>{t("Analyze a cost CSV in your browser.")}</p></div><button className="ops-button" disabled={!data||busy} onClick={exportData}>{t("Export analysis")}</button></header>
 <section className="ops-panel"><h2>{t("Data source")}</h2><p className="ops-callout">{t("Results cover the supplied rows only. Each currency is analyzed separately.")}</p><label className="finops-upload">{t("Select a cost CSV (up to 20 MB and 200,000 rows)")}<input aria-label={t("Cost CSV")} type="file" accept=".csv,text/csv" disabled={busy} onChange={e=>{void upload(e.target.files?.[0]);e.target.value='';}}/></label><details><summary>{t("CSV format")}</summary><p className="ops-copy">{t("Cost and usage exports of AWS, Azure and Google Cloud, and files in the FOCUS format, are recognised by their column names. For any other file you choose the columns. Use negative amounts for credits and refunds, and the same cost basis throughout.")}</p><p className="ops-subtle">{t("The file is read in your browser and is not uploaded.")}</p></details>{(error||result.error)&&<p role="alert" className="ops-callout">{error||result.error}</p>}{busy&&<p role="status">{t("Validating file…")}</p>}
 {source&&choosing&&<Columns key={source.name} table={source.table} start={source.mapping} options={source.options} onRead={(read,mapping,options)=>{setError('');show(read,source.name,source.table,mapping,options);}} onCancel={rows.length?()=>setChoosing(false):undefined}/>}
 {rows.length>0&&!choosing&&source&&<><p className="ops-subtle">{t("Read {n} lines of {name}. Reloading the page clears them.",{n:rows.length,name:source.name})}{source.skipped>0&&` ${t("{n} lines without a date were left out, usually totals.",{n:source.skipped})}`}{source.rounded>0&&` ${t("{n} amounts were rounded to six decimals.",{n:source.rounded})}`} <button type="button" className="ui-button" onClick={()=>setChoosing(true)}>{t("Change the columns")}</button></p><div className="ops-filters"><label>{t("Current period")}<select value={month} onChange={e=>setMonth(e.target.value)}>{months.map(m=><option key={m}>{m}</option>)}</select></label><label>{t("Compare with")}<select value={compare} onChange={e=>setCompare(e.target.value)}><option value="">{t("No comparison period")}</option>{months.map(m=><option key={m}>{m}</option>)}</select></label><label>{t("Currency")}<select value={currency} onChange={e=>setCurrency(e.target.value)}>{values('currency').map(v=><option key={v}>{v}</option>)}</select></label>{(['account','region','team'] as const).map(key=><label key={key}>{t(`cost-field:${key}`)}<select value={{account,region,team}[key]} onChange={e=>({account:setAccount,region:setRegion,team:setTeam}[key])(e.target.value)}><option value="">{t("All")}</option>{values(key).map(v=><option key={v}>{v}</option>)}</select></label>)}</div></>}
 </section>
 {data&&!choosing&&<><div className="now-metrics"><article className="now-metric"><span>{t("File costs,")}{" "}{month}</span><strong className="finops-money">{money(data.total)}</strong><small>{data.current_rows}{" "}{t("matching records")}</small></article><article className="now-metric"><span>{t("Change since")}{" "}{compare||t("Not selected")}</span><strong className="finops-money">{data.delta!==null&&data.delta>0?'+':''}{money(data.delta)}</strong><small>{data.change_percent===null?t("Percentage unavailable"):`${data.change_percent.toFixed(2)}%`}{" "}{t("previous period:")}{" "}{money(data.previous)}</small></article><article className="now-metric"><span>{t("Forecast")}</span><strong className="finops-money">{t("Insufficient evidence")}</strong><small>{t("Requires daily coverage and a validated forecast model")}</small></article><article className="now-metric"><span>{t("Savings")}</span><strong className="finops-money">{t("Not assessed")}</strong><small>{t("Requires usage, resource details, and pricing assumptions")}</small></article></div>
 <section className="ops-panel"><h2>{t("Cost drivers")}</h2><p className="ops-copy">{t("Compare service totals from the file. Team labels come from the CSV. Both periods must contain data to calculate the difference.")}</p>{data.delta===null?<p className="ops-callout">{t("At least one matching record is needed in each period.")}</p>:<><div className="finops-waterfall-row"><strong>{compare}{" "}{t("start")}</strong><div className="finops-track"><span style={{left:`${(Math.min(0,data.previous??0)-low)/span*100}%`,width:`${Math.abs(data.previous??0)/span*100}%`,background:'var(--muted)'}}/></div><span>{money(data.previous)}</span></div>{segments.map(s=><div className="finops-waterfall-row" key={s.service}><span>{s.service}</span><div className="finops-track" aria-label={`${s.service}: ${money(s.delta)}`}><span style={{left:`${(Math.min(s.start,s.end)-low)/span*100}%`,width:`${Math.abs(s.delta)/span*100}%`,background:s.delta>0?'var(--warn)':'var(--good)'}}/></div><span>{s.delta>0?'+':''}{money(s.delta)}</span></div>)}<div className="finops-waterfall-row"><strong>{month}{" "}{t("end")}</strong><div className="finops-track"><span style={{left:`${(Math.min(0,data.total??0)-low)/span*100}%`,width:`${Math.abs(data.total??0)/span*100}%`,background:'var(--muted)'}}/></div><span>{money(data.total)}</span></div><p className="ops-subtle">{t("The chart shows up to 10 cost drivers and groups the rest. Credits and refunds can make totals negative.")}</p></>}</section>
 <section className="ops-panel"><h2>{t("Costs by service")}</h2>{breakdown.slice(0,20).map(r=><div className="finops-waterfall-row" key={r.service}><span>{r.service}</span><div className="finops-track"><span style={{left:0,width:`${Math.max(0,r.current)/maxSpend*100}%`,background:'var(--good)'}}/></div><span>{money(r.current)}</span></div>)}<p className="ops-subtle">{t("Shows up to 20 services. The export includes all aggregates for the selected scope.")}</p></section><section className="ops-panel"><h2>{t("Allocation by account and team")}</h2><div className="ops-tabs" role="group" aria-label={t("Cost allocation")}>{(['account','team'] as const).map(key=><button key={key} aria-pressed={spendBy===key} onClick={()=>setSpendBy(key)}>{t(`cost-field:${key}`)}</button>)}</div>{split.slice(0,20).map(r=><div className="finops-waterfall-row" key={r.name}><span>{r.name}</span><div className="finops-track"><span style={{left:0,width:`${Math.max(0,r.units)/maxSplit*100}%`,background:'var(--good)'}}/></div><span>{money(r.units)}</span></div>)}<p className="ops-subtle">{t("Groups the current period by labels in the CSV. Shows up to 20 groups.")}</p></section>
 {canAsk&&data.delta!==null&&<section className="ops-panel"><h2>{t("FinOps assistant")}</h2><p className="ops-copy">{t("Explain changes using reconciled totals by service. The assistant receives aggregated costs only.")}</p><form onSubmit={e=>{e.preventDefault();void askAi();}}><div className="ops-filters"><label style={{flex:1}}>{t("Specific question (optional)")}<input value={question} maxLength={500} disabled={explaining} placeholder={t("Which service increased the most, and what evidence should I check?")} onChange={e=>setQuestion(e.target.value)}/></label></div><button className="ops-button" disabled={explaining}>{explaining?t("Analyzing…"):t("Explain cost changes")}</button></form>{aiError&&<p role="alert" className="ops-callout">{aiError}</p>}{aiResult&&<div className="ops-callout"><p><strong>{t("Summary:")}</strong> {aiResult.summary}</p><ul>{aiResult.key_drivers.map(d=><li key={d.service}><strong>{d.service}</strong> ({d.direction}): {d.observation}</li>)}</ul>{aiResult.missing_evidence.length>0&&<p className="ops-subtle">{t("Additional evidence:")}{" "}{aiResult.missing_evidence.join('; ')}</p>}</div>}</section>}
 </>}
 </>;
}
export default function Page() {
  const [source, setSource] = useState<"csv" | "aws">("csv");
  return (
    <main className="ops-workspace">
      <Gate min="viewer">
        {(me) => <>
          <div className="ops-tabs" role="group" aria-label={t("Cost source")}>
            <button aria-pressed={source === "csv"} onClick={() => setSource("csv")}>{t("Local CSV")}</button>
            <button aria-pressed={source === "aws"} onClick={() => setSource("aws")}>{t("AWS Billing View")}</button>
          </div>
          <div hidden={source !== "csv"}><FinOps canAsk={me.role !== "viewer"} /></div>
          {source === "aws" && <AwsCosts admin={me.role === "admin"} canAsk={me.role !== "viewer"} />}
        </>}
      </Gate>
    </main>
  );
}
