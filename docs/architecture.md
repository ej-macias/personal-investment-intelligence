# Architecture

## Review of the proposed design

The proposal holds up: three sources, PostgreSQL on Neon, medallion layers built by dbt,
GitHub Actions for scheduling, Streamlit with a tool-calling assistant. The skeleton keeps
all of it and changes or adds the following.

| Topic | Decision | Why |
|---|---|---|
| Bronze tables | Store raw payloads as JSONB in append-only tables with one common shape, instead of typed tables such as `robo_advisor_positions` | Ingestion stays trivial and never breaks on a new field; all parsing, typing and deduplication is dbt's job and is tested there |
| Idempotent loads | A record is inserted only if its content hash is new | Daily full refreshes of small endpoints add no rows; the database stays small |
| Positions | Rebuilt from transactions in `fct_positions_daily`; the robo-advisor's own snapshot is used to reconcile | Gives a full daily history rather than only the days the job ran, and yields a real data-quality test |
| Prices | EODHD first, then the price in the robo-advisor's portfolio snapshot, then forward fill | Robo-advisor funds get a daily price without spending EODHD calls |
| EODHD quota | Each run requests only symbols that are behind, stalest first, only the missing dates, capped by `EODHD_DAILY_CALL_BUDGET` (18, under the free tier's 20 calls a day). Crypto (`.CC`) symbols are behind after every calendar day, other symbols only after a weekday | One call per symbol per day at most; a backlog clears over several days instead of failing. Each new symbol costs about one call a day |
| Instrument metadata | The Airtable `instruments` table maps ISIN to EODHD symbol, asset class and region, and marks the benchmark | One hand-maintained place; holdings are not listed in the public repository |
| Demo isolation | A separate database fed by a generator that writes a fictional portfolio in the same raw payload shapes, valued at real EODHD closes of public ETFs | The whole pipeline is exercised identically on real market moves; the robo-advisor and Airtable are never called, so no personal row can reach the demo |
| Assistant access | Tools call fixed queries through a read-only role limited to `gold` | The model cannot read raw payloads or run arbitrary SQL, even if a prompt asks it to |
| One query layer | Dashboards and assistant tools call the same functions | A number in a chart and the same number in an answer cannot disagree |
| Semantic layer | Metrics (value, money invested, gain, gain %, money added, bought, sold) defined once in dbt for MetricFlow; the app keeps its fixed SQL | One definition for ad-hoc analysis, sliceable by time and instrument, without running MetricFlow inside Streamlit ([semantic-layer.md](semantic-layer.md)) |
| Login | Streamlit's built-in `st.login()` with Auth0 (email and password, sign-ups closed), plus an email allowlist that fails closed | No password handling in the app and no Google account needed; any OpenID Connect provider works by changing the `[auth]` secrets |
| CI | Runs the synthetic pipeline and `dbt build` against a PostgreSQL service container | Every change is tested end to end without touching real data |
| Data quality | Every model and column is described and tested; gold models have enforced contracts (declared column types and primary keys); unit tests cover fees, valuing a position before its first price, and leaving contributions out of returns | A change that would alter a gold table's shape, or a calculation, fails in CI instead of in the app |

## Table catalogue

### Bronze: schema `raw`

Columns in every table: `id, run_id, loaded_at, entity, record_key, payload, payload_hash`.

| Table | `entity` | `record_key` |
|---|---|---|
| `robo_advisor_portfolio` | account number | snapshot date |
| `robo_advisor_instrument_transactions` | account number | transaction reference |
| `robo_advisor_cash_transactions` | account number | transaction reference |
| `airtable_instruments` | Airtable table | record id |
| `airtable_transactions` | Airtable table | record id |
| `airtable_plan` | Airtable table | record id |
| `airtable_targets` | Airtable table | record id |
| `eodhd_prices` | symbol | price date |

### Silver: schema `silver`

| Model | Grain |
|---|---|
| `stg_robo_advisor__transactions` | transaction |
| `stg_robo_advisor__positions` | account, snapshot date, instrument |
| `stg_airtable__instruments` | instrument |
| `stg_airtable__transactions` | transaction |
| `stg_eodhd__prices` | symbol, date |
| `int_prices_daily` | instrument, calendar day (forward filled) |

### Gold: schema `gold`

| Model | Grain | Answers |
|---|---|---|
| `dim_instrument` | instrument | What is this holding? |
| `fct_transactions` | buy or sell | What did I trade? |
| `fct_positions_daily` | account, instrument, day | What did I hold and what was it worth? |
| `portfolio_performance` | day | Value, net invested, gain, time-weighted return |
| `investment_returns` | account, instrument | Cost, value and gain per holding today |
| `asset_allocation` | instrument and platform | Weights by asset class, region, instrument type, liquidity, platform or instrument |
| `benchmark_comparison` | benchmark, day | Am I ahead of or behind the market? |
| `portfolio_monthly` | month | Month-end value, money added, gain and return per month |
| `portfolio_highlights` | one row | Best and worst month, share of months with a gain, biggest drop from a high |
| `investment_plan` | one row | The owner's goal, horizon and rules, and money added per month on average |
| `target_checks` | limit (and value, for Any limits) | Each limit from the targets table against today: status and euros to fix |
| `portfolio_risk_daily` | day | Average risk weighted by money, and how much of the value is rated |
| `portfolio_risk` | one row | Today's average risk against the owner's range and goal |

Candidates for later: `fct_cash_flows` (deposits, withdrawals, fees), `portfolio_performance_monthly`,
`allocation_drift` against target weights, and a money-weighted return per account.

### Method notes

- **Return** is time-weighted: each day's change excludes money added or withdrawn that day.
- **Net invested** is buys minus sale proceeds, so total gain includes realised gains. It counts
  only your own money: in an employer pension plan, the employer's part of each contribution
  (`employer_share`) is gain. The time-weighted return still treats it as a contribution, so it
  shows how the investments did, not what the employer added.
- Positions with no price yet are valued at cost and flagged `is_price_estimated`. When the
  first real price arrives, the difference shows up as that day's return.
- Prices use the unadjusted close. Dividends paid in cash are not modelled yet.
- **Average risk** is weighted by money: sum of value × risk, divided by the value of the rated
  holdings. €7,000 at risk 3 and €3,000 at risk 6 average 3.9. Unrated holdings are left out and
  the share of the value that is rated is shown. Past days use today's ratings.

## Airtable base

One Airtable base holds what the pipeline cannot get from an API. You create the tables by
hand; the pipeline only reads them. `instruments` and `transactions` must exist, even if
`transactions` is empty: a missing one fails the whole Airtable step. `plan` and `targets` are
optional and skipped when missing.

Deleting a row in Airtable removes it from the app on the next run: every run also records
which rows each table has, and rows no longer listed are left out (the raw history keeps them).

Field names are read exactly as written: lowercase, in English (`isin`, not `ISIN`). A field
with any other name is silently ignored. The table names may differ from `instruments` and
`transactions` if you set the `AIRTABLE_INSTRUMENTS_TABLE` and `AIRTABLE_TRANSACTIONS_TABLE`
variables of the `private` GitHub environment (names or `tbl…` IDs); likewise
`AIRTABLE_PLAN_TABLE` and `AIRTABLE_TARGETS_TABLE`.

### `instruments`: what each instrument is

One row per instrument you hold anywhere, **robo-advisor funds included**, plus the benchmark. The robo-advisor
reports what you own but not how to classify it or where to find its daily price; this table
adds both. A robo-advisor fund without a row still appears, as "Unclassified" and without an EODHD
price. Rows without an `isin` are ignored.

| Field | Airtable type | Required | Meaning | Example |
|---|---|---|---|---|
| `isin` | Single line text (primary field) | Yes | The instrument's ISIN, the key that links it to its transactions and robo-advisor positions. Instruments without an ISIN, such as crypto, use a stable made-up ID. | `IE00B4L5Y983` |
| `name` | Single line text | Yes | Display name in the app and the assistant's answers. | `iShares Core MSCI World UCITS ETF` |
| `eodhd_symbol` | Single line text | For a daily price | EODHD ticker with its exchange suffix. The pipeline fetches a daily close for every symbol listed here. Leave it empty only if no price is needed. A symbol EODHD does not know is skipped and the run fails with a count of unknown symbols (not their names, since the logs are public); the other prices still load. | `EUNL.XETRA` |
| `asset_class` | Single select | Recommended | What the instrument invests in: `Equity`, `Fixed income`, `Money market`, `Mixed`, `Real estate`, `Commodities`, `Crypto`. Groups the allocation chart. Empty shows as "Unclassified". | `Equity` |
| `region` | Single select | Recommended | Where the instrument's holdings are, not where it is listed: `Global`, `Europe`, `Eurozone`, `North America`, `Emerging markets`, `China`… Groups the allocation by region. Empty shows as "Unclassified". | `Global` |
| `instrument_type` | Single select | Recommended | The wrapper you hold it through, independent of what it holds. Groups the allocation by type. Empty shows as "Unclassified". Values below. | `ETF` |
| `liquidity` | Single select | Recommended | How quickly it can be turned into cash. Groups the allocation by liquidity, to see how much is available at short notice. Empty shows as "Unclassified". Values below. | `Immediate` |
| `currency` | Single line text | No | Currency of the listing you trade, not the fund's base currency (an ETF with "USD" in its name bought on Xetra trades in EUR). Only EUR is supported for now, which is also the default, so it can be left empty. | `EUR` |
| `is_benchmark` | Checkbox | No | Tick on the one instrument you compare the portfolio against. It is priced but never counted as a holding. See [Choosing a benchmark](#choosing-a-benchmark). | ☐ |
| `ter` | Percent | No | The fund's yearly fee (TER), from its factsheet or justETF. Shown as a yearly cost in euros and used by the assistant. Empty for shares and anything without a fee. | `0.20%` |
| `risk` | Number or single select | Recommended | Your risk rating from 1 (lowest) to 7 (highest). Used for the portfolio's average risk. Empty or any other value counts as unrated. | `4` |
| `employer_share` | Percent | For an `Employer pension plan` | The part of each contribution your employer pays. That part counts as gain, not as money you invested. Empty for everything else. | `50%` |

`instrument_type` values:

| Value | Meaning | Example |
|---|---|---|
| `ETF` | Exchange-traded fund, bought and sold on an exchange like a share | Amundi Stoxx Europe 600 |
| `ETC` | Exchange-traded commodity, usually backed by a physical commodity | Xetra-Gold |
| `Index fund` | Mutual fund tracking an index, bought and sold through the fund manager | The funds in a robo-advisor funds account |
| `Pension plan` | Retirement savings plan with withdrawal restrictions | A global equity pension plan |
| `Employer pension plan` | Pension plan your employer pays into, part of each contribution; set `employer_share` | A company plan (plan de empleo) at the robo-advisor |
| `Share` | A listed company's shares | SAP |
| `Private shares` | Shares in an unlisted company | A startup |
| `Crypto` | A cryptocurrency held directly | Bitcoin |

`liquidity` values:

| Value | Meaning | Example |
|---|---|---|
| `Immediate` | Sold on an exchange within seconds; cash settles in about 2 working days | ETFs, ETCs, listed shares, crypto |
| `Days` | Sold on request; cash arrives within about a week | Index funds: sold at the next day's price, then transferred |
| `Restricted` | Only withdrawable in specific situations | Spanish pension plans: retirement, long-term unemployment, serious illness, or contributions at least 10 years old |
| `Illiquid` | No market; sold only if a buyer appears | Startup shares: usually only at a funding round, an acquisition or an IPO |

Example rows, an ETF held at a broker and a cryptocurrency:

| isin | name | eodhd_symbol | asset_class | region | instrument_type | liquidity | currency | is_benchmark |
|---|---|---|---|---|---|---|---|---|
| `IE00B4L5Y983` | iShares Core MSCI World UCITS ETF | `EUNL.XETRA` | Equity | Global | ETF | Immediate | EUR | ☐ |
| `CRYPTO-BTC` | Bitcoin | `BTC-EUR.CC` | Crypto | Global | Crypto | Immediate | EUR | ☐ |

### `transactions`: buys and sells outside the robo-advisor

One row per trade at an account the pipeline cannot read through an API: another broker, an
exchange, a crypto wallet. **Do not enter robo-advisor trades here**; they come from the robo-advisor's API and
would be counted twice. Every `isin` used here needs a row in `instruments`.

| Field | Airtable type | Required | Meaning | Example |
|---|---|---|---|---|
| `date` | Date | Yes | Trade date. Positions and returns change from this day. | `2026-03-02` |
| `isin` | Single line text | Yes | The instrument traded, matching an `isin` in `instruments`. | `IE00B4L5Y983` |
| `type` | Single select | Yes | `buy` or `sell` (case does not matter). Other values are kept but do not change the position. | `buy` |
| `quantity` | Number (decimals) | Yes | Units traded, always positive; `type` gives the direction. | `10` |
| `price` | Number (decimals) | Yes | Price per unit in EUR, before fees. | `98.40` |
| `fees` | Number (decimals) | No | Commission paid on the trade, 0 if empty. Added to the cost of a buy and taken off the proceeds of a sale. | `1.50` |
| `account` | Single line text | Recommended | Where the trade happened, to tell accounts apart. It is the platform shown in the app and in the allocation by platform (robo-advisor holdings show as the `ROBO_ADVISOR_PLATFORM` label, "Robo-advisor" by default). Use the same spelling every time. "Manual" if empty. | `Broker` |

Example row, a buy of the ETF above:

| date | isin | type | quantity | price | fees | account |
|---|---|---|---|---|---|---|
| 2026-03-02 | `IE00B4L5Y983` | buy | 10 | 98.40 | 1.50 | Broker |

The pipeline records this buy as €985.50 invested (10 × 98.40 + 1.50). From 2 March on, the
position is 10 units valued at each day's `EUNL.XETRA` close.

#### Crypto bought on an exchange and held in a wallet

There is no transfer type, and a position belongs to one `account`. So enter every purchase
directly at the wallet's account (for example `Crypto wallet`), even though it was bought on an
exchange and moved afterwards. Keep the wallet's quantity and the euros you paid both right like
this:

- `quantity`: the coins that **arrived in the wallet**, i.e. the coins bought minus the network
  fee the exchange took, in coins, to send them.
- `price`: the EUR price per coin the exchange executed.
- `fees`: the exchange's fee in EUR, plus the network fee in coins × that same `price`.

Example: 0.01 BTC bought at €62,000 with a €1.49 fee, then sent to the wallet with a 0.0002 BTC
network fee. That's €621.49 paid and 0.0098 BTC in the wallet:

| date | isin | type | quantity | price | fees | account |
|---|---|---|---|---|---|---|
| 2026-03-02 | `CRYPTO-BTC` | buy | 0.0098 | 62000 | 13.89 | Crypto wallet |

0.0098 × 62,000 + 13.89 = €621.49 invested. If several buys went out in one transfer, put
its network fee on the last buy before it. Coins later sent or spent from the wallet are a `sell`.

### `plan`: what the money is for (optional)

One row, edited when the plan changes. The assistant reads it before making any suggestion.

| Field | Airtable type | Meaning | Example |
|---|---|---|---|
| `goal` | Single line or long text (primary field) | What the money is for. | Retirement savings, plus a flat deposit in about 8 years |
| `horizon_year` | Number | The year the money is expected to be needed. | `2050` |
| `rules` | Long text | Your own investing rules, one instruction per line, for things a range cannot express. The assistant respects them in every suggestion. | Invest new money before selling anything. |
| `risk_min` | Number | Lowest accepted average risk, from 1 to 7. | `3` |
| `risk_target` | Number | The average risk you aim for. With a range and no target, the middle of the range. | `4` |
| `risk_max` | Number | Highest accepted average risk, from 1 to 7. | `5` |

Limits on shares of the portfolio belong in `targets`, where they are checked exactly. Contributions are not
entered: the assistant uses the money actually added per month over the last year.

### `targets`: your limits (optional)

One row per limit. Each row fills **exactly one** "what" field (`each_instrument` may add one select field to
narrow it), plus any of `min`, `target` and `max`:

| Field | Airtable type | Meaning |
|---|---|---|
| `asset_classes` | Multiple select | Asset classes, spelt as in `instruments`, or `Any` |
| `regions` | Multiple select | Regions, spelt as in `instruments`, or `Any` |
| `instrument_types` | Multiple select | ETF, ETC, Index fund, Pension plan, Employer pension plan, Share, Private shares, Crypto, or `Any` |
| `liquidity` | Multiple select | Immediate, Days, Restricted, Illiquid, or `Any` |
| `platforms` | Multiple select | The `ROBO_ADVISOR_PLATFORM` label ("Robo-advisor" by default) and the `account` names used in `transactions`, or `Any` |
| `instruments` | Link to `instruments` (several allowed) | Specific holdings; lookup fields are not needed |
| `each_instrument` | Checkbox | The limit applies to every holding separately. It may be combined with one select field to narrow it, e.g. `instrument_types: Share` for "no single company above 10%", which leaves diversified funds out |
| `min` / `target` / `max` | Percent | Lowest accepted share, where you aim to be, highest accepted share. Each optional. |
| `note` | Single line text | Why the limit exists; the assistant reads it |

How a row is read:
- **Several values** count together: `Emerging markets` + `China` max 15% limits their sum.
- **`Any`** (or `each_instrument`) applies the limit to every value separately: `platforms: Any`
  max 50% means no platform above 50%.
- **A value with its own single-value row** is left out of that dimension's `Any` row. For
  example, `regions: Global` with no numbers exempts worldwide funds from `regions: Any` max 40%.
- **Only a max (or only a min)** is a ceiling (or floor) with no target. With min and max and no
  target, the target is the middle of the range.

Example rows:

| asset_classes | regions | platforms | instruments | each_instrument | min | target | max | note |
|---|---|---|---|---|---|---|---|---|
| Equity | | | | ☐ | 55% | 60% | 65% | |
| Crypto | | | | ☐ | | 2% | 3% | speculative, keep small |
| | Emerging markets, China | | | ☐ | 5% | 10% | 15% | |
| | Any | | | ☐ | | | 40% | no single region dominates |
| | Global | | | ☐ | | | | worldwide funds are already spread out |
| | | Any | | ☐ | | | 50% | spread platform risk |
| | | | | ☑ | | | 20% | no single holding above 20% |

A limit for individual companies only, so that index funds such as a Stoxx 600 or S&P 500 ETF
are not caught by it: tick `each_instrument` and set `instrument_types` to `Share` (add
`Private shares` if wanted) with `max` 10%.

The app's Portfolio analysis shows each limit with today's share, the range, the status and
the euros to add or reduce. A share outside its range by up to 2 points (or a fifth of the
limit, if smaller: 0.6 points for a 3% maximum) is shown as "Slightly above maximum" or
"Slightly below minimum", with no fix suggested; beyond that the row is highlighted in red. The pipeline warns about rows that fill no or several "what"
fields, ranges out of order, and values that match nothing in your data.

Two optional formula fields make the grid easier to read; the pipeline ignores them. A primary
field `limit`:

```
IF({each_instrument}, "Each holding" &
    IF({instrument_types}, " (" & {instrument_types} & ")",
      IF({asset_classes}, " (" & {asset_classes} & ")",
        IF({regions}, " (" & {regions} & ")",
          IF({liquidity}, " (" & {liquidity} & ")",
            IF({platforms}, " (" & {platforms} & ")", ""))))),
  IF({instruments}, {instruments},
    IF({platforms}, "Platform: " & {platforms},
      IF({liquidity}, "Liquidity: " & {liquidity},
        IF({instrument_types}, "Type: " & {instrument_types},
          IF({regions}, "Region: " & {regions},
            IF({asset_classes}, {asset_classes}, "⚠ nothing selected")))))))
& ": " &
IF(AND({min}, {max}), ROUND({min} * 100, 1) & "–" & ROUND({max} * 100, 1) & "%",
  IF({max}, "max " & ROUND({max} * 100, 1) & "%",
    IF({min}, "min " & ROUND({min} * 100, 1) & "%", "no range")))
```

and a `check` field:

```
IF(
  IF({each_instrument},
    OR({instruments},
       (IF({asset_classes},1,0) + IF({regions},1,0) + IF({instrument_types},1,0) +
        IF({liquidity},1,0) + IF({platforms},1,0)) > 1),
    (IF({asset_classes},1,0) + IF({regions},1,0) + IF({instrument_types},1,0) +
     IF({liquidity},1,0) + IF({platforms},1,0) + IF({instruments},1,0)) != 1),
  "⚠ check the what fields",
  IF(AND({min}, {max}, {min} > {max}), "⚠ min above max", "✓")
)
```

### Classifying instruments

The values of `asset_class`, `region`, `instrument_type` and `liquidity` are labels you choose;
the app only groups by them. Use Single select fields so each value is always spelled the same.
The four fields answer different questions:

- `asset_class`: what does it invest in? A stock ETF is `Equity`, a bond ETF `Fixed income`.
  "ETF" is not an asset class; it goes in `instrument_type`.
- `region`: where are the holdings? An Irish-domiciled ETF holding Chinese companies is
  `China`. Euro cash and euro interest-rate funds are `Eurozone`, so they are not counted as
  European equity exposure.
- `instrument_type`: what wrapper do you hold it through?
- `liquidity`: how fast could it become cash?

Worked examples:

| Instrument | asset_class | region | instrument_type | liquidity |
|---|---|---|---|---|
| Amundi Stoxx Europe 600 ETF | Equity | Europe | ETF | Immediate |
| iShares Global Clean Energy ETF | Equity | Global | ETF | Immediate |
| iShares MSCI China Tech ETF | Equity | China | ETF | Immediate |
| Xtrackers EUR Overnight Rate Swap ETF | Money market | Eurozone | ETF | Immediate |
| An equity index fund in a robo-advisor funds account | Equity | the fund's region | Index fund | Days |
| A bond index fund in a robo-advisor funds account | Fixed income | the fund's region | Index fund | Days |
| A global equity pension plan | Equity | Global | Pension plan | Restricted |
| A global bond pension plan | Fixed income | Global | Pension plan | Restricted |
| Shares in a startup | Equity | the company's country | Private shares | Illiquid |

**The robo-advisor.** Add a row for every instrument the robo-advisor holds for you, but never its trades: the
monthly automatic purchases and everything else come from the robo-advisor's API.

- *Funds account*: one row per index fund you own, with its real ISIN (shown on the fund's page
  in the robo-advisor). `eodhd_symbol` is optional: EODHD usually lists such funds as `<ISIN>.EUFUND`;
  check with one call. With a symbol, the fund gets about a year of price history; without one,
  it is priced from the robo-advisor's daily snapshot from the first pipeline run on, and valued at cost
  before that.
- *Pension plan*: you own units of the plans themselves (Acciones and Bonos), not the funds they
  invest in, so add one row per plan. Pension plans have no ISIN; use the plan's DGSFP code
  (from its key information document) or the identifier the robo-advisor's API uses. Leave
  `eodhd_symbol` empty: plans are not listed, and their price comes from the robo-advisor's snapshot.
- *Employer pension plan*: the same, but with `instrument_type` set to `Employer pension plan`
  and `employer_share` to the part your employer pays (`50%` when it matches your half). The robo-advisor
  reports each contribution as one amount; the employer's part counts as gain. The test
  `assert_employer_plans_have_a_share` warns, and the daily run fails, while the share is
  missing.

The dbt test `assert_instruments_are_classified` warns about every instrument without a row
here, or without an `asset_class`, leaving out the benchmark. The daily pipeline then fails its
run, so GitHub emails you; the public log shows only how many. To see which, run this from
`dbt/` with the private database's `PG*` variables set, and copy the identifier the robo-advisor uses into
`isin`:

```
dbt show --inline "select isin, instrument_name from {{ ref('dim_instrument') }} where asset_class = 'Unclassified' and not is_benchmark" --limit -1
```

**Private shares.** There is no ISIN, so use a stable made-up ID such as `PRIVATE-ACME`, the same
in both tables. Leave `eodhd_symbol` empty. With no market price, the position is valued at what
you paid.

### Choosing a benchmark

A benchmark is a yardstick: an instrument you do not own, used to ask "would I have done better
just buying this?" Tick `is_benchmark` on its row and give it an `eodhd_symbol`. The pipeline
prices it every day but never counts it as a holding. Its row needs only `isin`, `name`,
`eodhd_symbol` and `is_benchmark`: leave the classification fields empty if you like, the
classification test skips it. The Portfolio analysis page charts your
return next to the benchmark's, both starting from zero on the first day they share in the
selected time window.

Choose one that carries about the same risk as your target allocation, and keep it fixed:
change it only when you deliberately change your strategy. A portfolio of about half stocks and
half bonds and cash compared with a 100% stock index would trail it in good years and beat it in
crashes, both because of risk rather than choices. A single fund with a fixed mix, such as
Vanguard LifeStrategy 40% or 60% Equity, is a fair yardstick that never needs updating.

## Security

### Where secrets live

No secret is stored in the repository. Each one lives in exactly one of these places:

| Place | Holds | Used by |
|---|---|---|
| `.env` on your machine (git-ignored) | Whatever you need locally | Local runs |
| GitHub environment `private` | Robo-advisor token, API URL and platform label; Airtable and EODHD tokens; pipeline database role | [pipeline.yml](../.github/workflows/pipeline.yml) |
| GitHub environment `demo` | Demo database credentials and the EODHD key (shared with `private`; it reads public prices only, so a leak costs quota, not data) | [demo.yml](../.github/workflows/demo.yml) |
| Streamlit app secrets (private app) | Read-only database role, Anthropic key, Auth0 client, allowlist | The private app |
| Streamlit app secrets (demo app) | Demo read-only role, Anthropic key | The public demo |
| GitHub environment `insights` | Read-only role on the private database, Anthropic key, SMTP server, an app password limited to sending, and the owner's address | [monthly-insights.yml](../.github/workflows/monthly-insights.yml) |

GitHub encrypts environment secrets, never shows them again after saving, masks them in logs
and does not pass them to pull requests from forks. The workflows refer to them by name.

### Safeguards in the code

- The monthly insights email logs only "sent" or an error type, never the summary, the
  addresses or any figure. The summary goes only to Anthropic's API and the owner's own
  mailbox. It is sent with an app password limited to SMTP: it can send mail, not read the
  mailbox, and can be revoked on its own. It never runs on the demo.

- `APP_ENV=demo` makes the ingestion refuse to run, and the synthetic generator (which
  truncates the raw tables) refuses to run anywhere else. With `--real-prices` it calls EODHD
  for the demo's public symbols only, and fetches before truncating, so a failed call leaves
  the previous demo data in place.
- Ingestion logs row counts only. HTTP errors are reduced to a status code, plus the Airtable
  table name or the robo-advisor endpoint template, never a URL (the EODHD token travels in it) or an
  account number.
- The app and the assistant use a role that can only `select` from `gold` ([sql/roles.sql](../sql/roles.sql)).
- In the private app, the assistant's conversations are saved in `app.assistant_conversations`
  ([sql/assistant_history.sql](../sql/assistant_history.sql)): the question and answer text,
  filtered by the logged-in email, deleted after 12 months without use. It is the only table
  the app's role can write to. Reopening a conversation reads the database only; the API is
  called when a new question is sent. The demo saves nothing.
- Tool arguments are validated; the one dynamic column name comes from a whitelist.
- Tool results never include `account_id` (for the robo-advisor, the account number) before they are sent
  to the Anthropic API. The dashboards still show it.
- The demo is open to anyone, so the assistant's API spend has four layers of protection:
  an optional access code (`ASSISTANT_ACCESS_CODE`) that strangers don't have; an optional
  cap on questions per day across all visitors (`ASSISTANT_DAILY_LIMIT`), counted per app
  process and so reset when Streamlit restarts the app; a per-session question limit; and
  the Anthropic Console's monthly spend limit on the demo's key, the only hard limit.

### One-time setup

1. **Neon**: create two projects, one private and one for the demo. In each, run the pipeline
   once, then run `sql/roles.sql` with a generated password. In the private project, also run
   `sql/assistant_history.sql` for the assistant's saved conversations.
2. **GitHub**: create the environments `private` and `demo`, add their secrets, and restrict
   `private` to the `main` branch (Settings → Environments → Deployment branches). Enable
   secret scanning push protection.
3. **Airtable**: create a base with the `instruments` and `transactions` tables described in
   [Airtable base](#airtable-base). Put its `app…` ID in the `AIRTABLE_BASE_ID` secret.
4. **Tokens**: give each the least access that works: an Airtable personal access token with
   only the `data.records:read` scope on that one base, and a pipeline database role separate
   from the app's.
5. **Auth0**: create a Regular Web Application with the callback URL
   `https://<private-app>.streamlit.app/oauth2callback`; on its Connections tab leave only
   Username-Password-Authentication on; disable sign-ups on that connection; create your own
   user and verify its email. Put the domain, client ID and secret in the private app's
   `[auth]` secrets ([.streamlit/secrets.toml.example](../.streamlit/secrets.toml.example)).
6. **Streamlit**: the demo runs `app/streamlit_app.py`; the private app runs
   `app/private_app.py` (Community Cloud allows one app per repository, branch and file).
   Community Cloud pulls each merge but reloads only changed files it watches. The repository's
   `src` folder is added to them in [.streamlit/config.toml](../.streamlit/config.toml); if an
   app still runs old code after a merge, change the date in the comment in `requirements.txt`,
   which makes Cloud reinstall and restart both apps.
7. **Anthropic**: set a monthly spend limit on the API key used by the demo.
8. **Monthly email**: at your email provider, create an app password limited to sending
   (SMTP). Create the GitHub environment `insights` (deployment branch `main`) with `PGHOST`,
   `PGDATABASE`, `PGUSER` (`app_reader`), `PGPASSWORD`, `ANTHROPIC_API_KEY`, `SMTP_HOST`,
   `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM` and `MAIL_TO` (the last three your own address).
   `SMTP_PORT` defaults to 465 (SSL); set it as a variable if your provider differs.

### Things to know

- Questions to the assistant, and the tool results it needs to answer them, are sent to the
  Claude API. Only aggregated `gold` data can be reached this way.
- Scheduled workflows in a public repository are paused by GitHub after 60 days without
  repository activity. [keepalive.yml](../.github/workflows/keepalive.yml) re-enables the
  pipeline and demo workflows monthly to prevent this.

## To verify against the live services

- Robo-advisor sell labels: only buys have been seen so far ("suscripción fondos inversión",
  "aportacion a plan de pensiones"). Redemptions and pension payouts are assumed to contain
  "reembolso" or "prestación"; an unrecognised label stops the build at the buy/sell test.
- EODHD free-tier limits and which of your funds it covers; set `EODHD_DAILY_CALL_BUDGET` and
  `EODHD_HISTORY_DAYS` accordingly.
- Current free-tier terms for Neon and Streamlit Community Cloud.
