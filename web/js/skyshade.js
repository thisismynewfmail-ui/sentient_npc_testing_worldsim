// The colour of the sky in a direction, shared by the sky dome (env.js) and the clouds (clouds.js), so distant clouds
// melt into exactly the sky behind them.  env.js sets the uniforms each frame.
import * as THREE from 'three';

export function skyUniforms() {
  return {
    uTop: { value: new THREE.Color() }, uHorizon: { value: new THREE.Color() }, uBottom: { value: new THREE.Color() },
    uSunGlow: { value: new THREE.Color() }, uDuskCol: { value: new THREE.Color(1.0, 0.5, 0.24) }, uSunDir: { value: new THREE.Vector3(0, 1, 0) },
    uDusk: { value: 0 }, uOvercast: { value: 0 },
  };
}

export const SKY_GLSL = /* glsl */`
uniform vec3 uTop;
uniform vec3 uHorizon;
uniform vec3 uBottom;
uniform vec3 uSunGlow;
uniform vec3 uDuskCol;
uniform vec3 uSunDir;
uniform float uDusk;
uniform float uOvercast;
vec3 skyColor(vec3 d) {
  float h = d.y;
  // zenith to horizon: deep blue overhead paling into a bright haze at the horizon
  vec3 c = h > 0.0 ? mix(uHorizon, uTop, pow(clamp(h, 0.0, 1.0), 0.42)) : mix(uHorizon, uBottom, clamp(-h * 1.2, 0.0, 1.0));
  float s = max(0.0, dot(d, uSunDir));
  // golden hour: a warm band low on the sky, brightest toward the sun; a rosy belt on the far side
  float band = exp(-abs(h) * 6.0);
  c = mix(c, uDuskCol, band * uDusk * (0.3 + 0.7 * pow(s, 1.6)) * (1.0 - uOvercast * 0.85));
  float anti = max(0.0, -dot(d, uSunDir));
  c += vec3(0.22, 0.1, 0.24) * band * uDusk * anti * anti * 0.4 * (1.0 - uOvercast);
  // the sun's glow: a broad haze and a halo
  c += uSunGlow * (pow(s, 5.0) * 0.3 + pow(s, 36.0) * 0.45);
  return c;
}
`;
