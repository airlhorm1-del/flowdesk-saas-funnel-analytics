-- Retention must be between 0 and 100%, and a cohort can't have more active customers than it started with.
select *
from {{ ref('fct_retention_cohorts') }}
where retention_pct < 0
   or retention_pct > 100
   or customers_active > cohort_customers