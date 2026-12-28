-- NanoChat: bottle lifecycle, replies, reports and Fly trip history.
begin;

alter table public.bottles add column if not exists status text not null default 'floating';
alter table public.bottles drop constraint if exists bottles_status_check;
alter table public.bottles add constraint bottles_status_check
  check (status in ('floating','picked','returned','expired'));
alter table public.bottles add column if not exists picked_at timestamptz;
alter table public.bottles add column if not exists returned_at timestamptz;

create table if not exists public.bottle_replies (
  id uuid primary key default gen_random_uuid(),
  bottle_id uuid not null references public.bottles(id) on delete cascade,
  author_id uuid not null references public.profiles(id) on delete cascade,
  body text not null check(length(trim(body)) between 1 and 1000),
  created_at timestamptz not null default now()
);
create index if not exists bottle_replies_bottle on public.bottle_replies(bottle_id, created_at);
alter table public.bottle_replies enable row level security;
revoke all on public.bottle_replies from anon, authenticated;

create or replace function public.pick_bottle()
returns table(
  id uuid, author_id uuid, body text, created_at timestamptz,
  author_name text, author_country_code text, author_country_name text,
  origin_country_code text, origin_country_name text
)
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user(); chosen uuid;
begin
  perform pg_advisory_xact_lock(hashtextextended(me::text,0));
  if (select count(*) from public.bottles where claimed_by = me) >= 10 then
    raise exception 'claim limit';
  end if;
  select b.id into chosen from public.bottles b
    where b.author_id <> me and b.claimed_by is null and b.status = 'floating'
      and b.expires_at > now() and not public.is_blocked(me, b.author_id)
    order by b.created_at
    for update skip locked
    limit 1;
  update public.bottles set claimed_by = me, status = 'picked', picked_at = now()
    where id = chosen;
  return query
    select b.id, b.author_id, b.body, b.created_at,
           p.display_name, p.country_code, p.country_name,
           b.origin_country_code, b.origin_country_name
    from public.bottles b
    join public.profiles p on p.id = b.author_id
    where b.id = chosen;
end $$;

create or replace function public.release_bottle(bottle_id uuid) returns boolean
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user();
begin
  update public.bottles set claimed_by = null, status = 'returned', returned_at = now()
    where id = bottle_id and claimed_by = me;
  return found;
end $$;

create or replace function public.my_bottles()
returns table(
  id uuid, body text, created_at timestamptz, expires_at timestamptz, status text,
  claimed_by uuid, picked_at timestamptz, returned_at timestamptz,
  claimed_by_name text, claimed_by_country_code text, claimed_by_country_name text,
  origin_country_code text, origin_country_name text
)
language sql security definer set search_path = '' as $$
  select b.id, b.body, b.created_at, b.expires_at, b.status,
         b.claimed_by, b.picked_at, b.returned_at,
         p.display_name, p.country_code, p.country_name,
         b.origin_country_code, b.origin_country_name
  from public.bottles b
  left join public.profiles p on p.id = b.claimed_by
  where b.author_id = public.require_user()
  order by b.created_at desc
  limit 30;
$$;

create or replace function public.reply_bottle(target_bottle uuid, message_body text) returns uuid
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := public.require_user();
  bottle public.bottles%rowtype;
  reply_id uuid;
begin
  message_body := trim(coalesce(message_body, ''));
  if length(message_body) not between 1 and 1000 then raise exception 'invalid reply'; end if;
  select * into bottle from public.bottles where id = target_bottle and expires_at > now();
  if bottle.id is null then raise exception 'bottle unavailable'; end if;
  if bottle.author_id <> me and bottle.claimed_by is distinct from me then
    raise exception 'not allowed';
  end if;
  if public.is_blocked(bottle.author_id, me) then raise exception 'blocked'; end if;
  insert into public.bottle_replies(bottle_id, author_id, body)
    values(target_bottle, me, message_body) returning id into reply_id;
  return reply_id;
end $$;

create or replace function public.bottle_replies(target_bottle uuid)
returns table(
  id uuid, author_id uuid, author_name text, author_country_code text,
  author_country_name text, body text, created_at timestamptz
)
language sql security definer set search_path = '' as $$
  select r.id, r.author_id, p.display_name, p.country_code, p.country_name,
         r.body, r.created_at
  from public.bottle_replies r
  join public.profiles p on p.id = r.author_id
  join public.bottles b on b.id = r.bottle_id
  where r.bottle_id = target_bottle
    and (b.author_id = public.require_user() or b.claimed_by = public.require_user())
  order by r.created_at asc
  limit 100;
$$;

create or replace function public.report_bottle(target_bottle uuid, reason text) returns void
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := public.require_user();
  bottle_author uuid;
  report_reason text := trim(coalesce(reason, ''));
begin
  if length(report_reason) < 5 then report_reason := 'بلاغ عن عبوة مسيئة'; end if;
  select author_id into bottle_author from public.bottles where id = target_bottle;
  if bottle_author is null then raise exception 'bottle unavailable'; end if;
  if bottle_author = me then raise exception 'cannot report own bottle'; end if;
  insert into public.reports(reporter_id, subject_id, reason)
    values(me, bottle_author, 'بلاغ عبوة: ' || left(report_reason, 900));
end $$;

create or replace function public.trip_history()
returns table(
  session_id uuid, partner_id uuid, display_name text,
  country_code text, country_name text, destination text, created_at timestamptz
)
language sql security definer set search_path = '' as $$
  select s.id, p.id, p.display_name, p.country_code, p.country_name,
         s.destination, s.created_at
  from public.trip_sessions s
  join public.profiles p on p.id =
    case when s.user_a = public.require_user() then s.user_b else s.user_a end
  where s.user_a = public.require_user() or s.user_b = public.require_user()
  order by s.created_at desc
  limit 20;
$$;

revoke execute on function public.pick_bottle(), public.release_bottle(uuid),
  public.my_bottles(), public.reply_bottle(uuid,text), public.bottle_replies(uuid),
  public.report_bottle(uuid,text), public.trip_history()
  from public, anon, authenticated;
grant execute on function public.pick_bottle(), public.release_bottle(uuid),
  public.my_bottles(), public.reply_bottle(uuid,text), public.bottle_replies(uuid),
  public.report_bottle(uuid,text), public.trip_history()
  to authenticated;
commit;
