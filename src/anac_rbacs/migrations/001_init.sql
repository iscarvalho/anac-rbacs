-- Portuguese full-text search that also ignores accents: "aviacao" matches "aviação".
CREATE EXTENSION IF NOT EXISTS unaccent;
CREATE TEXT SEARCH CONFIGURATION pt_unaccent (COPY = portuguese);
ALTER TEXT SEARCH CONFIGURATION pt_unaccent
    ALTER MAPPING FOR hword, hword_part, word WITH unaccent, portuguese_stem;

CREATE TABLE document_versions (
    id             serial PRIMARY KEY,
    rbac           text NOT NULL,
    amendment      integer NOT NULL,
    resolution     text NOT NULL,
    issued_on      date NOT NULL,
    effective_date date,
    source_url     text NOT NULL,
    sha256         char(64) NOT NULL,
    UNIQUE (rbac, amendment)
);

CREATE TABLE provisions (
    id            bigserial PRIMARY KEY,
    document_id   integer NOT NULL REFERENCES document_versions (id) ON DELETE CASCADE,
    citation      text NOT NULL,
    subpart       text,
    section       text NOT NULL,
    section_title text NOT NULL,
    path          text[] NOT NULL,
    text          text NOT NULL,
    amended_by    jsonb NOT NULL DEFAULT '[]',
    page          integer NOT NULL,
    -- Section title + ancestor paragraphs + own text: what gets searched and embedded.
    search_text   text NOT NULL,
    tsv           tsvector GENERATED ALWAYS AS (to_tsvector('pt_unaccent', search_text)) STORED,
    UNIQUE (document_id, citation)
);

CREATE INDEX provisions_tsv_idx ON provisions USING gin (tsv);
CREATE INDEX provisions_section_idx ON provisions (document_id, section);
