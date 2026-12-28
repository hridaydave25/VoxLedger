-- Self-checking tests. Run as a superuser after 001 and 002 on a NEW scratch database.
-- Draft revisions count per transaction, so this script commits. Drop the database afterwards.
\set ON_ERROR_STOP on
CREATE FUNCTION u(s text) RETURNS uuid LANGUAGE sql IMMUTABLE AS $$ SELECT lpad(s,32,'0')::uuid $$;

CREATE FUNCTION expect_error(q text, want text, label text) RETURNS text LANGUAGE plpgsql AS $$
BEGIN
  BEGIN EXECUTE q; SET CONSTRAINTS ALL IMMEDIATE;
  EXCEPTION WHEN others THEN
    SET CONSTRAINTS ALL DEFERRED;
    IF position(want in SQLERRM) = 0 THEN RAISE EXCEPTION 'FAIL: % wrong error: %', label, SQLERRM; END IF;
    RETURN 'PASS ' || label || ' -> ' || SQLERRM;
  END;
  RAISE EXCEPTION 'FAIL: % was accepted', label;
END $$;

CREATE FUNCTION ok(cond boolean, label text) RETURNS text LANGUAGE plpgsql AS $$
BEGIN
  IF cond IS NOT TRUE THEN RAISE EXCEPTION 'FAIL: %', label; END IF;
  RETURN 'PASS ' || label;
END $$;

-- Draft of tenant a for customer ca. Lines: n copies of (Lace, qty, metre, price).
CREATE FUNCTION mk(d text, state text, supply text, n int DEFAULT 1, qty numeric DEFAULT 1, price numeric DEFAULT 100)
RETURNS void LANGUAGE sql AS $$
  INSERT INTO invoice_drafts(id,business_id,customer_id,status,supply_type) VALUES (u(d),u('a'),u('ca'),state,supply);
  INSERT INTO invoice_draft_items(business_id,draft_id,line_no,product_name,quantity,unit,unit_price,product_id)
  SELECT u('a'),u(d),g,'Lace',qty,'metre',price,u('f1') FROM generate_series(1,n) g;
$$;
CREATE FUNCTION ver(d text) RETURNS int LANGUAGE sql AS $$ SELECT version FROM invoice_drafts WHERE id = u(d) $$;

-- SQL that inserts invoice n (one line) from draft d. GST follows the 001 rules unless overridden.
CREATE FUNCTION inv(n text, d text, v int, supply text DEFAULT 'INTRA_STATE', qty numeric DEFAULT 1,
                    price numeric DEFAULT 100, rate numeric DEFAULT 5, cust text DEFAULT 'ca',
                    item text DEFAULT 'Lace', product text DEFAULT 'f1',
                    c numeric DEFAULT NULL, s numeric DEFAULT NULL, i numeric DEFAULT NULL)
RETURNS text LANGUAGE plpgsql AS $$
DECLARE sub numeric := round(qty*price,2);
BEGIN
  c := coalesce(c, CASE WHEN supply='INTRA_STATE' THEN round(sub*rate/200,2) ELSE 0 END);
  s := coalesce(s, c);
  i := coalesce(i, CASE WHEN supply='INTER_STATE' THEN round(sub*rate/100,2) ELSE 0 END);
  RETURN format($q$
   INSERT INTO invoices(id,business_id,customer_id,draft_id,draft_version,invoice_number,customer_name,subtotal,tax_total,total,item_count,supply_type)
   VALUES (u(%L),u('a'),u(%L),u(%L),%L,'N-'||%L,'Cust A',%s,%s,%s,1,%L);
   INSERT INTO invoice_items(business_id,invoice_id,line_no,product_id,description,quantity,unit,unit_price,tax_rate,line_subtotal,tax_amount,line_total,cgst_amount,sgst_amount,igst_amount)
   VALUES (u('a'),u(%L),1,u(%L),%L,%s,'metre',%s,%s,%s,%s,%s,%s,%s,%s);
  $q$, n, cust, d, v, n, sub, c+s+i, sub+c+s+i, supply,
       n, product, item, qty, price, rate, sub, c+s+i, sub+c+s+i, c, s, i);
