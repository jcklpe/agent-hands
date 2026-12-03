---
name: repair-t3-threads
description: Diagnose stale T3 Code desktop timelines, refresh thread snapshots, and recover missing conversation messages. Use when an imported or repaired thread skips replies, shows stale history, or needs specific migration posts removed.
---

# Repair T3 threads

## Find the discrepancy

1. Identify the T3 environment and thread by ID. Read the thread in T3 and compare the actual desktop timeline around a recognizable pair of messages. Use desktop controls only within the user's authorization.
2. For imported history, locate the original provider session and inspect all relevant segments, including compressed or rotated segments. Preserve speaker, text, order and timestamps. Filter harness-only messages and deduplicate replayed entries by identity where available. Record which original attachments are available.
3. Distinguish missing source messages, a truncated import, and a stale desktop snapshot. Some T3 builds cap the standard import at 200 messages and skip existing imports. A transcript attachment can help with reference when requested. It does not populate individual message entries.

## Refresh the desktop timeline

When the server returns the expected messages and the desktop skips them, invalidate the persisted thread snapshots. Force Reload and clearing the HTTP and code caches alone can leave the IndexedDB snapshots intact.

- In T3 Code desktop on macOS, open **View → Toggle Developer Tools → Application → IndexedDB**. Installed builds may use different names. Verify the current database and object store before clearing.
- In the desktop build with database `t3code:connection-runtime`, the `thread` object store holds rebuildable conversation snapshots. Remove the affected entry if its key is identifiable. If necessary, clear that object store and confirm its entry count is zero. This clears cached snapshots across threads. Leave other object stores, sign-in storage and the conversation database alone.
- Force Reload the desktop window and reopen the target thread. Verify the expected user and assistant messages as separate entries at their chronological location. Check removals at that same location. A successful server read is only an intermediate check. Close Developer Tools when finished.

## Repair missing records

Prefer T3's supported thread or import actions. A local database repair is an exceptional path for an explicitly authorized thread when the supported actions cannot achieve the requested result. Discover the active environment's store and schema. The macOS beta build used `~/.t3/userdata/statev2.sqlite`, but paths, schemas and frontend caches can change.

- Take a consistent SQLite backup that includes committed WAL changes. Test the transaction against a copy and keep a scoped rollback. Keep backups and transcripts private.
- Use existing records and the installed build's importer as schema examples. Keep application events, message and timeline projections, positions and search/count indexes consistent. Use exact thread, run and item IDs. Preserve existing provider session bindings, unrelated turns and attachments. An attachment or a sent context message is not a substitute for native entries.
- For removals, match the exact messages and confirm the intended scope. Check associated acknowledgements, attachment references and replay events before changing them. Preserve original provider logs and unrelated app state.
- Check database integrity and read back the affected thread through T3. Then invalidate cached snapshots and verify the desktop. If it still differs, report the observed gap and keep the backup available.
