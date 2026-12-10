// The cloud field shared by the cloud boxes (clouds.js) and the cloud shadows on the ground (world.js): value noise
// over a grid of cells that drifts with the wind.  A cell holds cloud where its density is above zero; how far
// above sets how thick the cloud is.  Both shaders include CLOUD_GLSL and get the same uniforms (cloudUniforms()).
import * as THREE from 'three';

export function cloudUniforms() {
  return {
    uCloudOff: { value: new THREE.Vector2(0, 0) },    // drift of the field (blocks)
    uCloudCell: { value: 10 },                         // cell size (blocks)
    uCloudCover: { value: 0.4 },                       // 0 clear .. 1 a continuous deck
    uCloudScale: { value: 5.0 },                       // size of the cloud masses (cells)
    uCloudEvo: { value: 0 },                           // slow change of shape
    uCloudBase: { value: 150 },                        // cloud base height (blocks)
    uCloudShadow: { value: 0 },                        // how dark their shadows are on the ground (0: none)
  };
}

export const CLOUD_GLSL = /* glsl */`
uniform vec2 uCloudOff;
uniform float uCloudCell;
uniform float uCloudCover;
uniform float uCloudScale;
uniform float uCloudEvo;
uniform float uCloudBase;
uniform float uCloudShadow;
float cHash(vec2 p) {
  uint h = uint(int(p.x)) * 374761393u + uint(int(p.y)) * 668265263u;
  h = (h ^ (h >> 13u)) * 1274126177u;
  h ^= h >> 16u;
  return float(h & 0xffffffu) / 16777216.0;
}
float cNoise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(cHash(i), cHash(i + vec2(1.0, 0.0)), u.x), mix(cHash(i + vec2(0.0, 1.0)), cHash(i + vec2(1.0, 1.0)), u.x), u.y);
}
// density of the cloud cell at integer cell coordinates c (in the drifting frame); above zero there is cloud
float cloudDensity(vec2 c) {
  vec2 p = c / uCloudScale;
  float n = cNoise(p + vec2(uCloudEvo, 0.0)) * 0.64 + cNoise(p * 2.3 + vec2(31.7, -uCloudEvo * 1.3)) * 0.27 + cHash(c + 911.0) * 0.09;
  return n - (1.0 - uCloudCover);
}
// cloud over a world position, smooth between cells (for shadows)
float cloudAt(vec2 xz) {
  vec2 q = (xz - uCloudOff) / uCloudCell - 0.5;
  vec2 i = floor(q), f = fract(q);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(cloudDensity(i), cloudDensity(i + vec2(1.0, 0.0)), f.x), mix(cloudDensity(i + vec2(0.0, 1.0)), cloudDensity(i + vec2(1.0, 1.0)), f.x), f.y);
}
// how much sun reaches a point under the clouds (1 = all), looking up along the sun to the cloud base
float cloudLit(vec3 wp, vec3 sunDir) {
  if (uCloudShadow <= 0.0 || sunDir.y <= 0.02) return 1.0;
  vec2 p = wp.xz + sunDir.xz / max(sunDir.y, 0.2) * max(0.0, uCloudBase - wp.y);
  return 1.0 - uCloudShadow * smoothstep(-0.02, 0.16, cloudAt(p));
}
`;
