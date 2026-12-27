-- NanoChat 0.2: Nano Fly matchmaking, contact removal and block controls.
begin;

create table public.trip_waiters (
  user_id uuid primary key references public.profiles(id) on delete cascade,
  language text not null check(length(trim(language)) between 1 and 24),
  interest text not null default '' check(length(trim(interest)) <= 40),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null default (now() + interval '10 minutes')
);
create index trip_waiters_expiry on public.trip_waiters(expires_at);

alter table public.trip_waiters enable row level security;
revoke all on public.trip_waiters from anon, authenticated;

create or replace function public.find_trip(trip_language text, trip_interest text)
returns table(id uuid, nano_id bigint, display_name text)
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := public.require_user();
  chosen public.trip_waiters%rowtype;
begin
  trip_language := trim(coalesce(trip_language, ''));
  trip_interest := trim(coalesce(trip_interest, ''));
  if length(trip_language) not between 1 and 24 or length(trip_interest) > 40 then
    raise exception 'invalid trip';
  end if;
  perform pg_advisory_xact_lock(hashtextextended('nanochat-trip', 0));
  delete from public.trip_waiters where expires_at <= now();
  select w.* into chosen from public.trip_waiters w
    where w.user_id <> me
      and w.language = trip_language
      and (trip_interest = '' or w.interest = trip_interest)
      and not public.is_blocked(me, w.user_id)
    order by w.created_at
    for update skip locked
    limit 1;
  if chosen.user_id is null then
    insert into public.trip_waiters(user_id, language, interest)
      values(me, trip_language, trip_interest)
      on conflict (user_id) do update
        set language = excluded.language,
            interest = excluded.interest,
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
    values(me, chosen.user_id, 'accepted');
  return query
    select p.id, p.nano_id, p.display_name from public.profiles p where p.id = chosen.user_id;
end $$;

create or replace function public.cancel_trip() returns void
language sql security definer set search_path = '' as $$
  delete from public.trip_waiters where user_id = public.require_user();
$$;

create or replace function public.remove_contact(peer_id uuid) returns void
language sql security definer set search_path = '' as $$
  delete from public.contact_requests
  where (sender_id = public.require_user() and recipient_id = peer_id)
     or (sender_id = peer_id and recipient_id = public.require_user());
$$;

create or replace function public.blocked_users()
returns table(id uuid, nano_id bigint, display_name text)
language sql security definer set search_path = '' as $$
  select p.id, p.nano_id, p.display_name
  from public.blocks b
  join public.profiles p on p.id = b.blocked_id
  where b.owner_id = public.require_user()
  order by p.display_name
  limit 200;
$$;

create or replace function public.unblock_user(peer_id uuid) returns void
language sql security definer set search_path = '' as $$
  delete from public.blocks
  where owner_id = public.require_user() and blocked_id = peer_id;
$$;

create or replace function public.cleanup_expired() returns void
language plpgsql security definer set search_path = '' as $$
begin
  delete from public.envelopes where expires_at <= now();
  delete from public.stories where expires_at <= now();
  delete from public.bottles where expires_at <= now();
  delete from public.trip_waiters where expires_at <= now();
end $$;

revoke execute on function public.find_trip(text, text), public.cancel_trip(),
  public.remove_contact(uuid), public.blocked_users(), public.unblock_user(uuid)
  from public, anon, authenticated;
revoke execute on function public.cleanup_expired() from public, anon, authenticated;
grant execute on function public.find_trip(text, text), public.cancel_trip(),
  public.remove_contact(uuid), public.blocked_users(), public.unblock_user(uuid)
  to authenticated;
grant execute on function public.cleanup_expired() to service_role;

commit;
