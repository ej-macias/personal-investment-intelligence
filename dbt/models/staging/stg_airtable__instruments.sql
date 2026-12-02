with source as {{ airtable_current(source('raw', 'airtable_instruments')) }}

select
    record_key as airtable_record_id,
    payload -> 'fields' ->> 'isin' as isin,
    payload -> 'fields' ->> 'name' as instrument_name,
    nullif(payload -> 'fields' ->> 'eodhd_symbol', '') as eodhd_symbol,
    coalesce(payload -> 'fields' ->> 'asset_class', 'Unclassified') as asset_class,
    coalesce(payload -> 'fields' ->> 'region', 'Unclassified') as region,
    coalesce(payload -> 'fields' ->> 'instrument_type', 'Unclassified') as instrument_type,
    coalesce(payload -> 'fields' ->> 'liquidity', 'Unclassified') as liquidity,
    coalesce(payload -> 'fields' ->> 'currency', 'EUR') as currency,
    -- Yearly fee as a fraction: Airtable Percent fields arrive as 0.002 for 0.20%
    (payload -> 'fields' ->> 'ter')::numeric as ter,
    -- The owner's risk rating, 1 to 7. Anything else is left empty rather than failing the run.
    case
        when payload -> 'fields' ->> 'risk' ~ '^[1-7](\.0+)?$'
            then (payload -> 'fields' ->> 'risk')::numeric::integer
    end as risk_level,
    -- The part of each contribution an employer pays, as a fraction: a Percent field arrives as
    -- 0.5 for 50%. 0 when empty or not between 0 and 1, rather than failing the run.
    case
        when payload -> 'fields' ->> 'employer_share' ~ '^([0-9]+(\.[0-9]*)?|\.[0-9]+)$'
            then case
                when (payload -> 'fields' ->> 'employer_share')::numeric <= 1
                    then (payload -> 'fields' ->> 'employer_share')::numeric
                else 0
            end
        else 0
    end as employer_share,
    -- Airtable leaves unchecked checkboxes out of the payload
    coalesce((payload -> 'fields' ->> 'is_benchmark')::boolean, false) as is_benchmark
from source
where payload -> 'fields' ->> 'isin' is not null
