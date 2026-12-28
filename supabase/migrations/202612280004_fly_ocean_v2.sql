-- NanoChat: country profile, two-sided Fly sessions and richer Ocean bottles.
begin;

alter table public.profiles add column if not exists country_code text not null default '';
alter table public.profiles add column if not exists country_name text not null default '';
alter table public.profiles drop constraint if exists profiles_country_code_check;
alter table public.profiles add constraint profiles_country_code_check
  check (country_code = '' or country_code ~ '^[A-Z]{2}$');

create or replace function public.set_country(new_code text, new_name text) returns void
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user();
begin
  new_code := upper(trim(coalesce(new_code, '')));
  new_name := trim(coalesce(new_name, ''));
  if new_code !~ '^[A-Z]{2}$' or length(new_name) not between 1 and 80 then
    raise exception 'invalid country';
  end if;
  update public.profiles set country_code = new_code, country_name = new_name where id = me;
end $$;

alter table public.trip_waiters add column if not exists destination text not null default '';

create table if not exists public.trip_sessions (
  id uuid primary key default gen_random_uuid(),
  user_a uuid not null references public.profiles(id) on delete cascade,
  user_b uuid not null references public.profiles(id) on delete cascade,
  language text not null,
  interest text not null default '',
  destination text not null default '',
  status text not null default 'matched' check (status in ('matched','active','ended')),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null default (now() + interval '30 minutes'),
  ended_by uuid references public.profiles(id) on delete set null,
  check (user_a <> user_b)
);
create index if not exists trip_sessions_users on public.trip_sessions(user_a, user_b, status);
alter table public.trip_sessions enable row level security;
revoke all on public.trip_sessions from anon, authenticated;

create or replace function public.trip_start(
  trip_language text,
  trip_interest text,
  trip_destination text default ''
)
returns table(
  session_id uuid, partner_id uuid, nano_id bigint, display_name text,
  country_code text, country_name text, status text, destination text
)
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := public.require_user();
  chosen public.trip_waiters%rowtype;
  session_id_value uuid;
begin
  trip_language := trim(coalesce(trip_language, ''));
  trip_interest := trim(coalesce(trip_interest, ''));
  trip_destination := trim(coalesce(trip_destination, ''));
  if length(trip_language) not between 1 and 24 or length(trip_interest) > 40
     or length(trip_destination) > 60 then
    raise exception 'invalid trip';
  end if;
  perform pg_advisory_xact_lock(hashtextextended('nanochat-trip', 0));
  delete from public.trip_waiters where expires_at <= now();
  update public.trip_sessions set status = 'ended'
    where status in ('matched','active') and expires_at <= now();

  select s.id into session_id_value from public.trip_sessions s
    where (s.user_a = me or s.user_b = me) and s.status in ('matched','active')
      and s.expires_at > now()
    order by s.created_at desc limit 1;
  if session_id_value is not null then
    return query
      select s.id,
             p.id,
             p.nano_id,
             p.display_name,
             p.country_code,
             p.country_name,
             s.status,
             s.destination
      from public.trip_sessions s
      join public.profiles p on p.id = case when s.user_a = me then s.user_b else s.user_a end
      where s.id = session_id_value;
    return;
  end if;

  select w.* into chosen
    from public.trip_waiters w
    join public.profiles p on p.id = w.user_id
    where w.user_id <> me
      and w.language = trip_language
      and (trip_interest = '' or w.interest = trip_interest)
      and (trip_destination = '' or w.destination = '' or w.destination = trip_destination)
      and not public.is_blocked(me, w.user_id)
    order by w.created_at
    for update skip locked
    limit 1;

  if chosen.user_id is null then
    insert into public.trip_waiters(user_id, language, interest, destination)
      values(me, trip_language, trip_interest, trip_destination)
      on conflict (user_id) do update
        set language = excluded.language,
            interest = excluded.interest,
            destination = excluded.destination,
            created_at = now(),
            expires_at = now() + interval '10 minutes';
    return;
  end if;

  delete from public.trip_waiters where user_id = chosen.user_id;
  delete from public.trip_waiters where user_id = me;
  delete from public.contact_requests
    where (sender_id = me and recipient_id = chosen.user_id)
       or (sender_id = chosen.user_id and recipient_id = me);
  insert into public.contact_requests(sender_id, recipient_id, status)
    values(chosen.user_id, me, 'accepted');
  insert into public.trip_sessions(user_a, user_b, language, interest, destination)
    values(chosen.user_id, me, trip_language,
           coalesce(nullif(trip_interest, ''), chosen.interest),
           coalesce(nullif(trip_destination, ''), chosen.destination))
    returning id into session_id_value;

  return query
    select s.id,
           p.id,
           p.nano_id,
           p.display_name,
           p.country_code,
           p.country_name,
           s.status,
           s.destination
    from public.trip_sessions s
    join public.profiles p on p.id = chosen.user_id
    where s.id = session_id_value;
