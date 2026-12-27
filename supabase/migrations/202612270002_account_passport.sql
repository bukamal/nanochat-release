-- NanoChat 0.3: account deletion, trip passport stamps and bottle release.
begin;

create table public.trip_stamps (
  id bigint generated always as identity primary key,
  user_id uuid not null references public.profiles(id) on delete cascade,
  partner_id uuid not null references public.profiles(id) on delete cascade,
  created_at timestamptz not null default now(),
  check (user_id <> partner_id)
);
create index trip_stamps_user on public.trip_stamps(user_id);
alter table public.trip_stamps enable row level security;
revoke all on public.trip_stamps from anon, authenticated;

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
  insert into public.trip_stamps(user_id, partner_id)
    values(me, chosen.user_id), (chosen.user_id, me);
  return query
    select p.id, p.nano_id, p.display_name from public.profiles p where p.id = chosen.user_id;
end $$;

create or replace function public.trip_passport()
returns table(trips bigint, partners bigint)
language sql security definer set search_path = '' as $$
  select count(*)::bigint, count(distinct partner_id)::bigint
  from public.trip_stamps
  where user_id = public.require_user();
$$;

create or replace function public.release_bottle(bottle_id uuid) returns boolean
language plpgsql security definer set search_path = '' as $$
begin
  update public.bottles set claimed_by = null
    where id = bottle_id and claimed_by = public.require_user();
  return found;
end $$;

create or replace function public.delete_my_account() returns void
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := public.require_user();
begin
  delete from auth.users where id = me;
end $$;

revoke execute on function public.find_trip(text, text), public.trip_passport(),
  public.release_bottle(uuid), public.delete_my_account()
  from public, anon, authenticated;
grant execute on function public.find_trip(text, text), public.trip_passport(),
  public.release_bottle(uuid), public.delete_my_account()
  to authenticated;

commit;
