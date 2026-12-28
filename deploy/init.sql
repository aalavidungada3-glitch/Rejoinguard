-- Runs once, when the database volume is empty. Every service gets its own user, which can reach
-- only its own database. The databases share one server; use separate servers for more isolation.
\set ON_ERROR_STOP on
\getenv rg_owner RG_OWNER_PASSWORD
\getenv rg RG_PASSWORD
\getenv access ACCESS_PASSWORD
\getenv access_view ACCESS_VIEW_PASSWORD
\getenv textile TEXTILE_PASSWORD
\getenv booking BOOKING_PASSWORD
\getenv pharmacy PHARMACY_PASSWORD
CREATE ROLE rejoinguard_owner LOGIN PASSWORD :'rg_owner';   -- creates and changes tables
CREATE ROLE rejoinguard_app LOGIN PASSWORD :'rg';           -- reads and writes rows
CREATE ROLE access_app LOGIN PASSWORD :'access';
CREATE ROLE access_viewer LOGIN PASSWORD :'access_view';     -- only reads, for the demo page
CREATE ROLE textile_app LOGIN PASSWORD :'textile';
CREATE ROLE booking_app LOGIN PASSWORD :'booking';
CREATE ROLE pharmacy_app LOGIN PASSWORD :'pharmacy';

CREATE DATABASE rejoinguard OWNER rejoinguard_owner;
CREATE DATABASE access;
CREATE DATABASE textile;
CREATE DATABASE booking;
CREATE DATABASE pharmacy;
REVOKE CONNECT ON DATABASE postgres, rejoinguard, access, textile, booking, pharmacy FROM PUBLIC;
GRANT CONNECT ON DATABASE rejoinguard TO rejoinguard_app;
GRANT CONNECT ON DATABASE access TO access_app, access_viewer;
GRANT CONNECT ON DATABASE textile TO textile_app;
GRANT CONNECT ON DATABASE booking TO booking_app;
GRANT CONNECT ON DATABASE pharmacy TO pharmacy_app;

\connect rejoinguard
ALTER DEFAULT PRIVILEGES FOR ROLE rejoinguard_owner GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO rejoinguard_app;
ALTER DEFAULT PRIVILEGES FOR ROLE rejoinguard_owner GRANT USAGE ON SEQUENCES TO rejoinguard_app;

\connect access
\i /apps/access/schema.sql
GRANT SELECT, UPDATE ON systems, access_codes TO access_app;
GRANT SELECT, INSERT, DELETE ON system_admins TO access_app;
GRANT SELECT, INSERT ON applied_operations TO access_app;
GRANT SELECT ON systems, system_admins, access_codes TO access_viewer;

\connect textile
\i /apps/textile/schema.sql
GRANT SELECT, UPDATE ON stock TO textile_app;
GRANT SELECT, INSERT ON applied_operations TO textile_app;

\connect booking
\i /apps/booking/schema.sql
GRANT SELECT, INSERT ON bookings, applied_operations TO booking_app;

\connect pharmacy
\i /apps/pharmacy/schema.sql
GRANT SELECT, UPDATE ON medicines TO pharmacy_app;
GRANT SELECT, INSERT ON locker_claims, applied_operations TO pharmacy_app;
