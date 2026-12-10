// How each biome colours the world: grass, foliage and water tints (multipliers on the painted textures), how
// strongly the seasons shift its grass and leaves, and how snow lies there.  Chunks carry the biome of every column
// (the "BIOM" trailer of a chunk message, index (lx << 4) | lz); the mesher blends these values across biome
// borders and writes them into the vertices (see mesher_worker.js biomeTables).
//
// The order is sentient/world/worldmap.py BIOMES (ids never move; new biomes are appended there and here).
// The snow factor and the permanent snow sets mirror sentient/sim/weather.py SNOW_LOOK / PERM_ALWAYS / PERM_HIGH.

export const BIOMES = ['ocean', 'deep_ocean', 'beach', 'river', 'plains', 'meadow', 'forest', 'birch_forest', 'dark_forest',
  'taiga', 'tundra', 'snowy_peaks', 'mountains', 'desert', 'savanna', 'jungle', 'swamp', 'wasteland',
  'autumn_forest', 'cherry_grove', 'snowy_taiga', 'giant_taiga', 'alpine_meadow', 'badlands', 'highlands',
  'tropical_beach', 'volcanic', 'bamboo_forest'];
export const BIOME_ID = Object.fromEntries(BIOMES.map((b, i) => [b, i]));

// g: grass, f: foliage - the colour the land's grass and leaves take (an average colour; the shader lays it over the
// texture half desaturated, so the painted detail stays), w: water (rgb multiplier), sg / sl: seasonal response of
// grass / leaves (0 none .. 1 full), snow: snow factor (0 never lies, >1 deeper and longer), perm: snow that never
// melts, high: lasting snow up high
const T = (g, f, w, sg, sl, snow, perm = 0, high = 0) => ({ g, f, w, sg, sl, snow, perm, high });
export const BIOME_LOOK = {
  ocean: T([0.34, 0.55, 0.22], [0.25, 0.47, 0.17], [0.86, 0.96, 1.12], 0.6, 0.6, 0.8),
  deep_ocean: T([0.34, 0.55, 0.22], [0.25, 0.47, 0.17], [0.72, 0.86, 1.08], 0.6, 0.6, 0.8),
  beach: T([0.42, 0.58, 0.26], [0.3, 0.5, 0.19], [0.88, 1.08, 1.1], 0.6, 0.6, 0.6),
  river: T([0.34, 0.56, 0.22], [0.25, 0.48, 0.17], [0.94, 1.04, 1.05], 1.0, 1.0, 1.0),
  plains: T([0.36, 0.56, 0.22], [0.26, 0.48, 0.17], [1.0, 1.0, 1.0], 1.0, 1.0, 1.0),
  meadow: T([0.33, 0.58, 0.22], [0.25, 0.5, 0.17], [0.96, 1.02, 1.04], 1.0, 1.0, 1.0),
  forest: T([0.28, 0.49, 0.18], [0.22, 0.44, 0.15], [0.95, 1.0, 1.0], 1.0, 1.0, 1.0),
  birch_forest: T([0.39, 0.58, 0.22], [0.33, 0.52, 0.18], [0.96, 1.02, 1.02], 1.0, 1.0, 1.0),
  dark_forest: T([0.22, 0.38, 0.15], [0.17, 0.34, 0.13], [0.82, 0.92, 0.86], 0.9, 0.9, 0.9),
  taiga: T([0.27, 0.45, 0.3], [0.19, 0.39, 0.27], [0.86, 1.0, 1.08], 0.6, 0.6, 1.3, 0, 1),
  tundra: T([0.45, 0.52, 0.36], [0.3, 0.42, 0.3], [0.88, 1.0, 1.1], 0.5, 0.5, 1.5, 1),
  snowy_peaks: T([0.38, 0.5, 0.36], [0.24, 0.4, 0.3], [0.88, 1.02, 1.12], 0.3, 0.3, 1.5, 1),
  mountains: T([0.36, 0.5, 0.28], [0.24, 0.42, 0.24], [0.88, 1.0, 1.08], 0.8, 0.8, 1.3, 0, 1),
  desert: T([0.66, 0.6, 0.3], [0.5, 0.52, 0.22], [0.95, 1.08, 1.0], 0.0, 0.0, 0.0),
  savanna: T([0.62, 0.6, 0.26], [0.46, 0.52, 0.17], [0.98, 1.05, 0.94], 0.25, 0.2, 0.0),
  jungle: T([0.24, 0.6, 0.16], [0.18, 0.55, 0.12], [0.76, 1.06, 0.96], 0.0, 0.0, 0.0),
  swamp: T([0.33, 0.38, 0.18], [0.25, 0.33, 0.14], [0.66, 0.8, 0.54], 0.7, 0.7, 0.8),
  wasteland: T([0.5, 0.48, 0.26], [0.38, 0.4, 0.2], [0.84, 0.84, 0.74], 0.4, 0.4, 0.6),
  autumn_forest: T([0.48, 0.52, 0.22], [0.38, 0.46, 0.16], [0.95, 0.98, 0.95], 1.0, 1.0, 1.0),
  cherry_grove: T([0.38, 0.62, 0.3], [0.28, 0.54, 0.22], [0.92, 1.05, 1.1], 0.8, 0.8, 0.95),
  snowy_taiga: T([0.3, 0.46, 0.34], [0.18, 0.38, 0.29], [0.84, 0.98, 1.12], 0.4, 0.4, 1.5, 1),
  giant_taiga: T([0.3, 0.42, 0.22], [0.2, 0.38, 0.19], [0.9, 0.98, 1.02], 0.6, 0.6, 1.2, 0, 1),
  alpine_meadow: T([0.35, 0.6, 0.25], [0.25, 0.5, 0.2], [0.88, 1.03, 1.12], 0.8, 0.8, 1.3, 0, 1),
  badlands: T([0.66, 0.54, 0.26], [0.5, 0.46, 0.2], [1.0, 0.94, 0.84], 0.1, 0.1, 0.0),
  highlands: T([0.45, 0.52, 0.25], [0.32, 0.44, 0.19], [0.92, 1.0, 1.04], 0.9, 0.9, 1.1),
  tropical_beach: T([0.3, 0.62, 0.2], [0.22, 0.56, 0.14], [0.62, 1.16, 1.14], 0.0, 0.0, 0.0),
  volcanic: T([0.32, 0.34, 0.24], [0.26, 0.3, 0.2], [0.8, 0.82, 0.82], 0.2, 0.2, 0.15),
  bamboo_forest: T([0.32, 0.62, 0.18], [0.24, 0.56, 0.14], [0.9, 1.06, 1.0], 0.2, 0.2, 0.0),
};
// the half-desaturated average colour of the grass and leaf textures: a biome colour divided by these is the
// multiplier the shader needs (so plains keep the painted look)
const GRASS_REF = [0.383, 0.483, 0.328], LEAF_REF = [0.313, 0.428, 0.268];
const PLAINS = BIOME_LOOK.plains;

// packed for the mesher: per biome id 14 floats (grass rgb, foliage rgb, water rgb multipliers, sg, sl, snow, perm, high)
export const BIOME_STRIDE = 14;
export function packBiomes() {
  const out = new Float32Array(256 * BIOME_STRIDE);
  for (let i = 0; i < 256; i++) {
    const b = BIOME_LOOK[BIOMES[i]] || PLAINS;
    const g = b.g.map((v, k) => v / GRASS_REF[k]), f = b.f.map((v, k) => v / LEAF_REF[k]);
    out.set([...g, ...f, ...b.w, b.sg, b.sl, b.snow, b.perm, b.high], i * BIOME_STRIDE);
  }
  return out;
}

export function biomeName(id) { return BIOMES[id] || 'plains'; }
