# Phase 2.2.1 — Benchmark Fast OSM Extraction Alternatives

We have discovered this repository:

https://github.com/do-me/fast-osm-extraction

It demonstrates DuckDB Spatial's ST_ReadOSM() for extracting OSM PBF data.

Our existing project already has:
- A verified Western Zone PBF (~216 MB).
- 15 business category mappings.
- Five configured localities around Pune.
- Locality classification.
- BusinessRecord models.
- SQLite storage and deduplication.
- Provenance and ODbL attribution handling.
- An unfinished custom Python PBF parser.

The custom parser currently cannot extract PrimitiveGroups from the actual Geofabrik PBF.

## Objective

Find the fastest reliable way to extract our required business records from the existing PBF.

## Step 1 — Inspect the existing project

Do not modify anything initially.

Inspect:
- Existing PBF file and its exact path.
- Existing custom parser.
- Existing category mappings.
- Existing locality configuration.
- Existing database integration.
- Current Python environment and available disk/RAM.

## Step 2 — Evaluate DuckDB Spatial

Study:
https://github.com/do-me/fast-osm-extraction

Test whether DuckDB Spatial and ST_ReadOSM() work in our existing Python 3.12 environment.

Use the already-downloaded Western Zone PBF.

Determine:
- Which OSM element types are returned.
- How nodes, ways and relations are represented.
- How tags are exposed.
- Whether way geometries are resolved correctly.
- Whether business-relevant tags can be filtered efficiently.
- Memory consumption and execution time.
- Whether all 15 existing category mappings can be supported.

Do not assume the repository's planet benchmark applies to our environment.

## Step 3 — Evaluate Pyrosm

Documentation:
https://pyrosm.readthedocs.io/

Check whether Pyrosm can be installed in the existing virtual environment.

Test its custom filtering capabilities against our PBF.

Check:
- Node and way extraction.
- Business tags.
- Coordinates and geometry.
- Tag preservation.
- Memory usage.
- Runtime.
- Compatibility with Python 3.12.

## Step 4 — Compare actual results

Run both approaches against the same PBF.

Compare:
- Total relevant elements.
- Nodes extracted.
- Ways extracted.
- Businesses identified.
- Category distribution.
- Locality distribution.
- Phone and website availability.
- Runtime.
- Peak memory.
- Missing or malformed geometries.

Do not compare only speed. Extraction correctness is essential.

## Step 5 — Recommend the winner

Choose the most reliable approach for our actual requirements.

Prefer:
1. Correct business extraction.
2. Low memory consumption.
3. Compatibility with our environment.
4. Simple maintenance.
5. Reasonable speed.

Do not introduce unnecessary dependencies.

## Strict constraints

- Do not download the PBF again.
- Do not rewrite the existing project.
- Do not delete or overwrite existing database records.
- Do not implement AI scoring.
- Do not build a dashboard.
- Do not activate Google Places or Foursquare.
- Do not scrape Google Maps.
- Do not fabricate records.
- Do not spend time implementing both solutions into production.

## Final deliverable

Provide a comparison report with actual benchmark results.

If one solution works, demonstrate extracting real business records and converting a small test batch into our existing BusinessRecord model.

Do not declare Phase 2.2.1 complete until real records have been successfully extracted and validated.

Stop after the benchmark and recommendation unless implementation is straightforward and demonstrably successful.