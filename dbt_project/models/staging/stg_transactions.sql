-- stg_transactions.sql
-- Staging layer: cast types, rename, add time dimensions.
-- No business logic here — just clean, typed records.

WITH source AS (
    SELECT * FROM {{ source('raw', 'transactions') }}
),

cleaned AS (
    SELECT
        transaction_id,
        CAST(created_at AS TIMESTAMP)          AS created_at,
        country,
        psp,
        payment_method,
        status,
        CAST(amount AS DOUBLE)                 AS amount,
        currency,
        customer_id,
        NULLIF(TRIM(error_code), '')           AS error_code,

        -- Time dimensions
        DATE_TRUNC('day',  CAST(created_at AS TIMESTAMP))  AS tx_date,
        DATE_TRUNC('week', CAST(created_at AS TIMESTAMP))  AS tx_week,
        EXTRACT('hour'    FROM CAST(created_at AS TIMESTAMP))::INT AS hour_of_day,
        EXTRACT('dow'     FROM CAST(created_at AS TIMESTAMP))::INT AS day_of_week,
        -- day_of_week: 0 = Sunday … 6 = Saturday

        EXTRACT('month'   FROM CAST(created_at AS TIMESTAMP))::INT AS month_num,
        EXTRACT('year'    FROM CAST(created_at AS TIMESTAMP))::INT AS year_num

    FROM source
)

SELECT * FROM cleaned
