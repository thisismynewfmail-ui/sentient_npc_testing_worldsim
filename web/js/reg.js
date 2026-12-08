// The server's registry (items, blocks, clothes, species...), shared by every module that paints or
// builds things from it. main.js sets it once the game boots.
export let REG = null;
export function setReg(r) { REG = r; }
