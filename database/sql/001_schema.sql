-- VoxLedger proposed schema (PostgreSQL 15+). Not part of Phase 1.
-- Run once on an empty database: psql -v ON_ERROR_STOP=1 -f 001_schema.sql
BEGIN;

CREATE TABLE businesses (
    id            uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    external_ref  text        NOT NULL DEFAULT gen_random_uuid()::text UNIQUE,
    name          text        NOT NULL CHECK (btrim(name) <> ''),
    address       text        NOT NULL CHECK (btrim(address) <> ''),
    gstin         text,
    phone         text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    deleted_at    timestamptz
);
COMMENT ON TABLE businesses IS 'Tenant root. Archived with deleted_at, not deleted.';
COMMENT ON COLUMN businesses.external_ref IS 'String ID used by the current mock data, if any';

CREATE TABLE customers (
    id            uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id   uuid        NOT NULL REFERENCES businesses(id) ON DELETE RESTRICT,
    external_ref  text        NOT NULL DEFAULT gen_random_uuid()::text,
    name          text        NOT NULL CHECK (btrim(name) <> ''),
    address       text,
    gstin         text,
    aliases       text[]      NOT NULL DEFAULT '{}',
    phone         text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    deleted_at    timestamptz,
    UNIQUE (business_id, id),
    UNIQUE (business_id, external_ref)
);
COMMENT ON TABLE customers IS 'A business''s buyers. Names and phones are deliberately not unique.';
CREATE INDEX customers_name_idx  ON customers (business_id, lower(name)) WHERE deleted_at IS NULL;
CREATE INDEX customers_phone_idx ON customers (business_id, phone);

CREATE TABLE products (
    id            uuid          PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id   uuid          NOT NULL REFERENCES businesses(id) ON DELETE RESTRICT,
    external_ref  text        NOT NULL DEFAULT gen_random_uuid()::text,
    sku           text,
    name          text          NOT NULL CHECK (btrim(name) <> ''),
    unit          text          NOT NULL,
    hsn           text,
    aliases       text[]        NOT NULL DEFAULT '{}',
    unit_price    numeric(14,2) CHECK (unit_price >= 0),
    tax_rate      numeric(5,2)  CHECK (tax_rate BETWEEN 0 AND 100),
    created_at    timestamptz   NOT NULL DEFAULT now(),
    updated_at    timestamptz   NOT NULL DEFAULT now(),
    deleted_at    timestamptz,
    UNIQUE (business_id, id),
    UNIQUE (business_id, external_ref)
);
COMMENT ON TABLE products IS 'Current catalogue. Invoice items keep their own copies of values.';
CREATE UNIQUE INDEX products_sku_uq ON products (business_id, sku) WHERE sku IS NOT NULL;
CREATE INDEX products_name_idx ON products (business_id, lower(name)) WHERE deleted_at IS NULL;

CREATE TABLE conversations (
    id                uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id       uuid        NOT NULL REFERENCES businesses(id) ON DELETE RESTRICT,
    customer_id       uuid,
    participant_phone text        NOT NULL,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    UNIQUE (business_id, participant_phone),
    FOREIGN KEY (business_id, customer_id) REFERENCES customers (business_id, id)
);
COMMENT ON TABLE conversations IS 'One WhatsApp thread per business and participant phone.';
CREATE INDEX conversations_customer_idx ON conversations (business_id, customer_id);

CREATE TABLE messages (
    id                  uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id         uuid        NOT NULL,
    conversation_id     uuid        NOT NULL,
    whatsapp_message_id text,
    direction           text        NOT NULL CHECK (direction IN ('inbound','outbound')),
    sender_phone        text        NOT NULL,
    message_type        text        NOT NULL CHECK (message_type IN ('text','audio','image','document','other')),
    body                text,
    media_ref           text,
    transcription       text,
    language_code       text,
    sent_at             timestamptz NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    UNIQUE (business_id, whatsapp_message_id),
    FOREIGN KEY (business_id, conversation_id) REFERENCES conversations (business_id, id)
);
COMMENT ON COLUMN messages.whatsapp_message_id IS 'Unique per business so webhook retries are not stored twice';
CREATE INDEX messages_thread_idx ON messages (business_id, conversation_id, sent_at);

