-- Small, source-linked exercise cards for the separate local curriculum preview.
CREATE TABLE IF NOT EXISTS deci_course_activity (
  -- Versioned stable lesson/mode/task key.
  id TEXT PRIMARY KEY,
  -- Lesson that offers the exercise, including a revision lesson.
  lesson_id TEXT NOT NULL REFERENCES deci_course_lesson(id),
  -- Source locator for the glossary entry or page excerpt.
  evidence_id TEXT NOT NULL REFERENCES deci_content_evidence(id),
  -- One of the five non-board training modes.
  mode TEXT NOT NULL CHECK(mode IN ('spell','listen','speak','phrase','sentence')),
  -- Selection order within this lesson and mode.
  ordinal INTEGER NOT NULL CHECK(ordinal > 0),
  -- Student-facing exercise fields, no answer key.
  face_json TEXT NOT NULL,
  -- Server-side match key. Speaking carries no score or answer.
  answer_json TEXT NOT NULL,
  -- Verified OSS asset for a listening or speaking demonstration.
  asset_id TEXT REFERENCES deci_content_asset(id),
  -- Explicit development-only classification; never a formal content release.
  state TEXT NOT NULL CHECK(state = 'local_preview'),
  UNIQUE(lesson_id,mode,ordinal)
);
-- A resumable practice round in the local preview; recorder files never enter this table.
CREATE TABLE IF NOT EXISTS deci_course_activity_run (
  -- Opaque capability identifier issued only to the starting client.
  id TEXT PRIMARY KEY,
  -- Client opening key for idempotent retries.
  start_key TEXT NOT NULL UNIQUE,
  -- Chosen textbook lesson for this practice session.
  lesson_id TEXT NOT NULL REFERENCES deci_course_lesson(id),
  -- The selected training category.
  mode TEXT NOT NULL CHECK(mode IN ('spell','listen','speak','phrase','sentence')),
  -- Atomic round state containing card IDs, cursor, listened flag and verdicts.
  state_json TEXT NOT NULL,
  -- Creation time in Unix seconds.
  created_at INTEGER NOT NULL
);
-- Replay record used to deduplicate an answer or a media acknowledgement.
CREATE TABLE IF NOT EXISTS deci_course_activity_action (
  -- Parent run; actions are removed when it expires.
  run_id TEXT NOT NULL REFERENCES deci_course_activity_run(id) ON DELETE CASCADE,
  -- Unique per round request key.
  request_key TEXT NOT NULL,
  -- Hash of the submitted action fields.
  input_hash TEXT NOT NULL,
  -- Initial response encoded as JSON; does not include any recording.
  response_json TEXT NOT NULL,
  PRIMARY KEY(run_id,request_key)
);
