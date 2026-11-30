DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='ltg_api') THEN CREATE ROLE ltg_api LOGIN; END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='ltg_worker') THEN CREATE ROLE ltg_worker LOGIN; END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='ltg_migrator') THEN CREATE ROLE ltg_migrator LOGIN; END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='keycloak') THEN CREATE ROLE keycloak LOGIN; END IF;
END $$;
GRANT ltg_app TO ltg_migrator;
REVOKE CONNECT ON DATABASE legaltechgov FROM PUBLIC;
GRANT CONNECT ON DATABASE legaltechgov TO ltg_api,ltg_worker,ltg_migrator;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
