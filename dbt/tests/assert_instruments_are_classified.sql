-- Instruments missing from the Airtable instruments table, or left without an asset class,
-- show as Unclassified. Add or complete them there. The benchmark is left out: it is never
-- held, so its classification is not needed.
-- A warning here, so the build still refreshes every table. The daily pipeline then fails
-- the run on it (see .github/workflows/pipeline.yml).
{{ config(severity='warn') }}

select isin, instrument_name
from {{ ref('dim_instrument') }}
where asset_class = 'Unclassified'
  and not is_benchmark
