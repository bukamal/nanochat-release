-- NanoChat: encrypted image and voice bottles with temporary media access.
begin;

create table if not exists public.bottle_media (
  id uuid primary key,
  bottle_id uuid not null references public.bottles(id) on delete cascade,
  sender_id uuid not null references public.profiles(id) on delete cascade,
  storage_path text not null unique,
  size_bytes integer not null check(size_bytes between 1 and 10485760),
  content_type text not null check(length(content_type) between 1 and 120),
  duration_ms integer check(duration_ms is null or duration_ms between 0 and 600000),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null default (now() + interval '7 days')
);
create index if not exists bottle_media_bottle on public.bottle_media(bottle_id);
create index if not exists bottle_media_expiry on public.bottle_media(expires_at);
alter table public.bottle_media enable row level security;
revoke all on public.bottle_media from anon, authenticated;

create or replace function public.media_access(object_name text) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists(
    select 1 from public.media m
    where m.storage_path = object_name
      and (m.sender_id = auth.uid() or m.recipient_id = auth.uid())
      and m.expires_at > now()
  ) or exists(
    select 1 from public.bottle_media bm
    join public.bottles b on b.id = bm.bottle_id
    where bm.storage_path = object_name
      and (bm.sender_id = auth.uid() or b.claimed_by = auth.uid() or b.author_id = auth.uid())
      and bm.expires_at > now()
  );
$$;

create or replace function public.throw_bottle_v3(
  message_body text,
  bottle_language text default '',
  bottle_region text default '',
  bottle_topic text default '',
  release_hours integer default 0,
  bottle_kind text default 'text',
  media_id uuid default null,
  storage_path text default '',
  size_bytes integer default null,
  content_type text default '',
  duration_ms integer default null
) returns uuid
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := public.require_user();
  result uuid;
  code text;
  cname text;
  release_time timestamptz;
begin
  message_body := coalesce(message_body, '');
  bottle_language := trim(coalesce(bottle_language, ''));
  bottle_region := trim(coalesce(bottle_region, ''));
  bottle_topic := trim(coalesce(bottle_topic, ''));
  bottle_kind := coalesce(nullif(trim(bottle_kind), ''), 'text');
  if bottle_kind not in ('text','image','audio')
     or length(message_body) > 4000
     or length(bottle_language) > 24 or length(bottle_region) > 40
     or length(bottle_topic) > 40 or release_hours not between 0 and 168 then
    raise exception 'invalid bottle';
  end if;
  if bottle_kind = 'text' and length(trim(message_body)) not between 1 and 1000 then
    raise exception 'invalid bottle text';
  end if;
  if bottle_kind <> 'text' then
    if media_id is null or storage_path <> me::text || '/' || media_id::text || '.bin'
       or size_bytes is null or size_bytes not between 1 and 10485760
       or length(content_type) not between 1 and 120 then
      raise exception 'invalid bottle media';
    end if;
  end if;
  perform pg_advisory_xact_lock(hashtextextended(me::text,0));
  if (select count(*) from public.bottles where author_id = me
      and created_at > now() - interval '1 day') >= 5 then
    raise exception 'daily limit';
  end if;
  select p.country_code, p.country_name into code, cname from public.profiles p where p.id = me;
  release_time := now() + make_interval(hours => release_hours);
  insert into public.bottles(
    author_id, body, origin_country_code, origin_country_name,
    language, region, topic, release_at, expires_at
  ) values(
    me, message_body, coalesce(code, ''), coalesce(cname, ''),
    bottle_language, bottle_region, bottle_topic, release_time, release_time + interval '7 days'
  ) returning id into result;
  if bottle_kind <> 'text' then
    insert into public.bottle_media(
      id, bottle_id, sender_id, storage_path, size_bytes, content_type, duration_ms, expires_at
    ) values(
      media_id, result, me, storage_path, size_bytes, content_type, duration_ms,
      release_time + interval '7 days'
    );
  end if;
  return result;
end $$;

create or replace function public.expired_media()
returns table(storage_path text)
language sql stable security definer set search_path = '' as $$
  select m.storage_path from public.media m where m.expires_at <= now()
  union all
  select bm.storage_path from public.bottle_media bm where bm.expires_at <= now()
  limit 200;
$$;

create or replace function public.cleanup_expired() returns void
language plpgsql security definer set search_path = '' as $$
begin
  delete from public.envelopes where expires_at <= now();
  delete from public.stories where expires_at <= now();
  delete from public.bottles where expires_at <= now();
  delete from public.bottle_media where expires_at <= now();
  delete from public.trip_waiters where expires_at <= now();
  delete from public.media where expires_at <= now();
  delete from public.notification_events where expires_at <= now();
end $$;

revoke execute on function public.throw_bottle_v3(text,text,text,text,integer,text,uuid,text,integer,text,integer),
  public.media_access(text), public.expired_media(), public.cleanup_expired()
  from public, anon, authenticated;
grant execute on function public.throw_bottle_v3(text,text,text,text,integer,text,uuid,text,integer,text,integer)
  to authenticated;
grant execute on function public.media_access(text) to authenticated;
grant execute on function public.expired_media(), public.cleanup_expired() to service_role;
commit;
