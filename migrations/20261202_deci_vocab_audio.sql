-- MySQL 8.0: object keys are relative to the configured OSS bucket.
USE `deyan`;

ALTER TABLE deci_vocab_word
  ADD COLUMN audio_oss_key VARCHAR(1024) NULL COMMENT '朗读文件的 OSS 对象键',
  ADD COLUMN audio_locale VARCHAR(35) NULL COMMENT '朗读语言和地区，例如 en-US',
  ADD COLUMN audio_format VARCHAR(16) NULL COMMENT '朗读文件格式，例如 wav',
  ALGORITHM=INSTANT;

ALTER TABLE deci_vocab_sentence
  ADD COLUMN audio_oss_key VARCHAR(1024) NULL COMMENT '朗读文件的 OSS 对象键',
  ADD COLUMN audio_locale VARCHAR(35) NULL COMMENT '朗读语言和地区，例如 en-US',
  ADD COLUMN audio_format VARCHAR(16) NULL COMMENT '朗读文件格式，例如 wav',
  ALGORITHM=INSTANT;
