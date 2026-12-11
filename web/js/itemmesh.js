// Items as small meshes: block items as little cubes, everything else as a stack of sprite planes.
import * as THREE from 'three';
import { itemCanvas } from './sprites.js';
import { REG } from './reg.js';

const itemTexCache = new Map();
export function makeItemMesh(inst, size = 0.4) {
  const key = inst.k + ':' + (inst.col || '') + ':' + (inst.hue ?? '');
  let tex = itemTexCache.get(key);
  if (!tex) {
    const cv = itemCanvas(inst);
    tex = new THREE.CanvasTexture(cv);
    tex.magFilter = THREE.NearestFilter;
    tex.minFilter = THREE.NearestFilter;
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.isShared = true;
    if (cv instanceof Image && !cv.complete) cv.onload = () => { tex.needsUpdate = true; };
    itemTexCache.set(key, tex);
  }
  const d = REG && REG.items[inst.k];
  const grp = new THREE.Group();
  if (d && d.block && REG.blocks[d.block] && REG.blocks[d.block].shape === 'plate') {
    // a dropped NPC Display Stand: a thin plate
    grp.add(new THREE.Mesh(new THREE.BoxGeometry(size * 0.6, size * 0.12, size * 0.6), new THREE.MeshLambertMaterial({ map: tex })));
    return grp;
  }
  if (d && d.block && d.sprite && d.sprite.t === 'block' && REG.blocks[d.block] && ['cube', 'station', 'slab', 'stairs', 'chest'].includes(REG.blocks[d.block].shape)) {
    const m = new THREE.Mesh(new THREE.BoxGeometry(size * 0.6, size * 0.6, size * 0.6), new THREE.MeshLambertMaterial({ map: tex }));
    grp.add(m);
    return grp;
  }
  const mat = new THREE.MeshLambertMaterial({ map: tex, transparent: true, alphaTest: 0.5, side: THREE.DoubleSide });
  for (let i = 0; i < 3; i++) {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(size, size), mat);
    m.position.z = (i - 1) * size * 0.022;
    grp.add(m);
  }
  return grp;
}