CREATE TABLE invoice_drafts (
    id              uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id     uuid        NOT NULL REFERENCES businesses(id) ON DELETE RESTRICT,
    external_ref    text,
    customer_id     uuid,
    conversation_id uuid,
    supply_type     text        CHECK (supply_type IN ('INTRA_STATE','INTER_STATE')),
    status          text        NOT NULL DEFAULT 'INCOMPLETE'
                    CHECK (status IN ('INCOMPLETE','PENDING_CONFIRMATION','CONFIRMED','CANCELLED')),
    missing_fields  text[]      NOT NULL DEFAULT '{}',
    ambiguities     text[]      NOT NULL DEFAULT '{}',
    version         integer     NOT NULL DEFAULT 1 CHECK (version > 0),
    write_xid       xid8        NOT NULL DEFAULT pg_current_xact_id(),
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    UNIQUE (business_id, external_ref),
    FOREIGN KEY (business_id, customer_id) REFERENCES customers (business_id, id),
    FOREIGN KEY (business_id, conversation_id) REFERENCES conversations (business_id, id)
);
COMMENT ON TABLE invoice_drafts IS 'Editable and possibly incomplete. Not a financial record.';
COMMENT ON COLUMN invoice_drafts.version IS 'InvoiceDraft.revision';
COMMENT ON COLUMN invoice_drafts.status IS 'InvoiceDraft.state';
COMMENT ON COLUMN invoice_drafts.write_xid IS 'Transaction that last changed the revision. Internal.';
CREATE INDEX invoice_drafts_open_idx ON invoice_drafts (business_id, updated_at DESC)
    WHERE status IN ('INCOMPLETE','PENDING_CONFIRMATION');
CREATE INDEX invoice_drafts_customer_idx ON invoice_drafts (business_id, customer_id);

CREATE TABLE invoice_draft_items (
    id           uuid    PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id  uuid    NOT NULL,
    draft_id     uuid    NOT NULL,
    line_no      integer NOT NULL CHECK (line_no > 0),
    product_id   uuid,
    tax_rate     numeric CHECK (tax_rate BETWEEN 0 AND 100 AND tax_rate = round(tax_rate, 2)),
    hsn          text,
    FOREIGN KEY (business_id, product_id) REFERENCES products (business_id, id),
    product_name text,
    quantity     numeric CHECK (quantity > 0 AND quantity < 'Infinity'),
    unit         text,
    unit_price   numeric CHECK (unit_price >= 0 AND unit_price < 'Infinity'),
    UNIQUE (business_id, draft_id, line_no),
    FOREIGN KEY (business_id, draft_id) REFERENCES invoice_drafts (business_id, id) ON DELETE CASCADE
);
COMMENT ON TABLE invoice_draft_items IS 'ExtractedItem, in list order. Exact decimals, never rounded.';

