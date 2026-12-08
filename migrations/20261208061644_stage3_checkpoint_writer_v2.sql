-- Replacement dedicated checkpoint writer. Intentionally contains no password.
-- Keep the existing role, tables, migration rows, RLS settings, and policies intact.
CREATE ROLE inventory_checkpoint_writer_v2
  LOGIN
  NOSUPERUSER
  NOCREATEDB
  NOCREATEROLE
  NOINHERIT
  NOREPLICATION
  NOBYPASSRLS;

GRANT USAGE ON SCHEMA inventory_checkpoints
  TO inventory_checkpoint_writer_v2;

GRANT SELECT ON inventory_checkpoints.checkpoint_migrations
  TO inventory_checkpoint_writer_v2;

GRANT SELECT, INSERT, UPDATE ON
  inventory_checkpoints.checkpoints,
  inventory_checkpoints.checkpoint_blobs,
  inventory_checkpoints.checkpoint_writes
  TO inventory_checkpoint_writer_v2;

CREATE POLICY checkpoint_writer_v2_migrations_read
  ON inventory_checkpoints.checkpoint_migrations
  FOR SELECT TO inventory_checkpoint_writer_v2
  USING (true);

CREATE POLICY checkpoint_writer_v2_checkpoints_read
  ON inventory_checkpoints.checkpoints
  FOR SELECT TO inventory_checkpoint_writer_v2
  USING (true);
CREATE POLICY checkpoint_writer_v2_checkpoints_insert
  ON inventory_checkpoints.checkpoints
  FOR INSERT TO inventory_checkpoint_writer_v2
  WITH CHECK (true);
CREATE POLICY checkpoint_writer_v2_checkpoints_update
  ON inventory_checkpoints.checkpoints
  FOR UPDATE TO inventory_checkpoint_writer_v2
  USING (true) WITH CHECK (true);

CREATE POLICY checkpoint_writer_v2_blobs_read
  ON inventory_checkpoints.checkpoint_blobs
  FOR SELECT TO inventory_checkpoint_writer_v2
  USING (true);
CREATE POLICY checkpoint_writer_v2_blobs_insert
  ON inventory_checkpoints.checkpoint_blobs
  FOR INSERT TO inventory_checkpoint_writer_v2
  WITH CHECK (true);
CREATE POLICY checkpoint_writer_v2_blobs_update
  ON inventory_checkpoints.checkpoint_blobs
  FOR UPDATE TO inventory_checkpoint_writer_v2
  USING (true) WITH CHECK (true);

CREATE POLICY checkpoint_writer_v2_writes_read
  ON inventory_checkpoints.checkpoint_writes
  FOR SELECT TO inventory_checkpoint_writer_v2
  USING (true);
CREATE POLICY checkpoint_writer_v2_writes_insert
  ON inventory_checkpoints.checkpoint_writes
  FOR INSERT TO inventory_checkpoint_writer_v2
  WITH CHECK (true);
CREATE POLICY checkpoint_writer_v2_writes_update
  ON inventory_checkpoints.checkpoint_writes
  FOR UPDATE TO inventory_checkpoint_writer_v2
  USING (true) WITH CHECK (true);
