-- Text-layer captures for review, never a learner-facing publication.
CREATE TABLE IF NOT EXISTS deci_course_page_capture (
  -- Source-location ID, also the handle for audits of the normalized text.
  evidence_id TEXT PRIMARY KEY REFERENCES deci_content_evidence(id),
  -- Owning textbook unit, including supplemental pages at the end of a unit.
  unit_id TEXT NOT NULL REFERENCES deci_course_unit(id),
  -- Owning numbered lesson when the printed page belongs to one.
  lesson_id TEXT REFERENCES deci_course_lesson(id),
  -- Distinguishes numbered lesson pages from phonics, revision extras, or songs.
  capture_kind TEXT NOT NULL CHECK(capture_kind IN ('lesson_text_capture','supplementary_text_capture')),
  -- Extracted reading layer. Balloon and activity order are not considered reviewed.
  text_layer TEXT NOT NULL,
  -- layout_review_pending and image_only never count as published text training.
  review_state TEXT NOT NULL CHECK(review_state IN ('layout_review_pending','image_only')),
  -- Audio source state; this text capture does not itself carry recordings.
  original_audio_state TEXT NOT NULL CHECK(original_audio_state = 'not_supplied')
);
