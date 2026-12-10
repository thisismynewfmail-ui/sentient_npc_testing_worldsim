// What blocks give off, as the mesher reports it per chunk (ClientChunk.emit: x, y, z, kind, block id - five Int16
// per emitter, x and z local to the chunk).  particles.js turns these into steam, smoke, embers, falling leaves and
// petals; glow.js draws halos round the lamps.
export const EK = {
  cup: 1,          // a coffee cup: a thread of steam
  kitchen: 2,      // stoves and cooking stations: steam from the top
  chimney: 3,      // a chimney pot: smoke
  campfire: 4,     // smoke and embers (and a glow)
  maple: 5,        // leaves that fall all year: red and orange maple,
  golden: 6,       //   golden leaves,
  autumn: 7,       //   autumn leaves
  blossom: 8,      // cherry blossom: pink petals
  deciduous: 9,    // oak, birch and the like: leaves fall in autumn only
  glow: 10,        // lamps, lanterns, neon, LED panels, rune lamps, torches...: a halo
  brazier: 11,     // embers and a glow
};
export const EMIT_STRIDE = 5;
