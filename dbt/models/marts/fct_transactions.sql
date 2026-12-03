-- All buys and sells across the robo-advisor and manually tracked accounts, in one shape.
-- signed_quantity and signed_amount are positive for money going into an instrument.
-- signed_amount is the whole amount; employer_amount is the part of a buy an employer paid
-- (employer pension plans), which counts as gain rather than as the owner's money invested.
with robo_advisor as (
    select
        'robo_advisor'::text as source,
        account_id,
        transaction_id,
        trade_date,
        isin,
        transaction_type,
        quantity,
        price,
        amount
    from {{ ref('stg_robo_advisor__transactions') }}
),

manual as (
    select
        'airtable'::text as source,
        account_id,
        transaction_id,
        trade_date,
        isin,
        transaction_type,
        quantity,
        price,
        round(quantity * price + case when transaction_type = 'sell' then -fees else fees end, 2)
            as amount
    from {{ ref('stg_airtable__transactions') }}
),

unioned as (
    select * from robo_advisor
    union all
    select * from manual
)

select
    md5(u.source || '|' || u.account_id || '|' || u.transaction_id) as transaction_key,
    u.source,
    u.account_id,
    u.transaction_id,
    u.trade_date,
    u.isin,
    u.transaction_type,
    u.quantity,
    u.price,
    u.amount,
    case u.transaction_type when 'buy' then u.quantity when 'sell' then -u.quantity else 0 end
        as signed_quantity,
    case u.transaction_type when 'buy' then u.amount when 'sell' then -u.amount else 0 end
        as signed_amount,
    case
        when u.transaction_type = 'buy' then round(u.amount * coalesce(i.employer_share, 0), 2)
        else 0
    end as employer_amount
from unioned as u
left join {{ ref('dim_instrument') }} as i on u.isin = i.isin
