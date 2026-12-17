-- MySQL 8 course storage. Select the intended Deci database before running.
-- Additive only: these tables do not change existing account or textbook tables.
-- Course identifiers are kept as strings so bookmarks and account progress retain their IDs.

CREATE TABLE IF NOT EXISTS `deci_course_edition` (
  `id` VARCHAR(240) PRIMARY KEY,
  `title` TEXT NOT NULL,
  `isbn` VARCHAR(32) NOT NULL,
  `package_sha256` VARCHAR(64) NOT NULL,
  `manifest_json` LONGTEXT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_content_source` (
  `id` VARCHAR(240) PRIMARY KEY,
  `edition_id` VARCHAR(240) NOT NULL,
  `file_sha256` VARCHAR(64) NOT NULL,
  `metadata_json` LONGTEXT NOT NULL,
  FOREIGN KEY (`edition_id`) REFERENCES `deci_course_edition` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_content_evidence` (
  `id` VARCHAR(240) PRIMARY KEY,
  `source_id` VARCHAR(240) NOT NULL,
  `file_page` INT NOT NULL CHECK(`file_page` > 0),
  `printed_label` TEXT,
  `locator_json` LONGTEXT NOT NULL,
  FOREIGN KEY (`source_id`) REFERENCES `deci_content_source` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_course_unit` (
  `id` VARCHAR(240) PRIMARY KEY,
  `edition_id` VARCHAR(240) NOT NULL,
  `unit_no` INT NOT NULL CHECK(`unit_no` > 0),
  `title` TEXT NOT NULL,
  `evidence_id` VARCHAR(240),
  UNIQUE(`edition_id`,`unit_no`),
  FOREIGN KEY (`edition_id`) REFERENCES `deci_course_edition` (`id`),
  FOREIGN KEY (`evidence_id`) REFERENCES `deci_content_evidence` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_course_lesson` (
  `id` VARCHAR(240) PRIMARY KEY,
  `unit_id` VARCHAR(240) NOT NULL,
  `lesson_no` INT NOT NULL CHECK(`lesson_no` > 0),
  `title` TEXT NOT NULL,
  `evidence_id` VARCHAR(240),
  UNIQUE(`unit_id`,`lesson_no`),
  FOREIGN KEY (`unit_id`) REFERENCES `deci_course_unit` (`id`),
  FOREIGN KEY (`evidence_id`) REFERENCES `deci_content_evidence` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_learning_target` (
  `id` VARCHAR(240) PRIMARY KEY,
  `edition_id` VARCHAR(240) NOT NULL,
  `kind` VARCHAR(32) NOT NULL CHECK(`kind` IN ('vocabulary','phrase','pattern','phonics')),
  `display_text` TEXT NOT NULL,
  `evidence_id` VARCHAR(240),
  FOREIGN KEY (`edition_id`) REFERENCES `deci_course_edition` (`id`),
  FOREIGN KEY (`evidence_id`) REFERENCES `deci_content_evidence` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_target_form` (
  `id` VARCHAR(240) PRIMARY KEY,
  `target_id` VARCHAR(240) NOT NULL,
  `surface` VARCHAR(256) NOT NULL,
  `kind` VARCHAR(32) NOT NULL,
  UNIQUE(`target_id`,`surface`),
  FOREIGN KEY (`target_id`) REFERENCES `deci_learning_target` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_form_phonetic` (
  `form_id` VARCHAR(240) NOT NULL,
  `locale` VARCHAR(24) NOT NULL,
  `notation` VARCHAR(24) NOT NULL,
  `ipa` TEXT NOT NULL,
  `variant` VARCHAR(64) NOT NULL,
  `source_url` TEXT NOT NULL,
  PRIMARY KEY(`form_id`,`locale`,`notation`,`variant`),
  FOREIGN KEY (`form_id`) REFERENCES `deci_target_form` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_target_sense` (
  `id` VARCHAR(240) PRIMARY KEY,
  `target_id` VARCHAR(240) NOT NULL,
  `order_no` INT NOT NULL,
  `meaning_zh` TEXT NOT NULL,
  `evidence_id` VARCHAR(240),
  UNIQUE(`target_id`,`id`),
  UNIQUE(`target_id`,`order_no`),
  FOREIGN KEY (`target_id`) REFERENCES `deci_learning_target` (`id`),
  FOREIGN KEY (`evidence_id`) REFERENCES `deci_content_evidence` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_lesson_target` (
  `id` VARCHAR(240) PRIMARY KEY,
  `lesson_id` VARCHAR(240) NOT NULL,
  `target_id` VARCHAR(240) NOT NULL,
  `sense_id` VARCHAR(240) NOT NULL,
  `order_no` INT NOT NULL,
  `role` VARCHAR(32) NOT NULL CHECK(`role` IN ('core','review','example')),
  FOREIGN KEY(`target_id`,`sense_id`) REFERENCES deci_target_sense(`target_id`,`id`),
  UNIQUE(`lesson_id`,`order_no`),
  FOREIGN KEY (`lesson_id`) REFERENCES `deci_course_lesson` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_lesson_block` (
  `id` VARCHAR(240) PRIMARY KEY,
  `lesson_id` VARCHAR(240) NOT NULL,
  `order_no` INT NOT NULL,
  `content_json` LONGTEXT NOT NULL,
  `evidence_id` VARCHAR(240),
  UNIQUE(`lesson_id`,`order_no`),
  FOREIGN KEY (`lesson_id`) REFERENCES `deci_course_lesson` (`id`),
  FOREIGN KEY (`evidence_id`) REFERENCES `deci_content_evidence` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_content_asset` (
  `id` VARCHAR(240) PRIMARY KEY,
  `edition_id` VARCHAR(240) NOT NULL,
  `kind` VARCHAR(32) NOT NULL CHECK(`kind` IN ('audio','image')),
  `mime` TEXT NOT NULL,
  `sha256` VARCHAR(64) NOT NULL,
  `oss_key` VARCHAR(512) NOT NULL UNIQUE,
  `byte_length` INT NOT NULL CHECK(`byte_length` > 0),
  `metadata_json` LONGTEXT NOT NULL,
  FOREIGN KEY (`edition_id`) REFERENCES `deci_course_edition` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_course_cover` (
  `id` VARCHAR(240) PRIMARY KEY,
  `asset_id` VARCHAR(240) NOT NULL,
  `unit_id` VARCHAR(240),
  `lesson_id` VARCHAR(240),
  `alt` TEXT NOT NULL,
  UNIQUE(`unit_id`),
  UNIQUE(`lesson_id`),
  CHECK((unit_id IS NULL) != (lesson_id IS NULL)),
  FOREIGN KEY (`asset_id`) REFERENCES `deci_content_asset` (`id`),
  FOREIGN KEY (`unit_id`) REFERENCES `deci_course_unit` (`id`),
  FOREIGN KEY (`lesson_id`) REFERENCES `deci_course_lesson` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_expression` (
  `id` VARCHAR(240) PRIMARY KEY,
  `lesson_target_id` VARCHAR(240) NOT NULL,
  `evidence_id` VARCHAR(240),
  `text_en` TEXT NOT NULL,
  `text_zh` TEXT NOT NULL,
  `origin_kind` TEXT NOT NULL,
  FOREIGN KEY (`lesson_target_id`) REFERENCES `deci_lesson_target` (`id`),
  FOREIGN KEY (`evidence_id`) REFERENCES `deci_content_evidence` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_content_recording` (
  `id` VARCHAR(240) PRIMARY KEY,
  `form_id` VARCHAR(240),
  `expression_id` VARCHAR(240),
  `asset_id` VARCHAR(240) NOT NULL,
  `locale` VARCHAR(24) NOT NULL,
  `pace` TEXT NOT NULL,
  `metadata_json` LONGTEXT NOT NULL,
  CHECK((form_id IS NULL) != (expression_id IS NULL)),
  FOREIGN KEY (`form_id`) REFERENCES `deci_target_form` (`id`),
  FOREIGN KEY (`expression_id`) REFERENCES `deci_expression` (`id`),
  FOREIGN KEY (`asset_id`) REFERENCES `deci_content_asset` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_game_item` (
  `id` VARCHAR(240) PRIMARY KEY,
  `lesson_target_id` VARCHAR(240) NOT NULL,
  `expression_id` VARCHAR(240),
  `game_code` VARCHAR(32) NOT NULL,
  `variant` VARCHAR(64) NOT NULL,
  `training_category` TEXT NOT NULL,
  `difficulty` TEXT NOT NULL,
  `face_json` LONGTEXT NOT NULL,
  `metadata_json` LONGTEXT NOT NULL,
  FOREIGN KEY (`lesson_target_id`) REFERENCES `deci_lesson_target` (`id`),
  FOREIGN KEY (`expression_id`) REFERENCES `deci_expression` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_game_item_solution` (
  `item_id` VARCHAR(240) PRIMARY KEY,
  `scoring_version` TEXT NOT NULL,
  `answer_json` LONGTEXT NOT NULL,
  `feedback` TEXT NOT NULL,
  FOREIGN KEY (`item_id`) REFERENCES `deci_game_item` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_material_release` (
  `id` VARCHAR(240) PRIMARY KEY,
  `lesson_id` VARCHAR(240) NOT NULL,
  `state` VARCHAR(32) NOT NULL CHECK(`state` = 'local_preview'),
  `game_code` VARCHAR(32) NOT NULL,
  `created_at` BIGINT NOT NULL,
  FOREIGN KEY (`lesson_id`) REFERENCES `deci_course_lesson` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_material_release_item` (
  `release_id` VARCHAR(240) NOT NULL,
  `item_id` VARCHAR(240) NOT NULL,
  PRIMARY KEY(`release_id`,`item_id`),
  FOREIGN KEY (`release_id`) REFERENCES `deci_material_release` (`id`),
  FOREIGN KEY (`item_id`) REFERENCES `deci_game_item` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_course_match_run` (
  `id` VARCHAR(240) PRIMARY KEY,
  `release_id` VARCHAR(240) NOT NULL,
  `start_key` VARCHAR(96) NOT NULL UNIQUE,
  `created_at` BIGINT NOT NULL,
  `completed_at` BIGINT,
  `state_json` LONGTEXT NOT NULL,
  FOREIGN KEY (`release_id`) REFERENCES `deci_material_release` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_course_match_attempt` (
  `run_id` VARCHAR(240) NOT NULL,
  `request_key` VARCHAR(96) NOT NULL,
  `payload_sha256` VARCHAR(64) NOT NULL,
  `outcome_json` LONGTEXT NOT NULL,
  PRIMARY KEY(`run_id`,`request_key`),
  FOREIGN KEY (`run_id`) REFERENCES `deci_course_match_run` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_course_activity` (
  `id` VARCHAR(240) PRIMARY KEY,
  `lesson_id` VARCHAR(240) NOT NULL,
  `evidence_id` VARCHAR(240) NOT NULL,
  `mode` VARCHAR(32) NOT NULL CHECK(`mode` IN ('spell','listen','speak','phrase','sentence')),
  `ordinal` INT NOT NULL CHECK(`ordinal` > 0),
  `face_json` LONGTEXT NOT NULL,
  `answer_json` LONGTEXT NOT NULL,
  `asset_id` VARCHAR(240),
  `state` VARCHAR(32) NOT NULL CHECK(`state` = 'local_preview'),
  UNIQUE(`lesson_id`,`mode`,`ordinal`),
  FOREIGN KEY (`lesson_id`) REFERENCES `deci_course_lesson` (`id`),
  FOREIGN KEY (`evidence_id`) REFERENCES `deci_content_evidence` (`id`),
  FOREIGN KEY (`asset_id`) REFERENCES `deci_content_asset` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_course_activity_run` (
  `id` VARCHAR(240) PRIMARY KEY,
  `start_key` VARCHAR(96) NOT NULL UNIQUE,
  `lesson_id` VARCHAR(240) NOT NULL,
  `mode` VARCHAR(32) NOT NULL CHECK(`mode` IN ('spell','listen','speak','phrase','sentence')),
  `state_json` LONGTEXT NOT NULL,
  `created_at` BIGINT NOT NULL,
  FOREIGN KEY (`lesson_id`) REFERENCES `deci_course_lesson` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_course_activity_action` (
  `run_id` VARCHAR(240) NOT NULL,
  `request_key` VARCHAR(96) NOT NULL,
  `input_hash` VARCHAR(64) NOT NULL,
  `response_json` LONGTEXT NOT NULL,
  PRIMARY KEY(`run_id`,`request_key`),
  FOREIGN KEY (`run_id`) REFERENCES `deci_course_activity_run` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_course_source_page` (
  `evidence_id` VARCHAR(240) PRIMARY KEY,
  `edition_id` VARCHAR(240) NOT NULL,
  `unit_id` VARCHAR(240),
  `section` VARCHAR(64) NOT NULL,
  `text_layer` LONGTEXT NOT NULL,
  `review_state` TEXT NOT NULL CHECK(`review_state` IN ('layout_review_pending','image_only')),
  KEY `ix_deci_course_source_section` (`edition_id`,`section`),
  FOREIGN KEY (`evidence_id`) REFERENCES `deci_content_evidence` (`id`),
  FOREIGN KEY (`edition_id`) REFERENCES `deci_course_edition` (`id`),
  FOREIGN KEY (`unit_id`) REFERENCES `deci_course_unit` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_course_page_capture` (
  `evidence_id` VARCHAR(240) PRIMARY KEY,
  `unit_id` VARCHAR(240) NOT NULL,
  `lesson_id` VARCHAR(240),
  `capture_kind` TEXT NOT NULL CHECK(`capture_kind` IN ('lesson_text_capture','supplementary_text_capture')),
  `text_layer` LONGTEXT NOT NULL,
  `review_state` TEXT NOT NULL CHECK(`review_state` IN ('layout_review_pending','image_only')),
  `original_audio_state` TEXT NOT NULL CHECK(`original_audio_state` = 'not_supplied'),
  FOREIGN KEY (`evidence_id`) REFERENCES `deci_content_evidence` (`id`),
  FOREIGN KEY (`unit_id`) REFERENCES `deci_course_unit` (`id`),
  FOREIGN KEY (`lesson_id`) REFERENCES `deci_course_lesson` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

-- Serialize preview mutations as the previous SQLite writer transaction did.
CREATE TABLE IF NOT EXISTS `deci_course_write_lock` (
  `id` TINYINT NOT NULL PRIMARY KEY
) ENGINE=InnoDB;

INSERT INTO `deci_course_write_lock` (`id`) VALUES (1)
ON DUPLICATE KEY UPDATE `id` = 1;

CREATE TABLE IF NOT EXISTS `deci_course_practice_text` (
  `id` VARCHAR(240) PRIMARY KEY,
  `edition_id` VARCHAR(240) NOT NULL,
  `evidence_id` VARCHAR(240) NOT NULL,
  `kind` VARCHAR(32) NOT NULL CHECK(`kind` IN ('phrase','sentence')),
  `text_en` TEXT NOT NULL,
  `text_zh` TEXT NOT NULL,
  `asset_id` VARCHAR(240),
  KEY `ix_practice_text_edition` (`edition_id`,`kind`),
  FOREIGN KEY (`edition_id`) REFERENCES `deci_course_edition` (`id`),
  FOREIGN KEY (`evidence_id`) REFERENCES `deci_content_evidence` (`id`),
  FOREIGN KEY (`asset_id`) REFERENCES `deci_content_asset` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_course_review_item` (
  `id` VARCHAR(240) PRIMARY KEY,
  `edition_id` VARCHAR(240) NOT NULL,
  `unit_id` VARCHAR(240),
  `kind` VARCHAR(16) NOT NULL CHECK (`kind` IN ('target','phrase','sentence','excerpt')),
  `file_page` INT NOT NULL CHECK (`file_page` > 0),
  `payload_json` LONGTEXT NOT NULL,
  `fingerprint` CHAR(64) NOT NULL,
  `state` VARCHAR(16) NOT NULL CHECK (`state` IN ('pending','approved','rejected')),
  `reason` VARCHAR(240) NOT NULL,
  `reviewer` VARCHAR(120) NOT NULL,
  `reviewed_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  KEY `ix_course_review_queue` (`edition_id`,`state`,`kind`),
  FOREIGN KEY (`edition_id`) REFERENCES `deci_course_edition` (`id`),
  FOREIGN KEY (`unit_id`) REFERENCES `deci_course_unit` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_course_translation_draft` (
  `item_id` VARCHAR(240) PRIMARY KEY,
  `fingerprint` CHAR(64) NOT NULL,
  `model` VARCHAR(100) NOT NULL,
  `draft_zh` TEXT NOT NULL,
  `page_check` VARCHAR(24) NOT NULL,
  `flags_json` TEXT NOT NULL,
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  FOREIGN KEY (`item_id`) REFERENCES `deci_course_review_item` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_course_example_link` (
  `target_id` VARCHAR(240) NOT NULL,
  `sentence_id` VARCHAR(240) NOT NULL,
  `matched_form` VARCHAR(240) NOT NULL,
  `sense_no` INT,
  `fingerprint` CHAR(64) NOT NULL,
  `state` VARCHAR(16) NOT NULL CHECK (`state` IN ('pending','approved','rejected')),
  `reason` VARCHAR(240) NOT NULL,
  `reviewer` VARCHAR(120) NOT NULL,
  `reviewed_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`target_id`,`sentence_id`),
  FOREIGN KEY (`target_id`) REFERENCES `deci_learning_target` (`id`),
  FOREIGN KEY (`target_id`) REFERENCES `deci_course_review_item` (`id`),
  FOREIGN KEY (`sentence_id`) REFERENCES `deci_course_review_item` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS `deci_course_original_example` (
  `fingerprint` CHAR(64) NOT NULL PRIMARY KEY,
  `target_id` VARCHAR(240) NOT NULL,
  `sense_no` INT NOT NULL,
  `text_en` VARCHAR(320) NOT NULL,
  `text_zh` VARCHAR(320) NOT NULL,
  `author` VARCHAR(120) NOT NULL,
  `state` VARCHAR(16) NOT NULL DEFAULT 'pending',
  `reviewer` VARCHAR(120),
  `reason` VARCHAR(240),
  `asset_id` VARCHAR(240),
  `decision_hash` CHAR(64),
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  KEY `deci_original_target` (`target_id`,`state`),
  FOREIGN KEY (`target_id`) REFERENCES `deci_course_review_item` (`id`),
  FOREIGN KEY (`asset_id`) REFERENCES `deci_content_asset` (`id`),
  CHECK (`sense_no` > 0 AND `state` IN ('pending','approved','rejected')),
  CHECK (`state` <> 'approved' OR (`reviewer` IS NOT NULL AND LOWER(TRIM(`reviewer`)) <> LOWER(TRIM(`author`))
      AND `asset_id` IS NOT NULL AND `decision_hash` IS NOT NULL))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
