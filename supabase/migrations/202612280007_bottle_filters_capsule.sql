-- NanoChat: bottle language/region/topic filters and time capsules.
begin;

alter table public.bottles add column if not exists language text not null default '';
alter table public.bottles add column if not exists region text not null default '';
alter table public.bottles add column if not exists topic text not null default '';
alter table public.bottles add column if not exists release_at timestamptz not null default now();

create or replace function public.throw_bottle_v2(
  message_body text,
  bottle_language text default '',
  bottle_region text default '',
  bottle_topic text default '',
  release_hours integer default 0
) returns uuid
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := public.require_user();
  result uuid;
  code text;
  cname text;
  release_time timestamptz;
begin
  message_body := trim(coalesce(message_body, ''));
  bottle_language := trim(coalesce(bottle_language, ''));
  bottle_region := trim(coalesce(bottle_region, ''));
  bottle_topic := trim(coalesce(bottle_topic, ''));
  if length(message_body) not between 1 and 1000
     or length(bottle_language) > 24 or length(bottle_region) > 40
     or length(bottle_topic) > 40 or release_hours not between 0 and 168 then
    raise exception 'invalid bottle';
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
  return result;
end $$;

create or replace function public.pick_bottle_filtered(
  bottle_language text default '',
  bottle_region text default '',
  bottle_topic text default ''
)
returns table(
  id uuid, author_id uuid, body text, created_at timestamptz,
  author_name text, author_country_code text, author_country_name text,
  origin_country_code text, origin_country_name text,
  language text, region text, topic text, release_at timestamptz
)
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user(); chosen uuid;
begin
  bottle_language := trim(coalesce(bottle_language, ''));
  bottle_region := trim(coalesce(bottle_region, ''));
  bottle_topic := trim(coalesce(bottle_topic, ''));
  perform pg_advisory_xact_lock(hashtextextended(me::text,0));
  if (select count(*) from public.bottles where claimed_by = me) >= 10 then
    raise exception 'claim limit';
  end if;
  select b.id into chosen from public.bottles b
    where b.author_id <> me and b.claimed_by is null and b.status = 'floating'
      and b.expires_at > now() and b.release_at <= now()
      and (bottle_language = '' or b.language = bottle_language)
      and (bottle_region = '' or b.region = bottle_region)
      and (bottle_topic = '' or b.topic = bottle_topic)
      and not public.is_blocked(me, b.author_id)
    order by b.created_at
    for update skip locked
    limit 1;
  update public.bottles set claimed_by = me, status = 'picked', picked_at = now()
    where id = chosen;
  return query
    select b.id, b.author_id, b.body, b.created_at,
           p.display_name, p.country_code, p.country_name,
           b.origin_country_code, b.origin_country_name,
           b.language, b.region, b.topic, b.release_at
    from public.bottles b
    join public.profiles p on p.id = b.author_id
    where b.id = chosen;
end $$;

create or replace function public.my_bottles_v2()
returns table(
  id uuid, body text, created_at timestamptz, expires_at timestamptz, status text,
  claimed_by uuid, picked_at timestamptz, returned_at timestamptz,
  claimed_by_name text, claimed_by_country_code text, claimed_by_country_name text,
  origin_country_code text, origin_country_name text,
  language text, region text, topic text, release_at timestamptz
)
language sql security definer set search_path = '' as $$
  select b.id, b.body, b.created_at, b.expires_at, b.status,
         b.claimed_by, b.picked_at, b.returned_at,
         p.display_name, p.country_code, p.country_name,
         b.origin_country_code, b.origin_country_name,
         b.language, b.region, b.topic, b.release_at
  from public.bottles b
  left join public.profiles p on p.id = b.claimed_by
  where b.author_id = public.require_user()
  order by b.created_at desc
  limit 30;
$$;

revoke execute on function public.throw_bottle_v2(text,text,text,text,integer),
  public.pick_bottle_filtered(text,text,text), public.my_bottles_v2()
  from public, anon, authenticated;
grant execute on function public.throw_bottle_v2(text,text,text,text,integer),
  public.pick_bottle_filtered(text,text,text), public.my_bottles_v2()
  to authenticated;
commit;