CREATE TABLE invoices (
    id                  uuid          PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id         uuid          NOT NULL REFERENCES businesses(id) ON DELETE RESTRICT,
    customer_id         uuid          NOT NULL,
    draft_id            uuid          NOT NULL,
    draft_version       integer       NOT NULL,
    supply_type         text          NOT NULL CHECK (supply_type IN ('INTRA_STATE','INTER_STATE')),
    invoice_number      text          NOT NULL,
    seller_name         text NOT NULL,
    seller_address      text NOT NULL,
    seller_gstin        text,
    customer_address    text,
    customer_gstin      text,
    customer_name       text          NOT NULL,
    status              text          NOT NULL DEFAULT 'issued' CHECK (status IN ('issued','cancelled')),
    currency            char(3)       NOT NULL DEFAULT 'INR' CHECK (currency = 'INR'),
    issue_date          date          NOT NULL DEFAULT ((now() AT TIME ZONE 'Asia/Kolkata')::date),
    due_date            date,
    subtotal            numeric(14,2) NOT NULL CHECK (subtotal >= 0),
    tax_total           numeric(14,2) NOT NULL CHECK (tax_total >= 0),
    total               numeric(14,2) NOT NULL CHECK (total >= 0),
    item_count          integer       NOT NULL CHECK (item_count > 0),
    cancelled_at        timestamptz,
    cancellation_reason text,
    created_at          timestamptz   NOT NULL DEFAULT now(),
    updated_at          timestamptz   NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    UNIQUE (business_id, invoice_number),
    UNIQUE (business_id, draft_id),
    CHECK (total = subtotal + tax_total),
    CHECK (due_date >= issue_date),
    CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL)),
    FOREIGN KEY (business_id, customer_id) REFERENCES customers (business_id, id),
    FOREIGN KEY (business_id, draft_id) REFERENCES invoice_drafts (business_id, id)
);
COMMENT ON TABLE invoices IS 'Issued documents. Financial fields are immutable; correct by cancelling and reissuing.';
COMMENT ON COLUMN invoices.draft_id IS 'Unique, so one draft cannot become two invoices';
COMMENT ON COLUMN invoices.draft_version IS 'Draft version the user approved';
CREATE INDEX invoices_customer_idx ON invoices (business_id, customer_id, issue_date DESC);
CREATE INDEX invoices_date_idx     ON invoices (business_id, issue_date DESC);

CREATE TABLE invoice_items (
    id            uuid          PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id   uuid          NOT NULL,
    invoice_id    uuid          NOT NULL,
    line_no       integer       NOT NULL CHECK (line_no > 0),
    product_id    uuid NOT NULL,
    hsn           text,
    description   text          NOT NULL,
    quantity      numeric       NOT NULL CHECK (quantity > 0 AND quantity < 10000000000 AND quantity = round(quantity, 4)),
    unit          text          NOT NULL,
    unit_price    numeric       NOT NULL CHECK (unit_price >= 0 AND unit_price < 1000000000000 AND unit_price = round(unit_price, 2)),
    tax_rate      numeric       NOT NULL CHECK (tax_rate BETWEEN 0 AND 100 AND tax_rate = round(tax_rate, 2)),
    line_subtotal numeric(14,2) NOT NULL,
    cgst_amount   numeric(14,2) NOT NULL DEFAULT 0,
    sgst_amount   numeric(14,2) NOT NULL DEFAULT 0,
    igst_amount   numeric(14,2) NOT NULL DEFAULT 0,
    tax_amount    numeric(14,2) NOT NULL,
    line_total    numeric(14,2) NOT NULL,
    UNIQUE (business_id, invoice_id, line_no),
    CHECK (line_subtotal = round(quantity * unit_price, 2)),
    -- CGST and SGST are each rounded half-up on their own; IGST is rounded once.
    CHECK ((igst_amount = 0
            AND cgst_amount = round(line_subtotal * tax_rate / 200, 2)
            AND sgst_amount = cgst_amount)
        OR (cgst_amount = 0 AND sgst_amount = 0
            AND igst_amount = round(line_subtotal * tax_rate / 100, 2))),
    CHECK (tax_amount = cgst_amount + sgst_amount + igst_amount),
    CHECK (line_total = line_subtotal + tax_amount),
    FOREIGN KEY (business_id, invoice_id) REFERENCES invoices (business_id, id),
    FOREIGN KEY (business_id, product_id) REFERENCES products (business_id, id)
);
COMMENT ON TABLE invoice_items IS 'Historical snapshot of each line. Never updated or deleted.';
CREATE INDEX invoice_items_product_idx ON invoice_items (business_id, product_id);

