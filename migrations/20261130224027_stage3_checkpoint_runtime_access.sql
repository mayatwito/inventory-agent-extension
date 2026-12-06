CREATE ROLE inventory_checkpoint_writer
  LOGIN
  NOSUPERUSER
  NOCREATEDB
  NOCREATEROLE
  NOINHERIT
  NOREPLICATION
  NOBYPASSRLS;

GRANT USAGE ON SCHEMA inventory_checkpoints
  TO inventory_checkpoint_writer;

GRANT SELECT ON inventory_checkpoints.checkpoint_migrations
  TO inventory_checkpoint_writer;

GRANT SELECT, INSERT, UPDATE ON
  inventory_checkpoints.checkpoints,
  inventory_checkpoints.checkpoint_blobs,
  inventory_checkpoints.checkpoint_writes
  TO inventory_checkpoint_writer;

CREATE POLICY checkpoint_writer_migrations_read
  ON inventory_checkpoints.checkpoint_migrations
  FOR SELECT TO inventory_checkpoint_writer
  USING (true);

CREATE POLICY checkpoint_writer_checkpoints_read
  ON inventory_checkpoints.checkpoints
  FOR SELECT TO inventory_checkpoint_writer
  USING (true);
CREATE POLICY checkpoint_writer_checkpoints_insert
  ON inventory_checkpoints.checkpoints
  FOR INSERT TO inventory_checkpoint_writer
  WITH CHECK (true);
CREATE POLICY checkpoint_writer_checkpoints_update
  ON inventory_checkpoints.checkpoints
  FOR UPDATE TO inventory_checkpoint_writer
  USING (true) WITH CHECK (true);

CREATE POLICY checkpoint_writer_blobs_read
  ON inventory_checkpoints.checkpoint_blobs
  FOR SELECT TO inventory_checkpoint_writer
  USING (true);
CREATE POLICY checkpoint_writer_blobs_insert
  ON inventory_checkpoints.checkpoint_blobs
  FOR INSERT TO inventory_checkpoint_writer
  WITH CHECK (true);
CREATE POLICY checkpoint_writer_blobs_update
  ON inventory_checkpoints.checkpoint_blobs
  FOR UPDATE TO inventory_checkpoint_writer
  USING (true) WITH CHECK (true);

CREATE POLICY checkpoint_writer_writes_read
  ON inventory_checkpoints.checkpoint_writes
  FOR SELECT TO inventory_checkpoint_writer
  USING (true);
CREATE POLICY checkpoint_writer_writes_insert
  ON inventory_checkpoints.checkpoint_writes
  FOR INSERT TO inventory_checkpoint_writer
  WITH CHECK (true);
CREATE POLICY checkpoint_writer_writes_update
  ON inventory_checkpoints.checkpoint_writes
  FOR UPDATE TO inventory_checkpoint_writer
  USING (true) WITH CHECK (true);
