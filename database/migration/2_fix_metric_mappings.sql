-- Migration 2: Fix metric mappings
-- HISTORICAL, already applied. Do not use it to change formulas: they now live in
-- config/metrics.yaml and are applied with `python -m scripts.apply_metrics`.
-- Issue 1: 100.x heads are categorized as EQUITY/Share Capital but are actually ASSET/Investments
-- Issue 2: Total Investments metric is completely unmapped
-- Issue 3: Share Capital metric incorrectly includes 100.x heads

BEGIN TRANSACTION;

-- Step 1: Reclassify 100.x Investment heads from EQUITY to ASSET
UPDATE DIM_ACCOUNT_HEAD
SET financial_category = 'ASSET',
    financial_subcategory = 'Investments'
WHERE head_code LIKE '100.%' OR head_code = '100';

PRINT 'Step 1: Reclassified 100.x heads as ASSET/Investments';

-- Step 2: Remove 100.x from Share Capital metric mapping
DELETE mma FROM MAP_METRIC_ACCOUNT mma
INNER JOIN DIM_METRIC_GROUP mg ON mma.metric_group_id = mg.metric_group_id
INNER JOIN DIM_ACCOUNT_HEAD ah ON mma.account_head_id = ah.account_head_id
WHERE mg.metric_name = 'Share Capital' AND ah.head_code LIKE '100.%';

PRINT 'Step 2: Removed 100.x from Share Capital';

-- Step 3: Remove 100.x from Total Equity metric mapping
DELETE mma FROM MAP_METRIC_ACCOUNT mma
INNER JOIN DIM_METRIC_GROUP mg ON mma.metric_group_id = mg.metric_group_id
INNER JOIN DIM_ACCOUNT_HEAD ah ON mma.account_head_id = ah.account_head_id
WHERE mg.metric_name = 'Total Equity' AND ah.head_code LIKE '100.%';

PRINT 'Step 3: Removed 100.x from Total Equity';

-- Step 4: Map Total Investments to 100.x leaf heads
INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
SELECT 
    mg.metric_group_id,
    ah.account_head_id,
    1
FROM DIM_METRIC_GROUP mg
CROSS JOIN DIM_ACCOUNT_HEAD ah
WHERE mg.metric_name = 'Total Investments'
  AND ah.head_code LIKE '100.%'
  AND ah.is_leaf = 1
  AND NOT EXISTS (
      SELECT 1 FROM MAP_METRIC_ACCOUNT x 
      WHERE x.metric_group_id = mg.metric_group_id 
        AND x.account_head_id = ah.account_head_id
  );

PRINT 'Step 4: Mapped Total Investments to 100.x heads';

-- Step 5: Add 100.x to Total Assets (investments are assets)
INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
SELECT 
    mg.metric_group_id,
    ah.account_head_id,
    1
FROM DIM_METRIC_GROUP mg
CROSS JOIN DIM_ACCOUNT_HEAD ah
WHERE mg.metric_name = 'Total Assets'
  AND ah.head_code LIKE '100.%'
  AND ah.is_leaf = 1
  AND NOT EXISTS (
      SELECT 1 FROM MAP_METRIC_ACCOUNT x 
      WHERE x.metric_group_id = mg.metric_group_id 
        AND x.account_head_id = ah.account_head_id
  );

PRINT 'Step 5: Added 100.x to Total Assets';

COMMIT TRANSACTION;

-- Verification
SELECT mg.metric_name, COUNT(*) as head_count
FROM MAP_METRIC_ACCOUNT mma
JOIN DIM_METRIC_GROUP mg ON mma.metric_group_id = mg.metric_group_id
GROUP BY mg.metric_name
ORDER BY mg.metric_name;
