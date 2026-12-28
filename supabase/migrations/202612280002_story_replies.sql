-- NanoChat 0.4.1: story views, reply stats and story-reply push events.
begin;

alter table public.notification_events drop constraint if exists notification_events_kind_check;
alter table public.notification_events add constraint notification_events_kind_check
  check (kind in ('message','story','contact','story_reply'));
alter table public.notification_events add column if not exists message_id uuid;

create or replace function public.queue_envelope_push() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.notification_events(user_id, kind, actor_id, peer_id, priority, message_id)
  values (new.recipient_id, 'message', new.sender_id, new.sender_id, 'high', new.id);
  return new;
end $$;

create table if not exists public.story_views (
  story_id uuid not null references public.stories(id) on delete cascade,
  viewer_id uuid not null references public.profiles(id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key(story_id, viewer_id)
);

create table if not exists public.story_replies (
  id uuid primary key default gen_random_uuid(),
  story_id uuid not null references public.stories(id) on delete cascade,
  replier_id uuid not null references public.profiles(id) on delete cascade,
  message_id uuid not null references public.envelopes(id) on delete cascade,
  created_at timestamptz not null default now(),
  unique(story_id, message_id)
);
create index if not exists story_replies_story on public.story_replies(story_id);

alter table public.story_views enable row level security;
alter table public.story_replies enable row level security;
revoke all on public.story_views, public.story_replies from anon, authenticated;

create or replace function public.mark_story_view(sid uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := public.require_user();
  owner uuid;
begin
  select author_id into owner from public.stories where id = sid and expires_at > now();
  if owner is null or owner = me or public.is_blocked(me, owner) then
    return;
  end if;
  insert into public.story_views(story_id, viewer_id) values (sid, me)
  on conflict(story_id, viewer_id) do nothing;
end $$;

create or replace function public.record_story_reply(sid uuid, mid uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := public.require_user();
  owner uuid;
begin
  select author_id into owner from public.stories where id = sid and expires_at > now();
  if owner is null or owner = me or not public.are_contacts(me, owner)
     or public.is_blocked(me, owner) or public.is_blocked(owner, me) then
    raise exception 'not allowed';
  end if;
  if not exists(select 1 from public.envelopes where id = mid and sender_id = me) then
    raise exception 'message not found';
  end if;
  insert into public.story_replies(story_id, replier_id, message_id)
  values (sid, me, mid)
  on conflict(story_id, message_id) do nothing;
  delete from public.notification_events
    where message_id = mid and kind = 'message' and user_id = owner;
  insert into public.notification_events(user_id, kind, actor_id, peer_id, priority, message_id)
  values (owner, 'story_reply', me, me, 'high', mid);
end $$;

create or replace function public.my_story_stats()
returns table(story_id uuid, views bigint, replies bigint)
language sql stable security definer set search_path = '' as $$
  select s.id,
         (select count(*) from public.story_views v where v.story_id = s.id),
         (select count(*) from public.story_replies r where r.story_id = s.id)
  from public.stories s
  where s.author_id = public.require_user() and s.expires_at > now()
  order by s.created_at desc;
$$;

revoke execute on function public.mark_story_view(uuid), public.record_story_reply(uuid, uuid),
  public.my_story_stats() from public, anon, authenticated;
grant execute on function public.mark_story_view(uuid), public.record_story_reply(uuid, uuid),
  public.my_story_stats() to authenticated;

commit;
