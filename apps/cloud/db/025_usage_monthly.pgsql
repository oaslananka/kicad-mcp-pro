-- Durable per-account monthly call counters.
-- Like usage_tool_calls, these are observations only: no quota, allowance,
-- entitlement or limit is stored here. The counters outlive the 365-day
-- pruning of individual call rows, so long-term totals stay exact.

CREATE TABLE IF NOT EXISTS usage_monthly (
  owner_sub text NOT NULL CHECK (length(owner_sub) <= 256),
  period date NOT NULL CHECK (period = date_trunc('month', period)::date),
  calls bigint NOT NULL DEFAULT 0 CHECK (calls >= 0),
  success bigint NOT NULL DEFAULT 0 CHECK (success >= 0),
  denied bigint NOT NULL DEFAULT 0 CHECK (denied >= 0),
  error bigint NOT NULL DEFAULT 0 CHECK (error >= 0),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (owner_sub, period),
  CHECK (calls = success + denied + error)
);

-- Roll up everything already observed, using UTC calendar months.
INSERT INTO usage_monthly(owner_sub, period, calls, success, denied, error)
SELECT owner_sub,
       date_trunc('month', occurred_at AT TIME ZONE 'UTC')::date,
       count(*),
       count(*) FILTER (WHERE status = 'success'),
       count(*) FILTER (WHERE status = 'denied'),
       count(*) FILTER (WHERE status = 'error')
FROM usage_tool_calls
GROUP BY 1, 2
ON CONFLICT (owner_sub, period) DO NOTHING;
