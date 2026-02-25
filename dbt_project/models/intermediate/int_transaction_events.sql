-- int_transaction_events.sql
-- Intermediate layer: add business logic flags per transaction.
-- Downstream mart models aggregate these flags.

WITH stg AS (
    SELECT * FROM {{ ref('stg_transactions') }}
)

SELECT
    *,

    -- Success: money was captured
    (status = 'Captured')                    AS is_success,

    -- Authorized but not yet settled
    (status = 'Authorized')                  AS is_authorized,

    -- Declined by bank or processor
    (status = 'Declined')                    AS is_declined,

    -- Technical failure (timeout, outage, misconfiguration)
    (status = 'Failed')                      AS is_failed,

    -- Attempted = any status that went beyond Created/Pending
    (status IN ('Authorized', 'Captured', 'Declined', 'Failed'))  AS is_attempted,

    -- Drop = attempted but NOT successful
    (status IN ('Declined', 'Failed'))       AS is_drop,

    -- Approval = authorized or captured (bank said yes)
    (status IN ('Authorized', 'Captured'))   AS is_approved

FROM stg