CREATE TABLE payments (
    id              uuid          PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id     uuid          NOT NULL,
    invoice_id      uuid          NOT NULL,
    amount          numeric(14,2) NOT NULL CHECK (amount > 0),
    method          text          NOT NULL CHECK (method IN ('cash','upi','bank_transfer','cheque','other')),
    reference       text,
    idempotency_key text          NOT NULL,
    status          text          NOT NULL DEFAULT 'recorded' CHECK (status IN ('recorded','voided')),
    paid_at         timestamptz   NOT NULL,
    voided_at       timestamptz,
    void_reason     text,
    created_at      timestamptz   NOT NULL DEFAULT now(),
    UNIQUE (business_id, idempotency_key),
    CHECK ((status = 'voided') = (voided_at IS NOT NULL)),
    FOREIGN KEY (business_id, invoice_id) REFERENCES invoices (business_id, id)
);
COMMENT ON TABLE payments IS 'Append-only ledger. A mistake is voided, never deleted.';
CREATE INDEX payments_invoice_idx ON payments (business_id, invoice_id);

CREATE TABLE invoice_deliveries (
    id                  uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id         uuid        NOT NULL,
    invoice_id          uuid        NOT NULL,
    channel             text        NOT NULL DEFAULT 'whatsapp' CHECK (channel IN ('whatsapp','email')),
    recipient           text        NOT NULL,
    status              text        NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sent','delivered','read','failed')),
    provider_message_id text,
    error_detail        text,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, provider_message_id),
    FOREIGN KEY (business_id, invoice_id) REFERENCES invoices (business_id, id)
);
COMMENT ON TABLE invoice_deliveries IS 'One row per send attempt.';
CREATE INDEX invoice_deliveries_invoice_idx ON invoice_deliveries (business_id, invoice_id);
CREATE INDEX invoice_deliveries_pending_idx ON invoice_deliveries (created_at) WHERE status = 'pending';

CREATE TABLE ai_extraction_records (
    id                uuid         PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id       uuid         NOT NULL,
    message_id        uuid         NOT NULL,
    draft_id          uuid,
    model_name        text         NOT NULL,
    schema_version    text         NOT NULL,
    extracted_data    jsonb        NOT NULL CHECK (jsonb_typeof(extracted_data) = 'object'),
    confidence        numeric(5,4) CHECK (confidence BETWEEN 0 AND 1),
    validation_status text         NOT NULL DEFAULT 'pending' CHECK (validation_status IN ('pending','passed','failed')),
    validation_errors jsonb,
    created_at        timestamptz  NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, message_id) REFERENCES messages (business_id, id),
    FOREIGN KEY (business_id, draft_id) REFERENCES invoice_drafts (business_id, id) ON DELETE RESTRICT
);
COMMENT ON TABLE ai_extraction_records IS 'Audit of AI output. Never a source for invoice totals without deterministic validation.';
CREATE INDEX ai_extraction_message_idx ON ai_extraction_records (business_id, message_id);
CREATE INDEX ai_extraction_draft_idx   ON ai_extraction_records (business_id, draft_id);

-- ---------- integrity triggers ----------
CREATE FUNCTION touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['businesses','customers','products','conversations',
                           'invoice_drafts','invoices','invoice_deliveries'] LOOP
    EXECUTE format('CREATE TRIGGER touch BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION touch_updated_at()', t);
  END LOOP;
END $$;

CREATE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION '% on % is not allowed', TG_OP, TG_TABLE_NAME; END $$;

CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON invoice_items FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER no_delete BEFORE DELETE ON invoices FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER no_delete BEFORE DELETE ON payments FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE FUNCTION check_item_supply_type() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE kind text; catalogue_rate numeric;
BEGIN
  SELECT tax_rate INTO catalogue_rate FROM products
   WHERE id = NEW.product_id AND business_id = NEW.business_id;
  IF catalogue_rate IS DISTINCT FROM NEW.tax_rate THEN
    RAISE EXCEPTION 'tax rate does not match the catalogue';
  END IF;
  SELECT di.hsn INTO NEW.hsn FROM invoices inv
    JOIN invoice_draft_items di ON di.draft_id = inv.draft_id AND di.line_no = NEW.line_no
    WHERE inv.id = NEW.invoice_id;
  SELECT supply_type INTO kind FROM invoices
   WHERE id = NEW.invoice_id AND business_id = NEW.business_id;
  IF kind = 'INTRA_STATE' AND NEW.igst_amount <> 0 THEN
    RAISE EXCEPTION 'an intra-state line cannot carry IGST';
  END IF;
  IF kind = 'INTER_STATE' AND (NEW.cgst_amount <> 0 OR NEW.sgst_amount <> 0) THEN
    RAISE EXCEPTION 'an inter-state line cannot carry CGST or SGST';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER supply_type BEFORE INSERT ON invoice_items
  FOR EACH ROW EXECUTE FUNCTION check_item_supply_type();

CREATE FUNCTION guard_invoice_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (to_jsonb(NEW) - ARRAY['status','cancelled_at','cancellation_reason','updated_at','due_date'])
     IS DISTINCT FROM
     (to_jsonb(OLD) - ARRAY['status','cancelled_at','cancellation_reason','updated_at','due_date']) THEN
    RAISE EXCEPTION 'issued invoice fields are immutable';
  END IF;
  IF OLD.status = 'cancelled' AND NEW.status <> 'cancelled' THEN
    RAISE EXCEPTION 'a cancelled invoice cannot be reopened';
  END IF;
  IF OLD.status = 'cancelled' AND (NEW.cancelled_at IS DISTINCT FROM OLD.cancelled_at
       OR NEW.cancellation_reason IS DISTINCT FROM OLD.cancellation_reason) THEN
    RAISE EXCEPTION 'cancellation details are write-once';
  END IF;
  IF NEW.status = 'cancelled' AND EXISTS (SELECT 1 FROM payments
       WHERE invoice_id = OLD.id AND status = 'recorded') THEN
    RAISE EXCEPTION 'void the payments before cancelling the invoice';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER guard BEFORE UPDATE ON invoices FOR EACH ROW EXECUTE FUNCTION guard_invoice_update();

-- Checked at COMMIT, so header and items can be inserted in one transaction.
CREATE FUNCTION check_invoice_totals() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target uuid; ok boolean;
BEGIN
  IF TG_TABLE_NAME = 'invoices' THEN target := NEW.id; ELSE target := NEW.invoice_id; END IF;
  SELECT count(it.id) = i.item_count AND i.subtotal = sum(it.line_subtotal) AND i.tax_total = sum(it.tax_amount)
    INTO ok
    FROM invoices i LEFT JOIN invoice_items it ON it.invoice_id = i.id
   WHERE i.id = target GROUP BY i.id;
  IF ok IS NOT TRUE THEN
    RAISE EXCEPTION 'invoice % totals do not match its items', target;
  END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER totals AFTER INSERT ON invoices
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_invoice_totals();
CREATE CONSTRAINT TRIGGER totals AFTER INSERT ON invoice_items
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_invoice_totals();

-- Locks the invoice row so two concurrent payments cannot overpay it.
CREATE FUNCTION guard_payment() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE inv invoices%ROWTYPE; paid numeric(14,2);
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF OLD.status <> 'recorded' OR NEW.status <> 'voided'
       OR (to_jsonb(NEW) - ARRAY['status','voided_at','void_reason'])
          IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['status','voided_at','void_reason']) THEN
      RAISE EXCEPTION 'the only allowed change to a payment is voiding it';
    END IF;
    RETURN NEW;
  END IF;
  SELECT * INTO inv FROM invoices
   WHERE id = NEW.invoice_id AND business_id = NEW.business_id FOR UPDATE;
  IF inv.status = 'cancelled' THEN
    RAISE EXCEPTION 'cannot pay a cancelled invoice';
  END IF;
  SELECT coalesce(sum(amount),0) INTO paid FROM payments
   WHERE invoice_id = NEW.invoice_id AND status = 'recorded';
  IF NEW.status = 'recorded' AND paid + NEW.amount > inv.total THEN
    RAISE EXCEPTION 'payment exceeds outstanding balance of %', inv.total - paid;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER guard BEFORE INSERT OR UPDATE ON payments FOR EACH ROW EXECUTE FUNCTION guard_payment();

