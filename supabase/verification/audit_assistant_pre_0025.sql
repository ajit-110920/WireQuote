-- ============================================================================
-- WireQuote Pre-Migration Read-Only Audit for Migration 0025
-- Conversational AI Assistant (conversations, messages, proposals, executions)
-- Safe to run repeatedly; modifies NO data.
-- ============================================================================

SELECT
    table_name,
    'EXISTS' AS status
FROM information_schema.tables
WHERE table_schema = 'public'
  AND table_name IN (
      'assistant_conversations',
      'assistant_messages',
      'assistant_action_proposals',
      'assistant_action_executions'
  )
ORDER BY table_name;

SELECT
    p.proname AS function_name,
    pg_catalog.pg_get_function_identity_arguments(p.oid) AS args
FROM pg_catalog.pg_proc p
JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname IN (
      'create_assistant_conversation',
      'update_assistant_conversation',
      'delete_assistant_conversation',
      'append_assistant_turn',
      'execute_assistant_proposal_atomic'
  )
ORDER BY p.proname;
