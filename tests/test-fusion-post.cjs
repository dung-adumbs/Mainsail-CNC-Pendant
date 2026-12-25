const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync('post/Mainsail-CNC-Pendant.cps','utf8');
function context(){
 const output=[],rates={startSpeedFactor:100,travelFeed:3000,zTravelFeed:180,fastClearanceZ:5,maxSegment:10};
 const c={CAPABILITY_MILLING:1,MM:1,setCodePage(){},spatial:x=>x,createFormat:o=>({format:x=>Number(x).toFixed(o.decimals),areDifferent:(a,b)=>Math.abs(a-b)>.0005}),getProperty:k=>k==='materialLabel'?'MDF':rates[k],hasGlobalParameter:k=>k==='stock-upper-z',getGlobalParameter:()=>0,writeWords:w=>output.push(w.join(' ')),writeln:s=>output.push(s),error:m=>{throw Error(m)},MOVEMENT_RAPID:0,movement:1};
 vm.createContext(c);vm.runInContext(source,c);return {c,output};
}
{
 const {c,output}=context();c.emittedPosition={X:0,Y:0,Z:2};c.onLinear(20,0,2,250);
 assert(output.filter(x=>x.startsWith('; CNC_MOVE:')).every(x=>x==='; CNC_MOVE: CUT'));
 assert(output.filter(x=>x.startsWith('G1')).every(x=>x.endsWith('F250.0')),'Below-clearance cutting move must keep its feed');
}
{
 const {c,output}=context();c.emittedPosition={X:0,Y:0,Z:10};c.movement=0;c.onLinear(20,0,10,250);
 assert(output.includes('; CNC_MOVE: TRAVEL_XY'));assert(output.filter(x=>x.startsWith('G1')).every(x=>x.endsWith('F3000.0')));
}
{
 const {c,output}=context();c.emittedPosition={X:0,Y:0,Z:0};c.onRapid(10,20,10);
 const moves=output.filter(x=>x.startsWith('G1'));assert(moves[0].startsWith('G1 Z'));assert(moves.findIndex(x=>x.includes('X'))>0);
}
{
 const {c,output}=context();c.emittedPosition={X:0,Y:0,Z:10};c.onRapid(10,0,0);
 assert(output.indexOf('; CNC_MOVE: TRAVEL_XY')<output.indexOf('; CNC_MOVE: POSITION_Z'));
 for(let i=0;i<output.length;i++)if(output[i].startsWith('G1'))assert(output[i-1].startsWith('; CNC_MOVE:'));
}
assert(source.includes('CNC_FEED_MODE: V1'));assert(!source.includes('CNC_PENDANT_OPTIMIZER'));assert(source.includes('CNC_POST_VERSION:'));assert(source.includes('CNC_TRAVEL_CLEARANCE_MM:'));
{
 const {c,output}=context();c.emittedPosition={X:0,Y:0,Z:2};c.onRapid(5,0,2);
 assert(!output.includes('; CNC_MOVE: TRAVEL_XY'));assert(output.filter(x=>x.startsWith('G1')).every(x=>x.endsWith('F180.0')));
}
{
 const {c,output}=context(),range=(lo,hi)=>({getMinimum:()=>lo,getMaximum:()=>hi}),tool={number:1,description:'Test tool',diameter:3.175,clockwise:true};
 const section={type:1,isMultiAxis:()=>false,workPlane:{forward:{x:0,y:0,z:1}},workOffset:1,getTool:()=>tool,getForceToolChange:()=>false,getGlobalRange:()=>range(0,30),getGlobalZRange:()=>range(-1,10),getInitialPosition:()=>({x:0,y:0,z:5})};
 Object.assign(c,{unit:1,TYPE_MILLING:1,Vector:function(x,y,z){Object.assign(this,{x,y,z})},isSameDirection:()=>true,getNumberOfSections:()=>1,getSection:()=>section,currentSection:section,setRotation(){},getFramePosition:p=>p,getParameter:()=> 'Test operation',spindleSpeed:12000,tool,programName:'MARKER_TEST'});
 c.onOpen();c.onSection();c.onLinear(0,0,-1,100);c.onLinear(20,0,-1,250);c.onRapid(20,0,10);c.onRapid(30,20,10);c.onSectionEnd();c.onClose();
 assert(output.includes('; CNC_FEED_MODE: V1'));assert(output.includes('M3 S12000'));assert(output.includes('M5'));assert(output.includes('; CNC_RPM_CHANGE_V1: {"from":null,"to":12000,"reason":"section"}'));
 for(let i=0;i<output.length;i++)if(output[i].startsWith('G1')){assert(output[i-1].startsWith('; CNC_MOVE:'));assert(/ F[\d.]+$/.test(output[i]));}
 if(process.env.CNC_FIXTURE_OUTPUT)fs.writeFileSync(process.env.CNC_FIXTURE_OUTPUT,output.join('\n')+'\n');
}
console.log('PASS: CAM intent, explicit feeds, segmented markers, retract/XY/lower ordering.');

{const {c,output}=context();c.pauseHere('Fasteners',true);assert.equal(output[output.indexOf('PAUSE_BASE')-1],'; CNC_PAUSE: SAME_TOOL_RETURN');}
{const {c,output}=context();c.lastRPM=12000;c.onSpindleSpeed(9000);assert(output.includes('; CNC_RPM_CHANGE_V1: {"from":12000,"to":9000,"reason":"programmed"}'));assert.equal(output[output.length-1],'M3 S9000');}

