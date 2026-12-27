-- NanoChat 0.3.8: encrypted temporary media metadata and private storage policies.
begin;

create table if not exists public.media (
  id uuid primary key,
  sender_id uuid not null references public.profiles(id) on delete cascade,
  recipient_id uuid not null references public.profiles(id) on delete cascade,
  storage_path text not null unique,
  size_bytes integer not null check(size_bytes between 1 and 10485760),
  content_type text not null check(length(content_type) between 1 and 120),
  duration_ms integer check(duration_ms is null or duration_ms between 0 and 600000),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null default (now() + interval '7 days'),
  check(sender_id <> recipient_id)
);
create index if not exists media_recipient on public.media(recipient_id, created_at desc);
create index if not exists media_expiry on public.media(expires_at);

alter table public.media enable row level security;
revoke all on public.media from anon, authenticated;

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('nanochat-media', 'nanochat-media', false, 10485760, array['application/octet-stream'])
on conflict (id) do update
  set public = false,
      file_size_limit = 10485760,
      allowed_mime_types = array['application/octet-stream'];

create or replace function public.media_access(object_name text) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists(
    select 1 from public.media m
    where m.storage_path = object_name
      and (m.sender_id = auth.uid() or m.recipient_id = auth.uid())
      and m.expires_at > now()
  );
$$;

create or replace function public.create_media(
  media_id uuid, recipient_id uuid, storage_path text, size_bytes integer,
  content_type text, duration_ms integer default null
) returns void
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := public.require_user();
begin
  if me = recipient_id
     or not public.are_contacts(me, recipient_id)
     or public.is_blocked(me, recipient_id)
     or public.is_blocked(recipient_id, me) then
    raise exception 'not allowed';
  end if;
  if storage_path <> me::text || '/' || media_id::text || '.bin' then
    raise exception 'invalid media path';
  end if;
  if size_bytes not between 1 and 10485760 or length(content_type) not between 1 and 120 then
    raise exception 'invalid media metadata';
  end if;
  if (select count(*) from public.media where sender_id = me and created_at > now() - interval '1 day') >= 50 then
    raise exception 'daily limit';
  end if;
  insert into public.media(id, sender_id, recipient_id, storage_path, size_bytes, content_type, duration_ms)
  values (media_id, me, recipient_id, storage_path, size_bytes, content_type, duration_ms);
end $$;

create or replace function public.expired_media()
returns table(storage_path text)
language sql stable security definer set search_path = '' as $$
  select m.storage_path from public.media m where m.expires_at <= now() limit 200;
$$;

create or replace function public.cleanup_expired() returns void
language plpgsql security definer set search_path = '' as $$
begin
  delete from public.envelopes where expires_at <= now();
  delete from public.stories where expires_at <= now();
  delete from public.bottles where expires_at <= now();
  delete from public.trip_waiters where expires_at <= now();
  delete from public.media where expires_at <= now();
end $$;

drop policy if exists "nanochat_media_insert" on storage.objects;
create policy "nanochat_media_insert" on storage.objects
for insert to authenticated
with check (
  bucket_id = 'nanochat-media'
  and split_part(name, '/', 1) = auth.uid()::text
);

drop policy if exists "nanochat_media_read" on storage.objects;
create policy "nanochat_media_read" on storage.objects
for select to authenticated
using (bucket_id = 'nanochat-media' and public.media_access(name));

drop policy if exists "nanochat_media_delete" on storage.objects;
create policy "nanochat_media_delete" on storage.objects
for delete to authenticated
using (
  bucket_id = 'nanochat-media'
  and split_part(name, '/', 1) = auth.uid()::text
);

revoke execute on function public.media_access(text), public.create_media(uuid, uuid, text, integer, text, integer),
  public.expired_media(), public.cleanup_expired()
  from public, anon, authenticated;
grant execute on function public.media_access(text) to authenticated;
grant execute on function public.create_media(uuid, uuid, text, integer, text, integer) to authenticated;
grant execute on function public.expired_media(), public.cleanup_expired() to service_role;

commit;
