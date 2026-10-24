-- Optional, recommended verification in the SAME new project's SQL Editor.
-- All writes are rolled back. No keys, sessions, payload or photos are returned.
begin;
do $$
declare role_name text;
begin
  if not (select relrowsecurity from pg_class where oid = 'bagvision_private.shared_state'::regclass) then
    raise exception 'RLS must be enabled';
  end if;
  foreach role_name in array array['anon', 'authenticated'] loop
    if has_schema_privilege(role_name, 'bagvision_private', 'USAGE')
       or has_table_privilege(role_name, 'bagvision_private.shared_state', 'SELECT')
       or has_table_privilege(role_name, 'bagvision_private.shared_state', 'UPDATE')
       or has_function_privilege(role_name, 'public.bagvision_status_v1()', 'EXECUTE')
       or has_function_privilege(role_name, 'public.bagvision_load_v1()', 'EXECUTE')
       or has_function_privilege(role_name, 'public.bagvision_commit_v1(bigint,jsonb)', 'EXECUTE') then
      raise exception 'Unexpected client access: %', role_name;
    end if;
  end loop;
end $$;
set local role service_role;
do $$
declare current_state jsonb; sample jsonb; result jsonb; old_revision bigint;
begin
  if public.bagvision_status_v1()->>'migration' <> 'bagvision-shared-v1' then
    raise exception 'Wrong migration version';
  end if;
  current_state := public.bagvision_load_v1();
  old_revision := (current_state->>'revision')::bigint;
  sample := coalesce(nullif(current_state->'payload', 'null'::jsonb),
    '{"format":"bagvision-store-v1","tables":{"flights":[],"zones":[],"bags":[],"photos":[],"observations":[],"alerts":[],"actions":[],"meta":[],"sessions":[]}}'::jsonb);
  result := public.bagvision_commit_v1(old_revision, sample);
  if (result->>'revision')::bigint <> old_revision + 1 then
    raise exception 'Revision did not advance';
  end if;
  begin
    perform public.bagvision_commit_v1(old_revision, sample);
    raise exception 'Stale writer was incorrectly accepted';
  exception when sqlstate 'PT409' then
    null; -- Required: stale writes are rejected atomically.
  end;
  if (public.bagvision_load_v1()->>'revision')::bigint <> old_revision + 1 then
    raise exception 'Rejected write changed state';
  end if;
end $$;
reset role;
rollback;
select 'bagvision grants/RLS/RPC/CAS checks passed; test writes rolled back' as result;
