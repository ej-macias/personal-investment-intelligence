-- One price per instrument per calendar day.
-- EODHD is the primary source; the price the robo-advisor reports in each portfolio snapshot fills
-- gaps for free. Days without a quote (weekends, holidays, NAV lag) carry the last price.
with eodhd as (
    select
        i.isin,
        p.price_date,
        p.close_price,
        p.loaded_at,
        1 as source_priority
    from {{ ref('stg_eodhd__prices') }} as p
    inner join {{ ref('stg_airtable__instruments') }} as i on p.symbol = i.eodhd_symbol
),

robo_advisor as (
    select
        isin,
        snapshot_date as price_date,
        price as close_price,
        loaded_at,
        2 as source_priority
    from {{ ref('stg_robo_advisor__positions') }}
    where price is not null
),

observed as (
    select distinct on (isin, price_date)
        isin,
        price_date,
        close_price,
        loaded_at
    from (
        select * from eodhd
        union all
        select * from robo_advisor
    ) as unioned
    order by isin, price_date, source_priority
),

bounds as (
    select
        isin,
        min(price_date) as first_date
    from observed
    group by isin
),

spine as (
    select
        b.isin,
        g.d::date as date_day
    from bounds as b
    cross join lateral generate_series(
        b.first_date::timestamp, {{ as_of_date() }}::timestamp, interval '1 day'
    ) as g (d)
),

joined as (
    select
        s.isin,
        s.date_day,
        o.close_price as observed_price,
        o.loaded_at as observed_loaded_at,
        count(o.close_price) over (partition by s.isin order by s.date_day) as fill_group
    from spine as s
    left join observed as o on s.isin = o.isin and s.date_day = o.price_date
)

select
    isin,
    date_day,
    max(observed_price) over (partition by isin, fill_group) as close_price,
    observed_price is null as is_forward_filled,
    -- When the price used for the day was loaded, carried forward with it.
    max(observed_loaded_at) over (partition by isin, fill_group) as price_loaded_at,
    -- The day the price used was quoted for, so the app can tell how old a value is.
    max(case when observed_price is not null then date_day end)
        over (partition by isin, fill_group) as price_date
from joined
