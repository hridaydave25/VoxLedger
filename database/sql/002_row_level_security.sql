-- Optional second layer of tenant isolation. Run after 001.
-- The application must connect as a role that is NOT a superuser and lacks BYPASSRLS,
-- and set the tenant inside each transaction:
--   SELECT set_config('app.business_id', '<uuid>', true);
-- With no tenant set, no rows are visible.
BEGIN;
DO $$
DECLARE t text; col text;
BEGIN
  FOREACH t IN ARRAY ARRAY['businesses','customers','products','conversations','messages',
      'invoice_drafts','invoice_draft_items','invoices','invoice_items','payments',
      'invoice_deliveries','ai_extraction_records'] LOOP
    col := CASE WHEN t = 'businesses' THEN 'id' ELSE 'business_id' END;
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format($p$CREATE POLICY tenant ON %I
        USING (%I = nullif(current_setting('app.business_id', true), '')::uuid)
        WITH CHECK (%I = nullif(current_setting('app.business_id', true), '')::uuid)$p$, t, col, col);
  END LOOP;
END $$;
COMMIT;
