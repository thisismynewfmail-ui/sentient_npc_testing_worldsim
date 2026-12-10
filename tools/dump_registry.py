"""Write the block registry (as the browser receives it) to a JSON file, for tools/atlas_preview.mjs."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sentient.world import blocks as B

stations = [{"key": k, "label": lab, "prof": prof, "store": store, "color": "#%02x%02x%02x" % tuple(col), "motif": motif}
            for (k, lab, prof, store, col, motif) in B.STATION_DEFS]
with open(sys.argv[1] if len(sys.argv) > 1 else "registry.json", "w") as f:
    json.dump({"blocks": B.client_registry(), "stations": stations}, f)