-- ---------- draft-to-invoice conversion ----------
-- Confirm the draft first, then insert the invoice, in one transaction.
CREATE FUNCTION confirm_draft() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d invoice_drafts%ROWTYPE;
BEGIN
  IF NEW.status <> 'issued' THEN
    RAISE EXCEPTION 'a new invoice must be issued';
  END IF;
  IF NEW.draft_id IS NULL OR NEW.draft_version IS NULL THEN
    RAISE EXCEPTION 'draft_id and draft_version are required';
  END IF;
  SELECT * INTO d FROM invoice_drafts
   WHERE id = NEW.draft_id AND business_id = NEW.business_id FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'draft not found for this business';
  END IF;
  IF d.status <> 'CONFIRMED' THEN
    RAISE EXCEPTION 'draft is %, not CONFIRMED', d.status;
  END IF;
  IF d.customer_id IS DISTINCT FROM NEW.customer_id THEN
    RAISE EXCEPTION 'invoice customer does not match the draft';
  END IF;
  IF d.version IS DISTINCT FROM NEW.draft_version THEN
    RAISE EXCEPTION 'draft changed: approved version %, current version %', NEW.draft_version, d.version;
  END IF;
  IF d.supply_type IS DISTINCT FROM NEW.supply_type THEN
    RAISE EXCEPTION 'invoice supply type does not match the draft';
  END IF;
  SELECT name, address, gstin INTO NEW.seller_name, NEW.seller_address, NEW.seller_gstin
    FROM businesses WHERE id = d.business_id;
  SELECT name, address, gstin INTO NEW.customer_name, NEW.customer_address, NEW.customer_gstin
    FROM customers WHERE id = d.customer_id AND business_id = d.business_id;
  IF EXISTS (SELECT 1 FROM invoice_draft_items WHERE draft_id = d.id
              AND (quantity <> round(quantity, 4) OR unit_price <> round(unit_price, 2))) THEN
    RAISE EXCEPTION 'draft values exceed invoice precision (quantity 4, price 2 decimals)';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER confirm_draft BEFORE INSERT ON invoices FOR EACH ROW EXECUTE FUNCTION confirm_draft();

-- At COMMIT, invoice lines must be an exact copy of the approved draft lines.
CREATE FUNCTION check_invoice_matches_draft() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target uuid; src uuid; differs boolean;
BEGIN
  IF TG_TABLE_NAME = 'invoices' THEN target := NEW.id; ELSE target := NEW.invoice_id; END IF;
  SELECT draft_id INTO src FROM invoices WHERE id = target;
  SELECT EXISTS (
    SELECT 1
      FROM (SELECT line_no, product_id, tax_rate, product_name AS description, quantity, unit, unit_price
              FROM invoice_draft_items WHERE draft_id = src) d
      FULL JOIN
           (SELECT line_no, product_id, tax_rate, description, quantity, unit, unit_price
              FROM invoice_items WHERE invoice_id = target) i USING (line_no)
     WHERE d IS NULL OR i IS NULL
        OR ROW(d.product_id, d.tax_rate, d.description, d.quantity, d.unit, d.unit_price)
           IS DISTINCT FROM
           ROW(i.product_id, i.tax_rate, i.description, i.quantity, i.unit, i.unit_price)
  ) INTO differs;
  IF differs THEN
    RAISE EXCEPTION 'invoice lines do not match the approved draft';
  END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER matches_draft AFTER INSERT ON invoices
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_invoice_matches_draft();
CREATE CONSTRAINT TRIGGER matches_draft AFTER INSERT ON invoice_items
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_invoice_matches_draft();

