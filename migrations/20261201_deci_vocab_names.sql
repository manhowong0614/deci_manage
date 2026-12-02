-- One-time MySQL 8 migration for the imported WordsFunny source tables.
USE `deyan`;

RENAME TABLE `book` TO `deci_vocab_book`,
  `word` TO `deci_vocab_word`,
  `translation` TO `deci_vocab_translation`,
  `phrase` TO `deci_vocab_phrase`,
  `sentence` TO `deci_vocab_sentence`,
  `synonym` TO `deci_vocab_synonym`,
  `cognate` TO `deci_vocab_cognate`;

ALTER TABLE `deci_vocab_book`
  RENAME COLUMN `id` TO `book_id`,
  RENAME COLUMN `slug` TO `book_slug`,
  RENAME COLUMN `name` TO `title_zh`,
  RENAME COLUMN `cover` TO `cover_url`,
  RENAME COLUMN `createdAt` TO `created_at`,
  RENAME COLUMN `updatedAt` TO `updated_at`;

ALTER TABLE `deci_vocab_word`
  RENAME COLUMN `id` TO `word_id`,
  RENAME COLUMN `bookSlug` TO `book_slug`,
  RENAME COLUMN `slug` TO `word_slug`,
  RENAME COLUMN `word` TO `headword`,
  RENAME COLUMN `usPronounce` TO `phonetic_us`,
  RENAME COLUMN `ukPronounce` TO `phonetic_uk`,
  RENAME COLUMN `remember` TO `memory_hint`,
  RENAME COLUMN `createdAt` TO `created_at`,
  RENAME COLUMN `updatedAt` TO `updated_at`;

ALTER TABLE `deci_vocab_translation`
  RENAME COLUMN `id` TO `translation_id`,
  RENAME COLUMN `wordSlug` TO `word_slug`,
  RENAME COLUMN `pos` TO `part_of_speech`,
  RENAME COLUMN `transCn` TO `gloss_zh`,
  RENAME COLUMN `transEn` TO `gloss_en`,
  RENAME COLUMN `createdAt` TO `created_at`,
  RENAME COLUMN `updatedAt` TO `updated_at`;

ALTER TABLE `deci_vocab_phrase`
  RENAME COLUMN `id` TO `phrase_id`,
  RENAME COLUMN `wordSlug` TO `word_slug`,
  RENAME COLUMN `content` TO `phrase_en`,
  RENAME COLUMN `transCn` TO `gloss_zh`,
  RENAME COLUMN `createdAt` TO `created_at`,
  RENAME COLUMN `updatedAt` TO `updated_at`;

ALTER TABLE `deci_vocab_sentence`
  RENAME COLUMN `id` TO `sentence_id`,
  RENAME COLUMN `wordSlug` TO `word_slug`,
  RENAME COLUMN `content` TO `sentence_en`,
  RENAME COLUMN `transCn` TO `gloss_zh`,
  RENAME COLUMN `createdAt` TO `created_at`,
  RENAME COLUMN `updatedAt` TO `updated_at`;

ALTER TABLE `deci_vocab_synonym`
  RENAME COLUMN `id` TO `synonym_id`,
  RENAME COLUMN `wordSlug` TO `word_slug`,
  RENAME COLUMN `pos` TO `part_of_speech`,
  RENAME COLUMN `content` TO `synonym_en`,
  RENAME COLUMN `transCn` TO `gloss_zh`,
  RENAME COLUMN `createdAt` TO `created_at`,
  RENAME COLUMN `updatedAt` TO `updated_at`;

ALTER TABLE `deci_vocab_cognate`
  RENAME COLUMN `id` TO `cognate_id`,
  RENAME COLUMN `wordSlug` TO `word_slug`,
  RENAME COLUMN `pos` TO `part_of_speech`,
  RENAME COLUMN `content` TO `cognate_en`,
  RENAME COLUMN `transCn` TO `gloss_zh`,
  RENAME COLUMN `createdAt` TO `created_at`,
  RENAME COLUMN `updatedAt` TO `updated_at`;
