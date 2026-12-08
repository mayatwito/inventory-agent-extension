-- INSERT ... RETURNING decision_id requires SELECT on the returned column.
-- Keep the RPC invoker scoped to the identifier; do not grant decision content.
GRANT SELECT (decision_id)
  ON TABLE inventory.agent_decisions
  TO service_role;
