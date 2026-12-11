"""Server-side voxel world: chunk cache, background generation, edits and persistence."""
import concurrent.futures as cf
import multiprocessing
import os
import threading
import time

from ..world import blocks as B
from ..world import gen as G
from ..world.chunk import Chunk, CS, H, client_tile
from ..persist import writer
from ..core import pools

_SNOW = B.bid("snow_layer")
# edits whose cause is one of these are state a subsystem works out again by itself: the weather's snow and ice follow
# its saved fields (weather.json) and are laid again on a chunk as it is generated or loaded (World.prepare).  They do
# not make a chunk 'touched' - only player, NPC, builder, fluid and growth edits do - so a chunk is not saved for them
# and keeps being generated afresh (with the towns' newest buildings) instead of being frozen on disk
UNTRACKED = ("weather",)


def untracked(cause):
    """Is this edit one the world need not keep (see UNTRACKED)?"""
    return bool(cause) and isinstance(cause, (tuple, list)) and cause[0] in UNTRACKED


class World:
    def __init__(self, save_dir, seed, wm, towns, workers=None, use_processes=True):
        self.nav_cache = {}          # (cx, cz) -> {(x, y, z): node_ok result}
        self.save_dir = save_dir
        self.chunk_dir = os.path.join(save_dir, "chunks")
        os.makedirs(self.chunk_dir, exist_ok=True)
        self.seed = seed
        self.wm = wm
        self.towns = towns
        self.chunks = {}
        self.pending = {}
        self.payload_cache = {}
        self.lock = threading.RLock()
        self.listeners = []          # callables(x, y, z, bid, meta, cause)
        self.chunk_listeners = []    # callables(chunk) when a chunk becomes available
        # callables(chunk) run on a chunk just generated or read from disk, before anyone can see it (the weather lays its
        # snow on it).  They run on whatever thread delivers the chunk (the generator pool's, an HTTP thread, the game
        # thread): they may change only that chunk, straight through Chunk.set, and read nothing the game thread may be
        # changing at that moment without care
        self.prepare = []
        self.tile_listeners = []     # callables(x, y, z, tile) when a tile browsers show changes on its own (update_tile)
        self._cultures = (0, {})     # (towns counted, town id -> culture): the people a plot's signs are lettered for
        self.town_overrides = {}     # town id -> {plot key: change}
        self.generated_count = 0
        self.gen_time = 0.0
        n = workers or max(1, min(4, (os.cpu_count() or 2) - 1))
        self.pool = None
        self.local_ctx = None
        if use_processes:
            try:
                ctx = multiprocessing.get_context("spawn")
                self.pool = cf.ProcessPoolExecutor(max_workers=n, mp_context=ctx, initializer=G.worker_init,
                                                   initargs=(seed, wm.to_features(), towns))
                self.pool_kind = "process"
            except Exception:
                self.pool = None
        if self.pool is None:
            self.local_ctx = G.make_context(seed, wm, towns)
            self.pool = cf.ThreadPoolExecutor(max_workers=1)
            self.pool_kind = "thread"
        self._gen_lock = threading.Lock()

    # ------------------------------------------------------------------
    def _chunk_path(self, cx, cz):
        return os.path.join(self.chunk_dir, "c.%d.%d.bin" % (cx, cz))

    def _overrides_for(self, cx, cz):
        if not self.town_overrides:
            return None
        x, z = cx * CS + 8, cz * CS + 8
        out = {}
        for t in self.towns:
            if t["id"] in self.town_overrides and (t["x"] - x) ** 2 + (t["z"] - z) ** 2 < (t["r"] * 1.3 + 60) ** 2:
                out[t["id"]] = self.town_overrides[t["id"]]
        return out or None

    def _gen_local(self, cx, cz, overrides):
        with self._gen_lock:
            self.local_ctx.overrides = overrides or {}
            return G.generate(self.local_ctx, cx, cz).to_worker()

    def request(self, cx, cz):
        """Make sure the chunk is loaded or being generated; returns the Chunk if ready."""
        key = (cx, cz)
        with self.lock:
            c = self.chunks.get(key)
            if c is not None:
                return c
            if key in self.pending:
                return None
            path = self._chunk_path(cx, cz)
            queued = writer.pending(path)           # saved a moment ago and not on disk yet
            if queued is not None or os.path.exists(path):
                try:
                    if queued is not None:
                        c = Chunk.from_save(queued)
                    else:
                        with open(path, "rb") as f:
                            c = Chunk.from_save(f.read())
                    c.touched = True
                    if c.biomes is None:
                        c.biomes = self.column_biomes(cx, cz)     # saved before chunks carried their climate
                    self._prepare(c)
                    self.chunks[key] = c
                    self._notify_chunk(c)
                    return c
                except Exception:
                    pass
            ov = self._overrides_for(cx, cz)
            t0 = time.time()
            self.pending[key] = (None, t0)          # reserved: being handed to a generator
            pool = self.pool
        # hand the work over WITHOUT holding the world lock: the pool's own thread takes that lock to deliver
        # finished chunks (_done), and submit() can wait on the pool - holding both could deadlock the game
        try:
            if pool is None:
                raise RuntimeError("world is shutting down")
            if self.pool_kind == "process":
                fut = pool.submit(G.worker_generate, cx, cz, ov)
            else:
                fut = pool.submit(self._gen_local, cx, cz, ov)
        except Exception:
            with self.lock:
                self.pending.pop(key, None)
            return None
        with self.lock:
            if key in self.pending:
                self.pending[key] = (fut, t0)
        fut.add_done_callback(lambda f, k=key: self._done(k, f))
        return None

    def column_biomes(self, cx, cz):
        """The biome of every column of a chunk, from the world map (index (lx << 4) | lz)."""
        out = bytearray(CS * CS)
        x0, z0 = cx * CS, cz * CS
        for lx in range(CS):
            for lz in range(CS):
                try:
                    out[(lx << 4) | lz] = self.wm.column(x0 + lx, z0 + lz)[1] & 255
                except Exception:
                    out[(lx << 4) | lz] = 4
        return bytes(out)

    def _done(self, key, fut):
        try:
            data = fut.result()
        except Exception as e:
            if self.pool is not None:                # (cancelled because the world is closing: not a failure)
                print("chunk generation failed", key, e)
            with self.lock:
                self.pending.pop(key, None)
            return
        c = Chunk.from_worker(data)
        if c.biomes is None:
            c.biomes = self.column_biomes(c.cx, c.cz)    # (the version-1 generator does not record them)
        self._prepare(c)
        with self.lock:
            t0 = self.pending.pop(key, (None, time.time()))[1]
            if key not in self.chunks:
                self.chunks[key] = c
                self.generated_count += 1
                self.gen_time += time.time() - t0
        self._notify_chunk(c)

    def _prepare(self, c):
        """The prepare hooks on a chunk not yet in self.chunks (see self.prepare)."""
        for fn in list(getattr(self, "prepare", ())):
            try:
                fn(c)
            except Exception as e:
                print("chunk prepare error", e)

    def _notify_chunk(self, c):
        self.nav_invalidate_chunk(c.cx, c.cz)
        for fn in list(self.chunk_listeners):
            try:
                fn(c)
            except Exception as e:
                print("chunk listener error", e)

    # -- navigation cache ------------------------------------------------------
    # node_ok() results per chunk, so path searches don't re-read the same blocks thousands of times.  A node at
    # (x, y, z) depends on the blocks from y-1 (floor) to y+3 (headroom) in its column and on fence neighbours,
    # so a block change at (x, y, z) clears nodes (x-1..x+1, y-3..y+1, z-1..z+1); a chunk arriving clears itself
    # and its neighbours.
    def nav_invalidate_block(self, x, y, z):
        nc = self.nav_cache
        for xx in (x - 1, x, x + 1):
            for zz in (z - 1, z, z + 1):
                d = nc.get((xx >> 4, zz >> 4))
                if d:
                    for yy in range(y - 3, y + 2):
                        d.pop((xx, yy, zz), None)

    def nav_invalidate_chunk(self, cx, cz):
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                self.nav_cache.pop((cx + dx, cz + dz), None)

    def get_chunk(self, cx, cz):
        return self.chunks.get((cx, cz))

    def wait_chunk(self, cx, cz, timeout=10.0):
        end = time.time() + timeout
        while time.time() < end:
            c = self.request(cx, cz)
            if c is not None:
                return c
            time.sleep(0.01)
        return None

    def client_payload(self, cx, cz, wait=2.0):
        c = self.request(cx, cz)
        if c is None and wait > 0:
            end = time.time() + wait
            while c is None and time.time() < end:
                time.sleep(0.01)
                c = self.chunks.get((cx, cz))
        if c is None:
            return None
        key = (cx, cz)
        cached = self.payload_cache.get(key)
        if cached and cached[0] == c.version:
            return cached[1]
        data = c.to_client(self.plot_culture)
        self.payload_cache[key] = (c.version, data)
        if len(self.payload_cache) > 2048:
            self.payload_cache.clear()
        return data

    # -- block access --------------------------------------------------------
    def get(self, x, y, z):
        if y < 0 or y >= H:
            return 0
        c = self.chunks.get((x >> 4, z >> 4))
        if c is None:
            return None
        return c.ids[(((x & 15) << 4) | (z & 15)) * H + y]

    def get_meta(self, x, y, z):
        if y < 0 or y >= H:
            return 0
        c = self.chunks.get((x >> 4, z >> 4))
        if c is None:
            return 0
        return c.meta[(((x & 15) << 4) | (z & 15)) * H + y]

    def get_tile(self, x, y, z):
        c = self.chunks.get((x >> 4, z >> 4))
        if c is None:
            return None
        return c.tile(x & 15, y, z & 15)

    def set_tile(self, x, y, z, data):
        c = self.chunks.get((x >> 4, z >> 4))
        if c is None:
            return False
        c.set_tile(x & 15, y, z & 15, data)
        c.touched = True
        return True

    def update_tile(self, x, y, z, data, notify=True):
        """Change a tile that browsers show (a sign's words): saved like set_tile, the chunk's version moves on (so a
        browser loading it afterwards gets the new words, not a cached payload) and tile_listeners hear of it (the
        session sends it to the browsers at once).  notify=False: quietly - no tile_listeners (a browser would re-mesh
        the chunk for it); the caller tells the browsers itself (a Display Stand's settings: display_state)."""
        c = self.chunks.get((x >> 4, z >> 4))
        if c is None:
            return False
        c.set_tile(x & 15, y, z & 15, data)
        c.touched = True
        c.version += 1
        if not notify:
            return True
        for fn in list(self.tile_listeners):
            try:
                fn(x, y, z, data)
            except Exception as e:
                print("tile listener error", e)
        return True

    def plot_culture(self, key):
        """The people whose town a plot ('<town id>:<n>') belongs to, or None (wild sites, the player's own work)."""
        n, cult = self._cultures
        if n != len(self.towns):
            cult = {t["id"]: t.get("culture") for t in self.towns}
            self._cultures = (len(self.towns), cult)
        return cult.get(str(key or "").split(":", 1)[0])

    def client_tile(self, tile):
        """A tile as the browser gets it (chunk.client_tile), with the people of its plot."""
        return client_tile(tile, self.plot_culture) if tile else None

    def set(self, x, y, z, bid, meta=0, cause=None, tile=None):
        if y < 1 or y >= H:
            return False
        c = self.chunks.get((x >> 4, z >> 4))
        if c is None:
            return False
        i = (((x & 15) << 4) | (z & 15)) * H + y
        old = c.ids[i]
        c.set(x & 15, y, z & 15, bid, meta)
        if tile is not None:
            c.set_tile(x & 15, y, z & 15, tile)
        elif old == _SNOW and bid != _SNOW:
            c.tiles.pop(i, None)            # what snow kept of a plant it had buried goes with the snow (never onto a new block)
        if not untracked(cause):
            c.touched = True
        if not (old == bid and bid and B.SHAPE[bid] == "door"):         # a door opening doesn't change where people can stand
            self.nav_invalidate_block(x, y, z)
        for fn in list(self.listeners):
            try:
                fn(x, y, z, bid, meta, cause)
            except Exception as e:
                print("block listener error", e)
        return True

    def surface_y(self, x, z):
        c = self.chunks.get((x >> 4, z >> 4))
        if c is None:
            return None
        return c.heightmap[((x & 15) << 4) | (z & 15)]

    def solid_at(self, x, y, z):
        v = self.get(x, y, z)
        return v is not None and v > 0 and B.SOLID[v]

    # -- persistence ---------------------------------------------------------
    def save(self):
        n = 0
        with self.lock:
            items = list(self.chunks.items())
        for key, c in items:
            if c.touched and c.dirty:
                writer.write_bytes(self._chunk_path(*key), c.to_save())
                c.dirty = False
                n += 1
        return n

    def unload_far(self, centers, radius_chunks):
        """Drop untouched chunks far from every centre (touched ones are saved first)."""
        drop = []
        with self.lock:
            for key, c in self.chunks.items():
                far = True
                for (cx, cz) in centers:
                    if abs(key[0] - cx) <= radius_chunks and abs(key[1] - cz) <= radius_chunks:
                        far = False
                        break
                if far:
                    drop.append(key)
        for key in drop:
            self.nav_cache.pop(key, None)
        for key in drop:
            c = self.chunks.get(key)
            if c is None:
                continue
            if c.touched and c.dirty:
                writer.write_bytes(self._chunk_path(*key), c.to_save())
                c.dirty = False
            with self.lock:
                self.chunks.pop(key, None)
                self.payload_cache.pop(key, None)
        return len(drop)

    def shutdown(self):
        pool, self.pool = self.pool, None
        pools.retire(pool)                          # in the background; never blocks quitting