end $$;

create or replace function public.trip_status()
returns table(
  session_id uuid, partner_id uuid, nano_id bigint, display_name text,
  country_code text, country_name text, status text, destination text
)
language sql security definer set search_path = '' as $$
  select s.id,
         p.id,
         p.nano_id,
         p.display_name,
         p.country_code,
         p.country_name,
         s.status,
         s.destination
  from public.trip_sessions s
  join public.profiles p on p.id =
    case when s.user_a = public.require_user() then s.user_b else s.user_a end
  where (s.user_a = public.require_user() or s.user_b = public.require_user())
    and s.status in ('matched','active')
    and s.expires_at > now()
  order by s.created_at desc
  limit 1;
$$;

create or replace function public.trip_cancel() returns void
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user();
begin
  delete from public.trip_waiters where user_id = me;
  update public.trip_sessions set status = 'ended', ended_by = me
    where (user_a = me or user_b = me)
      and status in ('matched','active')
      and created_at > now() - interval '2 minutes';
end $$;

create or replace function public.trip_end(session_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user();
begin
  update public.trip_sessions set status = 'ended', ended_by = me
    where id = session_id and (user_a = me or user_b = me)
      and status in ('matched','active');
end $$;

alter table public.bottles add column if not exists origin_country_code text not null default '';
alter table public.bottles add column if not exists origin_country_name text not null default '';

create or replace function public.throw_bottle(message_body text) returns uuid
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := public.require_user();
  result uuid;
  code text;
  cname text;
begin
  perform pg_advisory_xact_lock(hashtextextended(me::text,0));
  if (select count(*) from public.bottles where author_id = me
      and created_at > now() - interval '1 day') >= 5 then
    raise exception 'daily limit';
  end if;
  select p.country_code, p.country_name into code, cname from public.profiles p where p.id = me;
  insert into public.bottles(author_id, body, origin_country_code, origin_country_name)
    values(me, trim(message_body), coalesce(code, ''), coalesce(cname, ''))
    returning id into result;
  return result;
end $$;

drop function if exists public.pick_bottle();
create function public.pick_bottle()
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
    where b.author_id <> me and b.claimed_by is null
      and b.expires_at > now() and not public.is_blocked(me, b.author_id)
    order by b.created_at
    for update skip locked
    limit 1;
  update public.bottles set claimed_by = me where bottles.id = chosen;
  return query
    select b.id, b.author_id, b.body, b.created_at,
           p.display_name, p.country_code, p.country_name,
           b.origin_country_code, b.origin_country_name
    from public.bottles b
    join public.profiles p on p.id = b.author_id
    where b.id = chosen;
end $$;

revoke execute on function public.set_country(text,text), public.trip_start(text,text,text),
  public.trip_status(), public.trip_cancel(), public.trip_end(uuid), public.pick_bottle()
  from public, anon, authenticated;
grant execute on function public.set_country(text,text), public.trip_start(text,text,text),
  public.trip_status(), public.trip_cancel(), public.trip_end(uuid), public.pick_bottle()
  to authenticated;

commit;
