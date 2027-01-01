-- One-time role and database setup, run by an operator as the RDS master user
-- (NOSUPERUSER, CREATEROLE, no BYPASSRLS). Verified on PostgreSQL 16 with the
-- same attributes. Passwords are set interactively afterwards with \password,
-- never written to a file or a command line.
--   psql "host=<rds-endpoint> dbname=lap_admin user=lap_master sslmode=verify-full sslrootcert=/etc/language-ai/rds-global-bundle.pem" -f create-roles.sql
\set ON_ERROR_STOP on
CREATE ROLE lap_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION;
-- PostgreSQL 16: CREATE DATABASE ... OWNER needs SET on that role.
GRANT lap_owner TO CURRENT_USER WITH SET TRUE, INHERIT FALSE;
CREATE DATABASE lap OWNER lap_owner;
-- Database-level grants are made as the owner (the master holds lap_owner
-- with SET but without INHERIT, so it acts as the owner only explicitly).
SET ROLE lap_owner;
REVOKE ALL ON DATABASE lap FROM PUBLIC;
-- Runtime role: created NOLOGIN here (lap_owner has no CREATEROLE); grants are
-- applied by lap_owner with `cloud_db.py grant-runtime --role lap_app` after
-- migrations. LOGIN + password are enabled last, then preflight must pass.
RESET ROLE;
CREATE ROLE lap_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION;
SET ROLE lap_owner;
GRANT CONNECT ON DATABASE lap TO lap_app;
RESET ROLE;
-- Afterwards (interactive):  \password lap_owner   ALTER ROLE lap_app LOGIN;   \password lap_app
