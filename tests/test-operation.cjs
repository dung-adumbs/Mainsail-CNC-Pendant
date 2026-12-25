const assert=require('assert');
const {metrics}=require('../src/cnc-operation.js');

const base=metrics({rpm:15000,feed:900,diameter:3.175,flutes:2,spindlePercent:100,chipPercent:100,actualRpm:15000});
assert.strictEqual(base.targetRpm,15000);
assert.strictEqual(base.fusionChip,0.03);
assert.strictEqual(base.targetChip,0.03);
assert.strictEqual(base.motionFeed,900);
assert(Math.abs(base.surfaceSpeed-149.618)<0.001);

const overridden=metrics({rpm:15000,feed:900,diameter:3.175,flutes:2,spindlePercent:80,chipPercent:120,actualRpm:10000});
assert.strictEqual(overridden.targetRpm,12000);
assert.strictEqual(overridden.targetChip,0.036);
assert.strictEqual(overridden.motionFeed,720);

const missing=metrics({rpm:15000,feed:0,diameter:0,flutes:0,spindlePercent:100,chipPercent:100});
assert.strictEqual(missing.fusionChip,null);
assert.strictEqual(missing.motionFeed,null);
assert.strictEqual(missing.surfaceSpeed,null);
console.log('operation calculations passed');
const {parseRpm,kRpm,percentOf,rpmOf}=require('../src/cnc-operation.js');
assert.strictEqual(parseRpm('15.3'),15300);
assert.strictEqual(parseRpm('15.25'),15250);
assert.strictEqual(parseRpm('15300'),15300);
assert.strictEqual(parseRpm('15,300'),15300);
assert.strictEqual(parseRpm(' 9 k'),9000);
assert.strictEqual(parseRpm('abc'),null);
assert.strictEqual(parseRpm(''),null);
assert.strictEqual(kRpm(15250),'15.25');
assert.strictEqual(kRpm(21500),'21.5');
assert.strictEqual(percentOf(18000,15000),120);
assert.strictEqual(rpmOf(80,15000),12000);
console.log('spindle RPM entry passed');
