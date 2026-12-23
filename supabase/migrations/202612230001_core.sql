-- NanoChat 0.1: transient text delivery, consent-based contacts, public discovery.
begin;

create table public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  nano_id bigint generated always as identity (start with 10000000) unique,
  username text unique check (username ~ '^[a-z][a-z0-9_]{2,23}$'),
  display_name text not null default 'مستخدم نانو' check (length(display_name) between 1 and 60),
  discoverable boolean not null default false,
  created_at timestamptz not null default now()
);

create function public.bootstrap_profile() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.profiles(id) values(new.id);
  return new;
end $$;
create trigger nanochat_signup after insert on auth.users
for each row execute function public.bootstrap_profile();
insert into public.profiles(id) select id from auth.users on conflict do nothing;

create table public.contact_requests (
  sender_id uuid not null references public.profiles(id) on delete cascade,
  recipient_id uuid not null references public.profiles(id) on delete cascade,
  status text not null default 'pending' check(status in ('pending','accepted','rejected')),
  created_at timestamptz not null default now(),
  primary key(sender_id,recipient_id), check(sender_id <> recipient_id)
);
create index contact_requests_recipient on public.contact_requests(recipient_id);

create table public.blocks (
  owner_id uuid not null references public.profiles(id) on delete cascade,
  blocked_id uuid not null references public.profiles(id) on delete cascade,
  primary key(owner_id,blocked_id), check(owner_id <> blocked_id)
);

create table public.envelopes (
  id uuid primary key,
  sender_id uuid not null references public.profiles(id) on delete cascade,
  recipient_id uuid not null references public.profiles(id) on delete cascade,
  body text check(length(body) between 1 and 4000),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null default (now() + interval '7 days'),
  delivered_at timestamptz,
  check(sender_id <> recipient_id)
);
create index envelopes_inbox on public.envelopes(recipient_id,created_at) where delivered_at is null;
create index envelopes_expiry on public.envelopes(expires_at);

create table public.bottles (
  id uuid primary key default gen_random_uuid(),
  author_id uuid not null references public.profiles(id) on delete cascade,
  body text not null check(length(body) between 1 and 1000),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null default (now() + interval '7 days'),
  claimed_by uuid references public.profiles(id) on delete set null
);
create index bottles_expiry on public.bottles(expires_at);

create table public.stories (
  id uuid primary key default gen_random_uuid(),
  author_id uuid not null references public.profiles(id) on delete cascade,
  body text not null check(length(body) between 1 and 700),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null default (now() + interval '24 hours')
);
create index stories_expiry on public.stories(expires_at);

create table public.reports (
  id uuid primary key default gen_random_uuid(),
  reporter_id uuid not null references public.profiles(id) on delete cascade,
  subject_id uuid not null references public.profiles(id) on delete cascade,
  reason text not null check(length(reason) between 5 and 1000),
  created_at timestamptz not null default now()
);

-- All access goes through explicitly authorized RPCs, never direct table writes.
alter table public.profiles enable row level security;
alter table public.contact_requests enable row level security;
alter table public.blocks enable row level security;
alter table public.envelopes enable row level security;
alter table public.bottles enable row level security;
alter table public.stories enable row level security;
alter table public.reports enable row level security;
revoke all on public.profiles, public.contact_requests, public.blocks, public.envelopes,
  public.bottles, public.stories, public.reports from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;

create function public.require_user() returns uuid
language plpgsql stable security definer set search_path = '' as $$
begin
  if auth.uid() is null then raise exception 'authentication required'; end if;
  return auth.uid();
end $$;

