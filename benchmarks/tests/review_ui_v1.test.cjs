const test = require("node:test");
const assert = require("node:assert/strict");
const C = require("../review_ui_v1.js");
const evidence={source:{tables:[{name:"s",columns:[{name:"x"}]}]},target:{tables:[{name:"t",columns:[{name:"a"},{name:"b"}]}]}};
const initial={source_table:"s",target_table:"t",target_column:"a",operation:"copy",inputs:[C.column("x","s")],part:null,namespace:null,enum_entries:null,explanation:"Evidence.",needs_review:false,confidence:0.5};
const packet={version:"browser_review_v1",packet_sha256:"test",initial_status:"draft_ready",evidence,coverage:{missing:[],duplicates:[],unexpected:[]},template:{session_sha256:"session",confirmed:false,status:"pending",migration_execution_authorized:false,reviewer:"",human_active_seconds:null,human_interventions:null,abort_reason:null,draft:{suggestions:[initial],questions:[],assumptions:[]}}};
test("normalizes field order, adds blank missing fields, never preconfirms",()=>{
 const d=C.alignedDraft(packet);
 assert.equal(d.suggestions.length,2);assert.equal(d.suggestions[0].needs_review,true);assert.equal(d.suggestions[1].operation,"unknown");assert.equal(packet.template.draft.suggestions[0].needs_review,false);
});
test("duplicate suggestions are unresolved, not selected by the UI",()=>{
 const p=C.copy(packet);p.template.draft.suggestions.push(C.copy(initial));assert.equal(C.alignedDraft(p).suggestions[0].operation,"unknown");
});
test("clock excludes pauses and counts elapsed segments",()=>{
 let now=0;const clock=C.clock(()=>now);clock.start();now=300;clock.pause();now=2000;assert.equal(clock.elapsed(),300);clock.start();now=2500;assert.equal(clock.elapsed(),800);clock.pause();assert.equal(clock.pauses(),2);
});
test("structural edits exclude confidence, confirmation and explanation",()=>{
 assert.equal(C.structural(initial),C.structural({...initial,needs_review:true,confidence:0,explanation:"Other"}));
 assert.notEqual(C.structural(initial),C.structural({...initial,operation:"normalize_plate"}));
});
test("known inputs and mandatory explanations gate confirmation",()=>{
 C.validateField(initial,evidence);
 assert.throws(()=>C.validateField({...initial,source_table:"wrong"},evidence));
 assert.throws(()=>C.validateField({...initial,explanation:""},evidence));
 assert.throws(()=>C.validateField({...initial,operation:"stable_uuid"},evidence));
});
test("outstanding balance requires related sum and approved local key",()=>{
 const f={...initial,operation:"outstanding_cents",inputs:[C.column("x","s"),C.column("x","s"),{kind:"sum",column:null,table:"s",value_column:"x",foreign_key:"x",local_key:"x"}]};
 C.validateField(f,evidence);f.inputs[2].local_key="bad";assert.throws(()=>C.validateField(f,evidence));
});
test("receipt accounts for review and abort without authorizing execution",()=>{
 const measurement={visible_review_ms:1500,structural_edit_events:2,question_resolution_events:1,coverage_acknowledged:false};
 const result=C.buildReceipt(packet,C.alignedDraft(packet),"r","aborted","time limit",measurement);
 assert.equal(result.review.human_active_seconds,1.5);assert.equal(result.review.human_interventions,3);assert.equal(result.review.confirmed,true);assert.equal(result.review.migration_execution_authorized,false);assert.equal(result.review.abort_reason,"time limit");
 assert.throws(()=>C.buildReceipt(packet,C.alignedDraft(packet),"r","aborted","",measurement));
});
test("coverage and provider failure gate submission",()=>{
 const p=C.copy(packet);p.coverage.missing=[["t","b"]];
 const m={visible_review_ms:0,structural_edit_events:0,question_resolution_events:0,coverage_acknowledged:false};
 assert.throws(()=>C.buildReceipt(p,C.alignedDraft(p),"r","submitted","",m));m.coverage_acknowledged=true;
 assert.equal(C.buildReceipt(p,C.alignedDraft(p),"r","submitted","",m).review.human_interventions,1);
 p.initial_status="provider_failed";assert.throws(()=>C.buildReceipt(p,C.alignedDraft(p),"r","submitted","",m));
});
