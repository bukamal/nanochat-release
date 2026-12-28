-- NanoChat: push events for bottle pickups, bottle replies and Fly matches.
begin;

alter table public.notification_events drop constraint if exists notification_events_kind_check;
alter table public.notification_events add constraint notification_events_kind_check
  check (kind in ('message','story','contact','story_reply','bottle_pick','bottle_reply','trip_match'));

create or replace function public.queue_bottle_pick_push() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if new.claimed_by is not null and new.claimed_by is distinct from old.claimed_by and new.author_id <> new.claimed_by then
    insert into public.notification_events(user_id, kind, actor_id, peer_id, priority)
      values(new.author_id, 'bottle_pick', new.claimed_by, new.claimed_by, 'normal');
  end if;
  return new;
end $$;
drop trigger if exists nanochat_queue_bottle_pick_push on public.bottles;
create trigger nanochat_queue_bottle_pick_push
after update of claimed_by on public.bottles
for each row execute function public.queue_bottle_pick_push();

create or replace function public.queue_bottle_reply_push() returns trigger
language plpgsql security definer set search_path = '' as $$
declare bottle_author uuid; bottle_claimer uuid;
begin
  select author_id, claimed_by into bottle_author, bottle_claimer
    from public.bottles where id = new.bottle_id;
  if bottle_author is not null and bottle_author <> new.author_id then
    insert into public.notification_events(user_id, kind, actor_id, peer_id, priority)
      values(bottle_author, 'bottle_reply', new.author_id, new.author_id, 'normal');
  end if;
  if bottle_claimer is not null and bottle_claimer <> new.author_id and bottle_claimer <> bottle_author then
    insert into public.notification_events(user_id, kind, actor_id, peer_id, priority)
      values(bottle_claimer, 'bottle_reply', new.author_id, new.author_id, 'normal');
  end if;
  return new;
end $$;
drop trigger if exists nanochat_queue_bottle_reply_push on public.bottle_replies;
create trigger nanochat_queue_bottle_reply_push
after insert on public.bottle_replies
for each row execute function public.queue_bottle_reply_push();

create or replace function public.queue_trip_match_push() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.notification_events(user_id, kind, actor_id, peer_id, priority)
    values(new.user_a, 'trip_match', new.user_b, new.user_b, 'high');
  insert into public.notification_events(user_id, kind, actor_id, peer_id, priority)
    values(new.user_b, 'trip_match', new.user_a, new.user_a, 'high');
  return new;
end $$;
drop trigger if exists nanochat_queue_trip_match_push on public.trip_sessions;
create trigger nanochat_queue_trip_match_push
after insert on public.trip_sessions
for each row execute function public.queue_trip_match_push();

revoke execute on function public.queue_bottle_pick_push(), public.queue_bottle_reply_push(),
  public.queue_trip_match_push() from public, anon, authenticated;
commit;
