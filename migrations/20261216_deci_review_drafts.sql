-- Review-only proposals. No application query uses these as teaching assets or targets.
CREATE TABLE IF NOT EXISTS deci_course_sense_voice_draft (
  item_id VARCHAR(240) NOT NULL,
  fingerprint CHAR(64) NOT NULL,
  sense_no INT NOT NULL CHECK (sense_no > 0),
  reading VARCHAR(32) NOT NULL,
  ipa VARCHAR(128) NOT NULL,
  sha256 CHAR(64) NOT NULL,
  byte_length INT NOT NULL CHECK (byte_length > 44),
  oss_key VARCHAR(240) NOT NULL,
  metadata_json TEXT NOT NULL,
  PRIMARY KEY (item_id,fingerprint,sense_no,reading),
  FOREIGN KEY (item_id) REFERENCES deci_course_review_item(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS deci_course_glossary_draft (
  evidence_id VARCHAR(240) NOT NULL,
  fingerprint CHAR(64) NOT NULL,
  candidate_count INT NOT NULL,
  candidates_json LONGTEXT NOT NULL,
  PRIMARY KEY (evidence_id,fingerprint),
  FOREIGN KEY (evidence_id) REFERENCES deci_course_source_page(evidence_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
