-- Retire the WordsFunny tables after dictionary and free practice move to the PDF course editions.
DROP TABLE IF EXISTS
  `deci_vocab_cognate`,
  `deci_vocab_synonym`,
  `deci_vocab_sentence`,
  `deci_vocab_phrase`,
  `deci_vocab_translation`,
  `deci_vocab_word`,
  `deci_vocab_book`;
