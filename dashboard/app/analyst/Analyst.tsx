"use client";

import { useEffect, useState } from "react";
import AppNav from "../AppNav";

type Report = {generatedAt:string;evidenceGeneratedAt:string;analyst:string;mode:string;report:string};

export default function Analyst(){
 const[report,setReport]=useState<Report|null>(null);
 const[running,setRunning]=useState(false);
 const[error,setError]=useState("");
 useEffect(()=>{fetch("http://127.0.0.1:3011/analyst").then(r=>r.ok?r.json():null).then(setReport).catch(()=>setReport(null))},[]);
 const run=async()=>{setRunning(true);setError("");try{const response=await fetch("http://127.0.0.1:3011/analyst/run",{method:"POST"});const body=await response.json();if(!response.ok)throw new Error(body.detail||body.error||"Analysis failed");setReport(body)}catch(reason){setError(reason instanceof Error?reason.message:"Analysis failed")}finally{setRunning(false)}};
 return <main className="research-page"><header className="topbar"><a className="brand brand-link" href="/"><span>TR</span><strong>TREND REAPER</strong></a><div className="top-status"><span className="live-dot"/>HERMES / MANUAL RESEARCH</div></header><AppNav active="analyst"/>
 <section className="research-hero"><div><p className="eyebrow">ON-DEMAND SECOND OPINION</p><h1>Research Analyst</h1><p>Hermes reviews a compact copy of the latest evidence. It cannot change rules, activate alerts, or place trades.</p></div><div className="analyst-actions"><button className="analyst-run" onClick={run} disabled={running}>{running?"Analyzing…":"Run fresh analysis"}</button></div></section>
 <section className="panel analyst-contract"><div><span>RUN MODE</span><strong>Manual only</strong></div><div><span>INPUT</span><strong>Summarized evidence</strong></div><div><span>AUTHORITY</span><strong>Research only</strong></div><div><span>SCHEDULE</span><strong>Never automatic</strong></div></section>
 {error&&<section className="panel analyst-error"><strong>Hermes could not complete this run.</strong><p>{error}</p></section>}
 {!report&&!running&&!error&&<section className="panel research-loading">No analyst report yet. Run one when you want a second opinion on the collected evidence.</section>}
 {running&&<section className="panel research-loading"><div className="radar"><i/></div><strong>Hermes is reviewing the latest evidence packet.</strong><p>This normally takes less than a few minutes. Keep this page open.</p></section>}
 {report&&!running&&<><section className="panel analyst-meta"><div><p className="panel-kicker">LATEST ANALYST REPORT</p><h2>{report.analyst} · read-only review</h2></div><div><span>Analyzed {new Date(report.generatedAt).toLocaleString()}</span><small>Evidence snapshot {new Date(report.evidenceGeneratedAt).toLocaleString()}</small></div></section><article className="panel analyst-report">{renderReport(report.report)}</article></>}
 </main>
}

function renderReport(text:string){return text.split(/\r?\n/).map((line,index)=>{if(line.startsWith("## "))return <h2 key={index}>{line.slice(3)}</h2>;if(line.startsWith("### "))return <h3 key={index}>{line.slice(4)}</h3>;if(/^[-*] /.test(line))return <p className="analyst-bullet" key={index}>{line.slice(2)}</p>;if(/^\d+\. /.test(line))return <p className="analyst-bullet numbered" key={index}>{line}</p>;if(!line.trim())return <br key={index}/>;return <p key={index}>{line.replaceAll("**","")}</p>})}
