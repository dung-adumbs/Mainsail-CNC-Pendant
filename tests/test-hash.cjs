const assert=require('assert'),crypto=require('crypto'),{sha256}=require('../src/cnc-hash.js');
for(const size of [0,1,55,56,63,64,65,1000,100003]){const bytes=crypto.randomBytes(size);assert.equal(sha256(new Uint8Array(bytes)),crypto.createHash('sha256').update(bytes).digest('hex'),'size '+size);}
console.log('PASS: LAN SHA-256 matches Node crypto.');
