"""Frozen copies of the version-1 world generators.

A saved world keeps only the chunks somebody changed; everything else - the terrain, every town plan and
every building - is regenerated from the seed when the world is loaded, and the town registry and the
people's homes, beds and workplaces refer to exactly those buildings.  So the generators an old world was
made with must never change, not even the order in which they draw random numbers.

Worlds made before generation version 2 (their map features carry no "version", their towns no "gen")
are planned and built by the modules in this package:

    city_engine_v1   town plans (streets, districts, plots, building specs)
    house_engine_v1  houses, shops and civic buildings
    mega_v1          megastructures and wilderness structures
    palettes_v1      the architectural palettes they use

New worlds (version 2) use sentient.build.*.  sentient.build.city_engine.plan_town / plot_blueprint send
each town and each plot to the right generation by its "gen" field.  Never edit these files: change the
version-2 modules instead.  tests/golden_v1.py checks that version 1 is byte-for-byte unchanged.
"""
