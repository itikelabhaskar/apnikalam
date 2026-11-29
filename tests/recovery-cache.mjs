import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

// Exercise the actual controller function at a Stop boundary after a lost ACK.
const text = fs.readFileSync(process.env.APNI_RECOVERY_SOURCE || "web/app.js", "utf8");
const start = text.indexOf("async function recover() {");
const end = text.indexOf("async function health()", start);
assert.ok(start >= 0 && end > start);
const recover = text.slice(start, end);
const result = await vm.runInNewContext(`(async () => {
  const old = {id:'draft',turnSeq:0,contentRevision:0,sentences:[],proposal:null};
  const latest = {id:'draft',turnSeq:1,contentRevision:1,sentences:[{id:'sentence',question:0,text:'Keep once.'}],proposal:null};
  let stopSerial=0,recoveringFrom=null,busy=false,activeJob=null,stopping=false;
  let offline=false,missingWork=null,linkedWork=null,ownershipBlocked=false,reviewBlocked=false;
  let draft=old,record={draftId:'draft',state:old,event:{action:'text',eventId:'lost-ack'}},saved=null,resumes=0;
  const audio={unlock(){},preloadOffline:async()=>{}};
  const ownershipChannel={postMessage(){}};
  const disk={claim:async()=>record};
  const nodes=new Map();
  const $=id=>{if(!nodes.has(id))nodes.set(id,{hidden:false,focus(){},checked:false});return nodes.get(id)};
  const api=async()=>latest;
  const json=(method,body)=>({method,body});
  const render=()=>{},notice=()=>{};
  const persist=async()=>{saved=JSON.parse(JSON.stringify(record));stopSerial++};
  const act=async()=>{resumes++};
  const begin=async()=>{},processAudio=async()=>{};
  ${recover}
  await recover();
  return {saved,resumes,dom:draft};
})()`);
assert.equal(result.dom.contentRevision, 1);
assert.equal(result.saved.state.contentRevision, 1);
assert.equal(result.saved.state.sentences[0].text, "Keep once.");
assert.equal(result.saved.event, null);
assert.equal(result.resumes, 0);
console.log("Lost-ACK recovery caches current text before clearing its outbox, including Stop: PASS");
