// Isolated FBX animation reader. No external files or texture requests are loaded.
import fs from 'node:fs';
import { FBXLoader } from './node_modules/three/examples/jsm/loaders/FBXLoader.js';
import { AnimationMixer, LoopOnce, Quaternion, Texture, TextureLoader } from './node_modules/three/build/three.module.js';
globalThis.window = { URL: { createObjectURL: () => 'blob:ignored' }, innerWidth: 1, innerHeight: 1 };
globalThis.document = { createElementNS: () => ({ addEventListener() {}, removeEventListener() {}, set src(v) {} }) };
globalThis.fetch = () => { throw Error('External requests are disabled'); };
// FBX motion never needs image data: do not open local or remote texture paths.
TextureLoader.prototype.load = function (url) {
  if (process.env.MOCAP_AUDIT_TEXTURES === '1') console.error('IGNORED_TEXTURE '+url);
  return new Texture();
};
const [file, out, takeName, startText, endText] = process.argv.slice(2);
if (fs.statSync(file).size > 256*1024*1024) throw Error('FBX is too large');
const bytes = fs.readFileSync(file);
const obj = new FBXLoader().parse(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset+bytes.byteLength), '');
const takes = obj.animations.map(a => ({name:a.name, duration:a.duration}));
if (takeName === '--list') { fs.writeFileSync(out, JSON.stringify({takes})); process.exit(0); }
const clip = takeName ? obj.animations.find(a=>a.name===takeName) : obj.animations.reduce((a,b)=>!a||b.duration>a.duration?b:a,null);
if (!clip) throw Error('Animation take not found');
const start = Number(startText||0), end = endText ? Number(endText) : clip.duration, fps=30;
if (!(start>=0 && end>start && end<=clip.duration+1e-5) || (end-start)*fps>100000) throw Error('Invalid animation range');
const nodes=[]; obj.traverse(n=>nodes.push(n));
if (nodes.length>1024) throw Error('Too many scene nodes');
if ((Math.floor((end-start)*fps+1e-6)+1)*nodes.length > 1000000) throw Error('Animation requires more memory than this experimental importer supports');
const names=nodes.map(n=>n.name), parents=nodes.map(n=>nodes.indexOf(n.parent));
function sample() {
  obj.updateMatrixWorld(true);
  return nodes.map(n=>{const q=new Quaternion(); n.getWorldQuaternion(q); const e=n.matrixWorld.elements; return [e[12]*.01,e[13]*.01,e[14]*.01,q.x,q.y,q.z,q.w];});
}
const rest=sample();
const mixer=new AnimationMixer(obj), action=mixer.clipAction(clip); action.setLoop(LoopOnce,1); action.clampWhenFinished=true; action.play();
const frames=[];
for(let i=0;i<=Math.floor((end-start)*fps+1e-6);i++){ mixer.setTime(start+i/fps); frames.push(sample()); }
fs.writeFileSync(out,JSON.stringify({names,parents,rest,frames,fps,take:clip.name,takes,start,end,units:'metres',axes:'three.js Y up'}));
