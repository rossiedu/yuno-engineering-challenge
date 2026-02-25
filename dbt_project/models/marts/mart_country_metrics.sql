-- mart_country_metrics.sql
-- Daily conversion rate trend per country.
-- Used for the overview conversion rate chart.

WITH events AS (
    SELECT * FROM {{ ref('int_transaction_events') }}
    WHERE is_attempted
),

daily AS (
    SELECT
        tx_date,
        country,
        currency,

        COUNT(*)                                      AS total_attempts,
        SUM(is_success::INT)                          AS success_count,
        SUM(is_drop::INT)                             AS drop_count,
        SUM(is_declined::INT)                         AS decline_count,
        SUM(is_failed::INT)                           AS fail_count,

        ROUND(100.0 * SUM(is_success::INT) / COUNT(*), 2)    AS conversion_rate,
        ROUND(100.0 * SUM(is_declined::INT) / COUNT(*), 2)   AS decline_rate,
        ROUND(100.0 * SUM(is_failed::INT)   / COUNT(*), 2)   AS failure_rate,

        SUM(amount)                                   AS total_amount,
        SUM(is_success::INT * amount)                 AS captured_amount

    FROM events
    GROUP BY 1, 2, 3
)

SELECT * FROM daily
ORDER BY tx_date, country
