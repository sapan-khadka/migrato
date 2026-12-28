"use strict";
const ReviewCore = (() => {
  const copy = value => JSON.parse(JSON.stringify(value));
  const key = item => JSON.stringify([item.target_table, item.target_column]);
  const column = (name, table) => ({kind:"column", column:name || null, table:table || null, value_column:null, foreign_key:null, local_key:null});
  const blank = (table, name) => ({source_table:null,target_table:table,target_column:name,operation:"unknown",inputs:[],part:null,namespace:null,enum_entries:null,explanation:"",needs_review:true,confidence:0});
  function alignedDraft(packet) {
    const prior = packet.template.draft;
    const suggestions = packet.evidence.target.tables.flatMap(table => table.columns.map(col => {
      const matches = prior.suggestions.filter(item => item.target_table === table.name && item.target_column === col.name);
      return matches.length === 1 ? {...copy(matches[0]),needs_review:true} : blank(table.name,col.name);
    }));
    return {...copy(prior),suggestions};
  }
  function structural(item) {
    return JSON.stringify([item.source_table,item.operation,item.inputs.map(i=>[
      i.kind,i.column,i.kind==="sum"?i.table:null,i.value_column,i.foreign_key,i.local_key
    ]),item.part,item.namespace,item.enum_entries===null?null:[...item.enum_entries].sort((a,b)=>a.source_value.localeCompare(b.source_value)).map(e=>[e.source_value,e.target_value])]);
  }
  function clock(now) {
    let started=null, total=0, pauses=0;
    return {
      start(){if(started===null) started=now();},
      pause(){if(started!==null){total+=Math.max(0,now()-started);started=null;pauses++;}},
      elapsed(){return Math.round(total+(started===null?0:Math.max(0,now()-started)));},
      running(){return started!==null;},
      pauses(){return pauses;}
    };
  }
  function validateField(item, evidence) {
    const tables=new Map(evidence.source.tables.map(t=>[t.name,t.columns.map(c=>c.name)]));
    const columns=tables.get(item.source_table);
    if(!columns || item.operation==="unknown") throw Error("Select a known source table and operation.");
    const balance=item.operation==="outstanding_cents";
    if(item.inputs.length!==(balance?3:1) || item.inputs.slice(0,balance?2:1).some(i=>i.kind!=="column" || !columns.includes(i.column))) throw Error("Select the required source columns.");
    if(balance){
      const s=item.inputs[2], related=tables.get(s.table);
      if(s.kind!=="sum" || !related || !related.includes(s.value_column) || !related.includes(s.foreign_key) || !columns.includes(s.local_key)) throw Error("Complete the sum table, value, foreign key and local key.");
    }
    if(item.operation==="split_name" && !["first","last"].includes(item.part)) throw Error("Select the name component.");
    if(item.operation==="stable_uuid" && !item.namespace?.trim()) throw Error("Enter the approved namespace from evidence.");
    if(item.operation==="enum_map" && (!item.enum_entries?.length || new Set(item.enum_entries.map(e=>e.source_value)).size!==item.enum_entries.length || item.enum_entries.some(e=>!e.source_value.length || !e.target_value.length))) throw Error("Enter unique source-to-target enum values.");
    if(!item.explanation.trim()) throw Error("Explain your decision using the shared evidence.");
  }
  function buildReceipt(packet,draft,reviewer,status,reason,measure) {
    if(!reviewer.trim() || !["submitted","aborted"].includes(status) || (status==="aborted" && !reason.trim())) throw Error("Reviewer and explicit submission or abort reason are required.");
    if(status==="submitted" && Object.values(packet.coverage).some(a=>a.length) && !measure.coverage_acknowledged) throw Error("Acknowledge the coverage issues before submitting.");
    if(status==="submitted" && packet.initial_status==="provider_failed") throw Error("Retain the provider failure as an aborted review.");
    const review={...copy(packet.template),reviewer:reviewer.trim(),status,confirmed:true,
      human_active_seconds:measure.visible_review_ms/1000,
      human_interventions:measure.structural_edit_events+measure.question_resolution_events+Number(measure.coverage_acknowledged),
      abort_reason:status==="aborted"?reason.trim():null,draft:copy(draft)};
    return {version:packet.version,packet_sha256:packet.packet_sha256,review,measurement:copy(measure)};
  }
  return {copy,key,column,alignedDraft,structural,clock,validateField,buildReceipt};
})();
if(typeof module!=="undefined" && module.exports) module.exports=ReviewCore;
if(typeof document!=="undefined") {
  const C=ReviewCore, packet=JSON.parse(document.getElementById("packet").textContent);
  const $=id=>document.getElementById(id), draft=C.alignedDraft(packet);
  const original=packet.template.draft, evidence=packet.evidence;
  const operations=["unknown","copy","split_name","normalize_plate","dollars_to_cents","stable_uuid","enum_map","outstanding_cents"];
  const tableNames=evidence.source.tables.map(t=>t.name);
  const cols=table=>evidence.source.tables.find(t=>t.name===table)?.columns.map(c=>c.name)||[];
  let index=0, current=null, editEvents=0, confirmEvents=0, receipt=null, startedAt=null, reviewer="", coverageAck=false;
  let notes=[], dirty=false;
  const timer=C.clock(()=>performance.now());
  function make(tag,text,cls) {const node=document.createElement(tag);if(text!==undefined) node.textContent=text;if(cls)node.className=cls;return node;}
  function json(value){return JSON.stringify(value,null,2);}
  function details(parent,label,value){const d=make("details");d.append(make("summary",label),make("pre",json(value)));parent.append(d);return d;}
  function options(select,values,selected,placeholder="Select…"){
    select.replaceChildren(new Option(placeholder,""));
    for(const v of values)select.add(new Option(v,v));
    if(selected && !values.includes(selected))select.add(new Option(selected+" (not in choices)",selected));
    select.value=selected||"";
  }
  function control(label,el,wide=false){const wrapper=make("div",undefined,wide?"wide":"");const l=make("label",label);l.htmlFor=el.id;wrapper.append(l,el);$("editor").append(wrapper);return el;}
  function select(id,label,values,value,wide=false){const node=make("select");node.id=id;options(node,values,value);return control(label,node,wide);}
  function input(id,label,value,wide=false,area=false){const node=make(area?"textarea":"input");node.id=id;node.value=value||"";return control(label,node,wide);}
  function readEditor(){
    const s={...C.copy(current),source_table:$("source").value||null,operation:$("operation").value||"unknown",inputs:[],part:null,namespace:null,enum_entries:null,explanation:$("explanation").value,needs_review:true};
    if(s.operation!=="unknown"){
      s.inputs=[C.column($("input-1").value,s.source_table)];
      if(s.operation==="outstanding_cents"){
        s.inputs.push(C.column($("input-2").value,s.source_table),{kind:"sum",column:null,table:$("sum-table").value||null,value_column:$("sum-value").value||null,foreign_key:$("sum-fk").value||null,local_key:$("sum-local").value||null});
      }
      if(s.operation==="split_name")s.part=$("part").value||null;
      if(s.operation==="stable_uuid")s.namespace=$("namespace").value||null;
      if(s.operation==="enum_map"){
        const raw=$("enum").value.trim();
        if(raw){
          s.enum_entries=raw.split("\n").filter(line=>line.trim()).map(line=>{const pos=line.indexOf("=");if(pos<1)throw Error("Enum format: source=target, one per line.");return {source_value:line.slice(0,pos).trim(),target_value:line.slice(pos+1).trim()};});
        }
      }
    }
    return s;
  }
  function editor(item){
    current=C.copy(item);$("editor").replaceChildren();
    const source=select("source","Source table",tableNames,item.source_table,true);
    const op=select("operation","Transformation",operations,item.operation,true);
    function parameters(s){
      $("editor").querySelectorAll("[data-parameter]").forEach(n=>n.remove());
      const fields=[];
      const add=fn=>{const el=fn();el.parentElement.dataset.parameter="true";fields.push(el);return el;};
      if(s.operation!=="unknown"){
        add(()=>select("input-1",s.operation==="outstanding_cents"?"Assessed column":"Input column",cols(s.source_table),s.inputs[0]?.column,true));
        if(s.operation==="outstanding_cents"){
          add(()=>select("input-2","Adjustment column",cols(s.source_table),s.inputs[1]?.column,true));
          const sum=s.inputs[2]||{};
          const t=add(()=>select("sum-table","Related sum table",tableNames,sum.table,true));
          const v=add(()=>select("sum-value","Sum value column",cols(sum.table),sum.value_column));
          const fk=add(()=>select("sum-fk","Related foreign key",cols(sum.table),sum.foreign_key));
          add(()=>select("sum-local","Current table local key",cols(s.source_table),sum.local_key));
          t.addEventListener("change",()=>{options(v,cols(t.value),null);options(fk,cols(t.value),null);dirty=true;});
        }
        if(s.operation==="split_name")add(()=>select("part","Name component",["first","last"],s.part));
        if(s.operation==="stable_uuid")add(()=>input("namespace","Approved namespace",s.namespace,true));
        if(s.operation==="enum_map")add(()=>input("enum","Enum entries (source=target, one per line)",s.enum_entries?.map(e=>e.source_value+"="+e.target_value).join("\n"),true,true));
      }
      add(()=>input("explanation","Decision / evidence justification",s.explanation,true,true));
      fields.forEach(el=>el.addEventListener("input",()=>{dirty=true;}));
    }
    parameters(item);
    // Rebuild operation-specific controls without automatically filling in any mapping.
    // Preserve the explanation and compatible first input; other parameters require explicit selection.
    function change(){
      const explanation=$("explanation")?.value||"";
      const col=$("input-1")?.value||null;
      parameters({...current,source_table:source.value||null,operation:op.value||"unknown",
        inputs:col && cols(source.value).includes(col)?[C.column(col,source.value)]:[],
        part:null,namespace:null,enum_entries:null,explanation});
      dirty=true;
    }
    source.addEventListener("change",change);op.addEventListener("change",change);
  }
  function fieldList(){
    const list=$("field-list");list.replaceChildren();let last="";
    draft.suggestions.forEach((item,i)=>{
      if(item.target_table!==last){list.append(make("div",item.target_table,"table-name"));last=item.target_table;}
      const b=make("button",(item.needs_review?"○ ":"✓ ")+item.target_column,i===index?"current":"");
      b.type="button";b.addEventListener("click",()=>{if(dirty&&!window.confirm("Discard unsaved field edits?"))return;index=i;showField();});list.append(b);
    });
    const n=draft.suggestions.filter(x=>!x.needs_review).length;
    $("progress").textContent=n+" / "+draft.suggestions.length+" fields confirmed · "+editEvents+" structural edit events";
  }
  function showField(){
    const item=draft.suggestions[index];
    $("field-heading").textContent=item.target_table+"."+item.target_column;
    const target=evidence.target.tables.find(t=>t.name===item.target_table)?.columns.find(c=>c.name===item.target_column);
    $("field-description").textContent=target?json(target):"";
    $("original").replaceChildren();
    const matches=original.suggestions.filter(s=>C.key(s)===C.key(item));
    details($("original"),"Original suggestion"+(matches.length===1?"":"s"),matches);
    editor(item);dirty=false;$("edit-error").textContent="";fieldList();
  }
  function commit(confirmed){
    try{
      const next=readEditor();
      if(confirmed)C.validateField(next,evidence);
      next.needs_review=!confirmed;
      if(C.structural(next)!==C.structural(draft.suggestions[index])){editEvents++;next.confidence=0;}
      if(confirmed)confirmEvents++;
      draft.suggestions[index]=next;dirty=false;
      $("status").textContent=confirmed?"Field confirmed; semantic correctness is not checked here.":"Unresolved field saved.";
      if(index<draft.suggestions.length-1)index++;
      showField();
    }catch(err){$("edit-error").textContent=err.message;}
  }
  function questions(){
    const root=$("questions");root.replaceChildren();
    for(const kind of ["questions","assumptions"]){
      draft[kind].forEach((q,i)=>{
        const panel=make("section");panel.append(make("strong",kind==="questions"?"Question":"Assumption"),make("p",q));
        const resolution=make("textarea");resolution.placeholder="Record how shared evidence resolves this item";resolution.maxLength=2000;
        const button=make("button","Record resolution");button.type="button";
        button.addEventListener("click",()=>{if(!resolution.value.trim())return;notes.push({kind,text:q,resolution:resolution.value.trim()});draft[kind].splice(i,1);questions();});
        panel.append(resolution,button);root.append(panel);
      });
    }
    if(!root.children.length)root.append(make("p","No unresolved questions or assumptions.","quiet"));
  }
  function buildEvidence(){
    const root=$("evidence");root.replaceChildren();
    for(const [k,v] of Object.entries(evidence)){
      if((k==="source" || k==="target") && Array.isArray(v.tables)){
        const group=make("details");group.append(make("summary",k+" schema"));
        for(const table of v.tables)details(group,table.name,table);
        details(group,"Other schema metadata",Object.fromEntries(Object.entries(v).filter(([key])=>key!=="tables")));
        root.append(group);
      }else details(root,k.replaceAll("_"," "),v);
    }
    details(root,"All original suggestions",original.suggestions);
  }
  function displayTime(){const secs=Math.floor(timer.elapsed()/1000);$("clock").textContent=String(Math.floor(secs/60)).padStart(2,"0")+":"+String(secs%60).padStart(2,"0");}
  function pause(){
    if(!timer.running()||receipt)return;
    timer.pause();displayTime();$("workspace").hidden=true;$("gate").hidden=false;
    $("gate-title").textContent="Review paused";$("gate-copy").textContent="Resume when you are ready. Your unsaved edits remain in this tab.";
    $("reviewer").disabled=true;$("start").textContent="Resume review";
  }
  function start(){
    if(receipt||document.hidden)return;
    if(!startedAt){
      reviewer=$("reviewer").value.trim();
      if(!reviewer){$("gate-error").textContent="Enter a reviewer identifier.";return;}
      startedAt=new Date().toISOString();buildEvidence();showField();questions();
    }
    $("gate-error").textContent="";$("gate").hidden=true;$("workspace").hidden=false;timer.start();displayTime();
  }
  function finish(status){
    try{
      if(!timer.running()||receipt||!$("attest").checked)throw Error("Explicit attestation is required.");
      if(dirty)throw Error("Save or discard the unsaved field edits first.");
      const reason=$("abort").value;
      if(status==="aborted"&&!reason.trim())throw Error("Enter an abort reason.");
      const currentMeasure={method:"visible_running_monotonic_browser_v1",visible_review_ms:timer.elapsed(),structural_edit_events:editEvents,field_confirmation_events:confirmEvents,question_resolution_events:notes.length,coverage_acknowledged:coverageAck,resolution_notes:notes,started_at_utc:startedAt,finished_at_utc:new Date().toISOString(),pause_events:timer.pauses()};
      receipt=C.buildReceipt(packet,draft,reviewer,status,reason,currentMeasure);
      timer.pause();displayTime();$("workspace").hidden=true;$("finish").hidden=false;
      $("receipt-summary").textContent=status+" · "+receipt.review.human_active_seconds+" visible review seconds · "+receipt.review.human_interventions+" intervention events.";
    }catch(err){$("finish-error").textContent=err.message;}
  }
  $("meta").textContent=packet.scenario+" · Arm "+packet.arm+" · "+packet.purpose;
  if(Object.values(packet.coverage).some(a=>a.length)){
    $("anomalies").hidden=false;$("coverage").textContent=json(packet.coverage);
    $("ack-coverage").addEventListener("change",()=>{coverageAck=$("ack-coverage").checked;});
  }
  if(packet.initial_status==="provider_failed"){$("submit").disabled=true;$("workspace-title").textContent="Retain failed provider attempt";}
  $("start").addEventListener("click",start);$("pause").addEventListener("click",pause);
  $("save-confirm").addEventListener("click",()=>commit(true));$("save-pending").addEventListener("click",()=>commit(false));
  $("discard").addEventListener("click",()=>{showField();$("status").textContent="Unsaved edits discarded.";});
  $("submit").addEventListener("click",()=>finish("submitted"));$("abort-button").addEventListener("click",()=>finish("aborted"));
  document.addEventListener("visibilitychange",()=>{if(document.hidden)pause();});
  window.addEventListener("beforeunload",event=>{if(startedAt&&!receipt){event.preventDefault();event.returnValue="";}});
  $("download").addEventListener("click",()=>{
    if(!receipt)return;
    const blob=new Blob([json(receipt)+"\n"],{type:"application/json"}), url=URL.createObjectURL(blob), a=make("a");
    a.href=url;a.download="migrato-review-"+packet.trial_id+"-"+packet.arm+".json";document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
  });
  setInterval(displayTime,500);
}
