-- mart_time_series.sql
-- Failure and decline rates by hour-of-day and day-of-week.
-- Used to surface the 8-10pm failure spike pattern.
-- Also provides a daily overview for the trend line.

WITH events AS (
    SELECT * FROM {{ ref('int_transaction_events') }}
    WHERE is_attempted
),

-- Hourly aggregation across all dimensions
hourly AS (
    SELECT
        hour_of_day,
        day_of_week,
        psp,
        country,

        COUNT(*)                                      AS total_attempts,
        SUM(is_failed::INT)                           AS fail_count,
        SUM(is_declined::INT)                         AS decline_count,
        SUM(is_drop::INT)                             AS drop_count,
        SUM(is_success::INT)                          AS success_count,

        ROUND(100.0 * SUM(is_failed::INT)   / COUNT(*), 2)  AS failure_rate,
        ROUND(100.0 * SUM(is_declined::INT) / COUNT(*), 2)  AS decline_rate,
        ROUND(100.0 * SUM(is_drop::INT)     / COUNT(*), 2)  AS drop_rate,
        ROUND(100.0 * SUM(is_success::INT)  / COUNT(*), 2)  AS conversion_rate

    FROM events
    GROUP BY 1, 2, 3, 4
)

SELECT * FROM hourly
ORDER BY hour_of_day, day_of_week, psp, country
