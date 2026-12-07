"""Reporting currency for the whole project: US dollars.

The UCI source prices are in pounds sterling. Every price is converted ONCE, at the start of the dbt
pipeline (stg_transactions_flagged.unit_price = raw Price x var('usd_per_gbp')), so every model,
table, chart and check downstream is in US dollars. Decided by Larry, 7 Dec 2026.

Rate: one fixed rate for the whole Dec 2009 - Dec 2011 period, the mean of the 2010 and 2011 annual
averages of FRED series AEXUSUK (U.S. dollars to one U.K. pound sterling: 1.5452 and 1.6043).
Segment cutoffs were set in pounds (£300 / £1,000 / £2,000) and are converted at the same rate
($472.50 / $1,575 / $3,150), so segment membership does not change.
Keep this value equal to usd_per_gbp in dbt/dbt_project.yml (validation/independent_checks.py checks it).
"""
USD_PER_GBP = 1.575