-- Resolve catalogue fields on edits, never silently refresh an approved revision.
CREATE FUNCTION snapshot_product() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.product_id IS NULL THEN
    NEW.tax_rate := NULL;
    NEW.hsn := NULL;
  ELSE
    SELECT tax_rate, hsn INTO NEW.tax_rate, NEW.hsn FROM products
      WHERE business_id = NEW.business_id AND id = NEW.product_id AND deleted_at IS NULL;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER snapshot_product BEFORE INSERT OR UPDATE ON invoice_draft_items
  FOR EACH ROW EXECUTE FUNCTION snapshot_product();

-- Terminal drafts are frozen.
CREATE FUNCTION freeze_confirmed_draft() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status = 'CANCELLED' THEN
    RAISE EXCEPTION 'a cancelled draft cannot be changed';
  END IF;
  IF OLD.status = 'CONFIRMED' THEN
    RAISE EXCEPTION 'a confirmed draft cannot be changed';
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER frozen BEFORE UPDATE OR DELETE ON invoice_drafts
  FOR EACH ROW EXECUTE FUNCTION freeze_confirmed_draft();

-- Revision rules. One transaction is one logical write: a new draft stays at 1
-- however many lines it gets, and a changed draft gains exactly 1.
CREATE FUNCTION guard_draft_revision() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  counted boolean;
  meta text[] := ARRAY['version','updated_at','write_xid'];
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.version <> 1 THEN RAISE EXCEPTION 'new drafts must start at revision 1'; END IF;
    IF NEW.status = 'CONFIRMED' THEN RAISE EXCEPTION 'a draft cannot be created CONFIRMED'; END IF;
    NEW.write_xid := pg_current_xact_id();
    RETURN NEW;
  END IF;
  counted := OLD.write_xid = pg_current_xact_id();
  IF NEW.status = 'CONFIRMED' THEN
    IF OLD.status <> 'PENDING_CONFIRMATION' THEN
      RAISE EXCEPTION 'only a draft pending confirmation can be confirmed';
    END IF;
    IF EXISTS (
      SELECT 1 FROM invoice_draft_items di
      LEFT JOIN products p ON p.id = di.product_id AND p.business_id = di.business_id
      WHERE di.draft_id = OLD.id AND (di.tax_rate IS NULL OR p.deleted_at IS NOT NULL
        OR p.tax_rate IS DISTINCT FROM di.tax_rate OR p.hsn IS DISTINCT FROM di.hsn
        OR p.name IS DISTINCT FROM di.product_name OR p.unit IS DISTINCT FROM di.unit)
    ) THEN
      RAISE EXCEPTION 'refresh the draft and review catalogue details before confirmation';
    END IF;
    IF counted OR NEW.version <> OLD.version + 1
       OR (to_jsonb(NEW) - meta - 'status') IS DISTINCT FROM (to_jsonb(OLD) - meta - 'status') THEN
      RAISE EXCEPTION 'confirmation must be the next revision and change nothing else';
    END IF;
  END IF;
  NEW.write_xid := OLD.write_xid;
  IF counted THEN
    IF NEW.version <> OLD.version THEN
      RAISE EXCEPTION 'only one revision per transaction';
    END IF;
  ELSIF NEW.version <> OLD.version OR (to_jsonb(NEW) - meta) IS DISTINCT FROM (to_jsonb(OLD) - meta) THEN
    IF NEW.version NOT IN (OLD.version, OLD.version + 1) THEN
      RAISE EXCEPTION 'revision must increase by exactly one';
    END IF;
    NEW.version := OLD.version + 1;
    NEW.write_xid := pg_current_xact_id();
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER revision BEFORE INSERT OR UPDATE ON invoice_drafts
  FOR EACH ROW EXECUTE FUNCTION guard_draft_revision();

