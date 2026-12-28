-- NanoChat 0.4.2: server-side notification preferences and muted conversations.
begin;

create table if not exists public.notification_preferences (
  user_id uuid primary key references public.profiles(id) on delete cascade,
  messages_enabled boolean not null default true,
  stories_enabled boolean not null default true,
  story_replies_enabled boolean not null default true,
  quiet_hours_enabled boolean not null default false,
  quiet_start smallint not null default 22 check (quiet_start between 0 and 23),
  quiet_end smallint not null default 8 check (quiet_end between 0 and 23),
  timezone_offset_minutes smallint not null default 0 check (timezone_offset_minutes between -840 and 840),
  updated_at timestamptz not null default now()
);

create table if not exists public.muted_conversations (
  user_id uuid not null references public.profiles(id) on delete cascade,
  peer_id uuid not null references public.profiles(id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key(user_id, peer_id),
  check(user_id <> peer_id)
);

alter table public.notification_preferences enable row level security;
alter table public.muted_conversations enable row level security;
revoke all on public.notification_preferences, public.muted_conversations from anon, authenticated;

create or replace function public.get_notification_preferences()
returns setof public.notification_preferences
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user();
begin
  insert into public.notification_preferences(user_id) values (me)
  on conflict(user_id) do nothing;
  return query select * from public.notification_preferences where user_id = me;
end $$;

create or replace function public.update_notification_preferences(
  new_messages boolean, new_stories boolean, new_replies boolean,
  new_quiet_enabled boolean, new_quiet_start integer, new_quiet_end integer,
  new_timezone_offset integer
) returns void
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user();
begin
  if new_quiet_start not between 0 and 23 or new_quiet_end not between 0 and 23
     or new_timezone_offset not between -840 and 840 then
    raise exception 'invalid notification preferences';
  end if;
  insert into public.notification_preferences(
    user_id, messages_enabled, stories_enabled, story_replies_enabled,
    quiet_hours_enabled, quiet_start, quiet_end, timezone_offset_minutes, updated_at
  ) values (me, new_messages, new_stories, new_replies, new_quiet_enabled,
            new_quiet_start, new_quiet_end, new_timezone_offset, now())
  on conflict(user_id) do update set
    messages_enabled = excluded.messages_enabled,
    stories_enabled = excluded.stories_enabled,
    story_replies_enabled = excluded.story_replies_enabled,
    quiet_hours_enabled = excluded.quiet_hours_enabled,
    quiet_start = excluded.quiet_start,
    quiet_end = excluded.quiet_end,
    timezone_offset_minutes = excluded.timezone_offset_minutes,
    updated_at = now();
end $$;

drop function if exists public.set_conversation_muted(uuid, boolean);
create function public.set_conversation_muted(target_peer uuid, muted boolean) returns void
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user();
begin
  if target_peer = me then raise exception 'invalid peer'; end if;
  if muted then
    insert into public.muted_conversations(user_id, peer_id) values (me, target_peer)
    on conflict(user_id, peer_id) do nothing;
  else
    delete from public.muted_conversations where user_id = me and peer_id = target_peer;
  end if;
end $$;

create or replace function public.muted_peer_ids()
returns table(peer_id uuid)
language sql stable security definer set search_path = '' as $$
  select m.peer_id from public.muted_conversations m where m.user_id = public.require_user();
$$;

revoke execute on function public.get_notification_preferences(), public.update_notification_preferences(
  boolean, boolean, boolean, boolean, integer, integer, integer),
  public.set_conversation_muted(uuid, boolean), public.muted_peer_ids()
  from public, anon, authenticated;
grant execute on function public.get_notification_preferences(), public.update_notification_preferences(
  boolean, boolean, boolean, boolean, integer, integer, integer),
  public.set_conversation_muted(uuid, boolean), public.muted_peer_ids()
  to authenticated;

commit;
