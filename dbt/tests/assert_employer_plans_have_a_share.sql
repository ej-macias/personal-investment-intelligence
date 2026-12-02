-- An employer pension plan without an employer_share in Airtable would count the employer's
-- contributions as the owner's money invested. Set the share on its row there.
-- A warning here, so the build still refreshes every table. The daily pipeline then fails
-- the run on it (see .github/workflows/pipeline.yml).
{{ config(severity='warn') }}

select isin, instrument_name
from {{ ref('dim_instrument') }}
where instrument_type = 'Employer pension plan'
  and employer_share = 0