-- A line change locks the draft and counts as that transaction's revision.
CREATE FUNCTION guard_draft_item() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE ids uuid[]; target uuid; state text;
BEGIN
  IF TG_OP = 'INSERT' THEN ids := ARRAY[NEW.draft_id];
  ELSIF TG_OP = 'DELETE' THEN ids := ARRAY[OLD.draft_id];
  ELSE ids := ARRAY[OLD.draft_id, NEW.draft_id];
  END IF;
  FOR target IN SELECT DISTINCT u FROM unnest(ids) u ORDER BY u LOOP
    SELECT status INTO state FROM invoice_drafts WHERE id = target FOR UPDATE;
    IF state = 'CANCELLED' THEN
      RAISE EXCEPTION 'items of a cancelled draft cannot be changed';
    END IF;
    IF state = 'CONFIRMED' THEN
      RAISE EXCEPTION 'items of a confirmed draft cannot be changed';
    END IF;
    UPDATE invoice_drafts SET version = version + 1
     WHERE id = target AND write_xid <> pg_current_xact_id();
  END LOOP;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER guard BEFORE INSERT OR UPDATE OR DELETE ON invoice_draft_items
  FOR EACH ROW EXECUTE FUNCTION guard_draft_item();

-- A draft cannot be marked confirmed without an invoice.
CREATE FUNCTION check_confirmed_has_invoice() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.status = 'CONFIRMED' AND NOT EXISTS
       (SELECT 1 FROM invoices WHERE draft_id = NEW.id) THEN
    RAISE EXCEPTION 'a confirmed draft must have an invoice';
  END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER has_invoice AFTER INSERT OR UPDATE ON invoice_drafts
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_confirmed_has_invoice();

-- ---------- deliveries of cancelled invoices ----------
CREATE FUNCTION guard_delivery() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE inv_status text;
BEGIN
  -- Status reports for messages already sent are still recorded.
  IF TG_OP = 'UPDATE' THEN
    IF NEW.invoice_id = OLD.invoice_id
       AND (NEW.status <> 'pending' OR OLD.status = 'pending') THEN
      RETURN NEW;
    END IF;
  END IF;
  SELECT status INTO inv_status FROM invoices
   WHERE id = NEW.invoice_id AND business_id = NEW.business_id FOR SHARE;
  IF inv_status = 'cancelled' THEN
    RAISE EXCEPTION 'cannot queue a delivery for a cancelled invoice';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER guard BEFORE INSERT OR UPDATE ON invoice_deliveries
  FOR EACH ROW EXECUTE FUNCTION guard_delivery();

CREATE FUNCTION stop_pending_deliveries() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  UPDATE invoice_deliveries SET status = 'failed', error_detail = 'invoice cancelled'
   WHERE invoice_id = NEW.id AND status = 'pending';
  RETURN NULL;
END $$;
CREATE TRIGGER stop_deliveries AFTER UPDATE OF status ON invoices
  FOR EACH ROW WHEN (OLD.status = 'issued' AND NEW.status = 'cancelled')
  EXECUTE FUNCTION stop_pending_deliveries();

-- Payment status is derived, so it can never drift from the ledger.
CREATE VIEW invoice_balances WITH (security_invoker = true) AS
SELECT i.business_id, i.id AS invoice_id, i.invoice_number, i.customer_id, i.total,
       coalesce(p.paid, 0)::numeric(14,2) AS amount_paid,
       CASE WHEN i.status = 'cancelled' THEN 0 ELSE i.total - coalesce(p.paid,0) END::numeric(14,2) AS balance_due,
       CASE WHEN i.status = 'cancelled'        THEN 'cancelled'
            WHEN coalesce(p.paid,0) >= i.total THEN 'paid'
            WHEN coalesce(p.paid,0) > 0        THEN 'partially_paid'
            ELSE 'unpaid' END AS payment_status
  FROM invoices i
  LEFT JOIN (SELECT invoice_id, sum(amount) AS paid FROM payments
              WHERE status = 'recorded' GROUP BY invoice_id) p ON p.invoice_id = i.id;
COMMIT;