create function public.is_blocked(a uuid,b uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists(select 1 from public.blocks where
    (owner_id=a and blocked_id=b) or (owner_id=b and blocked_id=a));
$$;
create function public.are_contacts(a uuid,b uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select not public.is_blocked(a,b) and exists(select 1 from public.contact_requests
    where status='accepted' and ((sender_id=a and recipient_id=b) or (sender_id=b and recipient_id=a)));
$$;

create function public.my_profile() returns setof public.profiles
language sql security definer set search_path = '' as $$
  select * from public.profiles where id=public.require_user();
$$;
create function public.update_profile(new_name text,new_username text,allow_discovery boolean)
returns void language plpgsql security definer set search_path = '' as $$
begin
  update public.profiles set display_name=trim(new_name),username=nullif(lower(trim(new_username)),''),
    discoverable=allow_discovery where id=public.require_user();
end $$;

create function public.search_users(query text)
returns table(id uuid,nano_id bigint,username text,display_name text)
language sql security definer set search_path = '' as $$
  select p.id,p.nano_id,p.username,p.display_name from public.profiles p
  where p.id <> public.require_user() and p.discoverable
    and not public.is_blocked(auth.uid(),p.id)
    and (p.nano_id::text=trim(query) or p.username=lower(ltrim(trim(query),'@')))
  limit 10;
$$;

create function public.request_contact(peer_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user();
begin
  perform pg_advisory_xact_lock(hashtextextended(me::text,0));
  if public.is_blocked(me,peer_id) or not exists(select 1 from public.profiles
      where id=peer_id and discoverable) then raise exception 'unavailable'; end if;
  if (select count(*) from public.contact_requests where sender_id=me
      and created_at > now()-interval '1 day') >= 20 then raise exception 'daily limit'; end if;
  insert into public.contact_requests(sender_id,recipient_id) values(me,peer_id) on conflict do nothing;
end $$;

create function public.contact_list()
returns table(id uuid,nano_id bigint,display_name text,status text,incoming boolean)
language sql security definer set search_path = '' as $$
  select p.id,p.nano_id,p.display_name,r.status,r.recipient_id=auth.uid()
  from public.contact_requests r join public.profiles p on
    p.id=case when r.sender_id=auth.uid() then r.recipient_id else r.sender_id end
  where (r.sender_id=public.require_user() or r.recipient_id=auth.uid())
    and not public.is_blocked(auth.uid(),p.id) order by r.created_at desc limit 200;
$$;
create function public.respond_contact(peer_id uuid,accept boolean) returns void
language plpgsql security definer set search_path = '' as $$
begin
  update public.contact_requests set status=case when accept then 'accepted' else 'rejected' end
  where sender_id=peer_id and recipient_id=public.require_user() and status='pending'
    and not public.is_blocked(auth.uid(),peer_id);
end $$;

create function public.send_message(message_id uuid,peer_id uuid,message_body text) returns void
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user();
begin
  if not public.are_contacts(me,peer_id) then raise exception 'contact approval required'; end if;
  if message_body is null or length(trim(message_body)) not between 1 and 4000 then
    raise exception 'invalid message'; end if;
  perform pg_advisory_xact_lock(hashtextextended(me::text,0));
  -- Tombstones retain IDs through expiry so a retry after ACK cannot redeliver a message.
  if exists(select 1 from public.envelopes where id=message_id and sender_id=me
      and recipient_id=peer_id) then return; end if;
  if (select count(*) from public.envelopes where sender_id=me and
      created_at > now()-interval '1 minute') >= 30 then raise exception 'rate limit'; end if;
  insert into public.envelopes(id,sender_id,recipient_id,body)
    values(message_id,me,peer_id,trim(message_body));
end $$;
create function public.inbox()
returns table(id uuid,sender_id uuid,body text,created_at timestamptz)
language sql security definer set search_path = '' as $$
  select e.id,e.sender_id,e.body,e.created_at from public.envelopes e
  where e.recipient_id=public.require_user() and e.delivered_at is null and e.expires_at>now()
    and not public.is_blocked(auth.uid(),e.sender_id)
  order by e.created_at limit 100;
$$;
create function public.ack_message(message_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
begin
  update public.envelopes set body=null,delivered_at=coalesce(delivered_at,now())
    where id=message_id and recipient_id=public.require_user();
end $$;

create function public.throw_bottle(message_body text) returns uuid
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user(); result uuid;
begin
  perform pg_advisory_xact_lock(hashtextextended(me::text,0));
  if (select count(*) from public.bottles where author_id=me
      and created_at>now()-interval '1 day')>=5 then raise exception 'daily limit'; end if;
  insert into public.bottles(author_id,body) values(me,trim(message_body)) returning id into result;
  return result;
end $$;
create function public.pick_bottle()
returns table(id uuid,author_id uuid,body text,created_at timestamptz)
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user(); chosen uuid;
begin
  perform pg_advisory_xact_lock(hashtextextended(me::text,0));
  if (select count(*) from public.bottles where claimed_by=me)>=10 then
    raise exception 'claim limit'; end if;
  select b.id into chosen from public.bottles b where b.author_id<>me and b.claimed_by is null
    and b.expires_at>now() and not public.is_blocked(me,b.author_id)
    order by b.created_at for update skip locked limit 1;
  update public.bottles set claimed_by=me where bottles.id=chosen;
  return query select b.id,b.author_id,b.body,b.created_at from public.bottles b where b.id=chosen;
end $$;

create function public.publish_story(message_body text) returns void
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user();
begin
  perform pg_advisory_xact_lock(hashtextextended(me::text,0));
  if (select count(*) from public.stories where author_id=me and expires_at>now())>=10 then
    raise exception 'daily limit'; end if;
  insert into public.stories(author_id,body) values(me,trim(message_body));
end $$;
create function public.story_feed()
returns table(id uuid,author_id uuid,display_name text,body text,expires_at timestamptz)
language sql security definer set search_path = '' as $$
  select s.id,s.author_id,p.display_name,s.body,s.expires_at from public.stories s
  join public.profiles p on p.id=s.author_id where s.expires_at>now()
    and (s.author_id=public.require_user() or public.are_contacts(auth.uid(),s.author_id))
  order by s.created_at desc limit 100;
$$;

create function public.block_user(peer_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.blocks values(public.require_user(),peer_id) on conflict do nothing;
end $$;
create function public.report_user(peer_id uuid,report_reason text) returns void
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user();
begin
  perform pg_advisory_xact_lock(hashtextextended(me::text,0));
  if (select count(*) from public.reports where reporter_id=me and
      created_at>now()-interval '1 day')>=10 then raise exception 'daily limit'; end if;
  insert into public.reports(reporter_id,subject_id,reason) values(me,peer_id,report_reason);
end $$;

create function public.cleanup_expired() returns void
language plpgsql security definer set search_path = '' as $$
begin
  delete from public.envelopes where expires_at<=now();
  delete from public.stories where expires_at<=now();
  delete from public.bottles where expires_at<=now();
end $$;

revoke execute on all functions in schema public from public,anon,authenticated;
grant execute on function public.my_profile(),public.update_profile(text,text,boolean),
  public.search_users(text),public.request_contact(uuid),public.contact_list(),
  public.respond_contact(uuid,boolean),public.send_message(uuid,uuid,text),public.inbox(),
  public.ack_message(uuid),public.throw_bottle(text),public.pick_bottle(),
  public.publish_story(text),public.story_feed(),public.block_user(uuid),public.report_user(uuid,text)
  to authenticated;
grant execute on function public.cleanup_expired() to service_role;

commit;