END $$;
-- The controlled transaction: confirm the expected revision, then issue from the new one.
CREATE FUNCTION confirm_sql(d text, expected int) RETURNS text LANGUAGE sql AS $$
  SELECT format($q$UPDATE invoice_drafts SET status='CONFIRMED', version=%s WHERE id=u(%L) AND version=%s;$q$,
                expected+1, d, expected) $$;
CREATE FUNCTION issue(d text, expected int, invoice_sql text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN EXECUTE confirm_sql(d, expected); EXECUTE invoice_sql; END $$;

INSERT INTO businesses(id,external_ref,name,address,gstin) VALUES
 (u('a'),'biz-a','A','Addr A','GSTIN-A'), (u('b'),'biz-b','B','Addr B',NULL);
INSERT INTO customers(id,external_ref,business_id,name,address,gstin,aliases) VALUES
 (u('ca'),'cust-1',u('a'),'Cust A','Market Road','G1','{"A traders","ए ट्रेडर्स"}'),
 (u('c2'),'cust-2',u('a'),'Cust A2',NULL,NULL,'{}'),
 (u('cb'),'cust-1',u('b'),'Cust B',NULL,NULL,'{}');
INSERT INTO products(id,external_ref,business_id,name,unit,unit_price,tax_rate,hsn,aliases) VALUES
 (u('f1'),'prod-1',u('a'),'Lace','metre',100,5,'5804','{lace}');

-- ===== catalogue fields and string IDs =====
SELECT ok((SELECT address='Addr A' AND gstin='GSTIN-A' AND external_ref='biz-a' FROM businesses WHERE id=u('a')), 'business address, gstin and string ID round-trip');
SELECT ok((SELECT address='Market Road' AND gstin='G1' AND aliases[2]='ए ट्रेडर्स' FROM customers WHERE business_id=u('a') AND external_ref='cust-1'), 'customer fields found by string ID');
SELECT ok((SELECT hsn='5804' AND aliases='{lace}' FROM products WHERE business_id=u('a') AND external_ref='prod-1'), 'product hsn and aliases round-trip');
SELECT expect_error($q$INSERT INTO businesses(name) VALUES ('x')$q$, 'address', 'business without an address');
SELECT expect_error($q$INSERT INTO invoice_drafts(business_id,customer_id) VALUES (u('a'),u('cb'))$q$, 'foreign key', 'cross-tenant customer');

-- ===== revisions =====
SELECT mk('d0','INCOMPLETE',NULL,0); SELECT ok(ver('d0')=1, 'new draft with no lines is revision 1');
SELECT mk('d1','INCOMPLETE','INTRA_STATE',1); SELECT ok(ver('d1')=1, 'new draft with one line is revision 1');
SELECT mk('d3','INCOMPLETE','INTRA_STATE',3); SELECT ok(ver('d3')=1, 'new draft with three lines is revision 1');
SELECT expect_error($q$INSERT INTO invoice_drafts(business_id,version) VALUES (u('a'),2)$q$, 'start at revision 1', 'creating at revision 2');
SELECT expect_error($q$INSERT INTO invoice_drafts(id,business_id) VALUES (u('d1'),u('a'))$q$, 'duplicate key', 'creating the same draft twice');

-- one replace(): header compare-and-swap first, then the lines
BEGIN;
UPDATE invoice_drafts SET customer_id=u('c2'), missing_fields='{price}', version=2 WHERE id=u('d3') AND version=1;
DELETE FROM invoice_draft_items WHERE draft_id=u('d3');
INSERT INTO invoice_draft_items(business_id,draft_id,line_no,product_name) VALUES (u('a'),u('d3'),1,'x'),(u('a'),u('d3'),2,'y');
UPDATE invoice_draft_items SET product_name='z' WHERE draft_id=u('d3') AND line_no=2;
UPDATE invoice_drafts SET ambiguities='{which x}' WHERE id=u('d3');
COMMIT;
SELECT ok(ver('d3')=2, 'a replace with many header and line changes adds exactly 1');
UPDATE invoice_drafts SET version=3 WHERE id=u('d3') AND version=2;
SELECT ok(ver('d3')=3, 'a replace with identical content still adds exactly 1');
WITH stale AS (UPDATE invoice_drafts SET version=3, status='CANCELLED' WHERE id=u('d3') AND version=2 RETURNING 1)
SELECT ok(count(*)=0 AND ver('d3')=3, 'a stale replace updates no rows') FROM stale;
SELECT expect_error($q$UPDATE invoice_drafts SET version=5 WHERE id=u('d3')$q$, 'exactly one', 'skipping a revision');
SELECT expect_error($q$UPDATE invoice_drafts SET version=1 WHERE id=u('d3')$q$, 'exactly one', 'lowering the revision');
SELECT expect_error($q$UPDATE invoice_drafts SET version=4 WHERE id=u('d3'); UPDATE invoice_drafts SET version=5 WHERE id=u('d3')$q$, 'one revision per transaction', 'two replaces in one transaction');
UPDATE invoice_draft_items SET product_name='w' WHERE draft_id=u('d3');
SELECT ok(ver('d3')=4, 'a line-only change to two lines adds exactly 1');
UPDATE invoice_drafts SET supply_type='INTER_STATE' WHERE id=u('d3');
SELECT ok(ver('d3')=5, 'a header-only change adds exactly 1');
UPDATE invoice_drafts SET customer_id=customer_id WHERE id=u('d3');
SELECT ok(ver('d3')=5, 'an update that changes nothing keeps the revision');

-- ===== states, supply type, missing fields =====
UPDATE invoice_drafts SET status='PENDING_CONFIRMATION' WHERE id=u('d0');
SELECT ok((SELECT status='PENDING_CONFIRMATION' FROM invoice_drafts WHERE id=u('d0')), 'PENDING_CONFIRMATION is stored');
UPDATE invoice_drafts SET status='CANCELLED' WHERE id=u('d0');
SELECT ok((SELECT status='CANCELLED' FROM invoice_drafts WHERE id=u('d0')), 'CANCELLED is stored');
SELECT ok((SELECT status='INCOMPLETE' FROM invoice_drafts WHERE id=u('d1')), 'INCOMPLETE is stored');
SELECT expect_error($q$UPDATE invoice_drafts SET status='open' WHERE id=u('d1')$q$, 'check constraint', 'old state name');
SELECT expect_error($q$UPDATE invoice_drafts SET supply_type='intra_state' WHERE id=u('d1')$q$, 'check constraint', 'lowercase supply type');
SELECT ok((SELECT missing_fields='{price}' AND ambiguities='{which x}' FROM invoice_drafts WHERE id=u('d3')), 'missing_fields and ambiguities round-trip');

-- ===== decimal precision =====
SELECT mk('e1','PENDING_CONFIRMATION','INTRA_STATE',1,1.234567890123,100);
SELECT mk('e2','PENDING_CONFIRMATION','INTRA_STATE',1,1,99.999);
SELECT ok((SELECT quantity::text='1.234567890123' FROM invoice_draft_items WHERE draft_id=u('e1')), 'draft keeps a 12-decimal quantity exactly');
SELECT ok((SELECT unit_price::text='99.999' FROM invoice_draft_items WHERE draft_id=u('e2')), 'draft keeps a 3-decimal price exactly');
SELECT expect_error(format('SELECT issue(%L,1,%L)','e1',inv('01','e1',2,qty=>1.2346)), 'exceed invoice precision', 'converting a quantity beyond 4 decimals');
SELECT expect_error(format('SELECT issue(%L,1,%L)','e2',inv('01','e2',2,price=>100)), 'exceed invoice precision', 'converting a price beyond 2 decimals');
SELECT expect_error(format('INSERT INTO invoice_draft_items(business_id,draft_id,line_no,quantity) VALUES (u(%L),u(%L),9,%L)','a','d1','NaN'), 'check constraint', 'NaN quantity');

-- ===== confirmation =====
SELECT mk('a5','PENDING_CONFIRMATION','INTRA_STATE',1,1.2345,100);
SELECT expect_error(inv('02','a5',1,qty=>1.2345), 'not CONFIRMED', 'invoicing an unconfirmed draft');
SELECT expect_error(confirm_sql('a5',1), 'must have an invoice', 'confirming without issuing');
SELECT expect_error(confirm_sql('d1',1)||inv('02','d1',2), 'pending confirmation', 'confirming an INCOMPLETE draft');
SELECT expect_error(confirm_sql('d0',3)||inv('02','d0',4), 'cancelled draft', 'confirming a CANCELLED draft');
SELECT expect_error($q$UPDATE invoice_drafts SET status='CONFIRMED', version=2, supply_type='INTER_STATE' WHERE id=u('a5')$q$, 'change nothing else', 'changing content while confirming');
SELECT expect_error($q$UPDATE invoice_draft_items SET unit_price=1 WHERE draft_id=u('a5'); UPDATE invoice_drafts SET status='CONFIRMED' WHERE id=u('a5')$q$, 'change nothing else', 'editing lines then confirming in one transaction');
SELECT expect_error($q$INSERT INTO invoice_drafts(business_id,status) VALUES (u('a'),'CONFIRMED')$q$, 'created CONFIRMED', 'creating a confirmed draft');
SELECT expect_error(confirm_sql('a5',1)||inv('02','a5',1,qty=>1.2345), 'draft changed', 'invoicing the pre-confirmation revision');
SELECT expect_error(confirm_sql('a5',1)||inv('02','a5',2,qty=>1.2345,cust=>'c2'), 'customer does not match', 'invoicing another customer');
SELECT expect_error(confirm_sql('a5',1)||inv('02','a5',2,qty=>1.2345,supply=>'INTER_STATE'), 'supply type does not match', 'invoicing another supply type');
SELECT expect_error(confirm_sql('a5',1)||inv('02','a5',2,qty=>2), 'do not match the approved draft', 'invoicing a different quantity');
SELECT expect_error(confirm_sql('a5',1)||inv('02','a5',2,qty=>1.2345,price=>99), 'do not match the approved draft', 'invoicing a different price');
SELECT expect_error(confirm_sql('a5',1)||inv('02','a5',2,qty=>1.2345,item=>'Silk'), 'do not match the approved draft', 'invoicing a different product name');
SELECT expect_error(confirm_sql('a5',1)||inv('02','a5',2,qty=>1.23451), 'check constraint', 'an invoice quantity beyond 4 decimals');
SELECT expect_error(confirm_sql('a5',1)||inv('02','a5',2,qty=>1.2345,rate=>12,product=>'f1'), 'does not match the catalogue', 'wrong tax rate for a catalogue product');
SELECT expect_error(confirm_sql('a5',1)||inv('02','a5',2,qty=>1.2345,rate=>5.001), 'does not match the catalogue', 'tax rate beyond 2 decimals');
SELECT expect_error(confirm_sql('a5',1)||inv('02','a5',2,qty=>1.2345,c=>3.08,s=>3.08), 'check constraint', 'GST split rounded down');
SELECT ok((SELECT status='PENDING_CONFIRMATION' AND version=1 FROM invoice_drafts WHERE id=u('a5')), 'failed issues leave the draft pending at revision 1');

SELECT expect_error($q$UPDATE invoice_drafts SET status='PENDING_CONFIRMATION' WHERE id=u('d0')$q$, 'cancelled draft', 'reopening after cancellation');
SELECT expect_error($q$INSERT INTO invoice_draft_items(business_id,draft_id,line_no) VALUES (u('a'),u('d0'),1)$q$, 'cancelled draft', 'adding a cancelled line');
SELECT expect_error(confirm_sql('a5',1)||inv('02','a5',2,qty=>1.2345,product=>NULL,rate=>0), 'does not match the catalogue', 'omitting the product to bypass GST');
UPDATE products SET tax_rate=12 WHERE id=u('f1');
SELECT expect_error(confirm_sql('a5',1)||inv('02','a5',2,qty=>1.2345,rate=>12), 'refresh the draft', 'catalogue GST changed after review');
UPDATE products SET tax_rate=5 WHERE id=u('f1');
SELECT issue('a5',1,inv('02','a5',2,qty=>1.2345,product=>'f1'));
SELECT ok((SELECT status='CONFIRMED' AND version=2 FROM invoice_drafts WHERE id=u('a5')), 'confirming adds exactly 1');
SELECT ok((SELECT i.draft_version=2 AND it.quantity=1.2345 AND i.subtotal=123.45 AND it.cgst_amount=3.09 AND it.sgst_amount=3.09 AND i.total=129.63
             FROM invoices i JOIN invoice_items it ON it.invoice_id=i.id WHERE i.id=u('02')), 'invoice uses the confirmed revision; 1.2345 and totals match');
SELECT expect_error($q$UPDATE invoice_drafts SET status='CANCELLED' WHERE id=u('a5')$q$, 'confirmed draft cannot be changed', 'changing a confirmed draft');
SELECT expect_error($q$DELETE FROM invoice_drafts WHERE id=u('a5')$q$, 'confirmed draft cannot be changed', 'deleting a confirmed draft');
SELECT expect_error($q$UPDATE invoice_draft_items SET quantity=9 WHERE draft_id=u('a5')$q$, 'items of a confirmed draft', 'editing a confirmed line');
SELECT expect_error($q$DELETE FROM invoice_draft_items WHERE draft_id=u('a5')$q$, 'items of a confirmed draft', 'deleting a confirmed line');
SELECT expect_error($q$INSERT INTO invoice_draft_items(business_id,draft_id,line_no) VALUES (u('a'),u('a5'),2)$q$, 'items of a confirmed draft', 'adding a confirmed line');
SELECT expect_error(inv('03','a5',2,qty=>1.2345), 'duplicate key', 'a second invoice for one draft');
DELETE FROM invoice_drafts WHERE id=u('d3');
SELECT ok(NOT EXISTS (SELECT 1 FROM invoice_draft_items WHERE draft_id=u('d3')), 'an unconfirmed draft deletes with its lines');

-- ===== GST at 1 rupee =====
SELECT mk('a7','PENDING_CONFIRMATION','INTRA_STATE',1,1,1);
SELECT mk('a8','PENDING_CONFIRMATION','INTER_STATE',1,1,1);
SELECT expect_error(confirm_sql('a7',1)||inv('11','a7',2,price=>1,c=>0,s=>0,i=>0.05), 'cannot carry IGST', 'IGST on an intra-state invoice');
SELECT expect_error(confirm_sql('a8',1)||inv('12','a8',2,'INTER_STATE',price=>1,c=>0.03,s=>0.03,i=>0), 'cannot carry CGST', 'CGST/SGST on an inter-state invoice');
SELECT issue('a7',1,inv('11','a7',2,price=>1));
SELECT issue('a8',1,inv('12','a8',2,'INTER_STATE',price=>1));
SELECT ok((SELECT cgst_amount=0.03 AND sgst_amount=0.03 AND igst_amount=0 AND line_total=1.06 FROM invoice_items WHERE invoice_id=u('11')), '1 rupee intra-state: 0.03 + 0.03, total 1.06');
SELECT ok((SELECT cgst_amount=0 AND sgst_amount=0 AND igst_amount=0.05 AND line_total=1.05 FROM invoice_items WHERE invoice_id=u('12')), '1 rupee inter-state: IGST 0.05, total 1.05');

-- ===== invoices, payments =====
SELECT mk('a9','PENDING_CONFIRMATION','INTRA_STATE',1,10,100);
SELECT issue('a9',1,inv('21','a9',2,qty=>10));
SELECT expect_error(format('INSERT INTO invoices(business_id,customer_id,invoice_number,customer_name,subtotal,tax_total,total,item_count,supply_type) VALUES (u(%L),u(%L),%L,%L,0,0,0,1,%L)','a','ca','x','x','INTRA_STATE'), 'are required', 'invoice without a draft');
SELECT expect_error($q$UPDATE invoices SET total=1, subtotal=1, tax_total=0 WHERE id=u('21')$q$, 'immutable', 'editing issued totals');
SELECT expect_error($q$UPDATE invoice_items SET quantity=1 WHERE invoice_id=u('21')$q$, 'not allowed', 'editing an issued line');
SELECT expect_error($q$INSERT INTO invoice_items(business_id,invoice_id,line_no,product_id,description,quantity,unit,unit_price,tax_rate,line_subtotal,tax_amount,line_total) VALUES (u('a'),u('21'),2,u('f1'),'free',1,'metre',0,5,0,0,0)$q$, 'do not match', 'adding a zero-value line later');
INSERT INTO payments(business_id,invoice_id,amount,method,idempotency_key,paid_at) VALUES (u('a'),u('21'),400,'upi','k1',now());
SELECT ok((SELECT payment_status='partially_paid' AND balance_due=650 FROM invoice_balances WHERE invoice_id=u('21')), 'partial payment');
SELECT expect_error($q$INSERT INTO payments(business_id,invoice_id,amount,method,idempotency_key,paid_at) VALUES (u('a'),u('21'),651,'cash','k2',now())$q$, 'exceeds outstanding', 'overpayment');
SELECT expect_error($q$UPDATE invoices SET status='cancelled', cancelled_at=now() WHERE id=u('21')$q$, 'void the payments', 'cancelling with payments');
SELECT expect_error($q$DELETE FROM payments$q$, 'not allowed', 'deleting a payment');
SELECT expect_error($q$DELETE FROM businesses WHERE id=u('a')$q$, 'foreign key', 'deleting a business with history');
INSERT INTO payments(business_id,invoice_id,amount,method,idempotency_key,paid_at) VALUES (u('a'),u('21'),650,'cash','k3',now());
SELECT ok((SELECT payment_status='paid' AND balance_due=0 FROM invoice_balances WHERE invoice_id=u('21')), 'full payment');

-- ===== cancellation and deliveries =====
INSERT INTO invoice_deliveries(business_id,invoice_id,recipient,status) VALUES (u('a'),u('02'),'p','pending'), (u('a'),u('02'),'s','sent');
UPDATE invoices SET status='cancelled', cancelled_at=now(), cancellation_reason='wrong' WHERE id=u('02');
SELECT ok((SELECT string_agg(recipient||':'||status, ',' ORDER BY recipient)='p:failed,s:sent' FROM invoice_deliveries), 'cancelling stops pending deliveries only');
SELECT expect_error($q$UPDATE invoices SET cancelled_at=now()-interval '1 day' WHERE id=u('02')$q$, 'write-once', 'changing the cancellation time');
SELECT expect_error($q$UPDATE invoices SET cancellation_reason=NULL WHERE id=u('02')$q$, 'write-once', 'clearing the cancellation reason');
SELECT expect_error($q$INSERT INTO invoice_deliveries(business_id,invoice_id,recipient) VALUES (u('a'),u('02'),'x')$q$, 'cancelled invoice', 'new delivery of a cancelled invoice');
SELECT expect_error($q$UPDATE invoice_deliveries SET status='pending' WHERE recipient='p'$q$, 'cancelled invoice', 'requeueing on a cancelled invoice');
UPDATE invoice_deliveries SET status='delivered' WHERE recipient='s';
SELECT ok((SELECT status='delivered' FROM invoice_deliveries WHERE recipient='s'), 'delivery report for a sent message is recorded');

-- ===== row-level security, as a role that owns nothing =====
CREATE ROLE vl_test NOLOGIN;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO vl_test;
SET ROLE vl_test;
SELECT set_config('app.business_id', u('a')::text, false);
SELECT mk('71','PENDING_CONFIRMATION','INTRA_STATE',1,1,100);
SELECT issue('71',1,inv('31','71',2));
SELECT ok((SELECT status='CONFIRMED' AND version=2 FROM invoice_drafts WHERE id=u('71')), 'restricted role can create, confirm and issue');
SELECT set_config('app.business_id', u('b')::text, false);
SELECT ok((SELECT count(*)=0 FROM invoice_balances) AND (SELECT count(*)=0 FROM invoice_drafts), 'tenant B sees no A invoices or drafts');
SELECT ok((SELECT count(*)=1 FROM customers), 'tenant B sees only its customer');
SELECT expect_error($q$INSERT INTO invoice_drafts(business_id) VALUES (u('a'))$q$, 'row-level security', 'tenant B writing a tenant A draft');
RESET ROLE;
DROP OWNED BY vl_test;
DROP ROLE vl_test;

SELECT ok((SELECT seller_address='Addr A' AND seller_gstin='GSTIN-A' AND customer_gstin='G1' AND hsn='5804'
  FROM invoices JOIN invoice_items ON invoice_items.invoice_id=invoices.id WHERE invoices.id=u('02')), 'PDF snapshot fields');
