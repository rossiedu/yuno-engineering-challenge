-- mart_payment_method_metrics.sql
-- Weekly approval rate per payment method × PSP × country.
-- Used to detect PIX/PSP-Alpha declining trend and method-level underperformance.

WITH events AS (
    SELECT * FROM {{ ref('int_transaction_events') }}
    WHERE is_attempted
),

weekly AS (
    SELECT
        tx_week,
        payment_method,
        psp,
        country,

        COUNT(*)                                      AS total_attempts,
        SUM(is_approved::INT)                         AS approved_count,
        SUM(is_success::INT)                          AS success_count,
        SUM(is_declined::INT)                         AS decline_count,
        SUM(is_failed::INT)                           AS fail_count,

        ROUND(100.0 * SUM(is_approved::INT) / COUNT(*), 2)   AS approval_rate,
        ROUND(100.0 * SUM(is_success::INT)  / COUNT(*), 2)   AS conversion_rate,
        ROUND(100.0 * SUM(is_declined::INT) / COUNT(*), 2)   AS decline_rate

    FROM events
    GROUP BY 1, 2, 3, 4
)

SELECT * FROM weekly
ORDER BY tx_week, payment_method, psp, country
