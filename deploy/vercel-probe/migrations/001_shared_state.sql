-- Run ONLY in the NEW Supabase project's SQL Editor, as postgres.
-- No local data is imported. This transaction is safe to re-run.
begin;

do $$
begin
  if not exists (select 1 from storage.buckets where id = 'bag-photos' and public = false) then
    raise exception 'Create the PRIVATE bag-photos bucket before applying this migration';
  end if;
end $$;

create schema if not exists bagvision_private;
revoke all on schema bagvision_private from public, anon, authenticated;
grant usage on schema bagvision_private to service_role;

-- One optimistic-concurrency aggregate preserves the existing Store transactions.
-- Payload contains rows and private object paths, NEVER JPEG bytes or API keys.
create table if not exists bagvision_private.shared_state (
  singleton boolean primary key default true check (singleton),
  revision bigint not null default 0 check (revision >= 0),
  payload jsonb,
  updated_at timestamptz not null default now(),
  check (payload is null or jsonb_typeof(payload) = 'object')
);
alter table bagvision_private.shared_state enable row level security;
revoke all on bagvision_private.shared_state from public, anon, authenticated, service_role;
grant select, update on bagvision_private.shared_state to service_role;
drop policy if exists backend_only on bagvision_private.shared_state;
create policy backend_only on bagvision_private.shared_state
  for all to service_role using (true) with check (true);
insert into bagvision_private.shared_state(singleton) values (true) on conflict do nothing;

create or replace function public.bagvision_status_v1()
returns jsonb language sql security invoker set search_path = '' as $$
  select jsonb_build_object('migration', 'bagvision-shared-v1', 'schema_version', 1,
    'revision', revision, 'initialized', payload is not null)
  from bagvision_private.shared_state where singleton = true;
$$;

create or replace function public.bagvision_load_v1()
returns jsonb language sql security invoker set search_path = '' as $$
  select jsonb_build_object('schema_version', 1, 'revision', revision, 'payload', payload)
  from bagvision_private.shared_state where singleton = true;
$$;

create or replace function public.bagvision_commit_v1(expected_revision bigint, new_payload jsonb)
returns jsonb language plpgsql security invoker set search_path = '' as $$
declare next_revision bigint; item text;
begin
  if new_payload is null or jsonb_typeof(new_payload) <> 'object'
     or (new_payload->>'format') is distinct from 'bagvision-store-v1'
     or pg_column_size(new_payload) > 20971520 then
    raise sqlstate 'PT400' using message = 'invalid_bagvision_state';
  end if;
  foreach item in array array['flights','zones','bags','photos','observations','alerts','actions','meta','sessions'] loop
    if jsonb_typeof(new_payload->'tables'->item) is distinct from 'array' then
      raise sqlstate 'PT400' using message = 'invalid_bagvision_table';
    end if;
  end loop;
  -- UPDATE rechecks revision after waiting on a concurrent writer's row lock.
  -- A lost comparison rolls back the entire RPC; no partial action is committed.
  update bagvision_private.shared_state
    set payload = new_payload, revision = revision + 1, updated_at = now()
    where singleton = true and revision = expected_revision
    returning revision into next_revision;
  if not found then
    raise sqlstate 'PT409' using message = 'bagvision_revision_conflict';
  end if;
  return jsonb_build_object('revision', next_revision);
end;
$$;

-- Explicit grants: works when automatic grants for new objects are disabled.
revoke all on function public.bagvision_status_v1() from public, anon, authenticated;
revoke all on function public.bagvision_load_v1() from public, anon, authenticated;
revoke all on function public.bagvision_commit_v1(bigint,jsonb) from public, anon, authenticated;
grant execute on function public.bagvision_status_v1() to service_role;
grant execute on function public.bagvision_load_v1() to service_role;
grant execute on function public.bagvision_commit_v1(bigint,jsonb) to service_role;

notify pgrst, 'reload schema';
commit;

-- Returns version/booleans only; no sessions, keys or user data.
select public.bagvision_status_v1();