{
 const {c,output}=context();c.MOVEMENT_LINK_DIRECT=9;c.movement=9;c.emittedPosition={X:0,Y:0,Z:6};c.onLinear(20,0,6,1000);
 assert(output.includes('; CNC_MOVE: TRAVEL_XY'));assert(output.filter(x=>x.startsWith('G1')).every(x=>x.endsWith('F3000.0')));
}
{
 const {c,output}=context();c.MOVEMENT_LINK_DIRECT=9;c.movement=9;c.emittedPosition={X:0,Y:0,Z:2};c.onLinear(20,0,2,1000);
 assert(!output.includes('; CNC_MOVE: TRAVEL_XY'));assert(output.filter(x=>x.startsWith('G1')).every(x=>x.endsWith('F1000.0')));
}

{
 const {c,output}=context();c.MOVEMENT_LINK_DIRECT=9;c.emittedPosition={X:0,Y:0,Z:6};c.onMovement(9);c.onLinear(20,0,6,1000);
 assert(output.includes('; CNC_MOVE: TRAVEL_XY'));assert(output.includes('; CNC_CAM_MOVEMENT: 9 LINK_DIRECT'));
 c.onMovement(1);c.onLinear(30,0,6,1000);assert.equal(output.at(-1).split(' ').at(-1),'F3000.0');
}

{const {c}=context();c.getGlobalParameter=()=>6;assert.equal(c.travelPlane(),11);}

{const {c,output}=context();c.emittedPosition={X:0,Y:0,Z:6};c.onLinear(20,0,6,1000);assert(output.includes('; CNC_MOVE: TRAVEL_XY'));}
{const {c,output}=context();c.getGlobalParameter=()=>6;c.emittedPosition={X:0,Y:0,Z:6};c.onLinear(20,0,6,1000);assert(!output.includes('; CNC_MOVE: TRAVEL_XY'));}

{
 const {c,output}=context();c.getGlobalParameter=()=>1;c.emittedPosition={X:2,Y:3,Z:-5};c.onLinear(2,3,16,1000);
 const moves=output.filter(x=>x.startsWith('G1'));assert(moves[0].includes('Z1.000 F1000.0'));assert(output.includes('; CNC_MOVE: TRAVEL_Z'));assert.equal(c.emittedPosition.Z,16);
}
{
 const {c,output}=context();c.getGlobalParameter=()=>25;c.emittedPosition={X:2,Y:3,Z:40};c.onLinear(2,3,20,700);
 const moves=output.filter(x=>x.startsWith('G1'));assert(moves.some(x=>x.includes('Z30.000 F180.0')));assert.equal(moves.at(-1),'G1 Z20.000 F700.0');assert(moves.filter(x=>Number(x.match(/Z([\d.]+)/)[1])>=30).every(x=>x.endsWith('F180.0')));
}

{const {c}=context();c.onParameter('job-description','P38 FASTEN ONLY');assert.equal(c.setupName(),'P38 FASTEN ONLY');}

{
 // 0.15: the post itself switches Klipper between cutting feed and rapid override.
 const {c,output}=context();c.emittedPosition={X:0,Y:0,Z:2};c.onLinear(20,0,2,250);c.onLinear(30,0,2,250);c.movement=0;c.onRapid(30,0,10);c.onRapid(40,0,10);c.movement=1;c.onLinear(40,0,-1,100);
 const modes=output.filter(x=>x.startsWith('CNC_SPINDLE_FEED_MODE'));
 assert.deepEqual(modes,['CNC_SPINDLE_FEED_MODE CUT=1','CNC_SPINDLE_FEED_MODE CUT=0','CNC_SPINDLE_FEED_MODE CUT=1'],'mode lines only on change: '+modes);
 for(let i=0;i<output.length;i++)if(output[i].startsWith('CNC_SPINDLE_FEED_MODE')){assert(output[i+1].startsWith('; CNC_MOVE:'));assert(output[i+2].startsWith('G1'));}
 const travel=output.findIndex(x=>x==='; CNC_MOVE: TRAVEL_XY');assert(output.slice(0,travel).reverse().find(x=>x.startsWith('CNC_SPINDLE_FEED_MODE'))==='CNC_SPINDLE_FEED_MODE CUT=0');
}
console.log('PASS: post-emitted feed mode switching.');

{
 // 0.16 field case (18 Dec 2026): Fusion stock top 13.9999999, retract height written as Z19.
 // Level links at the plane must be travel, not cutting feed.
 const {c,output}=context();c.getGlobalParameter=()=>14.0000001;c.emittedPosition={X:0,Y:0,Z:19};c.onLinear(20,0,19,2080);
 assert(output.includes('; CNC_MOVE: TRAVEL_XY'));assert(output.filter(x=>x.startsWith('G1')).every(x=>x.endsWith('F3000.0')));
}
{
 // Still strict: a link 0.01 mm under the plane keeps the cutting feed.
 const {c,output}=context();c.getGlobalParameter=()=>14;c.emittedPosition={X:0,Y:0,Z:18.99};c.onLinear(20,0,18.99,2080);
 assert(!output.includes('; CNC_MOVE: TRAVEL_XY'));assert(output.filter(x=>x.startsWith('G1')).every(x=>x.endsWith('F2080.0')));
}
{
 // Rapid at the plane from onRapid is also travel.
 const {c,output}=context();c.getGlobalParameter=()=>14.0000001;c.emittedPosition={X:0,Y:0,Z:19};c.onRapid(20,0,19);
 assert(output.includes('; CNC_MOVE: TRAVEL_XY'));
}
{
 // Pure Z up from stock top (float noise) to the plane is travel, with no zero-length split.
 const {c,output}=context();c.getGlobalParameter=()=>14.0000001;c.emittedPosition={X:0,Y:0,Z:14};c.onLinear(0,0,19,500);
 const moves=output.filter(x=>x.startsWith('G1'));assert.equal(moves.length,1);assert(moves[0].endsWith('F180.0'));
}
console.log('PASS: plane tolerance (0.16).');
