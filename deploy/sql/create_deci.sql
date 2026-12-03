-- Optional manual setup; tools/init_database.py uses the configured database name.
CREATE DATABASE IF NOT EXISTS `deci`
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
-- Then run: python -m flask --app app:create_app init-deci
