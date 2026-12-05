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
