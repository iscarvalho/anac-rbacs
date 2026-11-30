-- Stemming must see the accents: unaccent first splits "habilitação" from "habilitações".
-- Dropping the column also drops its index.
ALTER TABLE provisions DROP COLUMN tsv;
ALTER TABLE provisions
    ADD COLUMN tsv tsvector GENERATED ALWAYS AS (to_tsvector('portuguese', search_text)) STORED;
CREATE INDEX provisions_tsv_idx ON provisions USING gin (tsv);

DROP TEXT SEARCH CONFIGURATION pt_unaccent;
