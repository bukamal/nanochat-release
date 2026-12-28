-- NanoChat 0.4.0: Android FCM device tokens and generic push notification outbox.
begin;

create table if not exists public.device_tokens (
  id bigint generated always as identity primary key,
  user_id uuid not null references public.profiles(id) on delete cascade,
  token text not null unique check(length(token) between 20 and 4096),
  platform text not null default 'android' check(platform in ('android','ios','web')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  last_seen_at timestamptz not null default now()
);
create index if not exists device_tokens_user on public.device_tokens(user_id);

create table if not exists public.notification_events (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  kind text not null check(kind in ('message','story','contact')),
  actor_id uuid references public.profiles(id) on delete set null,
  peer_id uuid,
  priority text not null default 'normal' check(priority in ('low','normal','high')),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null default (now() + interval '24 hours'),
  processed_at timestamptz,
  attempts integer not null default 0,
  last_error text
);
create index if not exists notification_events_pending
  on public.notification_events(created_at) where processed_at is null;
create index if not exists notification_events_user
  on public.notification_events(user_id, created_at desc);

alter table public.device_tokens enable row level security;
alter table public.notification_events enable row level security;
revoke all on public.device_tokens, public.notification_events from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;

create or replace function public.register_device_token(
  new_token text, new_platform text default 'android'
) returns void
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user();
begin
  if length(trim(coalesce(new_token, ''))) < 20
     or new_platform not in ('android','ios','web') then
    raise exception 'invalid device token';
  end if;
  insert into public.device_tokens(user_id, token, platform)
  values (me, trim(new_token), new_platform)
  on conflict (token) do update
    set user_id = excluded.user_id,
        platform = excluded.platform,
        updated_at = now(),
        last_seen_at = now();
end $$;

create or replace function public.unregister_device_token(old_token text) returns void
language sql security definer set search_path = '' as $$
  delete from public.device_tokens
  where user_id = public.require_user() and token = old_token;
$$;

create or replace function public.queue_envelope_push() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.notification_events(user_id, kind, actor_id, peer_id, priority)
  values (new.recipient_id, 'message', new.sender_id, new.sender_id, 'high');
  return new;
end $$;

drop trigger if exists nanochat_queue_envelope_push on public.envelopes;
create trigger nanochat_queue_envelope_push
after insert on public.envelopes
for each row execute function public.queue_envelope_push();

create or replace function public.queue_contact_push() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if new.status = 'pending' then
    insert into public.notification_events(user_id, kind, actor_id, peer_id, priority)
    values (new.recipient_id, 'contact', new.sender_id, new.sender_id, 'normal');
  end if;
  return new;
end $$;

drop trigger if exists nanochat_queue_contact_push on public.contact_requests;
create trigger nanochat_queue_contact_push
after insert on public.contact_requests
for each row execute function public.queue_contact_push();

create or replace function public.cleanup_expired() returns void
language plpgsql security definer set search_path = '' as $$
begin
  delete from public.envelopes where expires_at <= now();
  delete from public.stories where expires_at <= now();
  delete from public.bottles where expires_at <= now();
  delete from public.trip_waiters where expires_at <= now();
  delete from public.media where expires_at <= now();
  delete from public.notification_events where expires_at <= now();
end $$;

revoke execute on function public.register_device_token(text, text),
  public.unregister_device_token(text), public.queue_envelope_push(),
  public.queue_contact_push(), public.cleanup_expired()
  from public, anon, authenticated;
grant execute on function public.register_device_token(text, text),
  public.unregister_device_token(text) to authenticated;
grant execute on function public.cleanup_expired() to service_role;

commit;
