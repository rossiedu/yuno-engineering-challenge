-- mart_psp_performance.sql
-- Aggregates approval/decline/failure metrics per PSP × country × week.
-- Used for PSP comparison charts and anomaly detection.

WITH events AS (
    SELECT * FROM {{ ref('int_transaction_events') }}
    WHERE is_attempted
),

weekly AS (
    SELECT
        tx_week,
        psp,
        country,
        payment_method,

        COUNT(*)                                      AS total_attempts,
        SUM(is_success::INT)                          AS success_count,
        SUM(is_authorized::INT)                       AS authorized_count,
        SUM(is_approved::INT)                         AS approved_count,
        SUM(is_declined::INT)                         AS decline_count,
        SUM(is_failed::INT)                           AS fail_count,
        SUM(is_drop::INT)                             AS drop_count,

        ROUND(100.0 * SUM(is_success::INT)  / COUNT(*), 2)   AS conversion_rate,
        ROUND(100.0 * SUM(is_approved::INT) / COUNT(*), 2)   AS approval_rate,
        ROUND(100.0 * SUM(is_declined::INT) / COUNT(*), 2)   AS decline_rate,
        ROUND(100.0 * SUM(is_failed::INT)   / COUNT(*), 2)   AS failure_rate,
        ROUND(100.0 * SUM(is_drop::INT)     / COUNT(*), 2)   AS drop_rate,

        SUM(amount)                                   AS total_amount,
        AVG(amount)                                   AS avg_amount

    FROM events
    GROUP BY 1, 2, 3, 4
)

SELECT * FROM weekly
ORDER BY tx_week, psp, country, payment_method
