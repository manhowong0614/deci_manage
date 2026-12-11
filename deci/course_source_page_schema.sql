-- Locally captured textbook source pages. Raw page text is never a student exercise by itself.
CREATE TABLE IF NOT EXISTS deci_course_source_page (
  -- Original physical PDF page, via the immutable source evidence record.
  evidence_id TEXT PRIMARY KEY REFERENCES deci_content_evidence(id),
  -- Source edition that owns this page, even for book-wide appendices.
  edition_id TEXT NOT NULL REFERENCES deci_course_edition(id),
  -- Unit for the page when the source declares a Unit; null for shared appendices.
  unit_id TEXT REFERENCES deci_course_unit(id),
  -- Source section such as unit, listening_scripts, grammar, or alphabetical_index.
  section TEXT NOT NULL,
  -- Extracted reading layer in source order; visual and editorial review are separate.
  text_layer TEXT NOT NULL,
  -- Captured material stays unpublished unless independently authored as an exercise.
  review_state TEXT NOT NULL CHECK(review_state IN ('layout_review_pending','image_only'))
);
CREATE INDEX IF NOT EXISTS deci_course_source_page_edition ON deci_course_source_page(edition_id,section);
