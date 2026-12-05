const assert=require('assert/strict'),crypto=require('crypto');
const {compile}=require('../src/cnc-pendant-rollup.js');const hash=b=>crypto.createHash('sha256').update(b).digest('hex');
const source=(n,version='0.12')=>new TextEncoder().encode(`; CNC_POST_VERSION: Mainsail-CNC-Pendant ${version}
; Job: Part__Setup__T${n}__date
; CNC_FUSION_SETUP: Setup
; CNC_MACHINE_VENDOR: Vendor
; CNC_MACHINE_MODEL: Model
; CNC_MACHINE_DESCRIPTION: Machine
; CNC_STOCK_TOP_WORK_Z_MM: 0
; CNC_TRAVEL_PLANE_WORK_Z_MM: 5
; CNC_TRAVEL_OFFSET_MM: 5
; CNC_TRAVEL_CLEARANCE_MM: 5
; CNC_PENDANT_OPTIMIZER: V1
; Tool ${n}: cutter
; CNC_OPERATION: cut
; Operation 1 bounds mm: X 0..10 Y 0..10 Z -1..5
G90
G21
M220 S100
M400
RESPOND MSG="Tool: cutter. Check work zero."
PAUSE_BASE
G1 Z5 F180
G1 X10 Y10 F300
G1 Z5 F180
M400
RESPOND MSG="Job complete. Turn router OFF manually."
M117 Job complete - router OFF
`);
const sources=[1,2].map(n=>({path:n+'.gcode',bytes:source(n)})),project={id:'test',name:'Part',reviewed_order:true,updated:'date',stages:sources.map(s=>({path:s.path,sha256:hash(s.bytes)}))};
const out=compile(project,sources,hash),text=new TextDecoder().decode(out.bytes);assert.equal(out.moves,6);assert.equal(out.pauses,2);assert.equal(text.split('; CNC_PENDANT_OPTIMIZER: V1').length,2);assert.equal(text.split('Job complete. Turn router OFF manually.').length,2);assert.equal(out.sha256,hash(out.bytes));
assert.throws(()=>compile({...project,reviewed_order:false},sources,hash));assert.throws(()=>compile(project,[sources[1],sources[0]],hash));assert.throws(()=>compile(project,[{...sources[0],bytes:source(3)},sources[1]],hash));
const annotated=sources.map((s,i)=>({...s,bytes:new TextEncoder().encode('; CNC_BATCH_V1: '+JSON.stringify({schema:1,id:'fixture',document:'Part',setup:'Side A',count:2,stage:i+1})+'\n; CNC_FUSION_OPERATION_V1: {"name":"cut"}\n'+new TextDecoder().decode(s.bytes))}));
const annotatedProject={...project,stages:annotated.map(s=>({path:s.path,sha256:hash(s.bytes)}))};
const annotatedOut=compile(annotatedProject,annotated,hash);assert.equal(annotatedOut.moves,out.moves);assert.equal(annotatedOut.pauses,out.pauses);assert.equal((new TextDecoder().decode(annotatedOut.bytes).match(/^M220 S100$/gm)||[]).length,1);const reversed=[...annotated].reverse();assert.throws(()=>compile({...annotatedProject,stages:reversed.map(s=>({path:s.path,sha256:hash(s.bytes)}))},reversed,hash),/Fusion batch/);
const rpmText=new TextDecoder().decode(source(6)).replace('; Tool 6: cutter','; Tool 6: cutter; router 16000 RPM\n; Tool 6: cutter; router 32081.6263240356 RPM\n; Tool 6: cutter; router 16000 RPM');
const rpmSource={path:'rpm.gcode',bytes:new TextEncoder().encode(rpmText)},rpmProject={...project,stages:[{path:rpmSource.path,sha256:hash(rpmSource.bytes)}]};
const rpmOut=compile(rpmProject,[rpmSource],hash);assert.equal(rpmOut.stage_count,1);assert.equal(rpmOut.sources[0].tool,'6: cutter');
const conflictingText=rpmText.replace('; Tool 6: cutter; router 32081.6263240356 RPM','; Tool 6: ball; router 32081.6263240356 RPM');
const conflicting={path:'conflicting.gcode',bytes:new TextEncoder().encode(conflictingText)},conflictingProject={...project,stages:[{path:conflicting.path,sha256:hash(conflicting.bytes)}]};
assert.throws(()=>compile(conflictingProject,[conflicting],hash),/exactly one tool/);
const v14Bytes=new TextEncoder().encode(new TextDecoder().decode(source(6,'0.14')).replace('M220 S100\nM400\nRESPOND MSG="Tool: cutter. Check work zero."\nPAUSE_BASE','M220 S100\nM3 S15000\nM400').replace('RESPOND MSG="Job complete. Turn router OFF manually."\nM117 Job complete - router OFF','M5\nRESPOND MSG="Job complete. Spindle stop commanded."\nM117 Job complete - spindle stopped')),v14Source={path:'v14.gcode',bytes:v14Bytes},v14Project={...project,stages:[{path:v14Source.path,sha256:hash(v14Bytes)}]};
const v14Out=compile(v14Project,[v14Source],hash),v14Text=new TextDecoder().decode(v14Out.bytes);assert.equal(v14Out.stage_count,1);assert.equal(v14Out.pauses,1);assert.match(v14Text,/Router OFF before tool work[\s\S]*PAUSE_BASE[\s\S]*M3 S15000/);assert.match(v14Text,/M5\nRESPOND MSG="Job complete\. Spindle stop commanded\."/);
const toolMeta=description=>'; CNC_FUSION_OPERATION_V1: '+JSON.stringify({name:'cut',tool:{number:6,description,type:'flat end mill',geometry:{DC:3.175,LCF:14,NOF:1,OAL:39,RE:0}}})+'\n';
const seamlessSources=['first description','same cutter, renamed'].map((description,index)=>{const bytes=new TextEncoder().encode('; CNC_BATCH_V1: '+JSON.stringify({schema:1,id:'same-tool',document:'Part',setup:'Setup',count:2,stage:index+1})+'\n'+toolMeta(description)+new TextDecoder().decode(v14Bytes));return {path:'same-'+index+'.gcode',bytes};});
const seamlessProject={...project,stages:seamlessSources.map(source=>({path:source.path,sha256:hash(source.bytes)}))},seamlessOut=compile(seamlessProject,seamlessSources,hash),seamlessText=new TextDecoder().decode(seamlessOut.bytes);
assert.equal(seamlessOut.pauses,1);assert.equal((seamlessText.match(/^PAUSE_BASE$/gm)||[]).length,1);assert.equal((seamlessText.match(/^M5$/gm)||[]).length,1);assert.equal(seamlessOut.sources[1].seamless_from_previous,true);assert.match(seamlessText,/CNC_PROJECT_STAGE: 2\/2[\s\S]*M3 S15000/);
const changedToolBytes=new TextEncoder().encode(new TextDecoder().decode(seamlessSources[1].bytes).replace('"DC":3.175','"DC":3.2')),changedToolSources=[seamlessSources[0],{path:'changed.gcode',bytes:changedToolBytes}],changedToolProject={...project,stages:changedToolSources.map(source=>({path:source.path,sha256:hash(source.bytes)}))},changedToolOut=compile(changedToolProject,changedToolSources,hash);
assert.equal(changedToolOut.pauses,2);assert.equal((new TextDecoder().decode(changedToolOut.bytes).match(/^M5$/gm)||[]).length,2);assert.equal(changedToolOut.sources[1].seamless_from_previous,false);
const futureBytes=source(6,'0.15'),futureSource={path:'future.gcode',bytes:futureBytes},futureProject={...project,stages:[{path:futureSource.path,sha256:hash(futureBytes)}]};
assert.throws(()=>compile(futureProject,[futureSource],hash),/0\.12 through 0\.14/);
console.log('PASS rollup: post 0.12-0.14 compatibility, future-version rejection, source order, checksums, pauses, same-physical-tool stage continuity, RPM-change tool identity, one optimizer header/completion, rejection of stale/unreviewed sources');
