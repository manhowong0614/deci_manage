BEGIN IMMEDIATE;
-- Canonical workbook edition and idempotent import fingerprint.
CREATE TABLE IF NOT EXISTS deci_course_edition (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Title for this row.
  title TEXT NOT NULL,
  -- ISBN as printed in the book.
  isbn TEXT NOT NULL,
  -- Digest of the curriculum package and phonetic entries for idempotent import.
  package_sha256 TEXT NOT NULL,
  -- Editorial curriculum package, without media bytes.
  manifest_json TEXT NOT NULL
);
-- File or editorial source of the edition.
CREATE TABLE IF NOT EXISTS deci_content_source (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the edition record.
  edition_id TEXT NOT NULL REFERENCES deci_course_edition(id),
  -- SHA-256 of the supplied source document.
  file_sha256 TEXT NOT NULL,
  -- Ancillary origin, rights and review metadata as JSON.
  metadata_json TEXT NOT NULL
);
-- Traceable locator for textbook-derived content.
CREATE TABLE IF NOT EXISTS deci_content_evidence (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the source record.
  source_id TEXT NOT NULL REFERENCES deci_content_source(id),
  -- One-based physical page in the original file.
  file_page INTEGER NOT NULL CHECK(file_page > 0),
  -- Human-readable page label printed in the book.
  printed_label TEXT,
  -- Page selector, source region, or row location encoded as JSON.
  locator_json TEXT NOT NULL
);
-- Ordered textbook unit within an edition.
CREATE TABLE IF NOT EXISTS deci_course_unit (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the edition record.
  edition_id TEXT NOT NULL REFERENCES deci_course_edition(id),
  -- Printed unit number in the book.
  unit_no INTEGER NOT NULL CHECK(unit_no > 0),
  -- Title for this row.
  title TEXT NOT NULL,
  -- Foreign key to the evidence record.
  evidence_id TEXT REFERENCES deci_content_evidence(id),
  UNIQUE(edition_id, unit_no)
);
-- Single lesson within a unit.
CREATE TABLE IF NOT EXISTS deci_course_lesson (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the unit record.
  unit_id TEXT NOT NULL REFERENCES deci_course_unit(id),
  -- Printed lesson number in its unit.
  lesson_no INTEGER NOT NULL CHECK(lesson_no > 0),
  -- Title for this row.
  title TEXT NOT NULL,
  -- Foreign key to the evidence record.
  evidence_id TEXT REFERENCES deci_content_evidence(id),
  UNIQUE(unit_id, lesson_no)
);
-- Vocabulary, phrase, pattern, or phonics learning objective.
CREATE TABLE IF NOT EXISTS deci_learning_target (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the edition record.
  edition_id TEXT NOT NULL REFERENCES deci_course_edition(id),
  -- Domain type for the record.
  kind TEXT NOT NULL CHECK(kind IN ('vocabulary','phrase','pattern','phonics')),
  -- Display text for this row.
  display_text TEXT NOT NULL,
  -- Foreign key to the evidence record.
  evidence_id TEXT REFERENCES deci_content_evidence(id)
);
-- Concrete spelling or phrase form for a target.
CREATE TABLE IF NOT EXISTS deci_target_form (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the target record.
  target_id TEXT NOT NULL REFERENCES deci_learning_target(id),
  -- Exact spelling of a word form or phrase.
  surface TEXT NOT NULL,
  -- Domain type for the record.
  kind TEXT NOT NULL,
  UNIQUE(target_id, surface)
);
-- Audited pronunciations for each form and locale.
CREATE TABLE IF NOT EXISTS deci_form_phonetic (
  -- Foreign key to the form record.
  form_id TEXT NOT NULL REFERENCES deci_target_form(id),
  -- Language/accent tag such as en-US.
  locale TEXT NOT NULL,
  -- Notation for this row.
  notation TEXT NOT NULL,
  -- International Phonetic Alphabet text without delimiting slashes.
  ipa TEXT NOT NULL,
  -- Audited pronunciation variant, such as strong form or default.
  variant TEXT NOT NULL,
  -- Reference URL where the IPA was checked.
  source_url TEXT NOT NULL,
  PRIMARY KEY(form_id,locale,notation,variant)
);
-- One Chinese sense of a learning target.
CREATE TABLE IF NOT EXISTS deci_target_sense (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the target record.
  target_id TEXT NOT NULL REFERENCES deci_learning_target(id),
  -- Display order within the parent record.
  order_no INTEGER NOT NULL,
  -- Chinese gloss for this single sense.
  meaning_zh TEXT NOT NULL,
  -- Foreign key to the evidence record.
  evidence_id TEXT REFERENCES deci_content_evidence(id),
  UNIQUE(target_id,id),
  UNIQUE(target_id, order_no)
);
-- Lesson-to-target association for an explicit sense and teaching role.
CREATE TABLE IF NOT EXISTS deci_lesson_target (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the lesson record.
  lesson_id TEXT NOT NULL REFERENCES deci_course_lesson(id),
  -- Foreign key to the target record.
  target_id TEXT NOT NULL,
  -- Foreign key to the sense record.
  sense_id TEXT NOT NULL,
  -- Display order within the parent record.
  order_no INTEGER NOT NULL,
  -- Core, review, or example status in the lesson.
  role TEXT NOT NULL CHECK(role IN ('core','review','example')),
  FOREIGN KEY(target_id,sense_id) REFERENCES deci_target_sense(target_id,id),
  UNIQUE(lesson_id, order_no)
);
-- Ordered textbook-based dialogue, activity or reading.
CREATE TABLE IF NOT EXISTS deci_lesson_block (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the lesson record.
  lesson_id TEXT NOT NULL REFERENCES deci_course_lesson(id),
  -- Display order within the parent record.
  order_no INTEGER NOT NULL,
  -- Content encoded as JSON.
  content_json TEXT NOT NULL,
  -- Foreign key to the evidence record.
  evidence_id TEXT REFERENCES deci_content_evidence(id),
  UNIQUE(lesson_id, order_no)
);
-- Remote attachment index for covers, voice recordings and game audio; stores metadata only.
CREATE TABLE IF NOT EXISTS deci_content_asset (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the edition record.
  edition_id TEXT NOT NULL REFERENCES deci_course_edition(id),
  -- Domain type for the record.
  kind TEXT NOT NULL CHECK(kind IN ('audio','image')),
  -- HTTP media type served to the client.
  mime TEXT NOT NULL,
  -- SHA-256 of the exact media object bytes.
  sha256 TEXT NOT NULL,
  -- Relative key in the private OSS bucket; never a signed URL or filesystem path.
  oss_key TEXT NOT NULL UNIQUE,
  -- Length of the verified OSS object in bytes.
  byte_length INTEGER NOT NULL CHECK(byte_length > 0),
  -- Ancillary origin, rights and review metadata as JSON.
  metadata_json TEXT NOT NULL
);
-- Cover media assigned to a course node.
CREATE TABLE IF NOT EXISTS deci_course_cover (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the asset record.
  asset_id TEXT NOT NULL REFERENCES deci_content_asset(id),
  -- Foreign key to the unit record.
  unit_id TEXT REFERENCES deci_course_unit(id),
  -- Foreign key to the lesson record.
  lesson_id TEXT REFERENCES deci_course_lesson(id),
  -- Alt for this row.
  alt TEXT NOT NULL,
  UNIQUE(unit_id),
  UNIQUE(lesson_id),
  CHECK((unit_id IS NULL) != (lesson_id IS NULL))
);
-- Reusable complete sentence or dialogue content.
CREATE TABLE IF NOT EXISTS deci_expression (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the lesson target record.
  lesson_target_id TEXT NOT NULL REFERENCES deci_lesson_target(id),
  -- Foreign key to the evidence record.
  evidence_id TEXT REFERENCES deci_content_evidence(id),
  -- Verbatim or explicitly adapted English expression.
  text_en TEXT NOT NULL,
  -- Chinese interpretation of the expression.
  text_zh TEXT NOT NULL,
  -- Origin kind for this row.
  origin_kind TEXT NOT NULL
);
-- A locatable pronunciation linked to a form or expression.
CREATE TABLE IF NOT EXISTS deci_content_recording (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the form record.
  form_id TEXT REFERENCES deci_target_form(id),
  -- Foreign key to the expression record.
  expression_id TEXT REFERENCES deci_expression(id),
  -- Foreign key to the asset record.
  asset_id TEXT NOT NULL REFERENCES deci_content_asset(id),
  -- Language/accent tag such as en-US.
  locale TEXT NOT NULL,
  -- Natural vs slow pronunciation.
  pace TEXT NOT NULL,
  -- Ancillary origin, rights and review metadata as JSON.
  metadata_json TEXT NOT NULL,
  CHECK((form_id IS NULL) != (expression_id IS NULL))
);
-- Student-facing game prompt attached to a lesson objective.
CREATE TABLE IF NOT EXISTS deci_game_item (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the lesson target record.
  lesson_target_id TEXT NOT NULL REFERENCES deci_lesson_target(id),
  -- Foreign key to the expression record.
  expression_id TEXT REFERENCES deci_expression(id),
  -- Internal code for the game contract such as R01.
  game_code TEXT NOT NULL,
  -- Audited pronunciation variant, such as strong form or default.
  variant TEXT NOT NULL,
  -- Published training category such as recognition or listening.
  training_category TEXT NOT NULL,
  -- Internal game presentation band; never selected by the learner.
  difficulty TEXT NOT NULL,
  -- Student-visible exercise material, with no answer key.
  face_json TEXT NOT NULL,
  -- Ancillary origin, rights and review metadata as JSON.
  metadata_json TEXT NOT NULL
);
-- Server-only grading key for a specific card.
CREATE TABLE IF NOT EXISTS deci_game_item_solution (
  -- Foreign key to the item record.
  item_id TEXT PRIMARY KEY REFERENCES deci_game_item(id),
  -- Scoring version for this row.
  scoring_version TEXT NOT NULL,
  -- Authoritative answer or grading rule, for server-only access.
  answer_json TEXT NOT NULL,
  -- Feedback for this row.
  feedback TEXT NOT NULL
);
-- Versioned game-material release boundary.
CREATE TABLE IF NOT EXISTS deci_material_release (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the lesson record.
  lesson_id TEXT NOT NULL REFERENCES deci_course_lesson(id),
  -- Availability of these items in the locally scoped release.
  state TEXT NOT NULL CHECK(state = 'local_preview'),
  -- Internal code for the game contract such as R01.
  game_code TEXT NOT NULL,
  -- Creation time, stored as Unix seconds in the local pilot.
  created_at INTEGER NOT NULL
);
-- Game cards frozen into one release.
CREATE TABLE IF NOT EXISTS deci_material_release_item (
  -- Foreign key to the release record.
  release_id TEXT NOT NULL REFERENCES deci_material_release(id),
  -- Foreign key to the item record.
  item_id TEXT NOT NULL REFERENCES deci_game_item(id),
  PRIMARY KEY(release_id,item_id)
);
-- Anonymous matching game, persisted for local resume.
CREATE TABLE IF NOT EXISTS deci_course_match_run (
  -- Stable primary key for the row.
  id TEXT PRIMARY KEY,
  -- Foreign key to the release record.
  release_id TEXT NOT NULL REFERENCES deci_material_release(id),
  -- Idempotency key for creating a round.
  start_key TEXT NOT NULL UNIQUE,
  -- Creation time, stored as Unix seconds in the local pilot.
  created_at INTEGER NOT NULL,
  -- Completion time in Unix seconds; NULL before completion.
  completed_at INTEGER,
  -- Snapshot containing card layout, cleared cards, hint use and incorrect attempts.
  state_json TEXT NOT NULL
);
-- Per-round idempotent matching actions and verdicts.
CREATE TABLE IF NOT EXISTS deci_course_match_attempt (
  -- Foreign key to the run record.
  run_id TEXT NOT NULL REFERENCES deci_course_match_run(id) ON DELETE CASCADE,
  -- Idempotency key scoped to a run.
  request_key TEXT NOT NULL,
  -- Digest of the submitted action and selected cards.
  payload_sha256 TEXT NOT NULL,
  -- Original verdict returned again when the action is retried.
  outcome_json TEXT NOT NULL,
  PRIMARY KEY(run_id,request_key)
);
PRAGMA user_version = 2;
COMMIT;
