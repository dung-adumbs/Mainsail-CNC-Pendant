// Tool-change pauses in PC-joined jobs and the second check for non-flat cutters.
const assert=require('assert'),m=require('../src/cnc-run.js'),encoder=new TextEncoder();
const flat={number:14,description:'1/4 2SF L19',type:'flat end mill',geometry:{DC:6.35,RE:0,TA:0,SFDM:6.35,LCF:19}};
const taperBall={number:11,description:'3.175 R0.5 IA6 L15',type:'tapered mill',geometry:{DC:1,RE:0.5,TA:3,SFDM:3.175,LCF:15}};
const op=(id,name,tool)=>'; CNC_FUSION_OPERATION_V1: '+JSON.stringify({id,name,strategy:'parallel',tool,rpm:15000,feed_mm_min:1500})+'\n';
// Layout exactly as combine.py writes it: stage header, RESPOND, CNC_TOOL_CHANGE, then the stage's post output.
const src='; CNC_COMBINED_V1: {"schema":1,"stages":2,"tools":[14,11]}\n'+
 '; CNC_PROJECT_STAGE: 1/2 Jum\n; CNC_TOOL_BEGIN Stage 1 T14 1/4 2SF L19\n'+op(3,'Adaptive',flat)+'; CNC_OPERATION: Adaptive\nG1 X0 Y0 Z19 F6000\nG1 X10 Y0 Z19 F39000\nG1 X10 Y0 Z1 F1500\nG1 X20 Y0 Z1 F1500\n'+
 '; CNC_PROJECT_STAGE: 2/2 Jum\n; CNC_TOOL_BEGIN Stage 2 T11 3.175 R0.5 IA6 L15\nRESPOND MSG="Tool change 2/2: fit T11"\nCNC_TOOL_CHANGE STAGE=2 TOOL=11 CLEARANCE=19.017\n'+
 op(21,'Parallel1',taperBall)+'; CNC_OPERATION: Parallel1\nG1 X20 Y0 Z19 F6000\nG1 X30 Y5 Z1 F1500\nG1 X40 Y5 Z1 F1500\n';
const bytes=encoder.encode(src),model=m.build(bytes);
assert.equal(model.pauses.length,1,'CNC_TOOL_CHANGE is a pause');assert.equal(model.pauses[0].kind,'tool');
const at=model.pauses[0].end,clock=m.timing(model,{factor:1,velocity:100,accel:1000,corner:1});
const c=m.context(model,clock,{virtual_sdcard:{file_position:at},pause_resume:{is_paused:true},'gcode_macro PAUSE_BASE':{valid:true,file_position:at},toolhead:{print_time:0,estimated_print_time:0}},0);
assert(c.toolChange,'paused at the tool change');assert.equal(c.stage.number,2);assert.equal(c.stage.tool.number,11,'shows the NEXT tool');assert.equal(c.op.name,'Parallel1');
// Plain PAUSE_BASE (same-tool stop) still works and is marked as such.
assert.equal(m.build(encoder.encode('; CNC_PROJECT_STAGE: 1/1 A\n'+op(1,'A',flat)+'G1 X0 Y0 Z5 F100\nPAUSE_BASE\nG1 X5 F100\n')).pauses[0].kind,'stop');
// Second check.
assert.equal(m.toolCheck(flat),null,'flat end mill: no second check');
let k=m.toolCheck(taperBall);assert.equal(k.kind,'Tapered ball mill');assert(k.details.join(' ').includes('tip radius 0.5 mm'));assert(k.details.join(' ').includes('taper 3°'));
assert.equal(m.toolCheck({number:2,type:'ball end mill',geometry:{DC:3.175,RE:1.5875}}).kind,'Ball end mill');
assert.equal(m.toolCheck({number:3,type:'chamfer mill',geometry:{DC:0.2,TA:30}}).kind,'V-bit / chamfer mill');
assert.equal(m.toolCheck({number:4,type:'flat end mill',geometry:{DC:6,RE:0.5}}).kind,'End mill with corner radius or taper');
assert.equal(m.toolCheck(null).kind,'Unknown tool','missing tool data also needs the second check');
assert.equal(m.toolCheck({number:5,type:'mystery cutter'}).kind,'Mystery Cutter');
// Start reads stage 1's tool from Moonraker header comments.
assert.equal(m.firstTool(['CNC_COMBINED_V1: {}','CNC_FUSION_OPERATION_V1: '+JSON.stringify({id:3,tool:taperBall}),'CNC_FUSION_OPERATION_V1: '+JSON.stringify({id:4,tool:flat})]).number,11);
assert.equal(m.firstTool(['nothing']),null);
console.log('PASS: tool-change pause shows the next tool; non-flat cutters need a second check.');
