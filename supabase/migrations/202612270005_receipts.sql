-- NanoChat 0.3.5: delivery and read receipts.
begin;

alter table public.envelopes
  add column if not exists read_at timestamptz;
create index if not exists envelopes_sender_status on public.envelopes(sender_id, delivered_at, read_at);

create or replace function public.mark_read(peer_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := public.require_user();
begin
  update public.envelopes
    set read_at = coalesce(read_at, now())
    where recipient_id = me
      and sender_id = peer_id
      and delivered_at is not null
      and read_at is null;
end $$;

create or replace function public.outbox_status()
returns table(id uuid, delivered_at timestamptz, read_at timestamptz)
language sql stable security definer set search_path = '' as $$
  select e.id, e.delivered_at, e.read_at
  from public.envelopes e
  where e.sender_id = public.require_user()
  order by e.created_at desc
  limit 500;
$$;

revoke execute on function public.mark_read(uuid), public.outbox_status()
  from public, anon, authenticated;
grant execute on function public.mark_read(uuid), public.outbox_status()
  to authenticated;

commit;
