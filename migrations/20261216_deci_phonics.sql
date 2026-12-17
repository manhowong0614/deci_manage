-- Shared pronunciation plans. Source keys are independent of the edition.
CREATE TABLE IF NOT EXISTS deci_phonics_rule (
  id VARCHAR(48) PRIMARY KEY,
  label VARCHAR(64) NOT NULL,
  difficulty INTEGER NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS deci_phoneme (
  id VARCHAR(12) PRIMARY KEY,
  ipa VARCHAR(12) NOT NULL,
  clip_key VARCHAR(32) NOT NULL,
  tip VARCHAR(128) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS deci_word_phonics (
  id CHAR(40) PRIMARY KEY,
  word VARCHAR(256) NOT NULL,
  locale VARCHAR(24) NOT NULL,
  variant VARCHAR(64) NOT NULL,
  source_ipa TEXT NOT NULL,
  source_name VARCHAR(96) NOT NULL,
  ipa VARCHAR(128) NOT NULL,
  status VARCHAR(16) NOT NULL CHECK (status IN ('verified','review','approved','rejected')),
  reason VARCHAR(96) NOT NULL,
  version VARCHAR(32) NOT NULL,
  reviewer VARCHAR(96) NOT NULL DEFAULT '',
  UNIQUE(word, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS deci_phonics_segment (
  plan_id CHAR(40) NOT NULL,
  seq INTEGER NOT NULL,
  rule_id VARCHAR(48) NOT NULL,
  grapheme VARCHAR(32) NOT NULL,
  positions_json TEXT NOT NULL,
  phones_json TEXT NOT NULL,
  PRIMARY KEY(plan_id,seq),
  FOREIGN KEY (plan_id) REFERENCES deci_word_phonics(id),
  FOREIGN KEY (rule_id) REFERENCES deci_phonics_rule(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
